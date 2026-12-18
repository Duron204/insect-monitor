# -*- coding: utf-8 -*-
"""环境监测：温湿度采样入库与查询。

设计要点：
- 采样时间以 UTC 存库（前端负责转本地），`recorded_at` 缺省取当前时间；
- 同一设备同一秒重复上报按 (device_id, recorded_at) 幂等更新，不新增行 ——
  LoRa 与 HTTP 双通道都可能送来同一条，这里先把去重规则定死；
- 树莓派侧的 SHT31 定时采集由 `services/environment.py` 的采样线程负责（默认关闭）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..deps import get_current_user, get_db, require_center
from ..models import Device, EnvironmentRecord, User, utcnow
from ..services.ownership import owner_scope
from ..schemas import EnvironmentIn, EnvironmentOut

router = APIRouter(
    prefix="/environment",
    tags=["environment"],
    dependencies=[Depends(require_center)],
)


def _naive_utc(value: datetime | None) -> datetime:
    if value is None:
        return utcnow()
    if value.tzinfo is not None:
        # 统一转成 UTC 后再去掉时区：全库约定 naive UTC，
        # 直接 astimezone() 会转成本地时区，导致时间整体偏移。
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _own_device(db: Session, device_id: int, user: User) -> Device:
    """设备必须归当前账号；不是我的统一 404，避免泄漏他人设备是否存在。"""
    device = db.get(Device, device_id)
    if device is None or device.owner_id != user.id:
        raise HTTPException(status_code=404, detail="设备不存在")
    return device


@router.post("", response_model=EnvironmentOut, summary="写入一条环境采样")
def create_record(
    payload: EnvironmentIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EnvironmentRecord:
    if not -40 <= payload.temperature <= 80:
        raise HTTPException(status_code=422, detail="温度超出合理范围（-40~80℃）")
    if not 0 <= payload.humidity <= 100:
        raise HTTPException(status_code=422, detail="湿度超出合理范围（0~100%）")

    if payload.device_id is not None:
        _own_device(db, payload.device_id, user)
    recorded_at = _naive_utc(payload.recorded_at)
    record = db.scalars(
        select(EnvironmentRecord).where(
            EnvironmentRecord.device_id == payload.device_id,
            EnvironmentRecord.recorded_at == recorded_at,
        )
    ).first()
    if record is None:
        record = EnvironmentRecord(device_id=payload.device_id, recorded_at=recorded_at)
        db.add(record)
    record.temperature = payload.temperature
    record.humidity = payload.humidity
    record.pressure = payload.pressure
    record.source = payload.source or "http"
    try:
        db.commit()
    except IntegrityError:
        # 并发同键：另一个请求刚插入了同一 (device_id, recorded_at)，退回去更新它。
        db.rollback()
        record = db.scalars(
            select(EnvironmentRecord).where(
                EnvironmentRecord.device_id == payload.device_id,
                EnvironmentRecord.recorded_at == recorded_at,
            )
        ).one()
        record.temperature = payload.temperature
        record.humidity = payload.humidity
        record.pressure = payload.pressure
        record.source = payload.source or "http"
        db.commit()
    db.refresh(record)
    return record


@router.get("", response_model=list[EnvironmentOut], summary="按时间窗查询环境曲线")
def list_records(
    hours: int = Query(24, ge=1, le=720),
    user: User = Depends(get_current_user),
    device_id: int | None = Query(None),
    limit: int = Query(1000, ge=1, le=5000),
    db: Session = Depends(get_db),
) -> list[EnvironmentRecord]:
    since = utcnow() - timedelta(hours=hours)
    owned = select(Device.id).where(owner_scope(Device.owner_id, user))
    stmt = select(EnvironmentRecord).where(
        EnvironmentRecord.recorded_at >= since,
        or_(EnvironmentRecord.device_id.is_(None), EnvironmentRecord.device_id.in_(owned)),
    )
    if device_id is not None:
        stmt = stmt.where(EnvironmentRecord.device_id == device_id)
    stmt = stmt.order_by(EnvironmentRecord.recorded_at.asc()).limit(limit)
    return list(db.scalars(stmt))


@router.get("/latest", response_model=EnvironmentOut | None, summary="最近一条环境采样")
def latest(
    device_id: int | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EnvironmentRecord | None:
    owned = select(Device.id).where(owner_scope(Device.owner_id, user))
    stmt = select(EnvironmentRecord).where(
        or_(EnvironmentRecord.device_id.is_(None), EnvironmentRecord.device_id.in_(owned))
    )
    if device_id is not None:
        stmt = stmt.where(EnvironmentRecord.device_id == device_id)
    return db.scalars(stmt.order_by(EnvironmentRecord.recorded_at.desc()).limit(1)).first()
