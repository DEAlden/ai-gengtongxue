"""Rounded arithmetic and comparisons. Original labels and source locations stay attached."""

import re, math, statistics, itertools, unicodedata
from collections import defaultdict, Counter
import numpy as np
from scipy import stats
from curves import add_curve
import verify


def key(s):
    return re.sub(r"[^\w]+|_", "", unicodedata.normalize("NFKC", str(s)).casefold())


def val(s):
    s = str(s).strip().replace("−", "-").replace("％", "%").replace(r"\%", "%")
    s = re.sub(r"(?<=\d),(?=\d{3}(?:[.,]|$))", "", s)
    s = re.sub(r"(?i)(?:\\(?:textbf|underline|mathbf)|[{}$*†‡↑↓])", "", s).strip()
    m = re.fullmatch(
        r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*%?(?:\s*(?:±|\+/-|\\pm)\s*\d*\.?\d+%?)?",
        s,
    )
    if not m:
        return None
    raw = m[1].lower()
    f = float(raw)
    if not math.isfinite(f) or abs(f) > 1e70:
        return None
    b, _, e = raw.partition("e")
    places = len(b.partition(".")[2]) - int(e or 0)
    return f, 0.5 * (10.0 ** (-max(-70, min(70, places))))


def num(s):
    v = val(s)
    return None if v is None else v[0]


def avg(k):
    return k in {
        "avg",
        "mean",
        "average",
        "平均",
        "平均值",
        "均值",
        "算术平均",
        "macroavg",
    }


def direction(s):
    if "↓" in s or key(s) in (
        "error",
        "rmse",
        "mae",
        "loss",
        "hd95",
        "wer",
        "fpr",
        "perplexity",
        "latency",
        "time",
        "flops",
        "mse",
        "ppl",
    ):
        return -1
    if "↑" in s or key(s) in (
        "accuracy",
        "acc",
        "f1",
        "f1score",
        "miou",
        "iou",
        "map",
        "dice",
        "recall",
        "precision",
        "auc",
        "auroc",
        "psnr",
        "ssim",
        "score",
        "bleu",
        "rougel",
        "dsc",
        "准确率",
        "召回率",
    ):
        return 1
    return 0


