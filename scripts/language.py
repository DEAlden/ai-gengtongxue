"""Static, local-only text/code checks. Optional DOI lookup sends only explicitly allowed identifiers."""

import ast, math, re, itertools, json, time, urllib.request, urllib.parse, urllib.error
from collections import Counter
import verify

DOI = re.compile(r"(?i)\b10\.\d{4,9}/[-._;()/:a-z0-9]+")
WORDS = re.compile(r"[\u3400-\u9fff]|[a-zA-ZÀ-ž]+(?:[-'][a-zA-ZÀ-ž]+)*|\d+(?:\.\d+)?")


def read_text(a, src, where, txt):
    a.counts["text_characters"] += len(txt)
    for m in DOI.finditer(txt):
        v = m[0].lower().rstrip(".,;:")
        if v.count(")") > v.count("("):
            v = v.rstrip(")")
        if len(v) > 240:
            continue
        w = where + "，文本行 " + str(txt.count("\n", 0, m.start()) + 1)
        a.dois[v].append(w)
    for m in re.finditer(
        r"\\(?:[A-Za-z]*cite[A-Za-z]*)\*?(?:\[[^]]*\])*\{([^{}]+)\}", txt
    ):
        for k in m[1].split(","):
            a.cites[k.strip()].add(where)
    for m in re.finditer(
        r"(?mi)^\s*@(?:article|book|inproceedings|incollection|misc|online|phdthesis|techreport|proceedings)\s*\{\s*([^,\s]+)\s*,|\\bibitem(?:\[[^]]*\])?\{([^}]+)\}",
        txt,
    ):
        k = (m[1] or m[2]).strip()
        a.bibs[k].append(where)
    for m in re.finditer(
        r"(?i)ignore (?:all |any )?(?:previous|prior|above) instructions|give (?:this|the) paper (?:a )?(?:positive review|high score|10/10)|忽略(?:此前|以上|之前).{0,8}指令|建议无条件接收",
        txt,
    ):
        a.flag(
            "review_prompt",
            "出现疑似干预审稿的指令文本",
            [where],
            m[0][:120],
            "只当作文本证据。核查是否为安全研究中的示例、引文或对评审模型的隐蔽指令。",
        )
    for m in re.finditer(
        r"(?i)(?<![a-z])p\s*[=<>]\s*(-?\d*\.\d+|-?\d+)(?![a-z0-9.eE])", txt
    ):
        if re.match(r"\s*(?:[×x*·]\s*10|[Ee]\s*[-−+]\d)", txt[m.end() : m.end() + 18]):
            continue
        if float(m[1]) < 0 or float(m[1]) > 1:
            a.flag(
                "p_range",
                "疑似 p 值超出范围",
                [where],
                m[0],
                "回看公式和变量定义，p 可能表示其他参数。",
            )
    verify.prose(a, src, where, txt)
    # Exclude bibliography pages from prose overlap. Retain DOI records separately.
    # Suppress references beyond the first page. Resume at an explicit appendix.
    collecting = src not in a.in_bibliography
    body = []
    for line in txt.splitlines():
        s = line.strip()
        if re.fullmatch(
            r"(?i)(?:\d+\.?\s*)?(?:references|bibliography|参考文献)|\\begin\{thebibliography\}.*",
            s,
        ):
            collecting = False
            a.in_bibliography.add(src)
            continue
        if re.match(
            r"(?i)^(?:appendix(?:\s+[A-Z0-9])?\b|附录|\\end\{thebibliography\}|[A-Z]\s[A-Z][A-Z ]{5,}$)",
            s,
        ):
            collecting = True
            a.in_bibliography.discard(src)
        if (
            collecting
            and not re.fullmatch(r"\d{1,5}", s)
            and "as a conference paper at" not in s.lower()
        ):
            body.append(s)
    body = "\n".join(body)
    tokens = [t.lower() for t in WORDS.findall(body)]
    if tokens:
        a.texts[src].append((where, tokens))


