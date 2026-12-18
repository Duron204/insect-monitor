# -*- coding: utf-8 -*-
"""操作审计：哈希链。

**为什么不只是"记一条日志"**：普通日志表靠数据库权限保护，能登库的人可以删。
这里每条记录都带 `prev_hash`，`entry_hash = SHA-256(canonical(prev, ts, actor,
action, target, detail))`；删一条、改一条、插一条都会让后续哈希全对不上。
审计日志只保存在本机的哈希链里，不写入任何外部链。

**为什么写入失败绝不能影响业务**：审计是旁路证据，不是业务前置条件。登录、
删任务这些动作不能因为审计表写不进去就失败，所以 hook 一律走
`record_safe()`：失败只记日志，不影响调用方。

**并发与原子性**：链式哈希要求「读上一条哈希 → 插入 → 提交」是一个原子步骤。
`record_safe()` 因此在**独立 Session 的独立事务**里写入并立即提交，进程锁覆盖
整个提交过程；不依赖调用方事务与 SAVEPOINT（pysqlite 下 savepoint 语义不可靠，
且锁覆盖不到调用方稍后的 commit，并发时两路会读到同一个 prev 导致断链）。
调用方应在本会话没有未提交写操作时调用（现有调用点都先 commit 业务写，或只是读过库）。
假设：调用方会话绑定的是普通 Engine / 文件型 SQLite（`sqlite:///:memory:` 每个连接
是各自独立的库，独立 Session 看不到表，不适用本写法）。
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from ..models import AuditLog, User, utcnow

log = logging.getLogger("insect.audit")

AUDIT_SCHEMA_VERSION = 1

#: 进程内串行化「读上一条哈希 → 写入 → 提交」：多个线程同时写审计时，
#: 若各自读到同一个 prev 再各自插入，链会分叉、verify 报断链。
#: 用 RLock 是因为 record() 自身也会取锁（record_safe 持锁后再调用它）。
#: 本应用是单进程部署（uvicorn 单 worker），一把进程锁足够；SQLite 本身也是单写者。
_write_lock = threading.RLock()


def _stamp(value: datetime) -> str:
    """统一成 UTC naive 的 ISO 串。

    SQLite 读回来没有时区、写入时有，同一个时间会格式化成两种字符串；
    统一成 UTC naive，链才验得一致。
    """
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat(timespec="microseconds")


def _canonical(
    *,
    prev_hash: str | None,
    ts: datetime,
    actor_id: int | None,
    actor_name: str | None,
    action: str,
    target: str | None,
    detail: str | None,
) -> str:
    payload = {
        "schema": AUDIT_SCHEMA_VERSION,
        "prev": prev_hash,
        "ts": _stamp(ts),
        "actor_id": actor_id,
        "actor_name": actor_name,
        "action": action,
        "target": target,
        "detail": detail,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def entry_hash_of(entry: AuditLog) -> str:
    """按记录当前字段重算 `entry_hash`（校验用，不信任库里存的）。"""
    canonical = _canonical(
        prev_hash=entry.prev_hash,
        ts=entry.ts,
        actor_id=entry.actor_id,
        actor_name=entry.actor_name,
        action=entry.action,
        target=entry.target,
        detail=entry.detail,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- 写入
def record(
    db: Session,
    action: str,
    *,
    actor: User | None = None,
    actor_name: str | None = None,
    target: str | None = None,
    detail: Any = None,
) -> AuditLog:
    """追加一条审计记录（不 commit，调用方决定事务边界）。

    并发场景请用 `record_safe()` —— 它用进程锁 + 独立事务把「读上一条哈希 →
    插入 → 提交」包成一个原子步骤；单独调用本函数再由调用方稍后 commit，
    锁覆盖不到提交，并发时可能断链。
    """
    with _write_lock:
        prev = db.scalar(select(AuditLog.entry_hash).order_by(AuditLog.id.desc()).limit(1))
        ts = utcnow()
        name = actor_name if actor_name is not None else (getattr(actor, "username", None))
        actor_id = getattr(actor, "id", None)
        detail_text = None
        if detail is not None:
            detail_text = detail if isinstance(detail, str) else json.dumps(
                detail, ensure_ascii=False, sort_keys=True, default=str
            )
        canonical = _canonical(
            prev_hash=prev,
            ts=ts,
            actor_id=actor_id,
            actor_name=name,
            action=action,
            target=target,
            detail=detail_text,
        )
        entry = AuditLog(
            ts=ts,
            actor_id=actor_id,
            actor_name=name,
            action=action,
            target=target,
            detail=detail_text,
            prev_hash=prev,
            entry_hash=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            entry_schema=AUDIT_SCHEMA_VERSION,
        )
        db.add(entry)
        db.flush()
    return entry


def record_safe(db: Session, action: str, **kwargs: Any) -> AuditLog | None:
    """业务旁路写审计：在独立事务中写入并提交，任何异常都只记日志，不影响调用方。

    独立 Session 用的是调用方同一个 Engine（同一个 SQLite 文件），但事务与业务
    完全分开：审计提交后即生效，不受业务后续 commit/rollback 影响；进程锁从
    读 prev 一直持有到 commit，并发写入严格串行、链不会分叉。
    """
    try:
        bind = db.get_bind()
        engine = bind if isinstance(bind, Engine) else getattr(bind, "engine", bind)
        with _write_lock:
            with Session(bind=engine, expire_on_commit=False) as session:
                entry = record(session, action, **kwargs)
                session.commit()
                return entry
    except Exception:  # noqa: BLE001 - 审计失败不能拖垮业务
        log.exception("审计记录写入失败（已忽略）：action=%s", action)
        return None


# ---------------------------------------------------------------- 校验
def verify(db: Session, *, sample: int | None = None) -> dict[str, Any]:
    """从头逐条重算，返回链是否完整、断在哪、链头是什么。"""
    rows = list(db.scalars(select(AuditLog).order_by(AuditLog.id)))
    prev: str | None = None
    broken_at: int | None = None
    for index, row in enumerate(rows):
        expected = entry_hash_of(row)
        if row.prev_hash != prev or row.entry_hash != expected:
            broken_at = row.id
            break
        prev = row.entry_hash
    head = rows[-1].entry_hash if rows else None
    return {
        "ok": broken_at is None,
        "count": len(rows),
        "broken_at": broken_at,
        "head_hash": head,
        "first_ts": rows[0].ts if rows else None,
        "last_ts": rows[-1].ts if rows else None,
    }


def recent(db: Session, limit: int = 50, offset: int = 0) -> list[AuditLog]:
    return list(
        db.scalars(
            select(AuditLog)
            .order_by(AuditLog.id.desc())
            .offset(max(0, offset))
            .limit(max(1, min(limit, 200)))
        )
    )


__all__ = [
    "AUDIT_SCHEMA_VERSION",
    "entry_hash_of",
    "record",
    "record_safe",
    "recent",
    "verify",
]
