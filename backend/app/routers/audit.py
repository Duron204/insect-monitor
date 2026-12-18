# -*- coding: utf-8 -*-
"""审计日志接口：看记录、验哈希链。

只给中心端登录用户看（`require_center`）。日志里有操作者用户名与目标，
属于内部运维日志，不对外公开。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..deps import get_db, get_current_user, require_center
from ..models import User
from ..services import audit

router = APIRouter(prefix="/audit", tags=["审计"], dependencies=[Depends(require_center)])


def _row(entry) -> dict:
    return {
        "id": entry.id,
        "ts": entry.ts,
        "actor_id": entry.actor_id,
        "actor_name": entry.actor_name,
        "action": entry.action,
        "target": entry.target,
        "detail": entry.detail,
        "prev_hash": entry.prev_hash,
        "entry_hash": entry.entry_hash,
    }


@router.get("/logs")
def list_logs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    rows = audit.recent(db, limit=limit, offset=offset)
    return {
        "items": [_row(entry) for entry in rows],
        "limit": limit,
        "offset": offset,
    }


@router.get("/verify")
def verify_chain(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    return audit.verify(db)
