"""Connect claims to result cells and static implementation evidence. No repository imports."""

import ast, csv, re, os, math
from collections import defaultdict, deque
from pathlib import Path
from tables import key, val, direction


def project_inputs(args):
    root = args.project.expanduser()
    if root.is_symlink() or not root.is_dir():
        raise ValueError("--project 需要常规源码目录")
    args.project = root = root.resolve()
    ignores = {
        "venv",
        "node_modules",
        "site-packages",
        "build",
        "dist",
        "cache",
        "__pycache__",
        "wandb",
        "logs",
        "outputs",
        "checkpoints",
        "data",
        "datasets",
        "vendor",
        "third_party",
        "secrets",
    }
    files = []
    total = 0
    for parent, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d.lower() not in ignores
            and not (Path(parent) / d).is_symlink()
        )
        for n in sorted(names):
            p = Path(parent) / n
            if n.startswith(".") or p.suffix.lower() not in (
                ".py",
                ".yaml",
                ".yml",
                ".json",
                ".toml",
            ):
                continue
            if (
                p.suffix.lower() != ".py"
                and not re.search(
                    "conf|param|train|model|eval|run|arg|setting|experiment|default|hparam|cfg",
                    n,
                    re.I,
                )
                and not set(p.relative_to(root).parts) & {"configs", "config"}
            ):
                continue
            if re.search(
                "secret|credential|password|token$|private_key|\\.env", n, re.I
            ):
                continue
            if not p.is_file() or p.is_symlink():
                continue
            size = p.stat().st_size
            if size > 3000000:
                raise ValueError(
                    f"{p.name} 超过 3 MB，指定更小的源码目录或单独传入文件"
                )
            total += size
            if total > 30000000 or len(files) >= 360:
                raise ValueError("源码目录超过 30 MB 或 360 个文件，请缩小到相关模块")
            files.append(p)
    if not files:
        raise ValueError("源码目录未找到支持的 Python 或配置文件")
    for z in args.entry:
        if (
            Path(z).is_absolute()
            or ".." in Path(z).parts
            or root / z not in files
            or not z.endswith(".py")
        ):
            raise ValueError("--entry 应指向范围内的 Python 入口")
    args.entry = [Path(z).as_posix() for z in args.entry]
    return files


def trace(a, kind, position, statement, target, observed, status, reason):
    if len(a.trace) >= 600:
        a.warn("仅展示前 600 条证据对应记录。")
        return
    a.trace.append(
        dict(
            kind=kind,
            where=position,
            statement=statement[:255],
            target=target,
            observed=observed,
            status=status,
            next_check=reason,
        )
    )


def comparable_label(label):
    return key(
        re.sub(
            r"\\(?:cite\w*)\{[^}]*\}|\[[\d,\s]+\]|\s*\((?:ours|本文)\)",
            "",
            label,
            flags=re.I,
        )
    )