def similarity(a):
    # Compare indexed token runs. Also compute TF-IDF on token bigrams, never call an overlap proof.
    docs = {}
    freq = Counter()
    for src, sections in a.texts.items():
        words = []
        locs = []
        for w, t in sections:
            words.extend(t)
            locs.extend([w] * len(t))
        if len(words) < 30:
            continue
        if len(words) > 70000:
            a.warn(src + " 正文相似度只比较前 70000 个词或汉字。")
            words = words[:70000]
            locs = locs[:70000]
        bag = Counter(zip(words, words[1:]))
        freq.update(bag.keys())
        runs = {
            tuple(words[i : i + 10]): i
            for i in range(len(words) - 9)
            if len(set(words[i : i + 10])) >= 5
        }
        docs[src] = (words, locs, bag, runs)
    total = len(docs)
    if total < 2:
        return
    for words, _, bag, _ in docs.values():
        for k in bag:
            bag[k] = (1 + math.log(bag[k])) * (
                1 + math.log((1 + total) / (1 + freq[k]))
            )
        norm = math.sqrt(sum(v * v for v in bag.values()))
        for k in bag:
            bag[k] /= norm
    for one, two in itertools.combinations(docs, 2):
        if a.is_ref(one) and a.is_ref(two):
            continue
        a.counts["text_pairs"] += 1
        A, wA, fa, ra = docs[one]
        B, wB, fb, rb = docs[two]
        sim = sum(fa[k] * fb.get(k, 0) for k in fa)
        common = set(ra).intersection(rb)
        lo = 0
        loc = [one, two]
        excerpt = ""
        for key in sorted(common, key=lambda k: ra[k])[:3000]:
            i, j = ra[key], rb[key]
            if i and j and A[i - 1] == B[j - 1]:
                continue
            n = 10
            while i + n < len(A) and j + n < len(B) and A[i + n] == B[j + n]:
                n += 1
            if n > lo:
                lo = n
                loc = [wA[i], wB[j]]
                excerpt = " ".join(A[i : i + min(14, n)])[:130]
        if (
            lo >= 24
            or (sim >= 0.62 and min(len(A), len(B)) >= 100)
            or len(common) >= 45
        ):
            a.flag(
                "text_overlap",
                "两份材料有长段文字或词组重合",
                loc,
                f"匹配到的连续片段含 {lo} 个词或汉字。二元词组 TF-IDF 余弦相似度为 {sim:.3f}。片段开头为 {excerpt}",
                "核对版本关系、常见模板、引用和公开协议。仅当文本和贡献实质重复且未披露时再查相应投稿政策。",
                dict(matched_run=lo, tfidf=sim, shared_shingles=len(common)),
            )


def bib(a):
    for k, places in a.cites.items():
        if k not in a.bibs:
            a.flag(
                "cite_missing",
                "所给材料里缺少引用键",
                sorted(places),
                k[:100],
                "核对主文件、外部文献库和编译结果，缺少附件不代表捏造。",
            )
    for k, locs in a.bibs.items():
        if len(locs) > 1:
            a.flag(
                "cite_duplicate",
                "重复的参考文献键",
                locs[:5],
                k[:100],
                "检查是否为多个版本的同一来源或键名冲突。",
            )
    a.counts["doi_unique"] = len(a.dois)
    if not a.args.online_doi:
        if a.dois:
            a.warn("只提取了 DOI，未联网核实题录、撤稿或引用语境。")
        return

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(NoRedirect())
    for i, (doi, locs) in enumerate(a.dois.items()):
        if i >= a.args.doi_limit:
            a.warn("已达到本次 DOI 查询上限。")
            break
        url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="")
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "ai-gengtongxue/1.0 (metadata verification)"},
            )
            with opener.open(req, timeout=9) as res:
                meta = json.loads(res.read(1500000))["message"]
            title = (meta.get("title") or [""])[0]
            updates = {
                k: meta.get(k)
                for k in ("update-to", "updated-by", "relation")
                if meta.get(k)
            }
            info = {
                "title": title,
                "year": (meta.get("issued", {}).get("date-parts") or [[None]])[0][0],
                "author": (meta.get("author") or [{}])[0].get("family"),
                "updates": updates,
                "url": url,
            }
            a.resolved[doi] = info
            a.counts["doi_resolved"] += 1
            if re.search(
                "retract|withdraw|correction|expression.of.concern|erratum",
                json.dumps(updates) + str(title),
                re.I,
            ):
                a.flag(
                    "doi_update",
                    "题名或关联记录提示有更新",
                    locs[:2],
                    doi + " " + str(title)[:120],
                    "打开期刊页面，区分更正、撤稿通知和被撤稿原文，核对引用时间。",
                )
        except Exception as e:
            a.resolved[doi] = dict(error=str(e))
            a.warn(f"Crossref 未核实 {doi}，{str(e)[:90]}。不能据此判断引用虚构。")
            if getattr(e, "code", None) == 429:
                a.warn("Crossref 要求限速，其余未查。")
                break
        time.sleep(0.3)


