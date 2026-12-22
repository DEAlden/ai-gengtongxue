"""Adapters for selected offline checks. Keep third-party signals separate from decisions."""

from collections import defaultdict
import re, math, json
import numpy as np
from scipy.stats import chi2
from vendor import (
    agreement,
    stats_check as st,
    interval_check as ci,
    table_math_check as tm,
    model_table_check as model,
    star_check as stars,
    reference_audit as refs,
)

TITLE = {
    "reported_p_inconsistent": "统计量与 p 值需要核对",
    "ci_bounds_invalid": "置信区间端点或估计值需要核对",
    "ci_p_inconsistent": "比值估计的置信区间与 p 值不吻合",
    "ci_asymmetric": "区间在对数尺度上不对称",
    "reported_t_inconsistent": "根据两组汇总量复算的 t 值不同",
    "reported_chi2_inconsistent": "按例数复算的卡方值不同",
    "regression_row_inconsistent": "回归系数、标准误或检验结果不一致",
    "anova_table_inconsistent": "方差分析表的数值关系需要核对",
    "count_percent_mismatch": "例数与百分比不吻合",
    "table_total_mismatch": "合计与分项不吻合",
    "subgroup_sum_mismatch": "正文分组人数之和与总数不一致",
    "effect_size_inconsistent": "效应量与检验统计量不一致",
    "significance_star_mismatch": "显著性标记与数据不吻合",
    "correlation_matrix_invalid": "所列相关矩阵需要核对",
    "reference_year_implausible": "文献年份超出合理范围",
    "reference_pages_implausible": "文献页码顺序需要核对",
    "reference_doi_malformed": "文献 DOI 书写异常",
    "reference_doi_publisher_mismatch": "DOI 前缀与期刊出版方待核",
    "reference_arxiv_inconsistent": "预印本编号与年份待核",
}


