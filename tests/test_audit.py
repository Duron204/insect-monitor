"""审计哈希链回归：并发写入不分叉、独立事务提交、业务回滚不丢审计。"""
from __future__ import annotations

import threading
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import AuditLog
from app.services import audit


def _maker(path: Path):
    engine = create_engine(
        f"sqlite:///{path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
        future=True,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def test_concurrent_record_safe_keeps_chain_intact(tmp_path: Path) -> None:
    maker = _maker(tmp_path / "audit.db")
    failures: list[tuple[int, int]] = []
    workers, per_worker = 8, 5

    def worker(idx: int) -> None:
        session = maker()
        try:
            for j in range(per_worker):
                if audit.record_safe(session, "test", actor_name="u", target=f"{idx}-{j}") is None:
                    failures.append((idx, j))
        finally:
            session.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert failures == []
    check = maker()
    try:
        result = audit.verify(check)
        assert result["ok"] is True
        assert result["count"] == workers * per_worker
        assert check.query(AuditLog).count() == workers * per_worker
    finally:
        check.close()


def test_record_safe_is_independent_of_caller_transaction(tmp_path: Path) -> None:
    maker = _maker(tmp_path / "audit2.db")
    caller = maker()
    try:
        assert audit.record_safe(caller, "x", actor_name="u") is not None
        # 调用方业务事务回滚，不应把已经提交的审计记录一起抹掉
        caller.rollback()
    finally:
        caller.close()
    check = maker()
    try:
        result = audit.verify(check)
        assert result["ok"] is True and result["count"] == 1
    finally:
        check.close()
