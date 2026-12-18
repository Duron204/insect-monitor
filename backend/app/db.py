# -*- coding: utf-8 -*-
"""数据库引擎与会话。

要点：
- SQLite 开 WAL：读多写少、且推理线程与请求线程并发访问时更稳。
- check_same_thread=False：推理跑在线程池里，连接会跨线程使用。
- 外键约束显式打开（SQLite 默认关闭），否则级联删除不生效。
- 其余 PRAGMA 都是"树莓派上别把 SD 卡和内存耗光"的取值，逐条注释见
  `_set_sqlite_pragma`；`busy_timeout` 与 sqlite3 的 `timeout` 连参双保险。
- 索引这类**可以幂等执行**的 schema 变更走 `apply_migrations()`（`PRAGMA
  user_version` 记账），不引入 Alembic：部署方式是"拷文件夹再重启"，启动时
  自己把老库补齐最省事。加列仍由 `add_missing_columns()` 负责。
"""
from __future__ import annotations

import logging

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

logger = logging.getLogger("insect.db")


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def init_engine(url: str, echo: bool = False) -> Engine:
    """初始化全局引擎与会话工厂。可重复调用（会重建）。"""
    global _engine, _SessionLocal

    connect_args: dict = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        # 等锁最多 15s（写入冲突时排队而不是立刻抛 "database is locked"）。
        connect_args["timeout"] = 15

    _engine = create_engine(url, echo=echo, future=True, connect_args=connect_args)

    if url.startswith("sqlite"):

        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA synchronous=NORMAL")
                # 等锁 8s：sqlite3 的 timeout 连参给的是 15s，这里按更保守的
                # 8s 落定（PRAGMA 后执行会覆盖连参），两者都是"排队而非报错"。
                cursor.execute("PRAGMA busy_timeout=8000")
                # WAL 自动 checkpoint 的页数阈值：512 页 × 4KB ≈ 2MB。
                # 默认 1000 页（≈4MB）会让 -wal 常驻 4MB 级别（见本次事故里
                # 4MB 的 app.db-wal 与 168KB 的主库）；树莓派 SD 卡上小一点更好。
                cursor.execute("PRAGMA wal_autocheckpoint=512")
                # 页缓存 8MB（负值 = KB）；再大在 Pi 上会挤占推理内存。
                cursor.execute("PRAGMA cache_size=-8000")
                # 临时表/排序放内存：统计接口的 GROUP BY、列表页的 ORDER BY
                # 都不再落到 SD 卡上（默认是 file，Pi 上明显更慢）。
                cursor.execute("PRAGMA temp_store=MEMORY")
            finally:
                cursor.close()

    _SessionLocal = sessionmaker(
        bind=_engine, autoflush=False, expire_on_commit=False, class_=Session
    )
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("数据库引擎尚未初始化，请先调用 init_engine()")
    return _engine


def session_factory() -> sessionmaker[Session]:
    """返回 sessionmaker（**是工厂，不是 Session**）。

    易踩坑：`session_factory()` 得到的是 maker，必须再调用一次才是 Session
    （`session_factory()()` 或 `maker()`）。
    """
    if _SessionLocal is None:
        raise RuntimeError("会话工厂尚未初始化，请先调用 init_engine()")
    return _SessionLocal


def create_all() -> None:
    """建表（幂等）。"""
    # 必须先 import 模型，否则 Base.metadata 里没有表定义
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=get_engine())


def add_missing_columns() -> list[str]:
    """给**已存在**的表补上模型里新加的列，返回补上的 `表.列` 清单。

    `create_all()` 只建**缺失的表**，绝不给已存在的表补列。于是"模型加了字段、
    库没迁移"会以最难看的形式炸出来：SQLAlchemy 查询整行时报
    `no such column`，设备列表整个 500 —— 而且是在**已经拷到树莓派上、
    重启之后**才炸。这台项目的部署方式是"把文件夹拷过去再重启"，没人会记得
    先跑一次迁移脚本，所以这一步必须在启动时自己做完。

    只处理**可空、且没有默认值**的列：这类 `ALTER TABLE ADD COLUMN` 是 SQLite
    原生支持的，不碰任何既有数据、不需要整表重建。带 NOT NULL 或默认值的列
    一律跳过并告警 —— 那属于需要重建表的迁移，请写进本文件下方的
    `_SCHEMA_MIGRATIONS`（按 `apply_migrations` 的版本号顺序执行），
    动手前先备份一份 `backend/data/app.db`。
    """
    from . import models  # noqa: F401

    engine = get_engine()
    inspector = inspect(engine)
    added: list[str] = []

    for table in Base.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue  # create_all 刚把它建好，列是齐的
        present = {column["name"] for column in inspector.get_columns(table.name)}
        pending: list[str] = []
        for column in table.columns:
            if column.name in present:
                continue
            if not column.nullable or column.default is not None or column.server_default is not None:
                logger.warning(
                    "表 %s 缺列 %s，但它非空或带默认值，启动时不敢自动补 —— 请写进 _SCHEMA_MIGRATIONS 并先备份",
                    table.name,
                    column.name,
                )
                continue
            pending.append(f"ADD COLUMN {column.name} {column.type}")
        if not pending:
            continue
        with engine.begin() as connection:
            for ddl in pending:
                connection.execute(text(f"ALTER TABLE {table.name} {ddl}"))
        for ddl in pending:
            name = ddl.split()[2]
            added.append(f"{table.name}.{name}")
            logger.info("已为既有表补列：%s.%s", table.name, name)

    return added


