# -*- coding: utf-8 -*-
"""树莓派边缘代理：把田里这台盒子的画面与识别结果**主动外拨**给中心。

## 为什么必须是外拨

这条链路上的每一次连接都由 Pi 发起 —— 配对、轮询、推流、上报任务，
**中心从不连进来**。这不是洁癖，是为了买一个具体的东西：现在跑在局域网，
以后把 `agent.center_url` 换成公网地址就完事，不需要 NAT 穿透、frp、内网映射，
也不用改一行前端（浏览器始终只跟中心说话）。中心主动连 Pi 的写法局域网能用，
换公网就得重写。

## 为什么跑在 Pi 的后端进程里，而不是独立进程

CSI/USB 摄像头**同一时刻只能被一个进程打开**。独立进程要么跟 Pi 自己的后端
抢设备，要么逼你永远别跑本机后端 —— 而 `deploy/insect-backend.service` 已经在跑了。
所以取帧收口到 `LocalCameraService.grab_frame()`：本机定时抓拍与推流共用同一个
`CameraSource`，只是节奏差得很远（2fps 取帧 vs 每 30 分钟一次推理）。

启用本代理时 `main.py` 的 lifespan **不会**再启动本机定时抓拍
（见那里的 `local_scheduler_active`），否则两个调度器各抓各的：同一帧推理两次、
每个间隔产出两条任务、4 核板上 CPU 直接翻倍。

## 磁盘 outbox

上报失败不止在内存里重试：每条待上报载荷都会**原子落盘**到
`<data_dir>/edge_outbox/*.json`，启动时恢复，发送成功才删。
原因很简单 —— 盒子断电/服务重启是常态，而"这一帧"是现场唯一的采样点，
进程内队列会让它静默消失。配额（条数 + 字节数）防的是坏网络把 SD 卡写满：
内存队列（`deque(maxlen=_PENDING_MAX)`）只是第一层缓存，真正的耐久在磁盘。

## 文件结构

- `edge_agent_transport.py`：错误类型、HTTP/WebSocket 传输封装、退避公式
- `edge_agent_state.py`：硬件标识与 `agent.json` 状态落盘
- 本文件：`EdgeAgentService` 状态机（配对 → 抓拍上报 → 推流 → 状态心跳）

## 依赖

WebSocket 客户端来自 `websockets`，它原本只是 `uvicorn[standard]` 的**传递**依赖，
`requirements-edge.txt` 里显式钉了 `websockets>=14`（面向的是新 asyncio 实现的
API：`connect` 收 `additional_headers`、关闭码在 `exc.rcvd.code`）。
这里惰性 import，缺了会给一条说清怎么装的中文错误 —— 代理是可选功能，
不该因为它把整个后端拖得起不来。
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import random
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import Settings, harden_permissions
from ..models import utcnow
from . import imaging
from .device_signature import public_key_from_private, signing_message
# 走模块而不是 `from .local_camera import SECONDS_PER_MINUTE`：这两种写法对
# monkeypatch 的行为不一样 —— 绑定值会在 import 时就固化成一个副本，
# 以后有人按 tests/test_local_camera.py 的惯例去 patch `local_camera` 里那一个，
# 会发现"改了没用"。引用模块属性则两种 patch 都生效。
from . import local_camera as local_camera_module
from .hostinfo import collect_host_metrics, describe_host
from .edge_agent_state import AgentState, hardware_id_from_system
from .edge_agent_transport import (
    AgentError,
    AgentTransport,
    HttpTransport,
    PermanentUploadError,
    TokenRejected,
    _next_ws_url,
    as_auth_rejection,
    backoff_delay,
)

logger = logging.getLogger(__name__)

#: 与 ws/agent.py 的 `_CLOSE_AUTH_REQUIRED` 对齐。**只在协议这一侧写死一次**，
#: 两处都改才算改 —— 这个数字是两边唯一的约定。

#: 中心回 ready 的等待上限。与 ws/agent.py 等 auth 的 15 秒同量级。
_AUTH_TIMEOUT_S = 15.0

#: 不推流时靠这个节奏发 hello 维持在线（中心的长连接会因此刷新 last_seen_at）
_IDLE_HEARTBEAT_S = 20.0

#: 自报诊断信息（`status` 报文）的间隔。10 秒与中心 `agent.heartbeat_s` 的默认值
#: 同量级：中心对这类报文的落库是节流的，发得更密也只是被丢掉。
_STATUS_INTERVAL_S = 10.0

#: 内存待上报队列的深度。落盘 outbox 另有一份配额（见下面的
#: `_OUTBOX_MAX_ITEMS` / `_OUTBOX_MAX_BYTES`）：内存只挡"网络断了但进程还活着"
#: 的短时积压，磁盘那层才是跨重启的耐久队列。
_PENDING_MAX = 64
# M1 设备签名私钥文件名（放在 data_dir 下，随盒子迁移）
_SIGNING_KEY_FILENAME = "device_ed25519.key"

#: 落盘 outbox 的目录名（位于 `settings.data_dir` 下）与配额。
#: 一张 JPEG 约 100–300KB，64 条最多十几 MB；再加字节上限
#: 是防"坏网络 + 300KB 大图"把 SD 卡写满。
_OUTBOX_DIRNAME = "edge_outbox"
_OUTBOX_MAX_ITEMS = _PENDING_MAX
_OUTBOX_MAX_BYTES = 32 * 1024 * 1024

#: 上报失败后的独立退避：1s → 2s → 4s … 上限 60s，发送成功一次就重置。
#: 与 `_capture_loop` 的抓拍间隔无关 —— 失败后不必等下一个 30 分钟。
_RETRY_BASE_S = 1.0
_RETRY_MAX_S = 60.0

#: 上报用的 JPEG 质量。比推流的 70 高：每 30 分钟才一张，
#: 而这张图是中心留档的"原图"，清晰度比带宽值钱。
_UPLOAD_QUALITY = 85

#: 推流取帧失败日志的节流间隔。摄像头没插好时每一拍都失败，
#: 2 fps 就是每秒两条 —— 与上面同一个理由，只是这一条更常见。
_STREAM_ERROR_LOG_INTERVAL_S = 30.0

#: 退避基数（秒）。首个失败等 5 秒左右，之后翻倍到 reconnect_max_s。
_BACKOFF_BASE_S = 5.0

#: 首次抓拍的等待。刚绑上就想看到一张结果图 —— 等满一个间隔（默认 30 分钟）
#: 会让"到底绑上没有"当场无法验证。所以先拍一张，之后才按间隔来。
_FIRST_CAPTURE_DELAY_S = 3.0

#: 两次轮询之间的**下限**。中心会在 pair/start 里告诉我们它希望的间隔（2 秒），
#: 但那个值是**对端给的**：真收到 0 就变成全速轮询，把盒子的一个核烧掉。
#: 这是"从不信任对端给的节奏"的那道闸。测试里 monkeypatch 它来提速。
_MIN_POLL_INTERVAL_S = 0.2

_PAIRING_NOTICE_FILE = "agent_pairing.txt"


# ====================================================================== 错误






# ================================================================== 硬件标识




# ================================================================== 状态落盘


# ==================================================================== 传输层












# ====================================================================== 退避


# ==================================================================== 代理本体
class EdgeAgentService:
    """把本机的摄像头画面与识别结果外拨给中心。

    线程模型：`start()` 起一个 daemon 线程，线程里跑一个**私有事件循环**
    （`asyncio.new_event_loop()`），与本项目"阻塞活扔线程"的既有约定一致。
    取帧与推理是阻塞调用，一律 `asyncio.to_thread` 丢出去，
    不占事件循环 —— 事件循环要留给"等 WS 可写"这种事。

    **不碰本地数据库**（所以构造它不需要 `session_factory`）：代理产出的
    结果属于中心，落在中心的 `tasks` 表里。盒子自己的库里不该出现这些记录 ——
    否则同一张图会在两边的历史页各看到一次，而"这台的"和"中心的"再也分不清。
    盒子上要看结果，就打开中心那个网页。

    环内结构：`_run` 是唯一的监督者。
    没有令牌就先跑 `_pair_loop`（直到拿到令牌），有令牌就跑
    `_capture_loop` + `_stream_loop` 两条循环；任一条抛 `TokenRejected`
    就清掉令牌、回到配对。网络类错误在**各循环内部**自己退避重试，
    不往上报 —— 上报就等于把两条无关的循环一起重启。
    """

    def __init__(
        self,
        settings: Settings,
        detector: Any,
        local_camera: Any,
        *,
        transport: AgentTransport | None = None,
    ) -> None:
        self._settings = settings
        self._detector = detector
        self._camera = local_camera
        self._state_path = Path(settings.data_dir) / "agent.json"
        self._state = AgentState.load(self._state_path)
        self._transport: AgentTransport = transport or HttpTransport(
            settings.agent.request_timeout_s
        )

        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop = threading.Event()
        self._lock = threading.RLock()

        # 重试队列：只存**待上报的载荷**，按 seq 顺序补发。
        # 中心 `device_ingest` 的唯一约束保证补发不会变成两条任务。
        self._pending: deque[dict] = deque(maxlen=_PENDING_MAX)
        # 定时抓拍与网页上传会同时走到 _flush_pending。两条协程都在同一个
        # 事件循环上，但上传是 await to_thread，会把队首暴露给另一条协程：
        # 不加锁时两边会各取一次队首，后 pop 的那次把空队列 pop 崩。
        self._flush_lock = asyncio.Lock()

        # 落盘 outbox + 独立退避重试（设计取舍见模块 docstring）
        self._outbox_dir = Path(settings.data_dir) / _OUTBOX_DIRNAME
        self._outbox_lock = threading.Lock()
        self._retry_task: asyncio.Task[None] | None = None
        self._retry_attempt = 0
        # camera.status() 与 vcgencmd 采集都是阻塞调用（后者还有 2 秒超时）：
        # 结果放到线程里取、按 status 周期复用，`_lock` 只保护内存字段。
        self._status_snapshot: dict[str, Any] | None = None
        self._status_snapshot_at = 0.0

        # M1 设备签名：私钥第一次启动时生成，落在 data_dir/device_ed25519.key
        # （与 agent.json 同目录，随盒子走）。缺失 cryptography 时降级为不上签名，
        # 中心默认也是"有公钥才验"，所以不影响老部署。
        self._signing_key_path = Path(settings.data_dir) / _SIGNING_KEY_FILENAME
        self._signing_key: Any = None
        self._signing_key_loaded = False

        self._poll_interval_s = 2.0
        self._hardware_id: str | None = None

        # 供 status() 与本地排障
        self._started_at: float | None = None
        self._connected = False
        self._frames_sent = 0
        self._skipped_frames = 0
        self._captures = 0
        self._uploads = 0
        self._last_upload_at: Any = None
        self._last_error: str | None = None
        self._last_error_at: Any = None
        # 推流取帧失败的日志节流（见 _log_throttled）
        self._stream_error_log_at: float | None = None

    # ------------------------------------------------------------ 生命周期
    @property
    def enabled(self) -> bool:
        """是否启用了代理。`main.py` 靠它决定要不要跳过本机定时抓拍。"""
        return bool(self._settings.agent.enabled)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def config(self):
        return self._settings.agent

    def start(self) -> dict[str, Any]:
        """起后台线程。已启用但没起线程时是幂等的。"""
        if not self.enabled:
            return self.status()
        with self._lock:
            if self.running:
                return self.status()
            self._stop.clear()
            self._started_at = time.time()
            self._thread = threading.Thread(
                target=self._thread_main, name="edge-agent", daemon=True
            )
            self._thread.start()
        logger.info(
            "边缘代理已启动：中心 %s，硬件标识 %s，推流 %s",
            self.config.center_url,
            self._resolve_hardware_id(),
            "开" if self.config.stream_enabled else "关",
        )
        return self.status()

    def shutdown(self, timeout_s: float = 10.0) -> dict[str, Any]:
        """停后台线程。

        `self._stop` 是 `threading.Event` 而不是 `asyncio.Event`，因为要能被
        **另一个线程**置位；环内的等待一律走 `_sleep_or_stop` 轮询它，
        所以这里置位后最多过一个轮询周期（0.2 秒）就会醒。
        """
        with self._lock:
            thread, loop = self._thread, self._loop
        self._stop.set()
        if loop is not None:
            # 唤醒可能正卡在 sleep 里的循环
            try:
                loop.call_soon_threadsafe(lambda: None)
            except RuntimeError:  # pragma: no cover - 环已关
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout_s)
            if thread.is_alive():
                # **不把 `_thread` 抹掉**：抹掉的话 `running` 会回答"没在跑"，
                # 而线程其实还在拨号 —— 于是 status() 和日志都说停干净了，
                # 实际没有，systemd 那边看到的是一个"停不下来又自称已停"的服务。
                # 停在 `_stop` 置位后的某次 IO 超时上是**正常**的，
                # 说真话比说好听的话有用。
                logger.warning(
                    "边缘代理线程在 %.0f 秒内没有退出（多半正卡在一次网络 IO 上），"
                    "保留 running=true 以便外部看到真实状态",
                    timeout_s,
                )
                return self.status()
        with self._lock:
            self._thread = None
        return self.status()

    # ------------------------------------------------------------ 线程入口
    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        with self._lock:
            self._loop = loop
        # 恢复上次没发出去的载荷。放在代理自己的线程里做：目录里可能有几十个
        # 小文件，不能拿到 HTTP 的事件循环上去读。
        self._restore_outbox()
        try:
            loop.run_until_complete(self._run())
        except Exception as exc:  # noqa: BLE001 - 线程里抛出去没人接
            self._note_error(f"代理主循环异常退出：{type(exc).__name__}: {exc}")
            logger.exception("边缘代理主循环异常退出")
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            finally:
                loop.close()
            with self._lock:
                self._loop = None
                self._connected = False
            logger.info("边缘代理已停止")

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                if not self._state.device_token:
                    await self._pair_loop()
                    if self._stop.is_set():
                        break
                await self._work_until_token_rejected()
            except TokenRejected as exc:
                logger.warning("设备令牌被中心拒绝（%s）：清掉本地令牌，回到配对", exc)
                self._forget_token()
            except asyncio.CancelledError:  # pragma: no cover - 关停路径
                raise
            except Exception as exc:  # noqa: BLE001 - 监督者不许死
                self._note_error(f"代理主循环出错：{type(exc).__name__}: {exc}")
                logger.exception("边缘代理主循环出错，5 秒后重试")
                await self._sleep_or_stop(5.0)

    async def _work_until_token_rejected(self) -> None:
        """跑两条工作循环，直到其中一条**主动**要求重新配对。

        `_work_until_token_rejected` 这个名字就是这里的契约：两条循环内部都
        自己处理网络错误并退避重试，所以能从这里逃出来的只有
        `TokenRejected`（和关停）。这也解释了为什么用 FIRST_COMPLETED —
        正常情况下它永远不返回。
        """
        tasks = {asyncio.create_task(self._capture_loop(), name="agent-capture")}
        tasks.add(asyncio.create_task(self._stream_loop(), name="agent-stream"))
        try:
            done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        for task in done:
            exc = task.exception()
            if exc is not None:
                raise exc

    def _forget_token(self) -> None:
        """令牌作废：清掉它并强制重新配对（连配对码也一起清）。"""
        with self._lock:
            self._state.device_token = ""
            self._state.device_id = None
            self._state.pairing_code = ""
            self._state.pairing_secret = ""
            self._state.save(self._state_path)

    def _note_error(self, message: str) -> None:
        with self._lock:
            self._last_error = message
            self._last_error_at = utcnow()

    def _log_throttled(self, message: str) -> None:
        """按固定间隔记一条日志。

        推流是 2fps：摄像头坏着的时候每 0.5 秒一条 warning，
        几分钟就能把 journalctl 冲垮，真正有用的那几条反而被埋掉。
        错误本身不受影响 —— 每次都进 `_note_error`（页面上始终是最新的原因）。
        """
        now = time.monotonic()
        with self._lock:
            last = self._stream_error_log_at
            if last is not None and now - last < _STREAM_ERROR_LOG_INTERVAL_S:
                return
            self._stream_error_log_at = now
        logger.warning(message)

    async def _sleep_or_stop(self, seconds: float) -> None:
        """睡 `seconds`，但 `shutdown()` 一置位就立刻醒。

        直接 `asyncio.sleep(1800)` 的话，收尾最多要等一整个抓拍间隔（30 分钟），
        systemd 只会把它当成"停不下来的服务"再补一刀。
        `threading.Event` 没法 await，所以只能按小步轮询 —— 0.2 秒的粒度
        对"等 30 分钟"这件事毫无成本。
        """
        deadline = time.monotonic() + max(0.0, seconds)
        while not self._stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            await asyncio.sleep(min(remaining, 0.2))

    # ------------------------------------------------------------ 地址/身份
    def _resolve_hardware_id(self) -> str:
        """稳定的硬件标识。优先级：配置 → 落盘 → 系统探测 → 新随机值（并落盘）。

        最后那一步的随机值必须落盘：不落盘的话每次重启都换一个 id，
        中心会把同一台盒子当成一台新设备，配对码也就永远对不上。
        """
        with self._lock:
            if self._hardware_id:
                return self._hardware_id
            configured = (self.config.hardware_id or "").strip()
            if configured:
                self._hardware_id = configured
            elif self._state.hardware_id:
                self._hardware_id = self._state.hardware_id
            else:
                detected = hardware_id_from_system() or f"dev-{uuid.uuid4().hex[:12]}"
                self._hardware_id = detected
                self._state.hardware_id = detected
                self._state.save(self._state_path)
            if self._state.hardware_id != self._hardware_id:
                self._state.hardware_id = self._hardware_id
                self._state.save(self._state_path)
            return self._hardware_id

    def _api(self, path: str) -> str:
        return f"{self.config.center_url.rstrip('/')}/api{path}"

    def _device_headers(self) -> dict[str, str]:
        return {"X-Device-Token": self._state.device_token}

    # ---------------------------------------------------------- M1 设备签名
    def _load_signing_key(self) -> Any:
        """懒加载 Ed25519 私钥：有就复用，没有就生成一份存盘。"""
        if self._signing_key_loaded:
            return self._signing_key
        self._signing_key_loaded = True
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except Exception:  # noqa: BLE001 - 没装依赖不致命
            logger.warning(
                "本机没有 cryptography，设备签名上报不可用（pip install cryptography）"
            )
            return None
        try:
            if self._signing_key_path.exists():
                raw = self._signing_key_path.read_bytes()
                # 老版本留下的私钥文件可能是 0644：读到就顺手收紧
                harden_permissions(self._signing_key_path)
                self._signing_key = Ed25519PrivateKey.from_private_bytes(raw)
            else:
                key = Ed25519PrivateKey.generate()
                raw = key.private_bytes(
                    serialization.Encoding.Raw,
                    serialization.PrivateFormat.Raw,
                    serialization.NoEncryption(),
                )
                self._signing_key_path.parent.mkdir(parents=True, exist_ok=True)
                # 先写临时文件再替换，避免写一半掉电留下半个私钥
                tmp = self._signing_key_path.with_suffix(".tmp")
                tmp.write_bytes(raw)
                os.replace(tmp, self._signing_key_path)
                harden_permissions(self._signing_key_path)
                self._signing_key = key
                logger.info("已生成设备签名私钥：%s", self._signing_key_path)
        except Exception:  # noqa: BLE001 - 失败就降级为不上签名
            logger.exception("设备签名私钥初始化失败，本次以「不签名」方式上报")
            self._signing_key = None
        return self._signing_key

    def _public_key_b64(self) -> str | None:
        key = self._load_signing_key()
        if key is None:
            return None
        try:
            return public_key_from_private(key)
        except Exception:  # noqa: BLE001
            logger.exception("导出设备公钥失败")
            return None

    def _sign_headers(self, payload: dict) -> dict[str, str]:
        """给一次上报生成签名头（nonce + 时间戳 + 签名）。"""
        key = self._load_signing_key()
        if key is None:
            return {}
        try:
            nonce = uuid.uuid4().hex
            timestamp = int(time.time())
            message = signing_message(nonce, timestamp, payload)
            signature = base64.b64encode(key.sign(message)).decode("ascii")
            return {
                "X-Device-Nonce": nonce,
                "X-Device-Timestamp": str(timestamp),
                "X-Device-Signature": signature,
            }
        except Exception:  # noqa: BLE001 - 签名失败只降级为不签名
            logger.exception("生成上报签名失败，本次以「不签名」方式上报")
            return {}

    def _agent_name(self) -> str:
        return self.config.name or socket.gethostname()

    # ------------------------------------------------------------ 配对循环
    async def _pair_loop(self) -> None:
        """没有令牌时：申请配对码 → 打印 → 每 2 秒轮询，直到拿到令牌。

        **短轮询而不是 long-poll**：代理本身就是个还要重连、要重配对的循环，
        long-poll 会在网络超时之上再叠一层超时；而同步 `def` 路由下挂住一个
        线程池 worker 25 秒，在 4 核 Pi 上是实打实的开销。
        2 秒 × 5 分钟 ≈ 150 个请求，局域网上不算什么。long-poll 留作以后的升级项。
        """
        attempt = 0
        while not self._stop.is_set():
            if not self._state.pairing_code:
                try:
                    await asyncio.to_thread(self._start_pairing)
                except Exception as exc:  # noqa: BLE001 - 网络问题，退避重试
                    await self._backoff(attempt, f"申请配对码失败：{exc}")
                    attempt += 1
                    continue
                attempt = 0

            try:
                result = await asyncio.to_thread(self._poll_pairing)
            except Exception as exc:  # noqa: BLE001 - 配对码还有效，退避重试
                await self._backoff(attempt, f"轮询配对结果失败：{exc}（配对码仍然有效）")
                attempt += 1
                continue

            attempt = 0
            status = str(result.get("status") or "")
            if status == "paired":
                self._on_paired(result)
                return
            if status == "pending":
                pass  # 正常，继续等
            elif status == "expired":
                logger.info("配对码已过期，重新申请一个")
                self._clear_pairing_attempt()
            else:  # unknown：中心不认识这台硬件，或它已经绑在别的账号下
                logger.warning(
                    "中心不认识这台硬件（或者它已经绑定了）。重新申请配对码；"
                    "如果网页上显示它已被绑定，请先在网页上解绑。"
                )
                self._clear_pairing_attempt()

            await self._sleep_or_stop(self._poll_interval_s)

    def _start_pairing(self) -> None:
        """`POST /api/devices/pair/start`，把码打印出来并落盘。"""
        host = describe_host()
        payload = {
            "hardware_id": self._resolve_hardware_id(),
            "name": self._agent_name(),
            "model": str(host.get("model") or "") or None,
            "agent_version": __version__[:32],
            "backend": str(self._settings.inference.backend)[:16],
            # M1：把本机公钥一起报给中心，中心只写进"还没有主人"的设备行。
            # 拿不到私钥（没装 cryptography）时为 None，中心忽略即可。
            "public_key": self._public_key_b64(),
        }
        status, body = self._transport.request_json(
            "POST", self._api("/devices/pair/start"), payload=payload
        )
        if status != 200 or not body.get("code"):
            raise AgentError(f"中心返回 HTTP {status}：{body.get('detail') or body}")
        # 中心没给凭证 = 它比这台盒子旧。这时轮询必然一直被回 `unknown`，
        # 坐等下去只会让人对着一个永远绑不上的码发呆，所以在第一次就明说。
        if not body.get("pairing_secret"):
            raise AgentError(
                "中心没有返回 pairing_secret —— 中心与代理的版本不一致，两边都要升级"
            )

        code = str(body["code"])
        with self._lock:
            self._state.pairing_code = code
            self._state.pairing_secret = str(body["pairing_secret"])
            self._state.device_id = body.get("pairing_id")
            self._state.save(self._state_path)
        reported = body.get("poll_interval_s")
        self._poll_interval_s = max(
            _MIN_POLL_INTERVAL_S, 2.0 if reported is None else float(reported)
        )
        self._announce_pairing_code(code)

    def _poll_pairing(self) -> dict:
        """`GET /api/devices/pair/poll`。返回中心给的 `{status, ...}`。

        凭证走**头**：中心只认 `X-Pairing-Secret`，`hardware_id` 从 query 走。
        这不是为了好看 —— query 会进访问日志，而凭证泄漏就等于配对能被旁人代领。
        """
        query = urllib.parse.urlencode({"hardware_id": self._resolve_hardware_id()})
        status, body = self._transport.request_json(
            "GET",
            self._api(f"/devices/pair/poll?{query}"),
            headers={"X-Pairing-Secret": self._state.pairing_secret},
        )
        if status != 200:
            raise AgentError(f"中心返回 HTTP {status}：{body.get('detail') or body}")
        return body

    def _on_paired(self, result: dict) -> None:
        token = str(result.get("device_token") or "")
        if not token:
            # 中心说 paired 却没给令牌 —— 只可能是实现坏了。
            # 当成网络错误重试（下一次轮询会再次拿到令牌，它的 TTL 由中心管）。
            raise AgentError("中心回了 paired 但没有带 device_token")
        with self._lock:
            self._state.device_token = token
            self._state.device_id = result.get("device_id")
            self._state.pairing_code = ""
            # 中心在交出令牌的那一刻已经把这枚凭证作废了，留着没有意义。
            self._state.pairing_secret = ""
            self._state.save(self._state_path)
        self._clear_pairing_notice()
        logger.info(
            "配对成功：设备 id=%s 名字=%s，令牌已落盘 %s",
            result.get("device_id"),
            result.get("name"),
            self._state_path,
        )

    def _clear_pairing_attempt(self) -> None:
        """把这一次配对整个丢掉：码和凭证是一对，不能只清其中一个。

        只清码的话，下一轮 `_start_pairing` 会顺手换掉凭证（那条路径是安全的），
        但反过来——只清凭证留着码——轮询就会对着一个已经不成立的配对一直问。
        所以这一对永远一起动。
        """
        with self._lock:
            self._state.pairing_code = ""
            self._state.pairing_secret = ""
            self._state.save(self._state_path)
        self._clear_pairing_notice()

    def _announce_pairing_code(self, code: str) -> None:
        """把配对码打进日志，并另存一份文本文件。

        用纯 ASCII 画框：CJK 是双宽字符，靠右补空格对齐的边框在终端里
        永远差几格；而 `═` 这类框线字在旧编码的控制台上可能直接编码失败。
        没有右边框就没有对齐问题，也就没有这两类坑。

        另存文件是为了 `systemctl status` 看不到滚动日志时还有地方能 `cat`。
        """
        box = (
            "\n"
            "============================================================\n"
            f"   设备配对码： {code}\n"
            "   去网页「我的设备 → 绑定设备」输入它完成绑定\n"
            "   有效期 5 分钟；过期后这里会自动打印一个新的\n"
            "============================================================\n"
        )
        # 用 INFO 而不是 WARNING：控制台里的醒目提示由 start_all.py 的配对码守护线程负责，
        # 这里再打一遍会在命令提示符里出现两个一模一样的框；写进日志/文件仍然保留。
        logger.info(box)
        try:
            path = Path(self._settings.data_dir) / _PAIRING_NOTICE_FILE
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{code}\n", encoding="utf-8")
            harden_permissions(path)
        except OSError as exc:  # 写不进去也要继续，日志里那份仍然有效
            logger.warning("配对码通知文件写入失败（不影响配对）：%s", exc)

    def _clear_pairing_notice(self) -> None:
        try:
            (Path(self._settings.data_dir) / _PAIRING_NOTICE_FILE).unlink(missing_ok=True)
        except OSError:  # pragma: no cover - 删不掉无关紧要
            pass

    # ------------------------------------------------------------ 落盘 outbox
    def _outbox_path(self, seq: Any) -> Path:
        try:
            name = f"{int(seq):010d}.json"
        except (TypeError, ValueError):  # pragma: no cover - seq 理论上总是整数
            name = f"{uuid.uuid4().hex}.json"
        return self._outbox_dir / name

    def _persist_payload(self, payload: dict[str, Any]) -> None:
        """把待上报载荷原子落盘（tmp + `os.replace`）。**同步**，由调用方丢线程。"""
        target = self._outbox_path(payload.get("seq"))
        try:
            self._outbox_dir.mkdir(parents=True, exist_ok=True)
            with self._outbox_lock:
                tmp = target.with_name(f"{target.name}.tmp")
                tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, target)
                self._enforce_outbox_quota()
        except OSError as exc:  # 写不进去也要继续上报，磁盘问题不该拖垮链路
            logger.warning("上报载荷落盘失败（不影响本次上报）：%s", exc)

    def _forget_payload(self, payload: dict[str, Any]) -> None:
        """**发送成功才删**本地文件。"""
        try:
            self._outbox_path(payload.get("seq")).unlink(missing_ok=True)
        except OSError as exc:  # pragma: no cover - 删不掉下次发送成功还会再试
            logger.warning("上报成功后删除本地 outbox 失败：%s", exc)

    def _quarantine_payload(self, payload: dict[str, Any]) -> None:
        """把被中心永久拒绝的载荷移到 `edge_outbox/dead/`，留证但不阻塞队列。"""
        source = self._outbox_path(payload.get("seq"))
        try:
            dead = self._outbox_dir / "dead"
            dead.mkdir(parents=True, exist_ok=True)
            if source.exists():
                os.replace(source, dead / source.name)
        except OSError as exc:  # 移不走就退化为删除，至少别卡住队列
            logger.warning("毒载荷移入 dead/ 失败，按丢弃处理：%s", exc)
            self._forget_payload(payload)

    def _enforce_outbox_quota(self) -> None:
        """条数 + 字节双上限，超了从最旧的开始删（并在日志里说清楚）。"""
        try:
            paths = sorted(self._outbox_dir.glob("*.json"))
        except OSError:  # pragma: no cover - 目录读不了就跳过
            return
        entries: list[tuple[Path, int]] = []
        total = 0
        for path in paths:
            try:
                size = path.stat().st_size
            except OSError:
                continue
            entries.append((path, size))
            total += size
        while entries and (len(entries) > _OUTBOX_MAX_ITEMS or total > _OUTBOX_MAX_BYTES):
            path, size = entries.pop(0)
            total -= size
            try:
                path.unlink(missing_ok=True)
            except OSError:  # pragma: no cover
                continue
            logger.warning("outbox 超过配额（%d 条 / %d 字节上限），删除最旧的一条：%s",
                           _OUTBOX_MAX_ITEMS, _OUTBOX_MAX_BYTES, path.name)

    def _restore_outbox(self) -> None:
        """启动时把 outbox 里的载荷按 seq 读回内存队列。只在代理线程里调。"""
        if not self._outbox_dir.is_dir():
            return
        try:
            paths = sorted(self._outbox_dir.glob("*.json"))
        except OSError:  # pragma: no cover
            return
        restored = 0
        deferred = 0
        for path in paths:
            if len(self._pending) >= _PENDING_MAX:
                deferred += 1
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.warning("outbox 文件损坏，已忽略：%s（%s）", path.name, exc)
                try:
                    path.unlink(missing_ok=True)
                except OSError:  # pragma: no cover
                    pass
                continue
            if isinstance(payload, dict):
                self._pending.append(payload)
                restored += 1
        if restored:
            logger.info("从磁盘 outbox 恢复了 %d 条待上报记录", restored)
        if deferred:
            # 装不下的继续留在磁盘上（下次启动再恢复），绝不在这里静默删。
            logger.warning("内存待上报队列已满，%d 条 outbox 记录留待下次启动", deferred)

    # ------------------------------------------------------------ 抓拍上报
    async def _capture_loop(self) -> None:
        """定时抓拍并上报，直到 `TokenRejected` 或关停。

        间隔取 `agent.capture_interval_min`，为 0 时沿用
        `local_camera.interval_min`；两者都为 0 就只推流、不自动上报
        （与 `LocalCameraService` 对 0 的解释保持一致：0 = 不自动抓）。
        """
        configured = int(self.config.capture_interval_min) or int(
            self._settings.local_camera.interval_min
        )
        if configured <= 0:
            logger.info("未配置抓拍间隔（agent 与 local_camera 都是 0）：只推流，不自动上报")
            # 不抓拍也要补发 outbox 里恢复出来的旧载荷，否则它们要等到重启才动
            await self._flush_pending_with_retry()
            await self._sleep_forever()
            return

        interval_s = max(1, configured) * local_camera_module.SECONDS_PER_MINUTE
        logger.info("定时抓拍已启动，间隔 %d 分钟", configured)
        # 先来一张：刚绑上就想看到结果图，等满一个间隔会让"绑上没有"当场无法验证。
        await self._sleep_or_stop(_FIRST_CAPTURE_DELAY_S)
        while not self._stop.is_set():
            try:
                payload = await asyncio.to_thread(self._capture_and_build)
            except Exception as exc:  # noqa: BLE001 - 取帧/推理失败，下一轮再来
                self._note_error(f"抓拍失败：{type(exc).__name__}: {exc}")
                logger.warning("抓拍失败（下一轮重试）：%s", exc)
            else:
                if len(self._pending) == self._pending.maxlen:
                    # 队列满 = 已经积压了几小时的上报，再多存只会吃光内存。
                    # 落盘的那一份也要一并删掉，否则重启后会"复活"一条已丢弃的记录。
                    dropped = self._pending.popleft()
                    await asyncio.to_thread(self._forget_payload, dropped)
                    logger.warning("上报队列已满，丢弃最旧的一条（seq=%s）", dropped.get("seq"))
                self._pending.append(payload)
                # 先落盘再发送：崩在"已入队未发出"之间时，重启还能补发
                await asyncio.to_thread(self._persist_payload, payload)
                await self._flush_pending_with_retry()
            await self._sleep_or_stop(interval_s)

    async def _flush_pending(self) -> bool:
        """按 seq 顺序补发队列；返回 True 表示队列已清空。

        中途失败就**整个退出**、下一次从头试：跳过失败的先发后面的，
        会让中心看到的任务顺序与现场发生的顺序不一致。
        """
        async with self._flush_lock:
            while self._pending and not self._stop.is_set():
                payload = self._pending[0]
                try:
                    await asyncio.to_thread(self._upload, payload)
                except TokenRejected:
                    raise
                except PermanentUploadError as exc:
                    # 毒载荷：移到 dead/ 留证，然后继续发下一条，别堵住队列。
                    self._note_error(f"上报被中心拒绝：{exc}")
                    logger.error(
                        "上报 seq=%s 被中心永久拒绝，移入 dead/：%s",
                        payload.get("seq"),
                        exc,
                    )
                    await asyncio.to_thread(self._quarantine_payload, payload)
                    self._pending.popleft()
                    continue
                except Exception as exc:  # noqa: BLE001 - 网络类问题，退避后重试
                    self._note_error(f"上报失败：{type(exc).__name__}: {exc}")
                    logger.warning(
                        "上报 seq=%s 失败（队列里还有 %d 条待补发）：%s",
                        payload.get("seq"),
                        len(self._pending),
                        exc,
                    )
                    return False
                # 发送成功才删本地文件
                await asyncio.to_thread(self._forget_payload, payload)
                self._pending.popleft()
                with self._lock:
                    self._uploads += 1
                    self._last_upload_at = utcnow()
        # 只有队列真的清空才重置代数。此前每成功一条就重置，导致
        # "发出去几条后网络又断"时 `_retry_flush` 的 finally 看到 0 不再排重试，
        # 剩下的记录要等下一次抓拍（可能 30 分钟后）才动。
        self._retry_attempt = 0
        return True

    async def _flush_pending_with_retry(self) -> None:
        """flush 一次；失败就交给独立退避重试，不依赖下一次抓拍。"""
        if not await self._flush_pending():
            self._schedule_retry()

    def _schedule_retry(self) -> None:
        """安排一次独立退避重试：1s → 2s → 4s … 上限 60s，成功即重置。

        已有重试在排队时不重复排（否则每次 flush 失败都会多一条 task）。
        """
        if self._stop.is_set():
            return
        if self._retry_task is not None and not self._retry_task.done():
            return
        self._retry_attempt = min(self._retry_attempt + 1, 16)
        delay = min(_RETRY_MAX_S, _RETRY_BASE_S * (2 ** (self._retry_attempt - 1)))
        self._retry_task = asyncio.create_task(
            self._retry_flush(delay), name="agent-outbox-retry"
        )

    async def _retry_flush(self, delay: float) -> None:
        try:
            await self._sleep_or_stop(delay)
            if self._stop.is_set() or not self._pending:
                return
            logger.info("退避 %.1f 秒后重试上报（第 %d 次）", delay, self._retry_attempt)
            await self._flush_pending()
        except TokenRejected as exc:
            # 令牌被吊销：清掉本地令牌，由主循环在下次上报/推流时回到配对。
            # 绝不能在无人 await 的 task 里抛出去（"Task exception was never
            # retrieved"），更不能拿着废令牌一直重试。
            logger.warning("退避重试被中心拒绝：%s", exc)
            self._forget_token()
            self._retry_attempt = 0
        except asyncio.CancelledError:  # pragma: no cover - 关停路径
            raise
        except Exception as exc:  # noqa: BLE001 - 重试自身的失败不能终止重试链
            self._note_error(f"上报重试失败：{type(exc).__name__}: {exc}")
            logger.warning("上报重试失败：%s", exc)
        finally:
            self._retry_task = None
            if self._pending and not self._stop.is_set() and self._retry_attempt > 0:
                self._schedule_retry()

    def _upload(self, payload: dict) -> None:
        """`POST /api/devices/tasks`。同步，由调用方丢线程。"""
        headers = self._device_headers()
        headers.update(self._sign_headers(payload))
        status, body = self._transport.request_json(
            "POST",
            self._api("/devices/tasks"),
            payload=payload,
            headers=headers,
        )
        if status == 200:
            logger.info(
                "上报成功：seq=%s task=%s 检出=%s%s",
                payload.get("seq"),
                body.get("task_id"),
                body.get("total_objects"),
                "（中心已收过，幂等）" if body.get("duplicate") else "",
            )
            return
        if status in (401, 403):
            # 令牌被解绑吊销了。清掉令牌回配对 —— 别在这里退避重试，
            # 一个作废的令牌重试一万次也还是 403。
            raise TokenRejected(f"上报被拒（HTTP {status}）：{body.get('detail') or body}")
        # 408/409/429 是"现在不行"（409 = 中心正持有同一 seq 的占位，租约内或另一路
        # 正在处理）：退避后重试。其余 4xx 才是"这条数据不行"，重试不会变好，移入 dead/。
        if 400 <= status < 500 and status not in (408, 409, 429):
            raise PermanentUploadError(
                f"上报被拒（HTTP {status}）：{body.get('detail') or body}"
            )
        raise AgentError(f"上报失败（HTTP {status}）：{body.get('detail') or body}")

    def _capture_and_build(self) -> dict[str, Any]:
        """取一帧 → 本机推理 → 组一个上报载荷。**同步**，由调用方丢线程。

        **不缩放这张图**：框坐标是**原图坐标系**，中心拿这张图去烧框。
        这里一缩，框就全部错位 —— 省几十 KB 不值得拿坐标正确性去换。
        推流那一路开实时识别时也会缩，但它在缩放**之后的同一个数组**上
        推理画框，坐标天然一致；这条定时抓拍不同，中心要的是原图留档。
        """
        frame, source_info = self._camera.grab_frame()
        backend = str(source_info["name"])
        # 只有 None 才算"没配"：conf=0 是合法配置（保留全部检测），与 local_camera 同口径。
        conf = (
            self._settings.local_camera.conf
            if self._settings.local_camera.conf is not None
            else self._settings.inference.conf
        )
        iou = (
            self._settings.local_camera.iou
            if self._settings.local_camera.iou is not None
            else self._settings.inference.iou
        )

        result = self._detector.infer(frame, conf, iou)
        payload = self._build_payload(
            frame,
            result.detections,
            source_name=f"树莓派摄像头（{backend}）",
            inference_ms=result.inference_ms,
            conf=conf,
            iou=iou,
        )
        with self._lock:
            self._captures += 1
        logger.info(
            "抓拍完成：seq=%s 检出=%d 耗时=%.0fms",
            payload.get("seq"),
            len(payload.get("detections") or []),
            result.inference_ms,
        )
        return payload

    def _build_payload(
        self,
        frame: Any,
        detections: list[Any],
        *,
        source_name: str,
        inference_ms: float,
        conf: float,
        iou: float,
    ) -> dict[str, Any]:
        """把「原图 + 检测结果」组装成中心 `/api/devices/tasks` 的载荷。

        网页上传与定时抓拍共用这一处，保证两条入口的字段、坐标口径、
        去重序号完全一致 —— 否则中心会看到两种"设备任务"，一条能看、一条错位。
        """
        # 一次编码同时拿到字节与 base64：上报要 base64，本地 outbox 要字节，
        # 分两次做会把整帧在 Pi 上多编码一遍。
        jpeg, image_base64 = imaging.encode_jpeg_base64(frame, _UPLOAD_QUALITY)
        if jpeg is None:
            raise AgentError("JPEG 编码失败，这一帧不上报")

        with self._lock:
            self._state.seq += 1
            seq = self._state.seq
            # seq 落盘要在**上传之前**：重发靠的是内存队列，而上报幂等靠的是 seq
            # 只增不减。崩在中间只会留下一个空缺的 seq（无害），
            # 但 seq 若回退，中心就会把新结果当成旧结果的重发而丢掉。
            self._state.save(self._state_path)

        return {
            "seq": seq,
            "captured_at": utcnow().isoformat(),
            "conf": float(conf),
            "iou": float(iou),
            "backend": str(self._settings.inference.backend)[:16],
            "source_name": str(source_name)[:128],
            "inference_ms": round(float(inference_ms), 2),
            # 刻意不发 counts / total_objects：中心从 detections 自己就能算出来，
            # 发过去只会多一个可能与中心口径不一致的真相来源（见 schemas.DeviceTaskIn）。
            "detections": [
                {
                    "class_id": int(det.class_id),
                    "class_name": str(det.class_name)[:64],
                    "zh_name": str(getattr(det, "zh_name", "") or "")[:64],
                    "score": float(det.score),
                    "bbox": [int(v) for v in det.bbox],
                    "track_id": det.track_id,
                    "frame_index": 1,
                }
                for det in detections
            ],
            "image_base64": image_base64,
        }

    def report_web_upload(
        self,
        frame: Any,
        detections: list[Any],
        *,
        source_name: str,
        inference_ms: float,
        conf: float,
        iou: float,
    ) -> bool:
        """网页上传也走设备上报链路。返回 True 表示已排入上报队列。

        只在**已启用代理且已配对**时生效；中心机（agent.enabled=false）永远返回
        False，所以同一份代码部署到两端不会重复上报。
        """
        if not self.enabled or not bool(getattr(self.config, "report_web_uploads", True)):
            return False
        with self._lock:
            if not self._state.device_token:
                return False
        # 先确认事件循环在跑，再生成 payload —— 否则会白白消耗一个 seq
        loop = self._loop
        if loop is None or not loop.is_running():
            logger.warning("代理事件循环未运行，网页上传未上报")
            return False
        try:
            payload = self._build_payload(
                frame,
                detections,
                source_name=source_name,
                inference_ms=inference_ms,
                conf=conf,
                iou=iou,
            )
            # 先落盘再入队：网页上传这条路径也可能撞上中心重启/断网
            self._persist_payload(payload)
            asyncio.run_coroutine_threadsafe(self._enqueue_and_flush(payload), loop)
        except Exception as exc:  # noqa: BLE001 - 上报失败不该让网页上传失败
            self._note_error(f"网页上传上报失败：{type(exc).__name__}: {exc}")
            logger.warning("网页上传上报失败：%s", exc)
            return False
        return True

    async def _enqueue_and_flush(self, payload: dict[str, Any]) -> None:
        if len(self._pending) == self._pending.maxlen:
            dropped = self._pending.popleft()
            await asyncio.to_thread(self._forget_payload, dropped)
            logger.warning("上报队列已满，丢弃最旧的一条（网页上传 seq=%s）", payload.get("seq"))
        self._pending.append(payload)
        try:
            await self._flush_pending_with_retry()
        except TokenRejected as exc:
            # 令牌作废由主循环统一处理：这里只记录，避免 scheduled task 抛异常
            logger.warning("网页上传上报被拒：%s", exc)
        except Exception as exc:  # noqa: BLE001
            self._note_error(f"网页上传上报失败：{type(exc).__name__}: {exc}")
            logger.warning("网页上传上报失败（留在队列里重试）：%s", exc)

    # ------------------------------------------------------------ 推流循环
    async def _stream_loop(self) -> None:
        """维持一条到中心的 WebSocket：推流 + 在线心跳。

        `stream_enabled=False` 时它也照连 —— 那条连接上的 `hello` 是这台盒子
        **唯一的在线凭据**（不推流的话，只有每 30 分钟一次的上报会刷新
        `last_seen_at`，而 `online` 的窗口只有 60 秒，界面会一直显示离线）。
        """
        url = _next_ws_url(self.config.center_url)
        attempt = 0
        while not self._stop.is_set():
            try:
                await self._stream_session(url, self._state.device_token)
            except TokenRejected:
                raise
            except asyncio.CancelledError:  # pragma: no cover - 关停路径
                raise
            except Exception as exc:  # noqa: BLE001 - 网络问题，退避重连
                rejection = as_auth_rejection(exc)
                if rejection is not None:
                    raise rejection
                await self._backoff(attempt, f"推流连接断开：{exc}")
                attempt += 1
                continue
            attempt = 0
        with self._lock:
            self._connected = False

    async def _stream_session(self, url: str, token: str) -> None:
        """一次连接：握手 → 推流/心跳，直到断开。"""
        async with self._transport.connect_ws(url) as ws:
            await ws.send(json.dumps({"type": "auth", "token": token}))
            ready = await self._recv_json(ws)
            if str(ready.get("type")) != "ready":
                # 中心会在 4401 关闭之前发一条 error —— 能读到它就直接定性，
                # 不必等关闭帧（有些中间设备会把关闭帧吞掉）。
                raise TokenRejected(f"中心没有放行：{ready.get('message') or ready}")
            plan = ready.get("stream") or {}
            with self._lock:
                self._connected = True
            logger.info(
                "推流已接入：设备 id=%s 名字=%s 中心给的流计划=%s",
                ready.get("device_id"),
                ready.get("name"),
                plan,
            )
            # 连上就先报一次：中心那边的调试面板不必等到第一个 10 秒周期才有数字。
            await self._send_status(ws)
            try:
                if self.config.stream_enabled:
                    await self._pump_frames(ws, plan)
                else:
                    await self._pump_heartbeat(ws)
            finally:
                with self._lock:
                    self._connected = False

    async def _recv_json(self, ws: Any) -> dict:
        """从连接上读一条 JSON（握手用 ready/error，心跳用 pong）。"""
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=_AUTH_TIMEOUT_S)
        except asyncio.TimeoutError as exc:
            raise AgentError("中心在 15 秒内没有回应 ready") from exc
        if isinstance(raw, (bytes, bytearray)):
            raw = bytes(raw).decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise AgentError(f"中心的 ready 不是合法 JSON：{raw[:120]!r}") from exc
        return parsed if isinstance(parsed, dict) else {}

    def _host_snapshot(self) -> dict[str, Any]:
        """盒子本机的硬件状况（温度/磁盘/内存），随 status 报文一起发。

        中心看不到盒子的 /proc 与磁盘，现场问的"是不是过热了""SD 卡是不是满了"
        只能由盒子自己回答。取不到就返回空字典 —— 缺字段在中心显示「未上报」，
        比编一个 0 更接近事实。
        """
        try:
            metrics = collect_host_metrics(disk_path=self._settings.project_root)
        except Exception:  # noqa: BLE001 - 采集失败不该影响推流
            return {}
        total_mb = metrics.get("mem_total_mb")
        free_mb = metrics.get("mem_free_mb")
        mem_used = None
        if total_mb and free_mb is not None:
            mem_used = round(100 * (1 - free_mb / total_mb), 1)
        flags = metrics.get("throttled_flags") or []
        return {
            "cpu_temp_c": metrics.get("cpu_temp_c"),
            "disk_used_percent": metrics.get("disk_used_percent"),
            "disk_free_mb": metrics.get("disk_free_mb"),
            "disk_total_mb": metrics.get("disk_total_mb"),
            "mem_used_percent": mem_used,
            "throttled": ",".join(str(flag) for flag in flags),
        }

    async def _send_status(self, ws: Any) -> None:
        """发一条 `status` 控制报文：把这台盒子的状态捎给中心。

        中心自己算不出这些 —— 它只知道"最后一次听到盒子是什么时候"，
        答不了"在线但为什么没画面"。于是网页的设备详情页才有东西可显示。
        字段的清洗在中心的 `ws/agent.py::_parse_status`：那边对类型一律宽容，
        所以**这里可以放心地直接发**，旧中心收到未知类型也只是回一条 error。

        `camera.status()` 与 vcgencmd 采集都是阻塞的（后者每个命令 2 秒超时），
        必须先在线程池里取好再拼报文 —— 否则推流循环每 10 秒被卡一次。
        """
        snapshot = await self._collect_status_snapshot()
        await ws.send(json.dumps(self._status_message(snapshot)))

    async def _collect_status_snapshot(self) -> dict[str, Any]:
        """线程池采集「画面来源 + 本机硬件」，同一个 status 周期内复用。"""
        now = time.monotonic()
        cached = self._status_snapshot
        if cached is not None and now - self._status_snapshot_at < _STATUS_INTERVAL_S:
            return cached
        camera = await asyncio.to_thread(self._camera.status)
        host = await asyncio.to_thread(self._host_snapshot)
        snapshot = {"camera_backend": camera.get("backend"), **host}
        self._status_snapshot = snapshot
        self._status_snapshot_at = time.monotonic()
        return snapshot

    def _status_message(self, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
        """给中心的状态报文。

        刻意**只挑中心用得上的那几个**，而不是把 `status()` 整屏都发出去：
        报文里混进 `center_url` 之类只属于盒子本机的东西，既没用，
        也会让协议越往后越难改（谁也不敢删字段）。

        锁**只保护内存字段**：阻塞采集一律在 `_collect_status_snapshot` 里
        丢线程完成，不允许在锁里做。
        """
        with self._lock:
            connected = self._connected
            frames_sent = self._frames_sent
            uploads = self._uploads
            pending_uploads = len(self._pending)
            last_error = self._last_error
            last_error_at = self._last_error_at
        message: dict[str, Any] = {
            "type": "status",
            # 版本号跟着报文走，中心的显示会自己跟上 —— 这套系统是靠
            # "拷文件夹 + 重启"升级的，不该指望重新配对才更新版本。
            "version": __version__,
            "streaming": connected,
            "stream_enabled": bool(self.config.stream_enabled),
            "frames_sent": frames_sent,
            "uploads": uploads,
            "pending_uploads": pending_uploads,
            "last_error": last_error,
            "last_error_at": _iso_or_none(last_error_at),
            "camera_backend": None,
        }
        # 画面来源与硬件状况：取不到的字段就不报（中心显示「未上报」，
        # 比编一个 0 更接近事实）。
        message.update(snapshot or {})
        return message

    def _grab_and_encode_stream_frame(self, width: int, quality: int) -> bytes | None:
        """取一帧、缩到推流宽度，再编码成 JPEG。"""
        frame, _info = self._camera.grab_frame()
        image = imaging.resize_keep_ratio(frame, width)
        return imaging.encode_jpeg(image, quality)

    async def _pump_frames(self, ws: Any, plan: dict) -> None:
        """按节拍取帧、编码、发送。

        **节拍对齐到计划时刻，而不是"干完活再睡一个间隔"**：后者会把取帧+编码的
        耗时叠加到间隔上，实际帧率永远低于目标，且越慢越低。
        干不完就直接**跳帧**并把落后一笔勾销（不补发）—— 排队只会让观众看到
        越来越旧的画面，比掉帧糟得多。这是唯一的丢帧策略，也是对的。

        `ready` 里的流计划**优先于本地配置**：中心知道它的观众要什么，
        也知道自己的带宽；盒子照做即可（不同则记一条日志，便于排障）。

        """
        config = self.config
        plan_fps = max(1, int(plan.get("fps") or config.stream_fps))
        quality = int(plan.get("quality") or config.stream_quality)
        width = max(1, int(plan.get("width") or config.stream_width))
        local = (config.stream_fps, config.stream_quality, config.stream_width)
        if (plan_fps, quality, width) != local:
            logger.info(
                "采用中心的流计划 %s（本机是 %s），差异属预期",
                (plan_fps, quality, width),
                local,
            )

        next_at = time.perf_counter()
        measured_at = next_at
        measured_frames = 0
        next_status_at = time.perf_counter() + _STATUS_INTERVAL_S
        while not self._stop.is_set():
            fps = plan_fps
            interval = 1.0 / fps

            next_at += interval
            delay = next_at - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
            else:
                # 落后了就跳帧，并把基准拉到"现在"，不试图追回积压的节拍
                next_at = time.perf_counter()
                with self._lock:
                    self._skipped_frames += 1

            try:
                jpeg = await asyncio.to_thread(
                    self._grab_and_encode_stream_frame, width, quality
                )
            except Exception as exc:  # noqa: BLE001 - 摄像头偶尔抽风，下一拍再试
                # 必须进状态：这是现场唯一能回答"盒子在线却没画面"的地方。
                # 之前只打日志，`/api/system/agent` 的 last_error 一直是空的，
                # 摄像头从开机就没出过图也看不出来。
                self._note_error(f"推流取帧失败：{type(exc).__name__}: {exc}")
                self._log_throttled(f"推流取帧/编码失败（下一拍重试）：{exc}")
                await asyncio.sleep(interval)
                continue

            if jpeg is None:
                continue
            # 只发二进制帧，收的是控制 JSON —— 这个方向约定见 ws/agent.py。
            # 发送本身不被用户配置的 fps 之外的东西节流；真慢到写不动时，
            # TCP 背压会让 `send` 挂住，下一拍自然就跳了。
            await ws.send(jpeg)
            with self._lock:
                self._frames_sent += 1
            measured_frames += 1

            # 周期性自报诊断。**放在发帧之后**：画面优先，状态晚 10 秒无所谓。
            if time.perf_counter() >= next_status_at:
                await self._send_status(ws)
                next_status_at = time.perf_counter() + _STATUS_INTERVAL_S

            now = time.perf_counter()
            if now - measured_at >= 60.0:
                with self._lock:
                    skipped = self._skipped_frames
                logger.info(
                    "推流实际 %.1f fps（目标 %d，累计跳帧 %d）",
                    measured_frames / (now - measured_at),
                    fps,
                    skipped,
                )
                measured_at, measured_frames = now, 0

    async def _pump_heartbeat(self, ws: Any) -> None:
        """不推流时的在线心跳：`ping` → 等 `pong`。

        等 pong 不只是礼貌：它顺手成了这条连接的健康检查 ——
        `send` 成功但对面已经死了的情况下（半开连接），只有收到 pong 才知道
        链路还活着，否则这条"在线"会一直假报下去。
        """
        while not self._stop.is_set():
            await ws.send(json.dumps({"type": "ping"}))
            reply = await self._recv_json(ws)
            if str(reply.get("type")) != "pong":
                raise AgentError(f"心跳没等到 pong：{reply}")
            # 报一次诊断。**放在 pong 之后**：pong 是这条连接的健康检查，
            # 先确认链路还活着，再往上捎状态。
            await self._send_status(ws)
            await self._sleep_or_stop(_IDLE_HEARTBEAT_S)

    async def _sleep_forever(self) -> None:
        """什么也不做，直到关停（用于"只推流不抓拍"的配置）。"""
        while not self._stop.is_set():
            await self._sleep_or_stop(60.0)

    # ---------------------------------------------------------------- 退避
    async def _backoff(self, attempt: int, message: str) -> None:
        delay = backoff_delay(
            attempt,
            base_s=_BACKOFF_BASE_S,
            max_s=self.config.reconnect_max_s,
            jitter=random.random(),
        )
        self._note_error(message)
        logger.warning("%s；%.1f 秒后重试", message, delay)
        await self._sleep_or_stop(delay)

    # ---------------------------------------------------------------- 状态
    def status(self) -> dict[str, Any]:
        """供 `GET /api/system/agent` 与本地排障。

        `paired` / `streaming` 都是**派生**的（有令牌 / 连接活着），不落库 ——
        落库的状态在崩溃后会卡在旧值上，而这里最需要的就是"现在到底怎么样"。
            """
        with self._lock:
            paired = bool(self._state.device_token)
            return {
                "enabled": self.enabled,
                "running": self.running,
                "center_url": self.config.center_url,
                # 这里**当场解析**而不是只读缓存：未启用、还没 start() 的时候，
                # 恰恰最需要看到"这台机器认自己是谁"（判断硬件标识是不是预期的
                # 那一个）。返回空串会让人以为标识没派生出来。
                "hardware_id": self._resolve_hardware_id(),
                "name": self._agent_name(),
                "device_id": self._state.device_id,
                "paired": paired,
                "streaming": self._connected,
                "stream_enabled": bool(self.config.stream_enabled),
                        # 配对码只在**还没绑上**的时候有意义：绑上之后它已经被中心清掉了，
                # 留在这里只会让人以为还能用。
                "pairing_code": "" if paired else self._state.pairing_code,
                "capture_interval_min": int(self.config.capture_interval_min)
                or int(self._settings.local_camera.interval_min),
                "seq": self._state.seq,
                "frames_sent": self._frames_sent,
                "skipped_frames": self._skipped_frames,
                "captures": self._captures,
                "uploads": self._uploads,
                "pending_uploads": len(self._pending),
                "last_upload_at": _iso_or_none(self._last_upload_at),
                "last_error": self._last_error,
                "last_error_at": _iso_or_none(self._last_error_at),
                "uptime_s": (
                    None if self._started_at is None else round(time.time() - self._started_at, 1)
                ),
            }


def _iso_or_none(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return value.isoformat()
    except AttributeError:  # pragma: no cover - 只在类型写错时
        return str(value)