def analyse(a, src, loc, rows, kind="table", linenos=None, strict=False, notes=""):
    if not rows or len(rows) < 2:
        a.warn(loc + " 没有可检查的数据行。")
        return
    h = [str(x).strip() for x in rows[0]]
    H = [key(k) for k in h]
    if not h:
        return
    data = [
        (list(map(str, row)) + [""] * max(0, len(h) - len(row)))[: len(h)]
        for row in rows[1:]
    ]
    where = [
        f"{loc}，第 {linenos[i] if linenos else i + 2} 行" for i in range(len(data))
    ]
    a.counts["tables"] += 1
    a.table_inventory.append(
        dict(
            source=src,
            where=loc,
            headers=h,
            rows=len(data),
            preview=data[:5] if kind == "pdf" else [],
            type=kind,
        )
    )
    record = [dict(zip(H, r)) for r in data]
    if kind != "pdf" and {"image", "baseline", "reported"} <= set(H):
        for r, w in zip(record, where):
            a.bars[(r["image"], r.get("chart", ""))].append((r, w))
        return
    if kind != "pdf" and {"m1", "sd1", "n1", "m2", "sd2", "n2", "p"} <= set(H):
        verify.two_groups(a, record, where)
        return
    if len(set(H)) < len(H) and kind != "pdf":
        a.warn(f"{loc} 有重名或规范化后相同的列，按列名核查可能不完整。")
    if kind != "pdf" and (
        H[0]
        in ("step", "steps", "epoch", "iteration", "iter", "x", "time", "轮次", "步数")
        or strict
    ):
        xs = [num(row[0]) for row in data]
        n = 0
        if None not in xs:
            for j, name in enumerate(h[1:], 1):
                ys = [num(row[j]) for row in data]
                if None not in ys and add_curve(
                    a, src, f"{loc}，列 {name}", xs, ys, loc
                ):
                    n += 1
        if n < len(h) - 1:
            a.warn(
                f"{loc} 共识别 {n}/{len(h) - 1} 条曲线。检查缺失值、点数和横轴顺序。"
            )
        return
    if kind != "pdf":
        if "split" in H and set(H) & {
            "id",
            "sampleid",
            "patientid",
            "group",
            "groupid",
            "hash",
            "sha256",
            "subjectid",
            "contenthash",
        }:
            samples(a, src, record, where)
            return
        if "seed" in H and "score" in H:
            runs(a, record, where)
            return
        if "sha256" in H and ("file" in H or "artifact" in H):
            a.manifests.extend(zip(record, where))
            return
        if (
            ("test" in H and "stat" in H)
            or "n" in H
            and any(k in H for k in ("mean", "events", "count"))
            or {"cihigh", "cilow"} <= set(H)
        ):
            statistics_rows(a, record, where)
            return
        if (
            {"tp", "fp", "fn"} <= set(H)
            or {"precision", "recall", "f1"} <= set(H)
            or "pvalue" in H
        ):
            statistics_rows(a, record, where)
        if (
            H[0]
            in (
                "sample",
                "sampleid",
                "id",
                "index",
                "record",
                "case",
                "subject",
                "patientid",
                "编号",
                "样本",
                "样本号",
            )
            or kind == "raw"
        ):
            raw_columns(a, h, data, loc, 1)
            return
        if all(num(r[0]) is not None for r in data) and len(data) >= 6:
            raw_columns(a, h, data, loc, 0)
            return
    verify.grouped(a, src, loc, h, data, notes)
    if len(data) <= 2000 and len(h) <= 100:
        a.paper_tables.append((src, loc, h, data, where))
    indices = [
        j
        for j in range(1, len(h))
        if not avg(H[j])
        and H[j]
        not in (
            "rank",
            "params",
            "flops",
            "total",
            "year",
            "id",
            "std",
            "sd",
            "n",
            "overall",
            "总计",
            "排名",
        )
        and sum(val(r[j]) is not None for r in data) >= max(1, len(data) * 0.5)
    ]
    names = [H[j] or f"v{j}" for j in indices]
    unique = len(set(names)) == len(names)
    comp = []
    for i, (r, w) in enumerate(zip(data, where)):
        if not r[0].strip():
            continue
        label = key(
            re.sub(r"(?i)\[\d+(?:,\s*\d+)*\]|\((?:ours|our method)\)", "", r[0])
        )
        pos = w + " (" + r[0][:90] + ")"
        d = {j: val(r[j]) for j in indices if val(r[j]) is not None}
        if (
            avg(H[-1])
            and sum(avg(k) for k in H) == 1
            and len(d) == len(indices) >= 2
            and val(r[-1])
            and unique
            and len(indices) == len(h) - 2
        ):
            xs = [v[0] for v in d.values()]
            mean = statistics.fmean(xs)
            rep, t = val(r[-1])
            tol = t + statistics.fmean(v[1] for v in d.values()) + 1e-9
            a.counts["averages_checked"] += 1
            if abs(mean - rep) > tol:
                a.flag(
                    "average",
                    "列出的平均值与等权均值不符",
                    [pos],
                    f"报告 {r[-1]}，按 {len(xs)} 项计算为 {mean:.8g}，考虑舍入后的容差 {tol:.6g}。",
                    "核实列是否错位，是否采用样本加权、不同子集或未显示的分项。",
                    dict(values=xs, reported=rep, recomputed=mean, tolerance=tol),
                    fact=kind != "pdf",
                )
        if len(d) >= 3:
            cols = {
                j: (k if unique else f"col{j}")
                for j, k in zip(indices, names)
                if j in d
            }
            obj = dict(
                source=src,
                table=loc,
                where=pos,
                label=label,
                values={k: d[j][0] for j, k in cols.items()},
                tol={k: d[j][1] for j, k in cols.items()},
                directions={k: direction(h[j]) for j, k in cols.items()},
            )
            a.rows.append(obj)
            comp.append(obj)
    if len(comp) > 500:
        a.warn(loc + " 方法超过 500 个，未遍历最优对照加常数的情形。")
    if 3 <= len(comp) <= 500 and len(indices) >= 4 and unique:
        ds = [direction(h[k]) for k in indices]
        if all(ds):
            full = [r for r in comp if len(r["values"]) == len(names)]
            for row in full:
                peers = [r for r in full if r is not row]
                if len(peers) < 2:
                    continue
                wins = [
                    max(range(len(peers)), key=lambda k: di * peers[k]["values"][name])
                    for name, di in zip(names, ds)
                ]
                if len(set(wins)) < 2:
                    continue
                delta = [
                    di * (row["values"][name] - peers[k]["values"][name])
                    for name, di, k in zip(names, ds, wins)
                ]
                if min(delta) > 0 and np.ptp(delta) < 1e-8:
                    a.flag(
                        "best_plus",
                        "各列相对最优对照的增益相同",
                        [row["where"]],
                        f"按指标方向计算的 {len(delta)} 列增益都为 {delta[0]:.7g}。",
                        "核对各项原始评测、舍入与是否为构造的示例。",
                        dict(columns=names, deltas=delta),
                    )
    for j in indices:
        di = direction(h[j])
        good = [(i, num(r[j])) for i, r in enumerate(data) if num(r[j]) is not None]
        if di and good:
            bi, b = max(good, key=lambda t: di * t[1])
            for i, x in good:
                if (r"\textbf" in data[i][j] or "**" in data[i][j]) and di * (
                    b - x
                ) > val(data[i][j])[1] + val(data[bi][j])[1]:
                    a.flag(
                        "best_highlight",
                        "强调的数值并非全列最优",
                        [where[i], where[bi]],
                        f"{h[j]} 列强调了 {x:g}，按指标方向还有 {b:g}。",
                        "核对加粗图例和分组范围。",
                    )