def check_claims(a):
    """Only connect a magnitude to an unambiguous comparison, preserving the reported unit."""
    bytable = []
    for src, loc, header, rows, locs in a.paper_tables:
        if a.is_ref(src):
            continue
        labels = [comparable_label(row[0]) for row in rows]
        own = [
            j
            for j, row in enumerate(rows)
            if re.search(r"(?i)\bours\b|本文|本方法|proposed", row[0])
        ]
        bytable.append((src, loc, header, rows, locs, labels, own))
    pattern = re.compile(
        r"(?i)(?P<verb>improv\w*|outperform\w*|exceed\w*|beat\w*|gain\w*|reduc\w*|提升|提高|增加|超过|高出|降低|减少|下降)[^。\n;；!?]{0,85}?(?:\bby\s+(?:an?\s+)?|了|达|为|约|(?<=[\u4e00-\u9fff]))?\s*(?P<amount>\d{1,3}(?:\.\d+)?)\s*(?P<unit>percentage\s+points?|个百分点|p\.?p\.?\b|points?\b|分(?=。|[，,\s])|%|％)"
    )
    # Absolute changes in loss and error metrics have no percentage unit.
    scalar = re.compile(
        r"(?i)(?:\b(?:reduce[sd]?|decrease[sd]?|lower(?:s|ed)?|improve[sd]?)\s+(?:the\s+)?(?:MAE|MSE|RMSE|HD95|loss|perplexity|PPL)\s+by\s+|(?:MAE|MSE|RMSE|HD95|loss|perplexity|PPL)\s*(?:下降|降低|减少)(?:了)?\s*)(?P<amount>\d{1,6}(?:\.\d+)?)(?![\w%％]|\.\d|\s*(?:%|％|percentage|points?\b|pp\b|个?百分点|倍|ms\b|mm\b))"
    )
    for src, parts in a.passages.items():
        if a.is_ref(src) or src.lower().endswith((".bib", ".log")):
            continue
        for pos, body in parts:
            for sentence in re.split(
                r"(?<=[。！？!?;；])|(?<=[.])\s+(?=[A-Z])|\n\s*\n", body
            ):
                sent = " ".join(sentence.replace(r"\%", "%").split())
                if not sent or len(sent) > 800:
                    continue
                for match in list(pattern.finditer(sent))+list(scalar.finditer(sent)):
                    amount, tol = val(match["amount"])
                    unit = match.groupdict().get("unit", "absolute")
                    relative = unit in ("%", "％")
                    loc = pos + "，原文 " + sent[:125]
                    if relative and not re.search(
                        r"\brelative(?:ly)?\b|相对", sent, re.I
                    ):
                        trace(
                            a,
                            "提升幅度",
                            pos,
                            sent,
                            "",
                            "百分比与百分点含义不明",
                            "未核验",
                            "先核实分母与绝对或相对提升口径。",
                        )
                        continue
                    claims = []
                    for table, tl, h, rows, ws, labels, own in bytable:
                        if table != src and not table.lower().endswith(
                            (".csv", ".xlsx", ".tsv", ".json")
                        ):
                            continue
                        if len(own) != 1:
                            continue
                        ours = own[0]
                        named = [
                            i
                            for i, name in enumerate(labels)
                            if i != ours and len(name) > 1 and name in key(sent)
                        ]
                        if len(named) != 1:
                            continue
                        peer = named[0]
                        columns = [
                            i
                            for i, header in enumerate(h)
                            if i
                            and len(key(header)) >= 2
                            and key(header) in key(sent)
                            and direction(header)
                        ]
                        if len(columns) != 1:
                            continue
                        j = columns[0]
                        v1, v0 = val(rows[ours][j]), val(rows[peer][j])
                        if v1 is None or v0 is None:
                            continue
                        x, dx = v1
                        y, dy = v0
                        if relative and y <= dy:
                            continue
                        factor = 1
                        if (
                            not relative
                            and unit.lower() not in ("point", "points", "分", "absolute")
                            and max(x, y) <= 1
                            and "%" not in rows[ours][j] + rows[peer][j]
                        ):
                            if key(h[j]) not in (
                                "f1",
                                "acc",
                                "accuracy",
                                "dice",
                                "auc",
                                "auroc",
                                "recall",
                                "precision",
                                "miou",
                                "map",
                                "dsc",
                                "iou",
                                "准确率",
                                "召回率",
                            ):
                                continue
                            factor = 100

                        def gain(u, v):
                            return (
                                direction(h[j])
                                * (u - v)
                                * (100 / v if relative else factor)
                            )

                        d = gain(x, y)
                        edges = [
                            gain(x + i * dx, y + k * dy)
                            for i in (-1, 1)
                            for k in (-1, 1)
                        ]
                        claims.append(
                            (ws[ours], ws[peer], h[j], d, min(edges), max(edges), x, y)
                        )
                    if len(claims) != 1:
                        trace(
                            a,
                            "提升幅度",
                            pos,
                            sent,
                            "",
                            "没有唯一匹配的比较行与列",
                            "未核验",
                            "核对比较对象、指标和测试划分。",
                        )
                        continue
                    p, q, col, delta, lo, hi, x, y = claims[0]
                    a.counts["improvements_checked"] += 1
                    fail = not lo - tol - 1e-8 <= amount <= hi + tol + 1e-8
                    displayunit = (
                        "%"
                        if relative
                        else (
                            "分"
                            if unit.lower() in ("point", "points", "分")
                            else " 个百分点"
                        )
                    )
                    if unit == "absolute": displayunit = ""
                    why = f"{col} 列，本文 {x:g}，对照 {y:g}。按指标方向计算为 {delta:.6g}{displayunit}，原文为 {amount:g}{displayunit}。"
                    nxt = "检查比较对象、绝对与相对变化、是否另有实验设置和四舍五入。"
                    trace(
                        a,
                        "提升幅度",
                        pos,
                        sent,
                        p + " / " + q,
                        why,
                        "待复核" if fail else "数值吻合",
                        nxt,
                    )
                    if fail:
                        a.flag(
                            "gain_claim",
                            "正文声称的提升与指定基线不符",
                            [loc, p, q],
                            why,
                            nxt,
                            dict(
                                metric=col,
                                reported=amount,
                                recomputed=delta,
                                unit=unit,
                                range=[lo, hi],
                            ),
                        )


