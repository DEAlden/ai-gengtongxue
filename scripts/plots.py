"""Optional local screens for vector scatter coordinates, increments and centered replicates."""

from collections import defaultdict
import numpy as np
from curves import draws


def collect(a, page, src, loc):
    if not a.args.deep_plots or a.is_ref(src):
        return
    parts = defaultdict(list)
    for n, g in enumerate(page.get_drawings()):
        r = g["rect"]
        k = len(g["items"])
        if k not in (1, 3, 4, 8) or not (0.15 < r.width < 15 and 0.15 < r.height < 15):
            continue
        if not 0.45 <= r.width / r.height <= 2.2:
            continue
        if g["type"] == "s" and k == 1 and g["items"][0][0] != "re":
            continue
        color = tuple(round(t, 3) for t in (g.get("fill") or g.get("color") or []))
        parts[(round(r.width, 1), round(r.height, 1), color, k, g["type"])].append(
            ((r.x0 + r.x1) / 2, -(r.y0 + r.y1) / 2, n)
        )
    for mask, pts in parts.items():
        if 24 <= len(pts) <= 10000:
            a.clouds.append((loc, mask, pts))
        elif len(pts) > 10000:
            a.warn(loc + " 单组散点超过 10000 个，跳过扩展筛查。")


def center(v):
    d = v - v.mean(axis=-1, keepdims=True)
    return d / np.maximum(1e-11, np.linalg.norm(d, axis=-1, keepdims=True))


def matrix(seeds, kind, offsets, n):
    starts = np.array(offsets, dtype=int)
    rows = []
    for s in seeds:
        v = draws(kind, s, n + int(starts.max()))
        rows.append(np.lib.stride_tricks.sliding_window_view(v, n)[starts])
    return np.vstack(rows)


def check_candidates(a, values, meta, kind, base, indices, filters, phase):
    # Each candidate is selected on its first two thirds. Only send stable second-segment correlations.
    Y = np.vstack(values)
    if Y.shape[1] < 20:
        return
    cut = int(Y.shape[1] * 0.65)
    yr = center(Y[:, :cut])
    ytest = center(Y[:, cut:])
    best = np.full(len(values), -1.0)
    keep = [None] * len(values)
    count = 0
    for tag, T in filters:
        if T.shape[1] != Y.shape[1]:
            continue
        scores = center(T[:, :cut]) @ yr.T
        count += T.shape[0]
        ids = np.abs(scores).argmax(axis=0)
        col = scores[ids, np.arange(len(values))]
        for j in np.flatnonzero(np.abs(col) > best):
            best[j] = abs(col[j])
            if best[j] < 0.975:
                continue
            t = ids[j]
            seed, off = indices[t]
            z = T[t]
            x = Y[j]
            if np.std(z[:cut]) < 1.0e-7 or np.std(x[:cut]) < 1.0e-6:
                continue
            test = float(center(z[cut:]) @ ytest[j])
            fit = np.polyfit(z[:cut], x[:cut], 1)
            approx = np.polyval(fit, z)
            e = float(
                np.linalg.norm(x[cut:] - approx[cut:])
                / max(np.linalg.norm(x[cut:] - x[cut:].mean()), 1e-8)
            )
            # Use the same offset and transform of a different seed as a contrast.
            other = next(
                (p for p, (s, h) in enumerate(indices) if h == off and s != seed), None
            )
            control = (
                None if other is None else float(center(T[other, cut:]) @ ytest[j])
            )
            keep[j] = (
                tag,
                seed,
                off,
                float(col[j]),
                test,
                e,
                control,
                approx,
                fit,
                z,
                None if other is None else indices[other][0],
            )
    a.counts["extended_trials"] += count * len(values)
    for j, v in enumerate(keep):
        if not v:
            continue
        tag, seed, off, pre, post, e, control, approx, fit, z, control_seed = v
        if (
            pre * post < 0
            or abs(post) < 0.97
            or e > 0.29
            or (control is not None and abs(control) > 0.86)
        ):
            continue
        if Y.shape[1] < 35 and min(abs(pre), abs(post)) < 0.995:
            continue
        if phase == "scatter" and min(abs(pre), abs(post)) < 0.994:
            continue
        if phase == "replicate" and min(abs(pre), abs(post)) < 0.999:
            continue
        a.deep_hits.append(
            (
                min(abs(pre), abs(post)) - 0.02 * e,
                meta[j],
                dict(
                    phase=phase,
                    engine=kind,
                    seed=seed,
                    offset=off,
                    transform=tag,
                    fit_r=pre,
                    tail_r=post,
                    control_tail_r=control,
                    control_seed=control_seed,
                    tail_relative_error=e,
                    fit_length=cut,
                    tail_length=len(z) - cut,
                    coefficients=fit.tolist(),
                ),
                Y[j],
                approx,
                z,
            )
        )


