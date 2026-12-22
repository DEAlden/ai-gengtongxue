"""Bar geometry from adu2077/papercheck, adapted to receive a local array."""
from dataclasses import dataclass
import numpy as np
import cv2

@dataclass
class Bar:
    x: int
    width: int
    height: int   # 像素高度（从基线往上）


def detect_bars(img: np.ndarray) -> tuple[list[Bar], int]:
    """检测共享基线的柱子，返回 (从左到右排序的 Bar 列表, 基线 y)。"""
    if img is None:
        return [], 0
    H, W = img.shape

    # 柱子通常比背景深，Otsu 反相二值化让柱子成为前景
    _, bw = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # 开运算去掉网格线/坐标轴细线和文字噪点
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))

    cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rects = [cv2.boundingRect(c) for c in cnts]
    # 过滤出"够大的竖直矩形"作为候选柱子
    rects = [r for r in rects
             if r[3] > 0.05 * H and r[2] > 0.012 * W and r[2] * r[3] > 0.002 * H * W]
    if not rects:
        return [], 0

    # 柱子共享同一基线：取最靠下的底边作为基线，只保留底边贴近它的矩形
    bottoms = sorted(y + h for _, y, _, h in rects)
    baseline = bottoms[-1]
    bars = [Bar(x, w, h) for (x, y, w, h) in rects if abs((y + h) - baseline) < 0.06 * H]
    bars.sort(key=lambda b: b.x)
    return bars, baseline
