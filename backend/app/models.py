# -*- coding: utf-8 -*-
"""ORM 模型（SQLAlchemy 2.0 声明式风格）。

时间约定：**全库统一存「无时区的 UTC」**，前端负责转本地时间。
SQLite 不原生支持时区，混用 aware/naive 会导致比较与排序出错，故统一 naive UTC。

字段设计依据：实施计划 §4。
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    """当前 UTC 时间（naive）。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def mtime_utc(path: Path) -> datetime:
    """文件的最后修改时间，**换算成 naive UTC**。文件不存在时抛 `OSError`。

    存在的理由：`datetime.fromtimestamp(ts)` 不给 tz 时得到的是**本机时区**的
    时间，而本项目所有 naive datetime 都是 UTC（见 `utcnow`）。两者混着比，
    差值就是这台机器的 UTC 偏移 —— 在 UTC+8 上过期文件会**晚 8 小时**才被清掉，
    在 UTC 以西的机器上则相反，**提前**删掉还没到期的文件。
    盒子上的 `TZ` 完全取决于部署，所以这里必须显式指定 UTC。
    """
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------- 常量
class TaskMode:
    IMAGE = "image"
    VIDEO = "video"
    CAMERA = "camera"
    FOLDER = "folder"
    # 边缘盒子（树莓派）本机直连摄像头的定时抓拍。
    LOCAL = "local"
    # 已绑定的树莓派**上报**过来的定时抓拍。
    # 与 LOCAL 的区别在"谁抓的"：LOCAL 是本机后端自己抓的，DEVICE 是别的盒子推来的。
    # （这一路曾经叫 INGEST，随设备接入层一并移除过，现在按账号绑定设备的需求接回来。）
    DEVICE = "device"
    ALL = (IMAGE, VIDEO, CAMERA, FOLDER, LOCAL, DEVICE)


class TaskStatus:
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    ALL = (PENDING, RUNNING, DONE, FAILED)


class AlertLevel:
    INFO = "info"
    WARN = "warn"
    CRITICAL = "critical"
    ALL = (INFO, WARN, CRITICAL)


class DeviceStatus:
    """设备的**生命周期**状态。

    刻意与"在线/离线"分开：这里只回答"这台设备跟某个账号绑没绑上"，
    在线与否是 `last_seen_at` 派生出来的瞬时判断，不落库。
    把两者混成一列，崩溃后就可能永远停在 online 上。
    """

    PENDING = "pending"    # 已在中心发起配对，等用户在网页上输入配对码
    ACTIVE = "active"      # 已绑定到某个账号
    UNBOUND = "unbound"    # 曾经绑定过，已被解绑（历史任务保留）
    ALL = (PENDING, ACTIVE, UNBOUND)


# ---------------------------------------------------------------- 用户
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # 登出时 +1：旧令牌携带的 tv 与库中不一致即失效（不需要黑名单表）
    token_version: Mapped[int | None] = mapped_column(nullable=True, default=0)
    # bcrypt 哈希（SHA-256 预哈希后再 bcrypt）；edge 自动账号建号时是随机口令
    password_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    avatar_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    must_reset_password: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return f"<User {self.id} {self.username!r}>"