FIELDS = {
    "lr": "学习率",
    "batch": "批量大小",
    "epochs": "训练轮数",
    "seeds": "随机种子数量",
    "warmup": "预热步数",
    "max_tokens": "最大生成长度",
}
ALIASES = {
    "lr": ("learning_rate", "lr", "init_lr", "base_lr"),
    "epochs": ("epochs", "n_epochs", "num_train_epochs", "max_epochs", "num_epochs"),
    "batch": (
        "batch_size",
        "batchsize",
        "train_batch_size",
        "per_device_train_batch_size",
    ),
    "seeds": ("n_seeds", "num_seeds"),
    "warmup": ("warmup_steps", "num_warmup_steps"),
    "max_tokens": ("max_new_tokens", "max_tokens", "max_output_tokens"),
}
LOOKUP = {key(k): f for f, keys in ALIASES.items() for k in keys}
NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
PHRASES = {
    "lr": "learning[ _-]rate|学习率",
    "batch": "batch[ _-]size|批量大小|批大小",
    "epochs": "(?:training[ _-])?epochs|训练轮数",
    "seeds": "number of (?:random )?seeds|随机种子数量",
    "warmup": "warmup steps|预热步数",
    "max_tokens": "max(?:imum)?[ _-](?:new|output)[ _-]tokens|最大生成长度",
}


def mentions(a):
    for src, parts in a.passages.items():
        if a.is_ref(src) or src.lower().endswith((".log", ".bib")):
            continue
        for pos, body in parts:
            for field, terms in PHRASES.items():
                pat = (
                    r"(?i)(?:\b(?:"
                    + terms
                    + r")|(?:"
                    + terms
                    + r"))\s*(?:is set to|set to|was set to|of|is|was|=|为|设为|设置为|:|：)?\s*("
                    + NUMBER
                    + r")(?!\w|\.\d)"
                )
                if field in ("epochs", "seeds", "warmup"):
                    suffix = {
                        "epochs": "(?:training )?epochs?\\b|轮(?:训练)?",
                        "seeds": "(?:different )?random seeds?\\b|个随机种子",
                        "warmup": "warmup steps?\\b|个预热步",
                    }[field]
                    pat += r"|(?<![\d.])(" + NUMBER + r")\s*(?:" + suffix + ")"
                for m in re.finditer(pat, body):
                    if re.search(
                        r"(?i)(?:baseline|prior work|previous work|对照|基线)[^.\n。]{0,38}$",
                        body[max(0, m.start() - 60) : m.start()],
                    ):
                        continue
                    t = float(m[1] or m[2])
                    loc = pos + "，文本行 " + str(body.count("\n", 0, m.start()) + 1)
                    if math.isfinite(t):
                        yield field, t, loc, m[0]