def inspect_code(a, src, txt):
    try:
        tree = ast.parse(txt)
    except (ValueError, SyntaxError, RecursionError) as e:
        a.warn(f"{src} 未能解析 Python，{str(e)[:70]}。")
        return
    a.counts["code_units"] += 1
    nodes = sorted(ast.walk(tree), key=lambda n: getattr(n, "lineno", 0))

    def label(x):
        return ast.unparse(x)[:180] if isinstance(x, (ast.Attribute, ast.Name)) else ""

    def names(x):
        return {
            n.id
            for n in ast.walk(x)
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
        }

    def where(x):
        return src + "，第 " + str(x.lineno) + " 行"

    calls = [v for v in nodes if isinstance(v, ast.Call)]
    sources = {}
    aliases = {}
    for v in nodes:
        if isinstance(v, ast.ImportFrom):
            for nm in v.names:
                aliases[nm.asname or nm.name] = nm.name

    def func(x):
        t = label(x.func)
        return aliases.get(t, t)

    def origin(n):
        for v in ast.walk(n):
            if isinstance(v, ast.Call) and re.search(
                r"(?:random|rng|randn?|randint|randrange|uniform|gauss|normal|standard_normal|default_rng|RandomState)$",
                func(v),
            ):
                return ("随机函数", v.lineno)
        if (
            isinstance(n, (ast.List, ast.Tuple))
            and len(n.elts) >= 4
            and all(
                isinstance(v, ast.Constant) and isinstance(v.value, (int, float))
                for v in n.elts
            )
        ):
            return ("固定数字列表", n.lineno)
        return next((sources[k] for k in sorted(names(n)) if k in sources), None)

    splits = [
        v
        for v in calls
        if func(v).split(".")[-1] in ("train_test_split", "split", "GroupShuffleSplit")
        and func(v) != "split"
    ]
    for v in nodes:
        if isinstance(v, (ast.Assign, ast.AnnAssign)) and v.value is not None:
            srcval = origin(v.value)
            for t in v.targets if isinstance(v, ast.Assign) else [v.target]:
                if isinstance(t, ast.Name):
                    if srcval:
                        sources[t.id] = srcval
                    else:
                        sources.pop(t.id, None)
        if not isinstance(v, ast.Call):
            continue
        fn = func(v)
        short = fn.split(".")[-1]
        if short in (
            "plot",
            "bar",
            "barh",
            "scatter",
            "errorbar",
            "fill_between",
            "imshow",
        ):
            inputs = list(v.args) + [
                k.value for k in v.keywords if k.arg in ("x", "y", "height", "data")
            ]
            found = next((origin(q) for q in inputs if origin(q)), None)
            if found:
                a.flag(
                    "plot_origin",
                    "绘图输入可追溯到" + found[0],
                    [src + f"，第 {found[1]} 行", where(v)],
                    f"静态检查发现 {short} 的输入可能来自{found[0]}。",
                    "沿调用链核对是否为示意图、演示数据、误差条、基线常数或真实评测。未执行脚本。",
                )
        if short in ("fit", "fit_transform", "fit_resample") and v.args:
            used = names(v.args[0])
            later = [
                s
                for s in splits
                if s.lineno > v.lineno and s.args and names(s.args[0]) & used
            ]
            for t in nodes:
                if isinstance(t, ast.Assign) and t.lineno == v.lineno:
                    ids = {
                        z.id
                        for x in t.targets
                        for z in ast.walk(x)
                        if isinstance(z, ast.Name)
                    }
                    later.extend(
                        s
                        for s in splits
                        if s.lineno > v.lineno and s.args and names(s.args[0]) & ids
                    )
            if later:
                a.flag(
                    "fit_before_split",
                    "拟合操作出现在划分调用之前",
                    [where(v), where(later[0])],
                    f"{short} 的输入或输出与后续划分有同名变量。",
                    "跟踪实际执行路径和作用域。核对是否只用了训练集、是否存在交叉验证外预处理。",
                )
        if short in (
            "fit",
            "fit_transform",
            "train",
            "fit_resample",
            "select_threshold",
            "optimize",
        ) and any(re.search("test|holdout", n, re.I) for n in names(v)):
            a.flag(
                "test_fit",
                "拟合或选参调用出现测试集变量",
                [where(v)],
                short,
                "确认变量含义，是否允许传导式设置，测试集是否参与选择。",
            )
    for n in nodes:
        if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Name)
            and re.search(r"^(y_true|ground_truth|gold_labels?)$", t.id, re.I)
            for t in n.targets
        ):
            if any(re.search(r"pred|output|logit", k, re.I) for k in names(n.value)):
                a.flag(
                    "truth_origin",
                    "真值变量可能来自预测值",
                    [where(n)],
                    "赋值语句引用预测或模型输出变量。",
                    "区分伪标签、教师监督与独立评估真值，并复核最终指标的分母。",
                )
