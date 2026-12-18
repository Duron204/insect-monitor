"""LoRa 兜底通道接收：独立接收进程投递结构化结果。

鉴权走 `X-LoRa-Token`（config.lora.token 为空时不校验），与用户登录无关；
幂等键 `(device_id, seq)`，重复投递返回 duplicate 而不是新增行。
"""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..deps import get_db
from ..models import LoRaDetection, utcnow

router = APIRouter(prefix="/lora", tags=["lora"])


class LoRaIn(BaseModel):
    device_id: int = Field(ge=1)
    seq: int = Field(ge=0)
    payload: dict = Field(default_factory=dict)
    rssi: float | None = None
    snr: float | None = None
    recorded_at: datetime | None = None


def _check_token(request: Request) -> None:
    settings = getattr(request.app.state, "settings", None)
    expected = str(getattr(getattr(settings, "lora", None), "token", "") or "")
    if expected and request.headers.get("X-LoRa-Token", "") != expected:
        raise HTTPException(status_code=401, detail="LoRa token 无效")


@router.post("/detection")
def ingest(body: LoRaIn, request: Request, db: Session = Depends(get_db)) -> dict:
    _check_token(request)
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
            payload_json=json.dumps(body.payload, ensure_ascii=False),
            rssi=body.rssi,
            snr=body.snr,
            recorded_at=body.recorded_at,
        )
    )
    db.commit()
    return {"status": "ok", "seq": body.seq}


@router.get("/link")
def link(db: Session = Depends(get_db), limit: int = Query(1, ge=1, le=50)) -> dict:
    total = db.scalar(select(func.count()).select_from(LoRaDetection)) or 0
    rows = db.scalars(
        select(LoRaDetection).order_by(LoRaDetection.id.desc()).limit(limit)
    ).all()
    last = rows[0] if rows else None
    return {
        "total": total,
        "last_seq": last.seq if last else None,
        "last_at": last.created_at.isoformat() if last else None,
        "last_rssi": last.rssi if last else None,
        "last_snr": last.snr if last else None,
        "server_time": utcnow().isoformat(),
    }
