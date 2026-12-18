# -*- coding: utf-8 -*-
"""设备上报的数字签名（Ed25519）与防重放。

**签什么**：`nonce.timestamp + 上报内容的规范化摘要`（seq、backend、来源名、
conf/iou/推理耗时、**原图 base64 的 sha256**、检测框列表）。不直接签 HTTP 体
的理由：base64 图片动辄几百 KB，两端各自 JSON 序列化也可能差一个空格或键序，
签"字段语义"比签字节稳，证明力一样 —— 只有持有私钥的那台盒子能算出这个签名。

**为什么不签 `captured_at`**：盒子上报时它是 Python datetime 序列化后的字符串，
中心解析后又变成 datetime；两端的时区/微秒写法不完全可控，很容易出现
"同一份数据两端算出的消息不一致"的假失败。seq 单调递增已足以区分"哪一次抓拍"。

**升级窗口**：中心只有在设备登记了公钥之后才验签；`security.require_device_signature`
为 true 时，没登记公钥、或带了签名但验不过、或没带签名，一律拒绝。
默认 false，是留给"老盒子还没升级"的过渡；一旦所有盒子都上报过公钥，
改成 true 即可强制。
"""
from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from typing import Any

__all__ = [
    "normalize_public_key",
    "signing_message",
    "verify_ed25519",
    "remember_nonce",
    "verify_device_payload",
    "public_key_from_private",
]

#: nonce 记忆池保留时长（秒）。比允许的时间窗更宽一点，避免"窗口边缘的 nonce
#: 刚被清掉、重放又能进来"这种缝隙。
_NONCE_TTL_S = 600.0
_MAX_NONCES = 20000

_nonce_lock = threading.Lock()
_seen_nonces: dict[tuple[int, str], float] = {}


def _b64decode_strict(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def _b64encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def normalize_public_key(text: str) -> str:
    """校验并归一化公钥（32 字节 Ed25519 的 base64）。不合法抛 ValueError。"""
    value = (text or "").strip()
    if not value:
        raise ValueError("公钥为空")
    try:
        raw = _b64decode_strict(value)
    except Exception as exc:  # noqa: BLE001 - 统一成一句可读的 ValueError
        raise ValueError("公钥不是合法 base64") from exc
    if len(raw) != 32:
        raise ValueError("公钥长度不是 32 字节（不是 Ed25519 公钥）")
    return _b64encode(raw)


def public_key_from_private(private_key: Any) -> str:
    """从 cryptography 的私钥对象取出公钥的 base64（32 字节）。"""
    from cryptography.hazmat.primitives import serialization

    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return _b64encode(raw)


def _field(payload: Any, name: str, default: Any = None) -> Any:
    if isinstance(payload, dict):
        return payload.get(name, default)
    return getattr(payload, name, default)


def _normalized_detections(payload: Any) -> list[list[Any]]:
    """把检测框压成可稳定比较的结构（顺序保留：它本来就是有序列表）。"""
    raw = _field(payload, "detections") or []
    out: list[list[Any]] = []
    for det in raw:
        bbox = _field(det, "bbox") or []
        track_id = _field(det, "track_id")
        out.append(
            [
                int(_field(det, "class_id") or 0),
                round(float(_field(det, "score") or 0.0), 6),
                [round(float(v), 2) for v in bbox],
                None if track_id is None else int(track_id),
            ]
        )
    return out


def signing_message(nonce: str, timestamp: int | str, payload: Any) -> bytes:
    """两端共用的签名消息。设备端与中心端**必须**算出同样的字节。"""
    image_b64 = str(_field(payload, "image_base64") or "")
    core = {
        "seq": int(_field(payload, "seq") or 0),
        "backend": str(_field(payload, "backend") or ""),
        "source_name": str(_field(payload, "source_name") or ""),
        "conf": round(float(_field(payload, "conf") or 0.0), 6),
        "iou": round(float(_field(payload, "iou") or 0.0), 6),
        "inference_ms": round(float(_field(payload, "inference_ms") or 0.0), 3),
        "image_sha256": hashlib.sha256(image_b64.encode("utf-8")).hexdigest(),
        "detections": _normalized_detections(payload),
    }
    body = json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"{nonce}.{timestamp}.{body}".encode("utf-8")


def verify_ed25519(public_key_b64: str, message: bytes, signature_b64: str) -> bool:
    """验签。任何异常（公钥坏了、签名不是 base64、验不过）都返回 False。"""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        key = Ed25519PublicKey.from_public_bytes(_b64decode_strict(public_key_b64))
        key.verify(_b64decode_strict(signature_b64), message)
        return True
    except InvalidSignature:
        return False
    except Exception:  # noqa: BLE001 - 形状不对的输入一律当作验签失败
        return False


def remember_nonce(device_id: int, nonce: str, now: float | None = None) -> str | None:
    """记住 nonce；重复返回错误说明，首次返回 None。"""
    current = time.time() if now is None else float(now)
    with _nonce_lock:
        # 先清过期项。正常情况下每秒最多几条，这里是 O(n) 也无所谓；
        # 真正要防的是"被刷到内存爆掉"，所以数量也有硬上限。
        if len(_seen_nonces) > _MAX_NONCES // 2:
            cutoff = current - _NONCE_TTL_S
            for key, seen_at in list(_seen_nonces.items()):
                if seen_at < cutoff:
                    del _seen_nonces[key]
        key = (device_id, nonce)
        if key in _seen_nonces:
            return "nonce 重复（疑似重放）"
        _seen_nonces[key] = current
        return None


def verify_device_payload(
    *,
    device_id: int,
    public_key: str | None,
    nonce: str | None,
    timestamp: int | None,
    signature: str | None,
    payload: Any,
    window_s: int,
    now: float | None = None,
) -> str | None:
    """校验一次设备上报。返回 None 表示通过，否则返回中文失败原因。

    `public_key` 为 None 时（老盒子）只在"不强制签名"的过渡期放行；
    是否放行由调用方根据 `settings.security.require_device_signature` 决定。
    """
    current = time.time() if now is None else float(now)
    if not public_key:
        return None if not signature else "设备尚未登记公钥，但带了签名"

    if not nonce or not timestamp or not signature:
        return "缺少签名头（X-Device-Nonce / X-Device-Timestamp / X-Device-Signature）"

    if abs(current - int(timestamp)) > max(30, int(window_s)):
        return "上报时间戳超出允许的误差窗口（请检查盒子时钟）"

    replay = remember_nonce(device_id, nonce.strip(), now=current)
    if replay is not None:
        return replay

    message = signing_message(nonce.strip(), int(timestamp), payload)
    if not verify_ed25519(public_key, message, signature.strip()):
        return "签名校验失败（可能被篡改，或不是这台设备发出的）"
    return None
