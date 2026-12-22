"""Local checks for scientific plots. Compare a finite library of simulation templates."""

from collections import defaultdict
from itertools import combinations
import random
import numpy as np


def add_curve(a, source, loc, x, y, group, color="", width=None):
    x, y = map(lambda v: np.asarray(v, dtype=float), (x, y))
    if (
        len(x) < 12
        or len(x) != len(y)
        or not (np.isfinite(x).all() and np.isfinite(y).all())
    ):
        return False
    if np.all(np.diff(x) < 0):
        x, y = x[::-1], y[::-1]
    if np.min(np.diff(x)) <= 0 or np.ptp(y) < 1e-10:
        return False
    a.curves.append(
        dict(source=source, where=loc, x=x, y=y, group=group, color=color, width=width)
    )
    return True


def vector_lines(a, page, source, loc):
    def emit():
        if len(points) < 12 or points[-1][0] - points[0][0] < 24:
            return
        x, y = np.asarray(points, dtype=float).T
        if np.ptp(y) < 0.15:
            return
        group = (loc, round(float(x[0]), 1), round(float(x[-1]), 1), len(x))
        where = f"{loc}，路径 {k}，段 {part + 1}"
        add_curve(
            a, source, where, x, -y, group, color, round(float(d.get("width") or 0), 4)
        )

    # PDF point coordinates, positive display y points upward. No guessed physical units.
    for k, d in enumerate(page.get_drawings()):
        if (
            d.get("type") != "s"
            or not d.get("color")
            or d.get("stroke_opacity", 1) == 0
        ):
            continue
        color = ",".join(f"{v:.3f}" for v in d["color"])
        points = []
        part = 0
        for it in d["items"]:
            if it[0] != "l":
                emit()
                points = []
                part += 1
                continue
            start, end = tuple(it[1]), tuple(it[2])
            if points and (
                max(abs(start[j] - points[-1][j]) for j in (0, 1)) > 0.005
                or end[0] <= start[0]
            ):
                emit()
                points = []
                part += 1
            if not points:
                points = [start]
            points.append(end)
        emit()


def correlate(a):
    """Affine align on a shared normalized x-grid. Include direct row-by-row verification."""
    grid = np.linspace(0, 1, 160)
    arr = []
    for i, c in enumerate(a.curves):
        x, y = c["x"], c["y"]
        z = np.interp(grid, (x - x[0]) / np.ptp(x), y)
        # Nearly affine plots and flat axes have little identifying information.
        e = z - np.polyval(np.polyfit(grid, z, 1), grid)
        if np.std(e) < np.std(z) * 0.015:
            continue
        arr.append((i, z, (z - z.mean()) / np.linalg.norm(z - z.mean())))
    if len(arr) < 2:
        return
    X = np.vstack([t[2] for t in arr])
    n = len(arr)
    a.counts["curve_pairs"] = n * (n - 1) // 2
    for start in range(0, n, 192):
        corr = X[start : start + 192] @ X.T
        for m in range(corr.shape[0]):
            i = m + start
            ci, yi, _ = arr[i]
            for j in np.flatnonzero(np.abs(corr[m, i + 1 :]) > 0.99995) + i + 1:
                cj, yj, _ = arr[j]
                p, q = a.curves[ci], a.curves[cj]
                if a.is_ref(p["source"]) and a.is_ref(q["source"]):
                    continue
                slope, offset = np.polyfit(yi, yj, 1)
                fit = slope * yi + offset
                err = float(np.linalg.norm(yj - fit) / np.linalg.norm(yj - yj.mean()))
                der = float(
                    np.linalg.norm(np.diff(yj - fit))
                    / max(1e-15, np.linalg.norm(np.diff(yj)))
                )
                if err > 0.006 or der > 0.04:
                    continue
                same = p["source"] == q["source"]
                a.flag(
                    "curve_affine",
                    "曲线形状高度一致" if same else "跨文件曲线经缩放平移后高度一致",
                    [p["where"], q["where"]],
                    f"横轴归一化后比较 160 个位置。纵轴变换为 {slope:.7g} × 前者 + {offset:.7g}，相对残差 {err:.3g}，差分相对残差 {der:.3g}。",
                    "核对数据源、图注、基线授权与复用说明。不同论文可能引用相同公开结果，简单解析函数也可能重合。",
                    dict(
                        scale=float(slope),
                        shift=float(offset),
                        relative_rmse=err,
                        derivative_error=der,
                    ),
                    lines=[yj, fit],
                )
                if a.counts["curve_affine"] >= 125:
                    a.warn("曲线匹配达到 125 对，剩余配对未检查。")
                    return