def implementation(src, ext, txt):
    values = []
    defs = []
    calls = []
    notes = []

    def add(k, n, line, typ):
        if (
            key(k) in LOOKUP
            and isinstance(n, (float, int))
            and not isinstance(n, bool)
            and math.isfinite(n)
        ):
            values.append(
                (LOOKUP[key(k)], float(n), src + "，第 " + str(line) + " 行", typ)
            )

    if ext != ".py":
        for m in re.finditer(
            r'(?mi)(?:^|[,{])\s*["\x27]?([a-z_][\w-]*)["\x27]?\s*[:=]\s*('
            + NUMBER
            + r")(?=[,\s}\]#]|$)",
            txt,
        ):
            add(m[1], float(m[2]), txt.count("\n", 0, m.start(1)) + 1, "配置文件")
        return values, defs, calls, notes
    try:
        t = ast.parse(txt)
    except (SyntaxError, ValueError):
        return values, defs, calls, notes

    def literal(n):
        return n.value if isinstance(n, ast.Constant) else None

    for n in ast.walk(t):
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            for item in n.targets if isinstance(n, ast.Assign) else [n.target]:
                if isinstance(item, ast.Name):
                    add(item.id, literal(n.value), n.lineno, "赋值")
                if isinstance(item, ast.Attribute):
                    add(item.attr, literal(n.value), n.lineno, "属性")
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if isinstance(literal(k), str):
                    add(literal(k), literal(v), v.lineno, "配置字典")
        if isinstance(n, ast.Call):
            fn = getattr(n.func, "id", getattr(n.func, "attr", ""))
            if fn:
                calls.append((fn, src, n.lineno))
            kw = {z.arg: literal(z.value) for z in n.keywords}
            if fn == "add_argument":
                for v in n.args:
                    if isinstance(literal(v), str) and literal(v).startswith("--"):
                        add(literal(v), kw.get("default"), n.lineno, "命令行默认值")
            for k, num in kw.items():
                if k:
                    add(k, num, n.lineno, "调用实参")
            if fn in ("f1_score", "precision_score", "recall_score") and kw.get(
                "average"
            ) in ("macro", "micro", "weighted", "samples"):
                values.append(
                    (
                        fn,
                        kw["average"],
                        src + "，第 " + str(n.lineno) + " 行",
                        "指标聚合",
                    )
                )
        if isinstance(n, ast.ClassDef):
            fw = next(
                (
                    z
                    for z in n.body
                    if isinstance(z, ast.FunctionDef) and z.name in ("forward", "call")
                ),
                None,
            )
            if not fw:
                continue
            defs.append((n.name, src, n.lineno))
            body = [
                z
                for z in fw.body
                if not (
                    isinstance(z, ast.Expr)
                    and isinstance(z.value, ast.Constant)
                    and isinstance(z.value.value, str)
                )
            ]
            if len(body) == 1 and (
                isinstance(body[0], (ast.Pass, ast.Raise))
                or isinstance(body[0], ast.Expr)
                and literal(body[0].value) is Ellipsis
                or isinstance(body[0], ast.Return)
                and isinstance(body[0].value, ast.Name)
                and any(arg.arg == body[0].value.id for arg in fw.args.args[1:])
            ):
                notes.append(
                    (
                        n.name,
                        src,
                        fw.lineno,
                        "入口只返回输入"
                        if isinstance(body[0], ast.Return)
                        else "入口直接抛出异常"
                        if isinstance(body[0], ast.Raise)
                        else "入口没有计算内容",
                    )
                )
    return values, defs, calls, notes


