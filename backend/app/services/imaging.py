# -*- coding: utf-8 -*-
"""图像读写与绘制。

**中文路径安全**：项目位于 `D:\\VScode project\\病虫害\\...`，
而 `cv2.imread` / `cv2.imwrite` 在非 ASCII 路径上会静默失败
（旧项目 `deal_data_txt.py:33` 正是踩了这个坑，返回 None 后紧接 `image.shape` 崩溃）。
这里统一走 `np.fromfile` / `imencode().tofile()`。
"""
from __future__ import annotations

import base64
import os
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .storage import ensure_disk_space

# 与前端 CJK 字体无关的绘制配色（BGR）：按类别 id 取模，保证同类同色
_PALETTE: tuple[tuple[int, int, int], ...] = (
    (95, 219, 61),    # 绿
    (61, 163, 232),   # 琥珀
    (232, 120, 61),   # 蓝
    (200, 80, 200),   # 紫
    (60, 200, 220),   # 黄
    (150, 150, 250),  # 红
    (110, 190, 90),
    (220, 180, 70),
)


def save_image(path: str | Path, image: np.ndarray, quality: int = 92) -> bool:
    """保存图像，支持中文路径。写盘前检查磁盘余量；任何失败返回 False（调用方必须检查）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = target.suffix.lower() or ".jpg"
    params: list[int] = []
    if suffix in (".jpg", ".jpeg"):
        params = [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)]
    elif suffix == ".png":
        params = [int(cv2.IMWRITE_PNG_COMPRESSION), 3]
    ok, buffer = cv2.imencode(suffix, image, params)
    if not ok:
        return False
    try:
        ensure_disk_space(target, len(buffer))
        buffer.tofile(str(target))
    except OSError:
        return False
    return True


def decode_image(data: bytes) -> np.ndarray | None:
    """从字节流解码图像（用于 multipart 上传与 base64 帧）。"""
    if not data:
        return None
    buffer = np.frombuffer(data, dtype=np.uint8)
    if buffer.size == 0:
        return None
    return cv2.imdecode(buffer, cv2.IMREAD_COLOR)


def encode_jpeg(image: np.ndarray, quality: int = 70) -> bytes | None:
    ok, buffer = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    return buffer.tobytes() if ok else None


def encode_jpeg_base64(image: np.ndarray, quality: int = 70) -> tuple[bytes | None, str]:
    """一次 JPEG 编码同时给出字节与 base64 文本。

    设备上报链路两者都要（POST 用 base64，本地 outbox 用字节），
    分两次做会把整帧多编码一遍 —— Pi 上这是几十毫秒。
    """
    jpeg = encode_jpeg(image, quality)
    if jpeg is None:
        return None, ""
    return jpeg, base64.b64encode(jpeg).decode("ascii")


def color_for(class_id: int) -> tuple[int, int, int]:
    return _PALETTE[int(class_id) % len(_PALETTE)]


_CJK_FONT_CANDIDATES = (
    # Windows（开发机 / 中心端）
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    # Linux / 树莓派（装了 Noto CJK 或文泉驿时可用）
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)


@lru_cache(maxsize=4)
def _cjk_font(size: int = 18) -> ImageFont.FreeTypeFont | None:
    """找一个能渲染中文的字体；找不到返回 None，调用方退回英文标签。"""
    candidates = []
    override = os.environ.get("INSECT_CJK_FONT", "").strip()
    if override:
        candidates.append(override)
    candidates.extend(_CJK_FONT_CANDIDATES)
    for candidate in candidates:
        if not Path(candidate).is_file():
            continue
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return None


def draw_detections(
    image: np.ndarray,
    detections: Iterable[object],
    *,
    draw_label: bool = True,
) -> np.ndarray:
    """在图上画框与标签（返回新图，不修改入参）。

    标签优先用中文名（`zh_name`），用 PIL + CJK 字体绘制 —— OpenCV 自带字体
    不支持中文。找不到中文字体时退回英文 `class_name`，不影响框与坐标。
    """
    canvas = image.copy()
    labels: list[tuple[int, int, int, int, str, str, tuple[int, int, int]]] = []
    for det in detections:
        bbox = getattr(det, "bbox", None)
        if bbox is None and isinstance(det, dict):
            bbox = det.get("bbox")
        if not bbox or len(bbox) < 4:
            continue
        x1, y1, x2, y2 = (int(v) for v in bbox[:4])
        class_id = int(getattr(det, "class_id", 0) if not isinstance(det, dict) else det.get("class_id", 0))
        score = float(getattr(det, "score", 0.0) if not isinstance(det, dict) else det.get("score", 0.0))
        zh_name = getattr(det, "zh_name", "") if not isinstance(det, dict) else det.get("zh_name", "")
        name = getattr(det, "class_name", "") if not isinstance(det, dict) else det.get("class_name", "")
        color = color_for(class_id)

        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
        if draw_label:
            text = f"{zh_name or name} {score:.2f}"
            # 没有中文字体时 cv2.putText 不能安全画中文；准备一份纯英文回退
            fallback = f"{name or zh_name} {score:.2f}"
            labels.append((x1, y1, x2, y2, text, fallback, color))

    font = _cjk_font(18) if draw_label and labels else None
    if font is not None:
        pil = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(pil)
        for x1, y1, x2, y2, text, fallback, color in labels:
            rgb = tuple(reversed(color))
            left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
            tw, th = right - left, bottom - top
            label_top = max(0, y1 - th - 6)
            draw.rectangle(
                [x1, label_top, x1 + tw + 8, label_top + th + 6],
                fill=rgb,
            )
            draw.text((x1 + 4, label_top + 2), text, font=font, fill=(20, 20, 20))
        # 转换回 BGR 时写回已有的 canvas：少一次整帧分配（Pi 上每帧都省）
        cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR, dst=canvas)
    elif labels:
        # 没有中文字体：退回 OpenCV 英文标签（保留功能，不假装能画中文）
        for x1, y1, x2, y2, _text, fallback, _color in labels:
            text = fallback  # 无 CJK 字体：只画英文，避免 OpenCV Unicode 异常
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            top = max(0, y1 - th - 8)
            cv2.rectangle(canvas, (x1, top), (x1 + tw + 8, top + th + 8), (40, 40, 40), -1)
            cv2.putText(
                canvas,
                text,
                (x1 + 4, top + th + 2),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (240, 240, 240),
                1,
                cv2.LINE_AA,
            )
    return canvas


def resize_keep_ratio(image: np.ndarray, max_side: int) -> np.ndarray:
    """等比缩放到最长边不超过 max_side（用于设备上传省流量）。"""
    height, width = image.shape[:2]
    longest = max(height, width)
    if longest <= max_side:
        return image
    scale = max_side / float(longest)
    return cv2.resize(
        image, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_AREA
    )


def from_base64_image(payload: str) -> np.ndarray | None:
    """解码前端/设备传来的 base64 帧；容忍带 data URL 前缀。"""
    if not payload:
        return None
    text = payload.split(",", 1)[-1] if payload.startswith("data:") else payload
    try:
        raw = base64.b64decode(text, validate=False)
    except (ValueError, TypeError):
        return None
    return decode_image(raw)


def count_by_class(detections: Sequence[object]) -> dict[str, int]:
    """按中文名（缺失则英文名）统计数量。"""
    counts: dict[str, int] = {}
    for det in detections:
        if isinstance(det, dict):
            name = det.get("zh_name") or det.get("class_name") or "未知"
        else:
            name = getattr(det, "zh_name", "") or getattr(det, "class_name", "") or "未知"
        counts[name] = counts.get(name, 0) + 1
    return counts