#: 当前代码期望的 schema 版本，存在 SQLite 的 `PRAGMA user_version` 里。
#: 0 = 老库（只有 create_all/add_missing_columns 管过），由下面的迁移补到 1。
SCHEMA_VERSION = 7

#: 每一版需要执行的 DDL，**必须全部幂等**（IF NOT EXISTS / IF EXISTS）：
#: 迁移失败时只记日志不记账，下次启动会原样重跑；所以重跑必须无害。
#: 新增/删除的索引要与 `models.py` 的 `__table_args__` 保持一致（两处对不上，
#: 新库与老库就会有两套索引）。
_SCHEMA_MIGRATIONS: dict[int, tuple[str, ...]] = {
    1: (
        # 1) 清掉同一列上的重复索引：
        #    - Device.owner_id 曾同时 index=True（ix_devices_owner_id）与显式
        #      Index("ix_devices_owner")，两条索引完全等价，只留显式那条；
        #    - Detection.task_id 的 ix_detections_task_id 被
        #      ix_detections_task_frame(task_id, frame_index) 前缀完整覆盖。
        "DROP INDEX IF EXISTS ix_devices_owner_id",
        "DROP INDEX IF EXISTS ix_detections_task_id",
        # 2) 新复合索引：让"按用户 + 时间排序"的列表、看板统计与设备心跳
        #    查询走一条索引，而不是 MULTI-INDEX OR + 临时 B 树排序。
        "CREATE INDEX IF NOT EXISTS ix_tasks_user_started "
        "ON tasks (user_id, started_at)",
        "CREATE INDEX IF NOT EXISTS ix_tasks_user_mode_started "
        "ON tasks (user_id, mode, started_at)",
        "CREATE INDEX IF NOT EXISTS ix_tasks_status_started "
        "ON tasks (status, started_at)",
        "CREATE INDEX IF NOT EXISTS ix_alerts_owner_ts ON alerts (owner_id, ts)",
        "CREATE INDEX IF NOT EXISTS ix_devices_status_last_seen "
        "ON devices (status, last_seen_at)",
    ),

}

_SCHEMA_MIGRATIONS[5] = (
    "DROP TABLE IF EXISTS evidence",
    "DROP TABLE IF EXISTS evidence_anchor",
)

_SCHEMA_MIGRATIONS[6] = (
    # 操作审计日志功能已整体移除：老库里的表一并清掉
    "DROP TABLE IF EXISTS audit_log",
)

_SCHEMA_MIGRATIONS[7] = (
    # 任务识别反馈（误检/漏检）。新库由 create_all 建表，老库在这里补齐。
    "CREATE TABLE IF NOT EXISTS task_feedback ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "task_id INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE, "
    "user_id INTEGER REFERENCES users (id) ON DELETE SET NULL, "
    "kind VARCHAR(16) NOT NULL, "
    "class_name VARCHAR(128), "
    "note TEXT, "
    "created_at DATETIME NOT NULL)",
    "CREATE INDEX IF NOT EXISTS ix_task_feedback_task "
    "ON task_feedback (task_id, created_at)",
)


def apply_migrations(engine: Engine | None = None) -> int:
    """把数据库 schema 升到 `SCHEMA_VERSION`，返回实际到达的版本。

    只做**幂等 DDL**（建/删索引、删除废弃表）。`create_all()` 只补缺失的**表**，老库里
    缺的索引它不管；`add_missing_columns()` 只管加列。所以启动顺序是
    `create_all()` → `add_missing_columns()` → `apply_migrations()`。

    失败时只吃异常并 `logger.exception`，不往上抛：索引没建成本身不影响
    正确性（只是慢），而"启动直接失败"会让整台设备黑掉 —— 对现场部署来说
    后者代价大得多。失败的那一版不写 user_version，下次启动会重跑（幂等）。
    """
    engine = engine or get_engine()
    if engine.dialect.name != "sqlite":
        return SCHEMA_VERSION

    with engine.connect() as connection:
        current = int(connection.exec_driver_sql("PRAGMA user_version").scalar() or 0)
    if current >= SCHEMA_VERSION:
        return current

    for version in range(current + 1, SCHEMA_VERSION + 1):
        statements = _SCHEMA_MIGRATIONS.get(version, ())
        try:
            with engine.begin() as connection:
                for item in statements:
                    if callable(item):
                        item(connection)
                    else:
                        connection.exec_driver_sql(item)
                connection.exec_driver_sql(f"PRAGMA user_version = {int(version)}")
        except Exception:  # noqa: BLE001 - 迁移失败只告警，不阻塞启动
            logger.exception(
                "数据库迁移 v%d 失败（共 %d 条 DDL），已跳过；下次启动会重试",
                version,
                len(statements),
            )
            return version - 1
        logger.info("数据库迁移完成：v%d → v%d（%d 条 DDL）", version - 1, version, len(statements))
    return SCHEMA_VERSION


def drop_all() -> None:
    from . import models  # noqa: F401

    Base.metadata.drop_all(bind=get_engine())
