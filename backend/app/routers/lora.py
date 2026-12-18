# -*- coding: utf-8 -*-
"""LoRa 兜底通道接收：独立接收进程投递结构化结果。

鉴权与开关（默认全部收紧）：

- `lora.enabled=false` 时投递接口按 404 处理（功能未启用就不暴露入口）；
- 投递接口必须带 `X-LoRa-Token`，与 `config.lora.token` 做常量时间比对；
  `token` 留空视为未配置、直接拒绝（503），**不再 fail-open**；
- `device_id` 必须指向库里已存在的设备，否则 404（不留给外键约束报 500）；
- `payload` 序列化后上限 4 KB —— LoRa 单帧只有几百字节，防止匿名大包写库；
- 读取链路状态的 `/lora/link` 给看板用，要求登录且只在主机端提供。

幂等键 `(device_id, seq)`，重复投递返回 duplicate 而不是新增行。
"""
from __future__ import annotations

import hmac
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..deps import get_current_user, get_db, require_center
from ..models import Device, LoRaDetection, utcnow

router = APIRouter(prefix="/lora", tags=["lora"])

#: 单条 payload 序列化后的上限（字节）。LoRa 单帧只有几百字节，4 KB 已极宽松。
MAX_PAYLOAD_BYTES = 4096


class LoRaIn(BaseModel):
    device_id: int = Field(ge=1)
    seq: int = Field(ge=0)
    payload: dict = Field(default_factory=dict)
    rssi: float | None = None
    snr: float | None = None
    recorded_at: datetime | None = None


def _require_enabled(request: Request) -> None:
    settings = getattr(request.app.state, "settings", None)
    if not bool(getattr(getattr(settings, "lora", None), "enabled", False)):
        raise HTTPException(status_code=404, detail="LoRa 链路未启用（config.yaml 的 lora.enabled=false）")


def _check_token(request: Request) -> None:
    settings = getattr(request.app.state, "settings", None)
    expected = str(getattr(getattr(settings, "lora", None), "token", "") or "")
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="LoRa token 未配置（config.yaml 的 lora.token），拒绝接收",
        )
    provided = request.headers.get("X-LoRa-Token", "")
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="LoRa token 无效")


def _naive_utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _iso_utc(value: datetime | None) -> str | None:
    """库里存的是 naive UTC；出接口补 `Z`（其余接口由 ORMModel 序列化器统一补）。

    不补的话前端 `new Date(value)` 会按浏览器本地时间解析，UTC+8 下显示早 8 小时。
    """
    return f"{value.isoformat()}Z" if value is not None else None


@router.post("/detection")
def ingest(body: LoRaIn, request: Request, db: Session = Depends(get_db)) -> dict:
    _require_enabled(request)
    _check_token(request)
    if db.get(Device, body.device_id) is None:
        raise HTTPException(status_code=404, detail="设备不存在")
    encoded = json.dumps(body.payload, ensure_ascii=False)
    if len(encoded.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"payload 超过 {MAX_PAYLOAD_BYTES} 字节上限")
    exists = db.scalar(
        select(LoRaDetection.id).where(
            LoRaDetection.device_id == body.device_id,
            LoRaDetection.seq == body.seq,
        )
    )
    if exists:
        return {"status": "duplicate", "seq": body.seq}
    db.add(
        LoRaDetection(
            device_id=body.device_id,
            seq=body.seq,
            payload_json=encoded,
            rssi=body.rssi,
            snr=body.snr,
            recorded_at=_naive_utc(body.recorded_at),
        )
    )
    try:
        db.commit()
    except IntegrityError:
        # 并发重复投递：另一个请求刚插入了同一 (device_id, seq)。唯一约束兜底，
        # 这里按幂等语义回 duplicate 而不是 500。
        db.rollback()
        return {"status": "duplicate", "seq": body.seq}
    return {"status": "ok", "seq": body.seq}


@router.get("/link", dependencies=[Depends(require_center), Depends(get_current_user)])
def link(
    request: Request,
    db: Session = Depends(get_db),
    limit: int = Query(1, ge=1, le=50),
) -> dict:
    lora_cfg = getattr(getattr(request.app.state, "settings", None), "lora", None)
    total = db.scalar(select(func.count()).select_from(LoRaDetection)) or 0
    rows = db.scalars(
        select(LoRaDetection).order_by(LoRaDetection.id.desc()).limit(limit)
    ).all()
    last = rows[0] if rows else None
    return {
        # 面板据此区分"未启用"与"已启用但没收到帧"，避免把历史测试数据当现行链路状态
        "enabled": bool(getattr(lora_cfg, "enabled", False)),
        "token_configured": bool(str(getattr(lora_cfg, "token", "") or "")),
        "total": total,
        "last_seq": last.seq if last else None,
        "last_at": _iso_utc(last.created_at if last else None),
        "last_rssi": last.rssi if last else None,
        "last_snr": last.snr if last else None,
        "server_time": _iso_utc(utcnow()),
    }