def draws(engine, seed, size):
    if engine.startswith("py_"):
        r = random.Random(seed)
        fn = r.random if engine == "py_uniform" else lambda: r.gauss(0, 1)
        return np.fromiter((fn() for _ in range(size)), float, count=size)
    r = (
        np.random.RandomState(seed)
        if engine.startswith("legacy")
        else np.random.default_rng(seed)
    )
    return r.random(size) if engine.endswith("uniform") else r.standard_normal(size)


def smooth(M, method):
    if method == "raw":
        return M
    if method.startswith("ma"):
        w = int(method[2:])
        pad = np.pad(M, ((0, 0), (w // 2, w // 2)), mode="constant")
        return np.lib.stride_tricks.sliding_window_view(pad, w, axis=1).mean(axis=-1)
    b = float(method[3:])
    out = M.copy()
    for j in range(1, M.shape[1]):
        out[:, j] = b * M[:, j] + (1 - b) * out[:, j - 1]
    return out


def basis(n, args):
    j = np.arange(n, dtype=float)
    u = j / (n - 1)
    B = [np.ones(n), u, u**2, u**3]
    names = ["1", "u", "u^2", "u^3"]
    for k in args.exp_scale:
        B.append(np.exp(-j / k))
        names.append(f"exp(-j/{k:g})")
    for start, scale in args.onset:
        B.append(-np.expm1(-np.maximum(j - start, 0) / scale))
        names.append(f"1-exp(-max(j-{start:g},0)/{scale:g})")
    return np.column_stack(B), u, names


def templates(n, args):
    offsets = sorted({n * k for k in range(args.blocks)} | set(args.offsets))
    engines = [
        "default_normal",
        "legacy_normal",
        "default_uniform",
        "legacy_uniform",
        "py_uniform",
        "py_normal",
    ]
    filters = [
        "raw",
        "ma3",
        "ma5",
        "ma7",
        "ma9",
        "ema0.1",
        "ema0.2",
        "ema0.3",
        "ema0.5",
    ]
    for engine in engines:
        size = max(offsets) + n
        step = max(1, min(len(args.seeds), int(1_200_000 / (len(offsets) * n))))
        for i in range(0, len(args.seeds), step):
            seeds = args.seeds[i : i + step]
            blocks = np.vstack(
                [
                    np.lib.stride_tricks.sliding_window_view(draws(engine, s, size), n)[
                        offsets
                    ]
                    for s in seeds
                ]
            )
            for method in filters:
                yield (
                    smooth(blocks, method),
                    [(engine, s, o, method) for s in seeds for o in offsets],
                )


def rng_signals(a):
    groups = defaultdict(list)
    for i, c in enumerate(a.curves):
        if not a.is_ref(c["source"]):
            groups[c["group"]].append(i)
    targets = defaultdict(list)
    for group, ids in groups.items():
        for i in ids:
            c = a.curves[i]
            n = len(c["y"])
            if n < 32 or n > a.args.max_points:
                a.counts["rng_length_skipped"] += 1
                continue
            targets[n].append(([i], c["y"]))
        # A trace minus another on the same grid can isolate simulated replicate noise.
        if len(ids) > 36:
            a.warn(f"{a.curves[ids[0]]['where']} 所在组超过 36 条曲线，仅检查单条。")
            continue
        for i, j in combinations(ids, 2):
            p, q = a.curves[i], a.curves[j]
            n = len(p["y"])
            if n < 32 or n > a.args.max_points or n != len(q["y"]):
                continue
            if p["color"] and q["color"] and p["color"] != q["color"]:
                continue
            if not np.allclose(p["x"], q["x"], atol=1e-3, rtol=0):
                continue
            y = p["y"] - q["y"]
            if np.ptp(y) > 1e-9:
                targets[n].append(([i, j], y))
    if a.counts["rng_length_skipped"]:
        a.warn(
            f"有 {a.counts['rng_length_skipped']} 条曲线长度不在 32 至 {a.args.max_points} 点范围内，未做随机数匹配。"
        )
    for n, rows in targets.items():
        if not rows:
            continue
        if len(rows) > 512:
            a.warn(f"{n} 点曲线仅比较前 512 个单条或差值序列。")
            rows = rows[:512]
        check_library(a, n, rows)


def check_library(a, n, rows):
    """Choose only on prefix. Evaluate one fixed model per series on untouched suffix."""
    args = a.args
    B, u, names = basis(n, args)
    cut = int(n * 0.68)
    tr = slice(args.trim, cut)
    te = slice(cut, n)
    if cut - args.trim < B.shape[1] + 10 or np.linalg.matrix_rank(B[tr]) < B.shape[1]:
        a.warn(f"{n} 点曲线的趋势参数在拟合段不能稳定确定，跳过。")
        return
    Q = np.linalg.qr(B[tr], mode="reduced")[0]
    Y = np.column_stack([t[1] for t in rows])
    raw = Y[tr]
    R = raw - Q @ (Q.T @ raw)
    rn = np.linalg.norm(R, axis=0)
    ok = rn > np.maximum(1e-10, 0.0001 * np.linalg.norm(raw - raw.mean(0), axis=0))
    a.counts["rng_low_information"] += int((~ok).sum())
    if not ok.any():
        return
    idx = np.where(ok)[0]
    R = R[:, ok] / rn[ok]
    best = np.zeros(len(idx))
    picked = [None] * len(idx)
    trials = 0
    for z, keys in templates(n, args):
        A = z[:, tr]
        D = A * u[tr]
        W = A - (A @ Q) @ Q.T
        W /= np.maximum(np.linalg.norm(W, axis=1, keepdims=True), 1e-12)
        V = D - (D @ Q) @ Q.T
        V -= np.sum(W * V, axis=1, keepdims=True) * W
        V /= np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-12)
        score = (W @ R) ** 2 + (V @ R) ** 2
        trials += len(keys)
        k = score.argmax(0)
        top = score[k, np.arange(len(idx))]
        for t in np.where(top > best)[0]:
            best[t] = top[t]
            picked[t] = keys[k[t]]
    a.counts["rng_series"] += len(idx)
    a.counts["rng_trials"] += trials * len(idx)
    for t in np.where(best >= 0.99)[0]:
        sel = idx[t]
        ids, y = rows[sel]
        engine, seed, off, method = picked[t]

        def model(s):
            z = smooth(draws(engine, s, off + n)[off:][None], method)[0]
            design = np.column_stack([B, z, z * u])
            coef = np.linalg.lstsq(design[tr], y[tr], rcond=None)[0]
            return coef, design @ coef, z

        coef, pred, z = model(seed)
        noise = pred - B @ coef[:-2]
        if np.std(noise[te]) < 1e-6 * max(np.std(y), 1.0e-9):
            continue
        ratio = np.linalg.norm(y[te] - pred[te]) / max(1e-12, np.linalg.norm(noise[te]))
        if ratio > 0.12:
            continue
        control = next(s for s in [1, 0, 17] if s != seed)
        wrong = model(control)[1]
        rmse = lambda v: float(np.sqrt(np.mean((y[te] - v[te]) ** 2)))
        if rmse(wrong) < max(8 * rmse(pred), 1e-10):
            continue
        err = float(np.max(np.abs(y[te] - pred[te])))
        facts = dict(
            engine=engine,
            seed=seed,
            offset=off,
            filter=method,
            signal="difference" if len(ids) > 1 else "trace",
            n=n,
            fit_indices=[args.trim, cut - 1],
            test_indices=[cut, n - 1],
            fit_partial_r2=float(min(1, best[t])),
            test_rmse=rmse(pred),
            test_max_error=err,
            relative_error=float(ratio),
            control_seed=control,
            control_rmse=rmse(wrong),
            templates_per_signal=trials,
            basis=names + ["z", "u*z"],
            coefficients=coef.tolist(),
            t="j=0..n-1, u=j/(n-1)",
        )
        loc = [a.curves[i]["where"] for i in ids]
        unit = " PDF 点" if a.curves[ids[0]]["width"] is not None else " 输入单位"
        eng_label = {
            "legacy": "NumPy RandomState",
            "default": "NumPy default_rng",
            "py": "Python random",
        }[engine.split("_")[0]]
        eng_label += " 正态分布" if engine.endswith("normal") else " 均匀分布"
        kernel = (
            "无平滑"
            if method == "raw"
            else (
                method[2:] + " 点移动平均"
                if method.startswith("ma")
                else "指数移动平均，系数 " + method[3:]
            )
        )
        a.flag(
            "rng_match",
            "曲线差值与模拟噪声吻合" if len(ids) > 1 else "曲线与模拟数据吻合",
            loc,
            f"{eng_label}，种子 {seed}，跳过 {off} 个输出，{kernel}。每个序列搜索 {trials:,} 个模板，拟合 {cut - args.trim} 点，后段 {n - cut} 点的均方根误差 {rmse(pred):.4g}{unit}。对照种子 {control} 的误差 {rmse(wrong):.4g}。",
            "查图注是否说明示意、模拟或人为扰动，核对绘图脚本和每次运行日志。匹配只涉及这些坐标，误差不等于造假概率。",
            facts,
            lines=[y, pred],
            extra={
                "j": np.arange(n),
                "used_for_fit": (
                    (np.arange(n) >= args.trim) & (np.arange(n) < cut)
                ).astype(int),
                "observed": y,
                "reconstructed": pred,
                "control": wrong,
                "filtered_noise": z,
            },
        )


def mean_alignment(a):
    """Compare plot coordinates, never presume visual hierarchy means arithmetic averaging."""
    families = defaultdict(list)
    for c in a.curves:
        if (
            c["color"]
            and c["width"]
            and len(c["x"]) >= 20
            and not a.is_ref(c["source"])
        ):
            families[(c["group"], c["color"])].append(c)
    for members in families.values():
        if not 3 <= len(members) <= 17:
            continue
        thick, *thin = sorted(members, key=lambda r: -r["width"])
        if thick["width"] < 1.5 * thin[0]["width"]:
            continue
        if any(not np.allclose(t["x"], thick["x"], atol=0.001, rtol=0) for t in thin):
            continue
        vals = np.vstack([t["y"] for t in thin])
        y = thick["y"]
        m = vals.mean(0)
        if np.ptp(vals) > 3 * max(np.ptp(y), 0.2):
            continue
        a.counts["means_compared"] += 1
        delta = y - m
        rms = float(np.sqrt(np.mean(delta**2)))
        if rms < max(0.02, np.ptp(y) * 0.001):
            continue
        a.flag(
            "mean_path",
            "同色粗线与细线的逐点均值有差异",
            [t["where"] for t in [thick] + thin],
            f"比较 {len(y)} 个横坐标。粗线与 {len(thin)} 条细线的等权均值相差最多 {np.max(abs(delta)):.4g} PDF 点，均方根误差 {rms:.4g} PDF 点。",
            "先确认图例是否将粗线定义为均值，坐标是否线性，是否先平滑、加权或仅展示部分运行。若定义不符，排除此项。",
            dict(
                curves=len(thin),
                n=len(y),
                rmse=rms,
                max_error=float(np.max(np.abs(delta))),
            ),
            lines=[y, m],
            extra=dict(index=np.arange(len(m)), thick=y, thin_mean=m, delta=delta),
        )