# ---------------------------------------------------------------- 绑定设备
class Device(Base):
    """一台绑到某个账号下的树莓派。

    **数据流方向是"盒子拨出去"**：盒子自己来中心配对、上报、推流，
    中心从不反向连盒子。于是"先用局域网、以后换公网/4G"就只是把
    盒子上的 `agent.center_url` 改一个值 —— 不需要 NAT 穿透或内网映射。

    设备是**账号私有**的：所有面向网页的接口都按 `owner_id` 过滤，
    别人的设备一律 404（不确认它存在）。规则写在 `services/ownership.py`。
    """

    __tablename__ = "devices"
    __table_args__ = (
        Index("ix_devices_owner", "owner_id"),
        # 设备列表按"在线优先 + 最近心跳"排序、巡检查"很久没心跳的在线设备"：
        # 复合索引让这条 ORDER BY 走索引，不需要把整表读出来再排。
        Index("ix_devices_status_last_seen", "status", "last_seen_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # 稳定硬件标识（树莓派取 /proc/cpuinfo 的 Serial）。重新配对时靠它认出
    # "还是同一台盒子"，从而复用同一行而不是每次重绑都新建一条。
    hardware_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(96), default="")
    model: Mapped[str | None] = mapped_column(String(96), nullable=True)   # Raspberry Pi 5 Model B
    owner_id: Mapped[int | None] = mapped_column(
        # 索引只由上面的 Index("ix_devices_owner") 提供。**别写 index=True**：
        # 那会再生成一条等价的 ix_devices_owner_id（同一列两条索引，写放大）。
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), default=DeviceStatus.PENDING)

    # 设备令牌**只存 sha256 十六进制**；明文只在配对成功那一刻回给盒子一次。
    # 用无盐 sha256 而非 bcrypt 的理由见 security.py 的模块头：
    # 令牌是高熵随机串，没有字典空间，bcrypt 只会让每次心跳白花 ~100ms。
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    # 待配对时的 6 位数字码与过期时刻。绑定成功即清空（一次性，防重放）。
    pairing_code: Mapped[str | None] = mapped_column(String(8), nullable=True, index=True)
    pairing_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 配对期间只有发起的那台盒子知道的握手凭证（`pair/start` 发、`pair/poll` 交）。
    # **只存 sha256**，与设备令牌同一套算法与理由（见 security.py 的模块头）。
    # 为什么配对码之外还要它：配对码是给人抄的，所以必须短到能抄（10^6），
    # 而 6 位空间在"谁知道 hardware_id"这个前提下挡不住轮询 —— 树莓派的 serial
    # 就明写在 /proc/cpuinfo 里。这个串不给人看，只回答一个二值问题：
    # "你是不是那个发起本次配对的盒子"。
    pairing_secret_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 配对成功到盒子把令牌取走之间的**短暂**存放。盒子轮询到 paired 后立即清空。
    # 之所以落库而不是放内存：盒子配到一半重启是明确要在支持范围内的场景。
    pending_token_plain: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 待交付的令牌**只认**绑定那一刻的那枚凭证（`bind_device` 时从
    # `pairing_secret_hash` 抄一份）。为什么不能只留上面那一列：`pairing_secret_hash`
    # 会被后续的 `pair/start` 换掉，而 `pair/start` 是匿名的 —— 只认"当前那一枚"的话，
    # 知道 serial 的人只要在绑定之后再发一次 `pair/start`，就凭空拿到了
    # "唯一能把待发令牌取走"的凭证（真盒子还没来得及 poll 的话，它就这么被顶了）。
    # 快照下来之后，"令牌只交给把这次配对做到最后的那台盒子"就是**结构上的事实**，
    # 而不是一句注释。与 `pending_token_plain` 同生同灭：只在交付那一刻一起清空。
    pending_token_secret_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    agent_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    backend: Mapped[str | None] = mapped_column(String(16), nullable=True)   # onnx | torch
    # 心跳。推流时每帧都刷新，但**落库被节流**（见 routers/devices.py 的 _touch_device）——
    # 否则 2fps 推流就是每秒两次写 SD 卡。
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_frame_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_task_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    bound_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # ---- 盒子自报的诊断信息（由 `/ws/agent` 的 status 报文写入）----
    #
    # 这一组回答的是**中心自己算不出来**的问题。中心能算的只有 `online`
    # （最后一次听到它是什么时候），而现场真正卡人的往往是另一句：
    # 「盒子在线，但为什么没画面 / 为什么识别结果一直不来」。
    # 答案只有盒子自己知道：推流开关是不是被关了、摄像头是不是从开机就打不开、
    # 待上报队列是不是积压了。所以让盒子把它自己 `/api/system/agent` 上
    # 那一屏状态原样捎上来，中心只负责存和显示。
    #
    # 全部**可空**：盒子没上报过就是 NULL，前端显示「未上报」，绝不编造 0 / false。
    # （0 帧和"不知道推了几帧"是两件事，混起来就没法排障了。）
    #: 盒子认为自己的推流连接是活的
    agent_streaming: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    #: 盒子上的 `agent.stream_enabled`：关掉的话在线也必然没画面
    agent_stream_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    #: 本次进程累计推上去的帧数（盒子重启即归零，看的是"有没有在动"）
    agent_frames_sent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: 累计上报成功的识别结果条数
    agent_uploads: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: 还压在重试队列里没发走的结果条数（>0 说明断过网）
    agent_pending_uploads: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: 最近一次错误的中文描述。**不会被自动清空** —— 它是"最近一次"，
    #: 显示时带着发生时刻，看时间就知道是不是陈年旧账。
    agent_last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    agent_last_error_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: 最后一次收到 status 报文的时刻。与 `last_seen_at` 的区别：后者是
    #: "最后一次听到它"（推流帧也算），这里只认 status 报文 —— 用来判断
    #: 面板上那些数字是刚才的，还是盒子升级之前的旧值。
    agent_status_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: 盒子**当前实际在用的画面来源**。取值与 `LocalCameraService` 的图像源名一致：
    #: `picamera2`（CSI 排线摄像头）/ `opencv`（USB 摄像头）/ `simulated`（模拟图，
    #: 即 `simulated_dir/` 里的样例照片）。**这一列是防误导的关键**：auto 后端在真实
    #: 摄像头检测不到时会静默回退到 simulated，网页上看起来"在线、有画面"，
    #: 实则播的是训练图 —— 没有这一列，谁也看不出画面是假的。
    #: NULL 表示盒子还没上报过；显示时务必区分它和"真的在用 simulated"。
    agent_camera_backend: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # ---- 设备身份（M1：设备签名上报）----
    #: Ed25519 公钥的 base64（32 字节）。盒子**第一次配对时**自报，之后每次上报
    #: 都带签名。可空：老盒子没有这一列，验签逻辑按"未登记"处理（见
    #: services/device_signature.py 里的升级窗口说明）。
    public_key: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # ---- 盒子本机的硬件状况（随 status 报文一起报）----
    #
    # 现场最常问的两句是"盒子是不是过热了""SD 卡是不是满了"，而这两件事
    # 中心一点都算不出来：中心只跟盒子通话，看不到它的 /proc 与磁盘。
    # 所以让盒子在 status 里顺带报三个数，中心只存不猜。
    #
    # 与上面那组一样**全部可空**：旧盒子不发这些字段，就显示「未上报」，
    # 绝不用 0 顶上 —— 0℃ 和"不知道多少度"在排障时是两个相反的结论。
    #: CPU 温度（℃）。树莓派上来自 `vcgencmd measure_temp`，取不到就是 NULL
    agent_cpu_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: 盒子项目根所在卷的使用率（%），SD 卡写满会让抓拍与上报一起失败
    agent_disk_used_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: 同上的剩余/总容量（MB），换算成人话给网页显示
    agent_disk_free_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent_disk_total_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: 内存使用率（%）。树莓派内存小，OOM 前最常见的征兆就是它一直贴着 90
    agent_mem_used_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: 固件限频/欠压标记（逗号分隔的英文旗标）。非空说明供电或散热有问题
    agent_throttled: Mapped[str | None] = mapped_column(String(160), nullable=True)

    def __repr__(self) -> str:
        return f"<Device {self.id} {self.name!r} {self.status} owner={self.owner_id}>"


