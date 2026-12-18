# -*- coding: utf-8 -*-
"""输入质量评估：把"拍得太远 / 太糊"变成可判定的结论。

**为什么需要这一层**：训练集是 416×416 的近距单目标图，部署现场却常是
广角田景。目标只剩几个像素时，YOLO 仍会从 15 类里挑一个最像的并给出
不低的置信度 —— 结果看起来正常，实际没有意义。与其在界面上假装检测成功，
不如在推理后给出两个低成本、可解释的质量标记：

1. **目标尺寸**：检测框短边 < ``min_target_px`` → ``too_small``（逐框标）；
2. **画面模糊**：灰度图拉普拉斯方差 < ``blur_threshold`` → ``blurry``（整帧一次）。

两者都**只做提示，不删除检测框**：删掉会让人以为"没拍到虫"，
保留并标注才能让人知道"拍到了但拍得不够清楚"。
"""
from __future__ import annotations

from typing import Any, Iterable

import cv2
import numpy as np

#: 模糊度统一在这个尺度上计算。拉普拉斯方差随分辨率变化，
#: 不先归一化的话，同一张图放大一倍就会被判成"更清晰"。
_BLUR_MAX_SIDE = 640


def blur_score(bgr: np.ndarray) -> float:
    """返回拉普拉斯方差（数值越低越糊）。空图返回 0。"""
    if bgr is None or getattr(bgr, "size", 0) == 0:
        return 0.0
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape[:2]
    scale = _BLUR_MAX_SIDE / max(height, width, 1)
    if scale < 1:
        gray = cv2.resize(
            gray,
            (max(1, int(width * scale)), max(1, int(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _warning(blurry: bool, too_small_count: int, min_target_px: int) -> str:
    if blurry and too_small_count:
        return (
            f"画面偏模糊，且有 {too_small_count} 个目标过小"
            f"（短边 < {min_target_px}px），结果仅供参考，建议靠近重拍。"
        )
    if blurry:
        return "画面偏模糊，检测结果可能不稳定，建议对焦后重拍。"
    if too_small_count:
        return (
            f"有 {too_small_count} 个目标过小（短边 < {min_target_px}px），"
            "这些目标无法可靠识别，建议靠近重拍。"
        )
    return ""


def coverage(
    detections: Iterable[Any],
    width: int,
    height: int,
    *,
    medium: float = 0.10,
    high: float = 0.30,
) -> tuple[float, str]:
    """检出框总面积 / 画面面积，映射为 low / medium / high。

    对叶片场景这是"病斑覆盖度"的粗略代理；对虫口场景是"目标占画面比例"。
    口径写进 API 字段名（coverage），不假装它是植保口径的病情指数。
    """
    if width <= 0 or height <= 0:
        return 0.0, "low"
    area = 0
    for det in detections:
        w = int(getattr(det, "width", 0) or 0)
        h = int(getattr(det, "height", 0) or 0)
        area += max(0, w) * max(0, h)
    ratio = min(1.0, area / float(width * height))
    if ratio >= high:
        level = "high"
    elif ratio >= medium:
        level = "medium"
    else:
        level = "low"
    return round(ratio, 4), level


def assess(
    bgr: np.ndarray,
    detections: Iterable[Any],
    *,
    min_target_px: int,
    blur_threshold: float,
) -> dict[str, Any]:
    """整帧质量评估。``detections`` 需已由 detector 填好 ``too_small``。"""
    score = blur_score(bgr)
    blurry = score < float(blur_threshold)
    dets = list(detections)
    too_small_count = sum(1 for det in dets if getattr(det, "too_small", False))
    return {
        "blurry": blurry,
        "blur_score": round(score, 1),
        "blur_threshold": float(blur_threshold),
        "min_target_px": int(min_target_px),
        "too_small_count": too_small_count,
        "warning": _warning(blurry, too_small_count, int(min_target_px)),
    }