def compare_rows(a):
    groups = defaultdict(list)
    for row in a.rows:
        groups[tuple(sorted(row["values"]))].append(row)
    for names, rows in groups.items():
        for r, s in itertools.combinations(rows, 2):
            if a.is_ref(r["source"]) and a.is_ref(s["source"]):
                continue
            if a.counts["row_pairs"] >= 400000:
                a.warn("已达到 400000 对结果行比较的上限。")
                return
            a.counts["row_pairs"] += 1
            if a.is_ref(r["source"]):
                r, s = s, r
            x = [r["values"][k] for k in names]
            y = [s["values"][k] for k in names]
            tol = [r["tol"][k] + s["tol"][k] + 1e-8 for k in names]
            det = dict(columns=names, first=x, second=y)
            labs = [r["where"], s["where"]]
            change = [k for k, l, v, t in zip(names, x, y, tol) if abs(l - v) > t]
            same = r["label"] == s["label"]
            if same and r["table"] != s["table"] and 0 < len(change) <= len(names) // 3:
                flips = []
                for k in change:
                    di = r["directions"][k]
                    peers = [
                        v
                        for v in rows
                        if v["table"] == r["table"] and v["label"] != r["label"]
                    ]
                    if peers and di:
                        other = max(v["values"][k] * di for v in peers)
                        if (r["values"][k] * di > other) != (
                            s["values"][k] * di > other
                        ):
                            flips.append(k)
                msg = (
                    "。代回对照值会改变该列第一名的判断，涉及 " + ", ".join(flips)
                    if flips
                    else ""
                )
                a.flag(
                    "baseline_change",
                    "同名方法只有部分结果不同",
                    labs,
                    "不同列为 "
                    + ", ".join(
                        f"{k} ({r['values'][k]:g} 与 {s['values'][k]:g})"
                        for k in change
                    )
                    + msg
                    + "。",
                    "核实对照版本、是否重跑、训练预算、数据集与指标口径。",
                    dict(det, changed=change, top_changes=flips),
                )
            if len(x) < 4 or min(len(set(x)), len(set(y))) < 3:
                continue
            diff = np.subtract(y, x)
            if np.max(abs(diff)) < 1e-9 and not same:
                a.flag(
                    "row_copy",
                    "不同方法的结果行完全相同",
                    labs,
                    f"{len(x)} 个对应列中的数字逐项相同。",
                    "核实是否为同一基线的别名、重印表格或舍入巧合。",
                    det,
                )
            elif abs(float(diff.mean())) > 1e-8 and np.ptp(diff) < 1.0e-8 * max(
                1, float(np.ptp(y))
            ):
                a.flag(
                    "row_shift",
                    "两行结果相差固定值",
                    labs,
                    f"后者减前者在 {len(x)} 列均为 {diff.mean():.8g}。",
                    "核实单位、校准方式和各次评测输出。",
                    dict(det, offset=float(diff.mean())),
                )