class DeviceIngest(Base):
    """设备上报的幂等台账：记住"这个 seq 已经收过了"。

    **为什么单独一张表，而不是给 tasks 加一个唯一列**：SQLite 的
    `ALTER TABLE ADD COLUMN` 带不了 UNIQUE，唯一约束会逼出一次整表重建；
    而新建一张表 `create_all` 顺手就建好了，风险为零。
    代理在网络抖动后重发同一个 seq 时，靠这张表认出重复、返回既有任务。
    """

    __tablename__ = "device_ingest"
    __table_args__ = (
        UniqueConstraint("device_id", "seq", name="uq_device_ingest_seq"),
        Index("ix_device_ingest_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    #: 这条 seq 落成的那条任务。**任务被删时这条台账要跟着走（CASCADE）**。
    #:
    #: 这里曾经写的是 `SET NULL`，看着更"安全"，实际会造出一个卡死的状态：
    #: 用户在历史页删掉一条任务 → 外键把 task_id 置空 → 而"task_id 为空"
    #: 正是 `_claim_seq` 用来表示"另一个请求正拿着这个 seq 在干活"的信号，
    #: 于是盒子重发这条 seq 会被告知"正在处理中，请稍后再试"，要等满
    #: 一个租约才恢复，而且提示信息还是错的。
    #:
    #: 语义上 CASCADE 也更对：台账回答的是"这个 seq 收过没有"。
    #: 任务既然被删了，这个 seq 就不该再算作"已收过"，盒子重发就该能补回来。
    #: （本项目开启了 `PRAGMA foreign_keys=ON`，见 db.py:43。）
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- 模型注册表
class ModelInfo(Base):
    """已训练/可用的权重注册表。指标来自同目录 results.csv 的解析结果。"""

    __tablename__ = "model_info"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)     # 显示名
    path: Mapped[str] = mapped_column(String(512))                  # 相对项目根
    arch: Mapped[str | None] = mapped_column(String(32), nullable=True)  # yolov8n/yolo11s...
    map50: Mapped[float | None] = mapped_column(Float, nullable=True)
    map50_95: Mapped[float | None] = mapped_column(Float, nullable=True)
    epochs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trained_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="weights")  # weights | runs
    profile: Mapped[str] = mapped_column(String(16), default="pc")       # pc | edge
    scenario: Mapped[str | None] = mapped_column(String(32), nullable=True)  # insect | corn_disease
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    exists: Mapped[bool] = mapped_column(Boolean, default=True)          # 文件是否还在
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    def __repr__(self) -> str:
        return f"<ModelInfo {self.id} {self.name!r} map50-95={self.map50_95}>"