def source_review(a):
    if not a.code_files:
        return
    a.counts["implementation_files"] = len(a.code_files)
    vals = defaultdict(list)
    defs = []
    uses = defaultdict(list)
    placeholders = []
    index = {}
    imports = defaultdict(set)
    for name, (ext, txt) in a.code_files.items():
        v, d, c, ph = implementation(name, ext, txt)
        for f, x, w, how in v:
            vals[f].append((x, w, how))
        for fn, file, line in c:
            uses[fn].append((file, line))
        defs.extend(d)
        placeholders.extend(ph)
        if ext == ".py":
            index[name.removesuffix(".py").replace("/", ".")] = name
            try:
                tree = ast.parse(txt)
            except (ValueError, SyntaxError):
                continue
            for n in ast.walk(tree):
                if isinstance(n, ast.Import):
                    imports[name].update(z.name for z in n.names)
                if isinstance(n, ast.ImportFrom):
                    base = n.module or ""
                    if n.level:
                        directory = name.split("/")[: -n.level]
                        base = ".".join(directory + ([base] if base else []))
                    if base:
                        imports[name].add(base)
                    for z in n.names:
                        imports[name].add((base + "." if base else "") + z.name)
    q = deque(a.args.entry)
    reach = set()
    while q:
        file = q.popleft()
        if file in reach:
            continue
        reach.add(file)
        for mod in sorted(imports[file]):
            local = (
                file.rsplit("/", 1)[0].replace("/", ".") + "." + mod
                if "/" in file
                else mod
            )
            for k in [mod, local, mod + ".__init__"]:
                if k in index:
                    q.append(index[k])
    if reach:
        a.counts["import_graph_files"] = len(reach)
        a.import_graph = sorted(reach)
    doc = " ".join(
        txt
        for src, parts in a.passages.items()
        if not a.is_ref(src) and not src.lower().endswith(".bib")
        for w, txt in parts
    )

    def compare(f, claimed, pos, short, name):
        rows = vals[f]
        scoped = [
            r
            for r in rows
            if not reach or r[1].split("，第 ")[0] in reach or r[2] == "配置文件"
        ]
        candidates = list(dict.fromkeys(scoped))
        values = {r[0] for r in candidates}
        nxt = "核实实际启动参数、覆盖顺序、训练阶段、分布式批量和运行日志。静态常数不能代替真实运行值。"
        if not candidates:
            trace(a, "论文与代码", pos, short, "", "未定位到同一设置", "未核验", nxt)
            return
        matches = any(
            math.isclose(x, claimed, rel_tol=1e-6, abs_tol=1e-13)
            if isinstance(x, float)
            else x == claimed
            for x in values
        )
        state = "多个候选" if len(values) > 1 else "静态值吻合" if matches else "待复核"
        details = "、".join(f"{how} {x}" for x, w, how in candidates[:5])
        target = " / ".join(w for x, w, how in candidates[:5])
        trace(a, "论文与代码", pos, short, target, details, state, nxt)
        a.counts["settings_compared"] += 1
        if not matches and len(values) == 1:
            a.flag(
                "setting_conflict",
                "论文与代码中的" + name + "不同",
                [pos] + [w for x, w, how in candidates[:5]],
                f"原文提到 {short}。代码中定位到{details}。",
                nxt,
                dict(field=f, reported=claimed, literals=sorted(values)),
            )

    seen = set()
    for field, t, pos, short in mentions(a):
        if (field, pos, t) in seen:
            continue
        seen.add((field, pos, t))
        compare(field, t, pos, short, FIELDS[field])
    for src, parts in a.passages.items():
        if a.is_ref(src):
            continue
        for pos, txt in parts:
            for m in re.finditer(
                r"(?i)\b(macro|micro|weighted)[ -]?(F1|recall|precision)\b|\b(F1|recall|precision)[ -]?(macro|micro|weighted)\b",
                txt,
            ):
                f = (m[2] or m[3]).lower() + "_score"
                compare(f, (m[1] or m[4]).lower(), pos, m[0], "指标聚合口径")
    for name, src, line in defs:
        if len(name) < 4 or not re.search(
            r"(?<!\w)" + re.escape(name) + r"(?!\w)", doc
        ):
            continue
        scope = [(p, i) for p, i in uses[name] if not reach or p in reach]
        dloc = f"{src}，第 {line} 行"
        callsites = [f"{p}，第 {i} 行" for p, i in scope[:5]]
        issue = next((x for x in placeholders if x[0] == name and x[1] == src), None)
        note = "核对入口、配置、注册表、子类覆盖、消融开关和真实前向调用。静态搜索不能证明模块实际执行。"
        state = "找到同名构造调用" if scope else "未定位到调用"
        trace(
            a,
            "模块调用",
            dloc,
            name,
            " / ".join(callsites),
            issue[-1] if issue else state,
            "待复核" if issue else state,
            note,
        )
        if issue:
            a.flag(
                "placeholder_module",
                "论文提到的模块可能是占位实现",
                [f"{src}，第 {issue[2]} 行"] + callsites,
                f"{name} 的计算{issue[-1]}。",
                note,
                dict(module=name, static_calls=len(scope)),
            )
        elif reach and not scope:
            a.flag(
                "untraced_module",
                "在入口的静态导入范围内未找到模块调用",
                [dloc] + a.args.entry,
                f"正文提到 {name}，找到了类定义，但未见同名构造调用。",
                note,
                dict(module=name, static_calls=0),
            )


def record(a):
    for item in a.findings:
        if item["code"] in (
            "setting_conflict",
            "gain_claim",
            "placeholder_module",
            "untraced_module",
        ):
            continue
        trace(
            a,
            item["title"],
            item["where"][0],
            item["observation"],
            " / ".join(item["where"][1:]),
            item["id"],
            item["level"],
            item["followup"],
        )
    if not a.trace:
        return
    cols = {
        "kind": "核查项",
        "where": "位置",
        "statement": "原文或观察",
        "target": "对照位置",
        "observed": "对照值或记录号",
        "status": "状态",
        "next_check": "下一步所需证据",
    }

    def guard(text):
        text = str(text)
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text

    with (a.out / "evidence.csv").open("w", encoding="utf-8-sig", newline="") as out:
        w = csv.writer(out)
        w.writerow(cols.values())
        for row in a.trace:
            w.writerow([guard(row[k]) for k in cols])