def raw_columns(a, h, data, loc, first):
    idx = list(range(first, min(len(h), first + 80)))
    if len(h) > first + 80:
        a.warn(loc + " 仅比较前 80 个测量列。")
    mat = np.array(
        [[np.nan if (f := num(r[j])) is None else f for j in idx] for r in data], float
    )
    if mat.size == 0:
        return
    a.counts["measurement_rows"] += len(data)
    if len(data) >= 6:
        lines = [f"{loc}，第 {i + 2} 行" for i in range(min(len(data), 20000))]
        for j, c in enumerate(idx):
            if len(a.blocks) >= 180:
                a.warn("跨表片段比对只取前 180 个测量列。")
                break
            a.blocks.append(
                (
                    loc,
                    h[c],
                    [float(v) if np.isfinite(v) else None for v in mat[:20000, j]],
                    lines,
                )
            )
        if len(data) > 20000:
            a.warn(loc + " 的跨表连续片段比对限于前 20000 行。")
    seen = {}
    duplicates = []
    for i, x in enumerate(mat):
        if len(x) < 3 or not np.isfinite(x).all():
            continue
        token = tuple(x)
        if token in seen:
            duplicates.append([seen[token] + 2, i + 2])
        seen[token] = i
    if duplicates:
        a.flag(
            "raw_duplicate",
            "多列测量值完全重复",
            [loc],
            f"共 {len(duplicates)} 处重复，示例行号 {duplicates[:4]}。",
            "检查技术重复、舍入、复制和不同样本是否共用记录。",
            dict(pairs=duplicates[:50]),
        )
    for i, j in itertools.combinations(range(len(idx)), 2):
        use = np.isfinite(mat[:, [i, j]]).all(1)
        x, y = mat[use, i], mat[use, j]
        if len(x) < 6 or min(len(np.unique(x)), len(np.unique(y))) < 5:
            continue
        beta, alpha = np.polyfit(x, y, 1)
        err = float(np.max(np.abs(y - beta * x - alpha)))
        rel = err / np.ptp(y)
        if rel < 1e-7:
            a.flag(
                "raw_affine",
                "测量列存在精确线性关系",
                [loc],
                f"{h[idx[j]]} = {beta:.9g} × {h[idx[i]]} + ({alpha:.9g})，共 {len(x)} 对，最大误差 {err:.3g}。",
                "优先排除单位转换、归一化、派生指标和刻意配对。",
                dict(
                    slope=float(beta),
                    intercept=float(alpha),
                    pairs=len(x),
                    max_error=err,
                ),
            )
        elif len(x) >= 12:
            delta = np.round(y - x, 9)
            counts = Counter(delta)
            if len(counts) <= len(x) // 4 and max(counts.values()) >= 4:
                a.flag(
                    "offset_blocks",
                    "两列差值集中在少数取值",
                    [loc],
                    f"{h[idx[i]]} 与 {h[idx[j]]} 共 {len(x)} 对，仅 {len(counts)} 种差值。",
                    "核对离散量表、分组校正、量化精度和原始仪器导出。",
                )


def samples(a, src, rows, locs):
    a.counts["sample_records"] += len(rows)
    for r, w in zip(rows, locs):
        split = key(r["split"])
        if not split:
            continue
        block = (r.get("dataset", ""), r.get("fold", ""))
        for idkey in (
            "id",
            "sampleid",
            "hash",
            "sha256",
            "patientid",
            "group",
            "groupid",
            "subjectid",
            "contenthash",
        ):
            ident = r.get(idkey, "").strip()
            if ident.lower() in ("", "-", "nan", "n/a", "unknown", "none", "null"):
                continue
            a.members[(block, idkey, ident)].append(
                (split, w, r.get("label") or r.get("target"))
            )
        if r.get("prediction") and (r.get("label") or r.get("target")):
            a.predictions[block + (r.get("model", ""), split)].append(
                (
                    w,
                    r["prediction"],
                    r.get("label") or r["target"],
                    r.get("reportedaccuracy", ""),
                )
            )