# ---------------------------------------------------------------- 检测任务
class Task(Base):
    """一次检测任务（人工上传、树莓派本机抓拍，或已绑定设备上报）。"""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_started_at", "started_at"),
        Index("ix_tasks_mode_status", "mode", "status"),
        # 列表页（tasks?user=...&order=started_at）与看板统计的骨架查询是
        # `WHERE user_id=? [AND mode=?] [AND status=?] ORDER BY started_at DESC`。
        # 单列 user_id 索引只能定位行，排序仍要临时 B 树；带 started_at 的复合
        # 索引才能同时完成过滤与排序（含 `user_id IS NULL` 的无主公共数据）。
        Index("ix_tasks_user_started", "user_id", "started_at"),
        Index("ix_tasks_user_mode_started", "user_id", "mode", "started_at"),
        # stats 的 `status='done' AND started_at>=?` 与启动时的陈旧任务清理走它。
        Index("ix_tasks_status_started", "status", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    #: 谁的数据。**NULL 不是"丢了归属"，而是"无主 = 公共"** —— 本机摄像头定时抓拍
    #: 写的就是 NULL（`services/local_camera.py`），更早的历史数据也是 NULL。
    #: 可见性规则只在 `services/ownership.py` 定义一次。注意它同时是**删除**的判据：
    #: 看得见 = 能删。
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 来源设备：人工上传与本机抓拍为 NULL，设备上报的任务指向 devices.id。
    # SET NULL 而非 CASCADE —— 解绑或删设备都不该连带删掉历史检测结果。
    device_id: Mapped[int | None] = mapped_column(
        ForeignKey("devices.id", ondelete="SET NULL"), nullable=True, index=True
    )
    model_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_info.id", ondelete="SET NULL"), nullable=True
    )

    mode: Mapped[str] = mapped_column(String(16))                  # TaskMode
    status: Mapped[str] = mapped_column(String(16), default=TaskStatus.PENDING)
    source_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    conf: Mapped[float] = mapped_column(Float, default=0.25)
    iou: Mapped[float] = mapped_column(Float, default=0.5)

    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    frame_count: Mapped[int] = mapped_column(Integer, default=0)
    # 视频任务的总帧数，用于计算进度；未知时为 NULL
    total_frames: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 框总数 与 跟踪去重后的虫数 —— 两者并列，避免"逐帧求和"式的错误计数
    total_objects: Mapped[int] = mapped_column(Integer, default=0)
    unique_objects: Mapped[int] = mapped_column(Integer, default=0)
    # 每类的框数 {"中文类名": 数量}。单独存一份，是为了让统计接口在
    # detections 明细被抽样/裁剪时依然准确，也免去大表聚合。
    counts_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    result_image_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    result_video_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    detections: Mapped[list["Detection"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Task {self.id} {self.mode} {self.status} frames={self.frame_count}>"


# ---------------------------------------------------------------- 检测明细
class Detection(Base):
    """框级明细。frame_index + track_id 是去重计数与历史回放的基础。"""

    __tablename__ = "detections"
    __table_args__ = (
        Index("ix_detections_task_frame", "task_id", "frame_index"),
        Index("ix_detections_class", "class_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        # 不要 index=True：ix_detections_task_frame(task_id, frame_index) 的
        # 前缀已经覆盖"按任务查明细"，再来一条单列索引只是拖慢写入。
        ForeignKey("tasks.id", ondelete="CASCADE")
    )
    frame_index: Mapped[int] = mapped_column(Integer, default=0)
    class_id: Mapped[int] = mapped_column(Integer, default=0)
    class_name: Mapped[str] = mapped_column(String(128))
    score: Mapped[float] = mapped_column(Float, default=0.0)
    x1: Mapped[int] = mapped_column(Integer, default=0)
    y1: Mapped[int] = mapped_column(Integer, default=0)
    x2: Mapped[int] = mapped_column(Integer, default=0)
    y2: Mapped[int] = mapped_column(Integer, default=0)
    track_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    task: Mapped["Task"] = relationship(back_populates="detections")

    def __repr__(self) -> str:
        return f"<Detection {self.id} task={self.task_id} {self.class_name} @{self.frame_index}>"


# ---------------------------------------------------------------- 告警
class Alert(Base):
    """一条告警。

    `owner_id` 是**从触发它的任务抄过来的**（`evaluate_task` 写 `task.user_id`），
    不是另找的一条归属链：告警属于"谁的数据触发的它"。冗余这一列有两个理由，
    都不是性能：

    1. 列表与 `ack-all` 需要一个能直接写进 `WHERE` 的谓词。走 `task_id` join 到
       `tasks` 也能算，但 `task_id` 是 `SET NULL` 的 —— 用户在历史页删掉那条任务后，
       告警就失去了归属，会**从主人的告警中心里消失**，这显然不对。
    2. 30 分钟去重（`services/alerts.py`）必须按归属分：按 `(rule, owner_id)`
       去重会让两个账号**互相压掉对方的告警**。
    """

    __tablename__ = "alerts"
    __table_args__ = (
        Index("ix_alerts_ts", "ts"),
        Index("ix_alerts_owner", "owner_id"),
        # 告警中心：`WHERE owner_id=? ORDER BY ts DESC` —— 复合索引同时过滤+排序，
        # 不再需要 MULTI-INDEX OR + 临时 B 树。
        Index("ix_alerts_owner_ts", "owner_id", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # 索引在 __table_args__ 里显式命名（不写 index=True，否则同一列会被建两条索引）
    owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    level: Mapped[str] = mapped_column(String(16), default=AlertLevel.INFO)
    rule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message: Mapped[str] = mapped_column(Text)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    acked: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------------------------------------------------------------- 虫害知识库
class Species(Base):
    """15 类害虫的农业知识卡：危害、寄主、防治建议。"""

    __tablename__ = "species"

    class_id: Mapped[int] = mapped_column(primary_key=True)
    en_name: Mapped[str] = mapped_column(String(128), unique=True)
    zh_name: Mapped[str] = mapped_column(String(64), index=True)
    host_crops: Mapped[str | None] = mapped_column(Text, nullable=True)
    damage: Mapped[str | None] = mapped_column(Text, nullable=True)
    control: Mapped[str | None] = mapped_column(Text, nullable=True)
    threshold_desc: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_path: Mapped[str | None] = mapped_column(String(512), nullable=True)

    def __repr__(self) -> str:
        return f"<Species {self.class_id} {self.zh_name}>"


class AuditLog(Base):
    """操作审计日志（哈希链）：谁、什么时候、对什么做了什么。

    单条记录防不住数据库管理员删改，所以每条都带 `prev_hash` -> `entry_hash`
    的链式哈希。删一条会让后面所有 entry_hash 对不上，整段删掉会让链头
    对不上 —— 想瞒过去就得同时改掉整个库里的后续记录。

    `actor_id` 用 SET NULL：账号注销不该抹掉"这个人做过这件事"的记录，
    `actor_name` 留一份当时的用户名快照。
    """

    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_ts", "ts"),
        Index("ix_audit_entry_hash", "entry_hash", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    actor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    target: Mapped[str | None] = mapped_column(String(200), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_schema: Mapped[int] = mapped_column(Integer, nullable=False, default=1)



class EnvironmentRecord(Base):
    """环境采样（温/湿/气压）。

    与检测结果同表族分离：环境是连续曲线，检测是离散事件，混表会让
    「按时间窗查曲线」和「按任务查结果」互相拖累。
    (device_id, recorded_at) 唯一：LoRa 与 HTTP 双通道送同一条时只更新不新增。
    """

    __tablename__ = "environment_records"
    __table_args__ = (
        UniqueConstraint("device_id", "recorded_at", name="uq_env_device_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int | None] = mapped_column(
        ForeignKey("devices.id", ondelete="SET NULL"), index=True, nullable=True
    )
    recorded_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    temperature: Mapped[float] = mapped_column(Float)
    humidity: Mapped[float] = mapped_column(Float)
    pressure: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="http")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LoRaDetection(Base):
    """LoRa 兜底通道收到的检测结果（按设备+序号幂等）。"""

    __tablename__ = "lora_detections"
    __table_args__ = (
        UniqueConstraint("device_id", "seq", name="uq_lora_detection_device_seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer, index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    rssi: Mapped[float | None] = mapped_column(Float, nullable=True)
    snr: Mapped[float | None] = mapped_column(Float, nullable=True)
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
