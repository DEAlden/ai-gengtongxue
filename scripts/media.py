"""Supplement exact checks with geometric matches. All locations refer to displayed source units."""

from itertools import combinations
from io import BytesIO
import hashlib, warnings
import cv2 as cv
import numpy as np
from PIL import Image, ImageOps

cv.setNumThreads(1)
cv.setRNGSeed(104729)


def image(a, src, where, b):
    if len(a.images) >= 200:
        a.warn("达到 200 张位图的限制，剩余图片未检查。")
        return
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(b)) as im:
                if im.width * im.height > 24000000:
                    raise ValueError("超过 2400 万像素")
                if getattr(im, "n_frames", 1) > 1:
                    a.warn(where + " 仅检查第一帧。")
                im = ImageOps.exif_transpose(im).convert("RGB")
                digest = hashlib.sha256(
                    str(im.size).encode() + im.tobytes()
                ).hexdigest()
                size = im.size
                im.thumbnail((1050, 1050), Image.Resampling.LANCZOS)
                gray = np.array(im.convert("L"))
        a.images.append(
            dict(source=src, where=where, gray=gray, digest=digest, size=size)
        )
    except Exception as e:
        a.warn(f"{where} 图像读取失败，{e}")


def features(im):
    points, d = cv.SIFT_create(
        nfeatures=1700, contrastThreshold=0.023
    ).detectAndCompute(im, None)
    return np.asarray([p.pt for p in points], np.float32), d


def region(x, y, fa, fb, same, flip):
    p, d = fa
    q, e = fb
    h, w = x.shape
    if d is None or e is None or min(len(p), len(q)) < 19:
        return
    pairs = cv.BFMatcher().knnMatch(d, e, k=6 if same else 2)

    def close(m):
        pt = q[m.trainIdx].copy()
        if flip:
            pt[0] = y.shape[1] - 1 - pt[0]
        return np.linalg.norm(p[m.queryIdx] - pt) < max(9, 0.065 * min(h, w))

    good = []
    for row in pairs:
        v = [m for m in row if not same or not close(m)]
        if len(v) >= 2 and v[0].distance < 0.76 * v[1].distance:
            good.append(v[0])
    if len(good) < 16:
        return
    u = np.float32([p[m.queryIdx] for m in good])
    v = np.float32([q[m.trainIdx] for m in good])
    M, mask = cv.estimateAffinePartial2D(
        u, v, method=cv.RANSAC, ransacReprojThreshold=2.4, confidence=0.999
    )
    if M is None or mask is None or mask.sum() < 16:
        return
    use = mask.ravel() > 0
    u = u[use]
    v = v[use]
    if len(np.unique(np.round(u), axis=0)) < 12:
        return
    hull = cv.convexHull(u)
    if cv.contourArea(hull) < max(800, 0.003 * h * w):
        return
    coverage = np.zeros((h, w), np.uint8)
    cv.fillConvexPoly(coverage, np.rint(hull).astype("int32"), 1)
    patch = cv.warpAffine(y, M, (w, h), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)
    good = cv.warpAffine(
        np.ones_like(y), M, (w, h), flags=cv.INTER_NEAREST | cv.WARP_INVERSE_MAP
    ).astype(bool) & (coverage > 0)
    if good.sum() < 600:
        return
    a, b = [cv.GaussianBlur(t, (5, 5), 1.0)[good].astype(float) for t in (x, patch)]
    if min(a.std(), b.std()) < 5:
        return
    r = float(np.corrcoef(a, b)[0, 1])
    if r < 0.90:
        return
    if flip:
        v[:, 0] = y.shape[1] - 1 - v[:, 0]

    def box(z):
        return np.r_[z.min(0), z.max(0)].round().astype(int).tolist()

    b1, b2 = box(u), box(v)
    if same and flip and np.linalg.norm(np.subtract(b1, b2)) < 0.1 * min(h, w):
        return
    return dict(
        points=int(use.sum()),
        correlation=r,
        flipped=flip,
        scale=float(np.linalg.norm(M[0, :2])),
        angle=float(np.degrees(np.arctan2(M[1, 0], M[0, 0]))),
        box1=b1,
        box2=b2,
    )


def compare(a):
    by_hash = {}
    unique = []
    for im in a.images:
        k = im["digest"]
        if k in by_hash:
            first = by_hash[k]
            if a.is_ref(first["source"]) and a.is_ref(im["source"]):
                continue
            a.flag(
                "image_exact",
                "解码后的 RGB 像素相同",
                [first["where"], im["where"]],
                f"图片尺寸 {im['size']}，像素摘要 {k[:16]}。",
                "核对图注与样本编号，排除共用输入、标注、图例和重复排版。",
                dict(pixel_digest=k),
                fact=True,
            )
        else:
            by_hash[k] = im
            unique.append(im)
    if a.args.skip_local_images:
        if unique:
            a.warn("已关闭局部图像匹配，只检查完全相同的图片。")
        return
    if len(unique) > 48:
        a.warn("局部图片匹配只取前 48 张不同的位图，其余仅查完全一致。")
    for im in unique[:48]:
        gray = im["gray"]
        im["features"] = [features(gray), features(cv.flip(gray, 1))]
    pairs = [(i, i) for i in range(min(len(unique), 48))] + list(
        combinations(range(min(len(unique), 48)), 2)
    )
    for i, j in pairs:
        im = unique[i]
        other = unique[j]
        if a.is_ref(im["source"]) and a.is_ref(other["source"]):
            continue
        a.counts["image_pairs"] += 1
        for flip in [False, True]:
            x, y = im["gray"], other["gray"]
            d = region(
                x,
                cv.flip(y, 1) if flip else y,
                im["features"][0],
                other["features"][int(flip)],
                i == j,
                flip,
            )
            if not d:
                continue
            d.update(size1=list(x.shape[::-1]), size2=list(y.shape[::-1]))
            words = (
                ("水平翻转后" if flip else "")
                + f"匹配到 {d['points']} 个特征点，局部相关系数 {d['correlation']:.4f}，缩放 {d['scale']:.3g} 倍。"
            )
            a.flag(
                "image_region",
                "图内局部匹配" if i == j else "两张图的局部区域匹配",
                [im["where"], other["where"]],
                words,
                "查看坐标框和原图，排除对称结构、共用图例、重复标注、同一输入和已披露的变换。",
                d,
                panels=[(x, d["box1"]), (y, d["box2"])],
            )
            break
    if a.images and not any(
        v.get("features", [(None, None)])[0][1] is not None for v in unique
    ):
        a.warn("未在图像中找到足够的局部特征，低纹理区域需目视复查。")