def run(a):
    if not a.args.deep_plots:
        return
    seeds = a.args.plot_seeds
    if len(seeds) < 2:
        raise ValueError("扩展检查需要至少两个对照种子")
    # Group markers in drawing order, never sort on image position.
    grouped = defaultdict(list)
    for loc, mask, pts in a.clouds[:80]:
        arr = np.asarray(pts)
        for q, axis in enumerate(["x", "y"]):
            for take in sorted(
                set(
                    [len(pts), len(pts) - 1]
                    + ([len(pts) // 2] if len(pts) >= 96 else [])
                ),
                reverse=True,
            ):
                if take < 24:
                    continue
                v = arr[:take, q]
                if np.std(v) < 0.05 or len(np.unique(v)) < 12:
                    continue
                where = f"{loc}，散点路径 {pts[0][2]} 至 {pts[take - 1][2]}，{axis} 轴"
                grouped[take].append((v, ([where], (loc, pts[0][2], axis))))
    if len(a.clouds) > 80:
        a.warn("扩展检查只取前 80 个散点组。")
    a.counts["scatter_groups"] = len(a.clouds)
    for n, bundle in grouped.items():
        Y, meta = zip(*bundle)
        ofs = sorted({n * k for k in range(12)} | {1, 2, 3, 4, 5, 10})
        indices = [(s, o) for s in seeds for o in ofs]
        for engine in [
            "legacy_normal",
            "default_normal",
            "legacy_uniform",
            "default_uniform",
        ]:
            z = matrix(seeds, engine, ofs, n)
            filters = [("raw", z)]
            if "normal" in engine and n <= 800:
                for beta in (0.25, 0.4, 0.45, 0.5, 0.6, 0.8, 1):
                    filters.append((f"exp({beta} z)", np.exp(beta * z)))
            check_candidates(a, Y, meta, engine, z, indices, filters, "scatter")
    grouped = defaultdict(list)
    families = defaultdict(list)
    for c in a.curves[:350]:
        if a.is_ref(c["source"]):
            continue
        x, y = c["x"], c["y"]
        n = len(x)
        if not 18 <= n <= 2100:
            continue
        if c["color"]:
            families[(c["group"], c["color"])].append(c)
        if n < 25:
            continue
        dx = np.diff(x)
        grid = np.rint((x - x[0]) / np.median(dx)).astype(int)
        if len(np.unique(grid)) != n or grid[-1] > min(2600, n * 1.75):
            continue
        if np.quantile(abs(grid - (x - x[0]) / np.median(dx)), 0.9) > 0.12:
            continue
        if np.ptp(np.diff(y)) < 0.0001:
            continue
        grouped[(int(grid[-1]) + 1, tuple(grid))].append(c)
    if len(a.curves) > 350:
        a.warn("扩展检查只取前 350 条曲线。")
    for (n, grid), cs in grouped.items():
        if n < 25:
            continue
        g = np.array(grid)
        starts = sorted({n * k for k in range(22)} | {1, 2, 3, 4, 5, 10})
        idx = [(s, o) for s in seeds for o in starts]
        # Select increments on the recorded grid. Missing vertices are never interpolated.
        active = np.where((np.diff(g)[:-1] == 1) & (np.diff(g)[1:] == 1))[0]
        if len(active) < 22:
            continue
        Y = np.diff(np.vstack([v["y"] for v in cs]), n=2, axis=1)[:, active]
        locs = [([v["where"]], v["where"]) for v in cs]
        for engine in ["legacy_normal", "default_normal"]:
            z = matrix(seeds, engine, starts, n)
            ix = g[active]
            f = [
                ("d2", z[:, ix + 2] - 2 * z[:, ix + 1] + z[:, ix]),
                ("d1", z[:, ix + 2] - z[:, ix + 1]),
            ]
            for k in (3, 5, 6, 7):
                t = np.cumsum(z, axis=1)
                t[:, k:] -= t[:, :-k].copy()
                t /= np.minimum(k, np.arange(n) + 1)
                f.append((f"trailing{k}", t[:, ix + 2] - 2 * t[:, ix + 1] + t[:, ix]))
            start = 2 if len(active) > 28 else 0
            check_candidates(
                a,
                Y[:, start:],
                locs,
                engine,
                z,
                idx,
                ((l, u[:, start:]) for l, u in f),
                "increments",
            )
    for family in families.values():
        if not 4 <= len(family) <= 13:
            continue
        thick, *thin = sorted(family, key=lambda c: -c["width"])
        if thick["width"] < 1.4 * thin[0]["width"] or len(thick["x"]) > 500:
            continue
        if any(not np.allclose(thick["x"], c["x"], atol=0.001, rtol=0) for c in thin):
            continue
        Y = np.array([c["y"] for c in thin])
        offset = Y - Y.mean(axis=0)
        n = Y.size
        starts = [k * n for k in range(12)]
        for engine in ["legacy_normal", "default_normal"]:
            z = matrix(seeds, engine, starts, n).reshape(-1, *Y.shape)
            z = (z - z.mean(axis=1, keepdims=True)).reshape(-1, n)
            # For each run split by time rather than by run index.
            order = np.arange(n).reshape(*Y.shape).T.ravel()
            check_candidates(
                a,
                [offset.ravel()[order]],
                [([c["where"] for c in thin], thick["where"])],
                engine,
                z,
                [(s, o) for s in seeds for o in starts],
                [("centered", z[:, order])],
                "replicate",
            )
    # Discard ties based solely on prefix strength. Tail diagnostics are descriptive.
    seen = set()
    for _, (loc, identifier), det, y, p, z in sorted(
        a.deep_hits, key=lambda t: -abs(t[2]["fit_r"])
    ):
        if identifier in seen:
            continue
        seen.add(identifier)
        phase = det["phase"]
        title = {
            "scatter": "散点坐标与模拟序列高度相关",
            "increments": "曲线二阶差分与模拟扰动高度相关",
            "replicate": "多次运行的中心化偏差与模拟序列吻合",
        }[phase]
        note = f"种子 {det['seed']}，跳过 {det['offset']} 个输出。前段与后段相关系数分别为 {det['fit_r']:.6f} 和 {det['tail_r']:.6f}，对照种子 {det['control_seed']} 的后段为 {det['control_tail_r']:.4f}。"
        det["test_indices"] = [det["fit_length"], len(y) - 1]
        det["signal"] = phase
        a.flag(
            "plot_" + phase,
            title,
            loc,
            note,
            "这里只核对所列坐标或变换后的序列。排除模拟实验、人工抖动、图例和已披露的数据增强，复核原始记录。",
            det,
            lines=[y, p],
            extra={
                "index": np.arange(len(y)),
                "observed_transform": y,
                "simulation_fit": p,
                "template": z,
            },
        )