def finite(x):
    if isinstance(x, dict):
        return {str(k): finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [finite(v) for v in x]
    if isinstance(x, np.generic):
        x = x.item()
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def accept(a, items, doc, where):
    for v in items:
        typ = v["type"]
        stat = finite(v.get("stat", {}))
        if typ == "reference_ai_tool_artifact":
            continue
        if typ == "effect_size_inconsistent" and re.search(
            r"(?:∆|Δ|change in|incremental)\s*R", v.get("location", ""), re.I
        ):
            continue
        location = (
            v.get("location", where)
            .replace(where + "#表1", where)
            .replace("#正文:", "，原文 ")
            .replace("#", "，")
        )
        title = TITLE.get(typ, "统计报告需要核对")
        desc = (
            v.get("explanation", "请对照原始记录核查。")
            .split("请核对")[0]
            .split("请对照")[0]
            .split("（决策性")[0]
            .split("；")[0]
        )
        next_step = "结合原始表格复核样本范围、舍入、校正、检验方向和实际统计模型。"
        if typ.startswith("reference_"):
            next_step = "对照出版页面与预印本版本。期刊论文可能先发表后上传，换出版社也会改变 DOI 前缀。"
            desc = "题录解析结果为 " + json.dumps(stat, ensure_ascii=False)[:210] + "。"
        elif typ == "subgroup_sum_mismatch":
            ar = stat["sentences"][0]
            desc = (
                f"原文给出总数 {ar['total']}，各组 {ar['parts']} 的和为 {ar['sum']}。"
            )
            next_step = "核对是互斥完备分组，还是另有组别、失访、缺失或排除。"
        elif (
            typ in ("reported_p_inconsistent", "ci_p_inconsistent")
            and "recomputedRange" in stat
        ):
            lo, hi = stat["recomputedRange"]
            desc = f"原报 {stat.get('reported', '')}，按统计量的显示精度重算，p 值范围为 {lo:.4g} 至 {hi:.4g}。"
            if hi == 0:
                desc = f"原报 {stat.get('reported', '')}，复算的 p 值小于计算精度。"
            if stat.get("oneTailedConsistent"):
                desc += "按单侧检验可解释。"
            if typ.startswith("ci_"):
                next_step = "核实是否为同一模型的 Wald 区间。精确法、Bootstrap 或多重校正可能解释差异。"
        elif typ == "table_total_mismatch" and stat.get("cells"):
            item = stat["cells"][0]
            desc = f"第 {item.get('row')} 行第 {item.get('col')} 列报告 {item.get('reported')}，分项合计 {item.get('sum')}。"
            next_step = "复核是否包含未单列的其他类别、缺失数据或交叉分类。"
        elif typ == "ci_asymmetric":
            next_step = "先核对区间构造方法，不适用于非 Wald 区间。"
        desc = desc.replace("；", "。").strip(" ，。") + "。"
        label = "statistic" if typ == "reported_p_inconsistent" else typ
        sig = (label, location, repr(stat))
        if sig in a.seen_extra:
            continue
        a.seen_extra.add(sig)
        a.flag(
            label,
            title,
            [location],
            desc,
            next_step,
            dict(rule=typ, source="HoneyMeta/geng-skills", values=stat),
        )


def guard(a, where, name, func):
    try:
        return func()
    except Exception as e:
        a.warn(f"{where} 的{name}未完成，{type(e).__name__}。请核对输入格式。")
        if name not in a.failed:
            a.failed.append(name)
        return None


def prose(a, src, where, txt):
    if len(txt) > 1200000:
        a.warn(where + " 的统计与题录解析只取前 120 万字符。")
        txt = txt[:1200000]
    a.passages[src].append((where, txt))
    if src.lower().endswith(".bib"):
        return

    def run():
        tests = st.extract_reported_tests(txt)
        count = 0
        for test in tests:
            lo, hi, _ = st.p_interval(test, chi2.sf)
            if all(math.isfinite(float(x)) for x in (lo, hi)):
                count += 1
        a.counts["p_recomputed"] += count
        accept(a, st.check_reported_tests(txt, where, chi2.sf), src, where)
        accept(a, st.check_effect_sizes(txt, where), src, where)
        accept(a, ci.check_text_intervals(txt, where), src, where)
        accept(a, tm.check_subgroup_sums(txt, where), src, where)

    guard(a, where, "正文统计检查", run)


def grouped(a, src, where, h, data, notes=""):
    if len(data) > 2500 or len(h) > 140 or len(h) < 2:
        return
    rich = {
        "index": 0,
        "caption": "",
        "notes": notes,
        "rows": [[{"text": s} for s in r] for r in [h] + data],
    }

    def run():
        a.counts["expanded_tables"] += 1
        for fn in (tm.check_count_percent, tm.check_totals):
            accept(a, fn(rich, where), src, where)
        accept(a, ci.check_table_intervals([rich], where), src, where)
        accept(a, st.check_summary_tables([rich], where, chi2.sf), src, where)
        items, checked = model.check_model_tables([rich], where, chi2.sf)
        a.counts["model_tables_checked"] += int(checked)
        accept(a, items, src, where)
        checks = stars.check_star_tables([rich], where)
        accept(a, checks[0] if isinstance(checks, tuple) else checks, src, where)

    guard(a, where, "表格统计检查", run)


def score_stats(a, r, w):
    if not (
        r.get("sd")
        and r.get("mean")
        and r.get("integer", "").lower() in ("yes", "是", "true", "1")
    ):
        return

    def run():
        n = int(r["n"])
        k = int(r.get("items") or 1)
        if (
            not 2 <= n
            or k < 1
            or n * k > 30000
            or any(
                not re.fullmatch(r"-?\d{1,9}(?:\.\d{1,10})?", r[x].strip())
                for x in ("mean", "sd")
            )
        ):
            a.warn(w + " 的整数标准差检查超出计算范围或精度未注明。")
            return
        if float(r["sd"]) < 0:
            return
        scale = (
            [int(r["min"]), int(r["max"])] if r.get("min") and r.get("max") else None
        )
        if scale and scale[0] >= scale[1]:
            a.warn(w + " 量表上下界无效。")
            return
        D = agreement.grimmer(r["mean"], r["sd"], n, k, scale)
        if D["status"] == "not_testable":
            a.counts["grimmer_uninformative"] += 1
            return
        a.counts["grimmer_checked"] += 1
        if D["status"] == "inconsistent" and not D.get("note"):
            alt = (
                "按总体标准差计算可以吻合。"
                if any("总体" in f["slip"] for f in D.get("slips", []))
                else ""
            )
            a.flag(
                "integer_sd",
                "整数评分的均值与标准差无法同时成立",
                [w],
                f"n = {n}，均值 {r['mean']}，样本标准差 {r['sd']}。允许显示精度的舍入后，未找到满足约束的整数平方和。"
                + alt,
                "复核整数假设、条目数、缺失评分、标准差分母与是否报告了标准误。",
                dict(
                    n=n,
                    items=k,
                    scale=scale,
                    mean=r["mean"],
                    sd=r["sd"],
                    source="Get-AI-Team/paper-lie-detector",
                    alternatives=D.get("slips", []),
                ),
            )

    guard(a, w, "整数标准差检查", run)


def two_groups(a, record, locations):
    for r, w in zip(record, locations):
        if r.get("design", "").lower() not in (
            "independent",
            "independent_t",
            "独立样本",
        ):
            a.warn(w + " 未明确是独立两组，跳过 t 检验。")
            continue

        def run():
            if (
                not all(1 < int(r[k]) <= 10**7 for k in ("n1", "n2"))
                or min(float(r[k]) for k in ("sd1", "sd2")) <= 0
            ):
                raise ValueError()
            D = agreement.ttest(
                **{k: r[k] for k in ("m1", "m2", "n1", "n2", "sd1", "sd2", "p")},
                t=r.get("t") or None,
            )
            a.counts["two_group_tests"] += 1
            if D["status"] == "inconsistent":
                alt = [x["slip"] for x in D.get("slips", [])]
                a.flag(
                    "two_group_t",
                    "两组汇总数据与所报检验不一致",
                    [w],
                    D["detail"]
                    + "。"
                    + ("候选解释包括" + "、".join(alt) + "。" if alt else ""),
                    "核实是否独立、是否有协变量校正、是否为单侧，以及 SD 和 SEM 的标记。",
                    dict(
                        source="Get-AI-Team/paper-lie-detector",
                        alternatives=D.get("slips", []),
                        summary={
                            k: r[k] for k in ("m1", "m2", "n1", "n2", "sd1", "sd2", "p")
                        },
                    ),
                )

        guard(a, w, "两组 t 检验", run)


def bibliography(a):
    """Do not assume that a DOI or an arXiv upload proves that a citation supports a claim."""
    owners = defaultdict(list)
    for src, parts in a.passages.items():
        for where, txt in parts:
            entries = []
            if src.lower().endswith(".bib"):
                blocks = list(
                    re.finditer(
                        r"(?mi)^\s*@(?!comment|string|preamble)\w+\s*[({]\s*([^,]+),",
                        txt,
                    )
                )
                for i, m in enumerate(blocks):
                    body = txt[
                        m.end() : blocks[i + 1].start()
                        if i + 1 < len(blocks)
                        else len(txt)
                    ]
                    fields = {
                        k.lower(): s.strip().replace("{", "").replace("}", "")
                        for k, s in re.findall(
                            r'(?is)\b(author|title|year|journal|booktitle|pages|eprint|doi|url)\s*=\s*["{]([^"}]+)["}]',
                            body,
                        )
                    }
                    line = txt.count("\n", 0, m.start()) + 1
                    text = ". ".join(
                        fields[k]
                        for k in (
                            "author",
                            "year",
                            "title",
                            "journal",
                            "booktitle",
                            "pages",
                        )
                        if k in fields
                    )
                    if fields.get("doi"):
                        text += ". DOI: " + fields["doi"]
                    if fields.get("eprint"):
                        text += ". arXiv:" + fields["eprint"]
                    entries.append(
                        dict(
                            fields,
                            text=text,
                            key=m[1].strip(),
                            location=f"{src}，行 {line}，{m[1].strip()}",
                        )
                    )
            else:
                cite = re.split(
                    r"(?mi)^\s*(?:bibliography|references|参考文献)\s*$",
                    txt,
                    maxsplit=1,
                )
                if len(cite) == 2:
                    for x in re.finditer(
                        r"(?ms)^\s*\[(\d+)\]\s*(.*?)(?=^\s*\[\d+\]\s*|\Z)", cite[1]
                    ):
                        entries.append(
                            dict(
                                text=x[2][:650],
                                number=int(x[1]),
                                location=where + f"，参考文献 [{x[1]}]",
                            )
                        )
            if not entries:
                continue
            if len(entries) > 2000:
                a.warn(where + " 仅核对前 2000 个题录条目。")
                entries = entries[:2000]
            a.counts["bibliography_entries"] += len(entries)
            alerts, _ = refs.audit_references(entries, "", where)
            accept(a, alerts, src, where)
            for v in entries:
                doi = v.get("doi") or ""
                if not doi:
                    m = re.search(r"(?i)10\.\d{4,9}/[-._;()/:a-z0-9]+", v["text"])
                    if m:
                        doi = m[0]
                doi = (
                    re.sub(r"(?i)^https?://(?:dx\.)?doi\.org/", "", doi)
                    .lower()
                    .strip()
                    .rstrip(".,;")
                )
                if not doi:
                    continue
                if v.get("title"):
                    owners[doi].append(v)
    from difflib import SequenceMatcher

    def match(x, y):
        clean = lambda s: re.sub(r"[\W_]+", "", re.sub("<[^>]+>", "", s).lower())
        u, v = clean(x), clean(y)
        return (
            len(u) >= 10
            and len(v) >= 10
            and SequenceMatcher(None, u[:500], v[:500]).ratio() < 0.68
        )

    for doi, records in owners.items():
        if len(records) > 1:
            for record in records[1:]:
                if match(records[0]["title"], record["title"]):
                    a.flag(
                        "doi_title_conflict",
                        "同一 DOI 对应不同题名",
                        [records[0]["location"], record["location"]],
                        f"两条文献均使用 {doi}，题名分别为 {records[0]['title'][:140]} 和 {record['title'][:140]}。",
                        "查出版社页面，核实译名、更名、勘误或 DOI 误贴。",
                        dict(doi=doi),
                    )
        official = a.resolved.get(doi, {})
        if official.get("title"):
            for record in records:
                a.counts["doi_titles_compared"] += 1
                if match(official["title"], record["title"]):
                    a.flag(
                        "doi_metadata",
                        "Crossref 题名与文献条目有较大差异",
                        [record["location"]],
                        f"DOI {doi}。条目题名为 {record['title'][:160]}，Crossref 题名为 {official['title'][:160]}。",
                        "回查出版版本、译名和勘误。即使题录吻合也需核实引用语境。",
                        dict(doi=doi, url=official.get("url")),
                    )


def barcheck(a):
    from vendor.bars import detect_bars

    for (filename, chart), group in a.bars.items():
        ims = [
            d
            for d in a.images
            if a.sources[d["source"]]["name"] == filename and d["where"] == d["source"]
        ]
        if len(ims) != 1:
            a.warn(f"{filename} 未提供唯一的独立柱状图文件，不能比较柱高。")
            continue
        im = ims[0]
        bars, baseline = detect_bars(im["gray"])
        if len(bars) != len(group) or len(group) < 3:
            a.warn(
                f"{filename} 检出 {len(bars)} 根柱，表中有 {len(group)} 项，需要至少 3 项且数量一致，未比较。"
            )
            continue
        origin = {r.get("baseline", "") for r, w in group}
        try:
            if len(origin) != 1 or any(
                r.get("axis", "linear").strip().lower() != "linear" for r, w in group
            ):
                raise ValueError()
            obs = np.array([float(r["reported"]) for r, w in group])
            zero = float(next(iter(origin)))
            x = obs - zero
            if not np.isfinite(x).all() or np.min(x) <= 0:
                raise ValueError()
        except ValueError:
            a.warn(filename + " 要求同一线性基线和大于基线的数值。未比较柱高。")
            continue
        y = np.array([b.height for b in bars])
        factor = float(np.median(y / x))
        delta = y - factor * x
        a.counts["bars_compared"] += len(group)
        for i, (r, w) in enumerate(group):
            if abs(delta[i]) > max(4, 0.05 * factor * x[i]):
                b = bars[i]
                a.flag(
                    "bar_mismatch",
                    "柱高与标注值的比例不一致",
                    [im["where"], w],
                    f"第 {i + 1} 根柱高 {b.height} 像素，按基线 {zero:g} 与各柱比例中位数推算应为 {factor * x[i]:.1f} 像素。",
                    "确认从左到右顺序、截断纵轴、颜色、误差棒和柱顶定位。只适用于单面板的非堆叠线性柱图。",
                    dict(
                        index=i + 1,
                        reported=float(obs[i]),
                        origin=zero,
                        preview_heights=y.tolist(),
                        pixels_per_unit=factor,
                        source="adu2077/papercheck",
                    ),
                    panels=[
                        (
                            im["gray"],
                            [b.x, baseline - b.height, b.x + b.width, baseline],
                        )
                    ],
                )


def cross_blocks(a):
    """Index overlapping short runs; verify maximal shared subsequences across distinct tables."""
    seen = defaultdict(list)
    flagged = set()
    compared = 0
    for term in a.blocks:
        loc, name, col, lines = term
        for i in range(len(col) - 5):
            w = tuple(col[i : i + 6])
            if None in w or len(set(w)) < 5:
                continue
            if np.ptp(np.diff(w)) <= 1.0e-10:
                continue
            for old, idx in seen[w][:12]:
                l1, n1, x, positions = old
                if l1 == loc or (l1, n1, loc, name) in flagged:
                    continue
                compared += 1
                length = 6
                while (
                    idx + length < len(x)
                    and i + length < len(col)
                    and x[idx + length] is not None
                    and x[idx + length] == col[i + length]
                ):
                    length += 1
                if length == 6 and min(len(col), len(x)) > 16:
                    continue
                flagged.add((l1, n1, loc, name))
                a.flag(
                    "copied_block",
                    "不同数据表含相同的连续测量片段",
                    [positions[idx] + "，列 " + n1, lines[i] + "，列 " + name],
                    f"不同位置的 {length} 个连续数值完全相同。依次核对两列的原始行号和实验分组。",
                    "排除同一对照组、重复导出、相同样本、固定时间表以及共用校准数据。",
                    dict(
                        first_rows=[idx + 2, idx + length + 1],
                        second_rows=[i + 2, i + length + 1],
                        length=length,
                    ),
                )
            if len(seen[w]) < 12:
                seen[w].append((term, i))
            if len(seen) > 200000:
                a.warn("连续片段索引达到上限，剩余列未比对。")
                return
    a.counts["block_candidates"] += compared


def partial_pm(a):
    """Compare mean ± spread jointly across different files. Common control rows are not novel findings."""
    from tables import key

    index = defaultdict(list)
    seen = set()
    rx = re.compile(r"^\s*([-−+]?\d*\.?\d+)\s*(?:±|\\pm|\+/-)\s*(\d*\.?\d+)")
    pairs = 0
    for src, loc, h, rows, places in a.paper_tables:
        if len(h) < 5:
            continue
        for row, where in zip(rows, places):
            v = []
            for i, s in enumerate(row[1:]):
                m = rx.match(re.sub(r"[{}$*]", "", s))
                if m:
                    v.append((i, float(m[1].replace("−", "-")), float(m[2])))
            if len(v) < 4 or len({k[1:] for k in v}) < 3:
                continue
            label = key(re.sub(r"(?i)\b(?:ours|proposed)\b|\[[0-9, ]+\]", "", row[0]))
            group = (len(h), tuple(x[0] for x in v))
            for oldsrc, name, cols, oldloc, values in index[group]:
                if oldsrc == src or (a.is_ref(src) and a.is_ref(oldsrc)):
                    continue
                if (
                    not label
                    or not name
                    or name == label
                    or name.startswith(label)
                    or label.startswith(name)
                ):
                    continue
                if (oldsrc, src, label, name) in seen:
                    continue
                pairs += 1
                if pairs > 150000:
                    a.warn("含标准差的局部比对达到配对上限。")
                    return
                hits = [u[0] + 2 for u, w in zip(v, values) if u[1:] == w[1:]]
                if len(hits) < 4 or len(hits) < 0.70 * len(v):
                    continue
                seen.add((oldsrc, src, label, name))
                a.flag(
                    "paired_values",
                    "不同署名行中均值和离散度同时相同",
                    [oldloc, where],
                    f"{len(v)} 个可比位置中，{len(hits)} 处均值和 ± 后的数值都相同。对应列号为 {hits}。",
                    "目前按列位置筛查。回看两份原表的多层表头与方法别名，排除公共基线、引用和同一试验的不同版本。",
                    dict(
                        first=values, second=v, headers=[cols, h], matching_columns=hits
                    ),
                )
            index[group].append((src, label, h, where, v))
    a.counts["pm_pairs"] = pairs