def compare_samples(a):
    signals = defaultdict(list)
    for (block, k, _), items in a.members.items():
        if len({x[0] for x in items}) > 1:
            signals[("split_overlap", k)].append(
                [items[0][1], next(x[1] for x in items if x[0] != items[0][0])]
            )
        if (
            k not in ("patientid", "group", "groupid", "subjectid")
            and len({x[2] for x in items if x[2]}) > 1
        ):
            signals[("label_conflict", k)].append([x[1] for x in items[:5]])
    for (code, k), pairs in signals.items():
        title = (
            "同一标识跨数据划分出现"
            if code == "split_overlap"
            else "同一样本标识对应多个标签"
        )
        a.flag(
            code,
            title,
            pairs[0],
            f"按 {k} 比较，共 {len(pairs)} 个标识匹配。为保护隐私，仅列行号。",
            "先核对数据集、折号、命名空间和任务。患者分组、重复采集、标签修订和多标签任务需要区分。",
            dict(field=k, examples=pairs[:20], count=len(pairs)),
        )
    for _, items in a.predictions.items():
        n = len(items)
        acc = sum(x[1].strip() == x[2].strip() for x in items) / n
        a.counts["predictions_checked"] += n
        for r in {x[-1] for x in items if x[-1]}:
            if val(r):
                y, t = val(r)
                base = 100 if "%" in r or y > 1 else 1
                if abs(y - acc * base) > t + 1.0e-9:
                    a.flag(
                        "accuracy",
                        "逐例预测与报告的准确率不符",
                        [items[0][0], items[-1][0]],
                        f"按标签字符串精确匹配，{n} 行的准确率为 {acc:.6%}，报告 {r}。",
                        "确认样本筛选、标签编码、分母、类别权重与聚合方式。",
                        dict(n=n, accuracy=acc),
                        fact=True,
                    )


def runs(a, records, where):
    groups = defaultdict(list)
    for r, w in zip(records, where):
        if num(r["score"]) is not None:
            groups[
                tuple(
                    r.get(k, "")
                    for k in ("model", "dataset", "split", "metric", "config", "fold")
                )
            ].append((r, w))
    for items in groups.values():
        a.counts["runs_checked"] += len(items)
        scores = [num(r["score"]) for r, w in items]
        seeds = [r["seed"] for r, w in items]
        ws = [w for r, w in items]
        if len(set(seeds)) < len(seeds):
            a.flag(
                "seed_repeat",
                "同一组实验存在重复种子",
                ws[:3],
                f"{len(seeds)} 条记录只有 {len(set(seeds))} 个不同种子。",
                "核实是重启、检查点、重复导出，还是独立重复。",
            )
        for k, x in [
            ("reportedmean", statistics.fmean(scores)),
            ("reportedsd", statistics.stdev(scores) if len(scores) > 1 else None),
            ("reportedn", len(items)),
        ]:
            for y in {r.get(k, "") for r, w in items}:
                if x is None or val(y) is None:
                    continue
                rep, t = val(y)
                if abs(rep - x) > t + 1e-9:
                    msg = (
                        "报告均值与最高分相同。"
                        if k == "reportedmean" and abs(rep - max(scores)) <= t
                        else ""
                    )
                    a.flag(
                        "run_summary",
                        "运行记录与所报汇总不符",
                        [ws[0], ws[-1]],
                        f"按所给 {len(items)} 行重算 {k} 得 {x:.8g}，报告 {rep:g}。"
                        + msg,
                        "核对日志完整性、失败运行、筛选标准与标准差分母，核对是否仅展示最佳检查点。",
                        dict(field=k, value=x, reported=rep, n=len(items)),
                        fact=True,
                    )