def trace_entries(a):
    """Separate literal defaults, imports, construction, use and run evidence."""
    for file in a.args.entry:
        if file not in a.code_files:
            a.warn(f"未按入口标识加载 {file}，不能追踪调用。")
            continue
        try:
            tree = ast.parse(a.code_files[file][1])
        except (ValueError, SyntaxError):
            continue
        nodes = list(ast.walk(tree))
        calls = [n for n in nodes if isinstance(n, ast.Call)]
        options = [n for n in calls if getattr(n.func, "attr", "") == "add_argument"]
        parses = [
            n
            for n in calls
            if getattr(n.func, "attr", "")
            in (
                "parse_args",
                "parse_known_args",
                "parse_intermixed_args",
                "parse_known_intermixed_args",
            )
        ]
        if options:
            trace(
                a,
                "参数传递",
                f"{file}，第 {options[0].lineno} 行",
                "命令行参数设置",
                file,
                "找到参数解析语句" if parses else "只找到参数声明，入口未见参数解析",
                "静态检查" if parses else "未核验",
                "检查外部启动器、实际配置、启动命令与训练日志。",
            )
            if not parses:
                a.warn(
                    file
                    + " 入口定义了命令行选项，但未见解析调用。默认值不能视为实际运行参数。"
                )
        for n in nodes:
            if not (
                isinstance(n, ast.Assign)
                and isinstance(n.value, ast.Call)
                and isinstance(n.value.func, ast.Name)
            ):
                continue
            cls = n.value.func.id
            if not cls[:1].isupper() or cls in ("ArgumentParser", "Path", "Namespace"):
                continue
            for name in n.targets:
                if not isinstance(name, ast.Name) or not re.search(
                    r"model|net|backbone|encoder|decoder", name.id, re.I
                ):
                    continue
                uses = [
                    z
                    for z in nodes
                    if isinstance(z, ast.Name)
                    and isinstance(z.ctx, ast.Load)
                    and z.id == name.id
                    and z.lineno >= n.lineno
                ]
                if not uses:
                    a.warn(
                        f"{file} 第 {n.lineno} 行构造 {cls} 后，入口内未见对变量 {name.id} 的读取。请核实外部调用和运行日志。"
                    )
                trace(
                    a,
                    "构造与使用",
                    f"{file}，第 {n.lineno} 行",
                    cls,
                    file,
                    f"同名变量后续读取 {len(uses)} 处",
                    "静态检查" if uses else "未核验",
                    "通过变量读取找调用链，仍需查看模型是否接收实际数据。",
                )
    if not a.args.entry:
        return
    for file in getattr(a, "import_graph", []):
        if file not in a.code_files:
            continue
        try:
            tree = ast.parse(a.code_files[file][1])
        except (ValueError, SyntaxError):
            continue
        for cls in (x for x in ast.walk(tree) if isinstance(x, ast.ClassDef)):
            if cls.bases or cls.decorator_list:
                continue
            methods = {
                z.name: z
                for z in cls.body
                if isinstance(z, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            op = methods.get("forward")
            if not op:
                continue
            assigned = {
                n.attr
                for n in ast.walk(cls)
                if isinstance(n, ast.Attribute)
                and isinstance(n.ctx, ast.Store)
                and getattr(n.value, "id", "") == "self"
            }
            if any(
                getattr(q.func, "id", "") == "setattr"
                for q in ast.walk(cls)
                if isinstance(q, ast.Call)
            ):
                continue
            assigned.update(
                t.id
                for n in cls.body
                if isinstance(n, ast.Assign)
                for t in n.targets
                if isinstance(t, ast.Name)
            )
            for q in ast.walk(op):
                if (
                    isinstance(q, ast.Call)
                    and isinstance(q.func, ast.Attribute)
                    and getattr(q.func.value, "id", "") == "self"
                ):
                    if q.func.attr not in assigned and q.func.attr not in methods:
                        trace(
                            a,
                            "前向依赖",
                            f"{file}，第 {q.lineno} 行",
                            cls.name + ".forward",
                            file,
                            "类内未定位到 self." + q.func.attr + " 的定义",
                            "未核验",
                            "检查初始化、外部属性注入或省略的代码。",
                        )
                        a.warn(
                            f"{file} 第 {q.lineno} 行调用 self.{q.func.attr}，在类内未定位到定义。请核对属性注入和初始化。"
                        )