def statistics_rows(a, rows, locs):
    for r, w in zip(rows, locs):
        a.counts["statistics_rows"] += 1
        verify.score_stats(a, r, w)

        def get(k):
            return num(r.get(k, ""))

        def note(t, s, why="复核独立性、分母、单位、统计检验和舍入精度。"):
            a.flag("statistic", t, [w], s, why)

        n = get("n")
        m = get("mean")
        k = get("count") if "count" in r else get("events")
        if n is not None and n <= 0:
            note("样本数非正", f"n = {n:g}。")
        if n and n > 0:
            if k is not None:
                if k < 0 or k > n:
                    note(
                        "计数超出样本量",
                        f"计数 {k:g}，样本量 {n:g}。",
                        "确定计数是否容许一名受试者发生多次事件。",
                    )
                if (
                    get("percent") is not None
                    and abs(100 * k / n - get("percent")) > val(r["percent"])[1] + 1e-9
                ):
                    note(
                        "计数与百分比不符",
                        f"{k:g}/{n:g} 约为 {100 * k / n:.6g}%，报告 {r['percent']}。",
                    )
            if m is not None and key(r.get("integer", "")) in (
                "yes",
                "1",
                "true",
                "是",
            ):
                d = n * (get("items") or 1)
                if abs(m * d - round(m * d)) > d * val(r["mean"])[1] + 1e-8:
                    note(
                        "整数观测无法产生所报均值",
                        f"均值 {m:g}，观测数 {d:g}，考虑最后一位舍入仍无整数总和。",
                        "只适用于完整、未加权的整数评分。复核缺失值和条目数。",
                    )
        if (get("sd") or 0) < 0:
            note("标准差小于零", f"报告标准差 {r['sd']}。")
        L, H = get("cilow"), get("cihigh")
        if None not in (L, H):
            if L > H:
                note("区间端点次序矛盾", f"区间为 [{L:g}, {H:g}]。")
            if get("estimate") is not None and not L <= get("estimate") <= H:
                note(
                    "估计值不在所报区间内",
                    f"点估计 {r['estimate']}，区间 [{L:g}, {H:g}]。",
                    "检查所报参数、变换尺度及区间方法。部分偏差校正区间可不包含点估计。",
                )
        p = get("p") if "p" in r else get("pvalue")
        if p is not None and not 0 <= p <= 1:
            note("p 值超出范围", str(p))
        test = key(r.get("test", ""))
        s = get("stat")
        df = get("df") or get("df1")
        df2 = get("df2")
        if p is not None and s is not None:
            alt = key(r.get("alternative", "twosided"))
            calc = None
            if test in ("t", "z") and (test == "z" or (df and df > 0)):
                dist = stats.norm if test == "z" else stats.t(df)
                if alt in ("twosided", ""):
                    calc = 2 * dist.sf(abs(s))
                elif alt in ("less", "greater"):
                    calc = dist.cdf(s) if alt == "less" else dist.sf(s)
            if test in ("chi2", "chisquare", "χ2") and df and df > 0 and s >= 0:
                calc = stats.chi2.sf(s, df)
            if test == "f" and df and df > 0 and df2 and df2 > 0 and s >= 0:
                calc = stats.f.sf(s, df, df2)
            if calc is not None and math.isfinite(calc):
                a.counts["p_recomputed"] += 1
                if abs(calc - p) > val(r.get("p") or r.get("pvalue"))[1] + 1e-6:
                    note(
                        "检验统计量与 p 值需要核对",
                        f"按 {test} 检验重算 p = {calc:.7g}，报告 {p:g}。",
                        "核对单侧或双侧、检验统计量的舍入、多重比较校正和自由度。",
                    )
            else:
                a.warn(w + " 未识别检验类型、单侧方向或自由度，未重算 p 值。")
        tp, fp, fn, pr, rc, f1 = [
            get(k) for k in ("tp", "fp", "fn", "precision", "recall", "f1")
        ]
        if f1 is not None:
            expected = None
            if None not in (tp, fp, fn) and 2 * tp + fp + fn > 0:
                expected = 2 * tp / (2 * tp + fp + fn)
            elif None not in (pr, rc) and pr + rc > 0:
                expected = 2 * pr * rc / (pr + rc) / (100 if max(pr, rc) > 1 else 1)
            if expected is not None and abs(
                expected * (100 if f1 > 1 or "%" in r["f1"] else 1) - f1
            ) > max(val(r["f1"])[1] * 3, 1e-7):
                note(
                    "F1 与汇总值不一致",
                    f"按同一混淆矩阵重算 F1 为 {expected:.7g}，报告 {f1:g}。",
                    "宏平均 F1 未必等于宏平均精确率与召回率的调和平均数。",
                )
