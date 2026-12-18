# -*- coding: utf-8 -*-
"""FastAPI 应用入口。

启动方式（三种，任选）：
    1) 项目根执行 `python start_all.py`（推荐：自动挑解释器、装依赖检查、开浏览器；
       边缘端加 `--edge` 即可托管前端 dist，运行期按 __EDGE__ 收窄页面）
    2) cd backend && python -m app.main
    3) cd backend && python -m uvicorn app.main:create_app --factory --port 8000

刻意**不在模块级创建 app** —— 否则 `import app.main` 就会建库、写文件，
测试与脚本导入时会带上副作用。要做 ASGI 目标请用 `--factory`。
"""
from __future__ import annotations

import uuid

import asyncio
import base64
import hashlib
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.responses import Response

from . import __version__
from .config import Settings, harden_permissions, load_settings
from .db import add_missing_columns, apply_migrations, create_all, init_engine, session_factory
from .media_guard import TaskMediaGuard
from .routers import alerts as alerts_router
from .routers import environment as environment_router
from .routers import audit as audit_router
from .routers import auth as auth_router
from .routers import detection as detection_router
from .routers import devices as devices_router
from .routers import health as health_router
from .routers import local_camera as local_camera_router
from .routers import models as models_router
from .routers import species as species_router
from .routers import stats as stats_router
from .routers import lora as lora_router
from .routers import system as system_router
from .routers import tasks as tasks_router
from .services import appdata, knowledge, scenarios
from .services.detector import DetectorService
from .services.edge_agent import EdgeAgentService
from .services.frame_hub import FrameHub
from .services.local_camera import LocalCameraService
from .services.maintenance import backup_database, purge_artifacts
from .services.ownership import warn_legacy_unowned
from .services.video import reset_stale_tasks
from .ws import agent as ws_agent
from .ws import detection as ws_detection

logger = logging.getLogger("insect")

# 开发期前端跑在 Vite 端口上才需要 CORS；生产由后端同源托管，不走 CORS
_DEV_CORS_ORIGINS = [
    "http://127.0.0.1:3000",
    "http://localhost:3000",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]

# 这些前缀不参与 SPA 回退：未命中时应返回 JSON 404，而不是把 index.html 当接口返回
_API_PREFIXES = ("api/", "media/", "ws/", "docs", "redoc", "openapi.json")

# 设备画面清扫：多久扫一次、多久没更新算过期。
# 过期阈值取得比 ONLINE_WINDOW_S（60 秒）短，是为了让"画面已经不新了"
# 比"设备算离线了"更早发生 —— 观众不该在徽标还绿着的时候盯着一个冻住的画面。
_FRAME_SWEEP_INTERVAL_S = 15.0
_FRAME_MAX_AGE_S = 30.0

# ---- 安全响应头 -------------------------------------------------------------
#
# 前端是同源托管的 SPA：没有第三方 CDN、字体、脚本，所以可以给很紧的 CSP。
# 内联脚本只允许白名单里的 sha256（见 _content_security_policy）；当前 index.html
# 已不含内联脚本，白名单为空 → script-src 只剩 'self'。保留该机制是为了以后若再加
# 启动脚本时不必退回 'unsafe-inline'。
_SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    # 只允许本页自己用摄像头（检测页预览）；麦克风完全不需要。
    "Permissions-Policy": "camera=(self), microphone=()",
}

_CSP_BASE = (
    "default-src 'self'; "
    "img-src 'self' data: blob:; "
    # 产物视频/摄像头预览走 media 元素，blob: 供前端本地预览
    "media-src 'self' blob:; "
    # 前后端同源；WebSocket 也同源（ws/wss 仍需显式放行）
    "connect-src 'self' ws: wss:; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; "
    "frame-ancestors 'none'"
)

#: 匹配**没有 src 属性**的内联 <script>（通用机制：当前 index.html 不含内联脚本，
#: 白名单为空；以后若加启动脚本无需退回 'unsafe-inline'）。
_INLINE_SCRIPT_RE = re.compile(
    r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL
)


def _inline_script_hashes(index_html: Path) -> list[str]:
    """把 index.html 里的内联脚本压成 CSP 可用的 sha256 白名单（没有则返回空）。

    **必须按浏览器看到的原始字节计算**：CSP 的 sha256 是对 `<script>` 与
    `</script>` 之间那段文本**原样**（含缩进/换行，不做 strip、不做换行归一化）
    取哈希。这里用 `read_bytes().decode()` 而不是 `read_text()`，因为后者的
    通用换行会把 CRLF 折成 LF，算出来的哈希与浏览器不一致 —— 结果就是内联
    脚本被 CSP 拦掉（页面仍能开，但脚本不执行）。
    """
    try:
        html = index_html.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    # HTML 解析器会先把 CRLF / 单独 CR 归一成 LF，再对脚本文本取哈希；
    # 构建产物在 Windows 上可能是 CRLF，不归一就会算出与浏览器不同的值。
    html = html.replace("\r\n", "\n").replace("\r", "\n")
    hashes: list[str] = []
    for match in _INLINE_SCRIPT_RE.finditer(html):
        body = match.group(1)
        if not body.strip():
            continue
        digest = hashlib.sha256(body.encode("utf-8")).digest()
        hashes.append("'sha256-" + base64.b64encode(digest).decode("ascii") + "'")
    return hashes


def _content_security_policy(dist: Path | None) -> str:
    """按**将要托管的那份** index.html 生成 CSP（内联脚本按哈希放行；没有则只有 'self'）。"""
    script_src = "'self'"
    if dist is not None:
        hashes = _inline_script_hashes(dist / "index.html")
        if hashes:
            script_src += " " + " ".join(hashes)
    return _CSP_BASE + f"; script-src {script_src}"


class SecurityHeadersMiddleware:
    """纯 ASGI 中间件：给所有 HTTP 响应补安全头。

    刻意不用 `BaseHTTPMiddleware`：它会再包一层 StreamingResponse，对 Range/媒体流
    （视频拖动、MJPEG）有副作用。这里只改 `http.response.start` 的 headers。

    `setdefault` 语义：内层已经设过的头不会被覆盖 —— `media_guard` 给
    `/media/outputs` 设的 `referrer-policy` 因此仍然生效。
    """

    def __init__(self, app, *, csp: str) -> None:
        self.app = app
        self._headers = {**_SECURITY_HEADERS, "Content-Security-Policy": csp}

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def _send(message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for key, value in self._headers.items():
                    headers.setdefault(key, value)
            await send(message)

        await self.app(scope, receive, _send)


def _resolve_frontend_dist(settings: Settings) -> Path | None:
    """选要托管的前端构建产物：单一构建产物 `vue-frontend/dist`。

    两者都不存在时**只告警、不抛异常**：后端接口仍然可用（开发时前端跑 Vite，
    Pi 上也可以先只跑 API）。`serve_frontend=false` 时返回 None。
    """
    if not settings.server.serve_frontend:
        return None
    root = settings.project_root / "vue-frontend"
    candidates = ("dist",)  # 单一构建产物：edge 只切运行期页面集合
    for name in candidates:
        path = root / name
        if not path.is_dir():
            continue
        if settings.server.edge_mode and name == "dist":
            logger.info("edge_mode=true：使用统一构建产物 dist（运行期按 __EDGE__ 收窄页面集合）")
        return path
    logger.warning(
        "serve_frontend=true 但找不到前端构建产物（尝试过 %s）：页面将不可用，接口仍正常。"
        "请先在 vue-frontend 下执行构建。",
        "、".join(f"vue-frontend/{name}" for name in candidates),
    )
    return None


async def _maintenance_loop(application: FastAPI) -> None:
    """后台维护：定期在线备份数据库，并按 `retention_days` 清理过期产物。

    周期来自 `storage.auto_backup_interval_hours`（<=0 关闭）。sqlite 与文件 IO 都是
    同步的，所以丢进 worker 线程跑；清理限量（`max_tasks=500`）—— 维护可以慢，
    但不能阻塞事件循环，也不能一次把 SD 卡删爆。
    """
    settings = application.state.settings
    interval_s = float(settings.storage.auto_backup_interval_hours) * 3600.0
    if interval_s <= 0:
        return
    interval_s = max(interval_s, 60.0)
    while True:
        await asyncio.sleep(interval_s)
        try:
            await asyncio.to_thread(_run_maintenance_once, settings)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 后台维护失败不能拖垮服务
            logger.warning("后台维护失败（下个周期重试）：%s", exc)


def _run_maintenance_once(settings: Settings) -> None:
    """在线备份 + 限量清理。在 `asyncio.to_thread` 里跑，避免阻塞事件循环。"""
    try:
        backup = backup_database(settings)
        logger.info(
            "后台维护：数据库已备份到 %s（%s 字节）", backup["path"], backup["bytes"]
        )
    except Exception as exc:  # noqa: BLE001 - 备份失败也要继续尝试清理
        logger.warning("后台维护：数据库备份失败：%s", exc)

    session = session_factory()()
    try:
        summary = purge_artifacts(settings, session, dry_run=False, max_tasks=500)
    finally:
        session.close()
    if not summary.get("enabled"):
        logger.info("后台维护：产物清理已关闭（retention_days<=0）")
        return
    logger.info(
        "后台维护完成：任务产物 %s 个、孤儿目录 %s 个、上传 %s 个，释放 %.1f MB（失败 %s 项）",
        summary["tasks"],
        summary["orphan_dirs"],
        summary["uploads"],
        summary["bytes"] / 1e6,
        summary.get("failed", 0),
    )


async def _sweep_stale_frames(app: FastAPI) -> None:
    """定期丢掉太久没更新的设备画面。

    正常情况下 `/ws/agent` 断开时就会 `hub.forget`，但**半开连接**
    （网线拔了、对端直接断电）不会触发断开事件，那一帧就会一直留在内存里，
    被当成"当前画面"发给后来的观众。这个清扫是那种情况下的兜底：
    **只丢内存里那一帧，数据库里的设备行不动** —— 网络断了而已，
    绑定关系、历史记录都不该受影响。
    """
    hub = app.state.frame_hub
    while True:
        await asyncio.sleep(_FRAME_SWEEP_INTERVAL_S)
        try:
            dropped = hub.evict_stale(_FRAME_MAX_AGE_S)
        except Exception as exc:  # noqa: BLE001 - 清扫失败不该拖垮这个循环
            logger.warning("清理过期画面失败：%s", exc)
            continue
        if dropped:
            logger.info("已清理 %d 台设备的过期画面：%s", len(dropped), dropped)


def _build_route_table(app: FastAPI) -> list[tuple[re.Pattern[str], set[str]]]:
    """从 OpenAPI 描述里建一张「路径正则 -> 允许的方法」表。

    为什么不用 `app.router.routes` 逐个匹配：本项目实测的
    Starlette 1.7 / FastAPI 0.143 里，`include_router` 之后
    `app.router.routes` 中**每个子路由只对应一个不透明的条目**
    （`path` 与 `path_regex` 都是 None），拿不到真实路径与方法，
    因此那条路走不通。OpenAPI 描述是稳定的公开契约，与内部实现解耦。
    """
    table: list[tuple[re.Pattern[str], set[str]]] = []
    try:
        spec = app.openapi()
    except Exception:  # noqa: BLE001 - 取不到描述时退化为"路径不存在"判断
        return table
    for path, operations in (spec.get("paths") or {}).items():
        pattern = re.compile("^" + re.sub(r"\{[^/}]+\}", "[^/]+", path) + "$")
        methods = {
            name.upper()
            for name in operations
            if name.lower() in ("get", "post", "put", "patch", "delete")
        }
        table.append((pattern, methods))
    return table


def _lookup_route(app: FastAPI, path: str) -> tuple[bool, set[str]]:
    """返回 (该路径是否存在于任何方法, 该路径允许的方法集合)。结果缓存在 app.state。"""
    table = getattr(app.state, "route_table", None)
    if table is None:
        table = _build_route_table(app)
        app.state.route_table = table
    for pattern, methods in table:
        if pattern.match(path):
            return True, methods
    return False, set()


def _reconcile_scenario_with_model(state: object) -> None:
    """启动时按默认权重的类别名校准生效场景。

    场景文件（label_map/species/alert_rules）是随仓库复制的工作副本，
    重新打包或换权重后可能和权重不同步（15 类害虫配 11 类病害标签）。
    这里在模型预加载成功后自愈：类别名与某个 profile 完全相等就切过去，
    否则只告警、不动现有文件（用户自上传的自定义权重属于这种情况）。
    """
    detector_service = getattr(state, "detector", None)
    if detector_service is None:
        return
    try:
        names = detector_service.names()
    except Exception as exc:  # noqa: BLE001 - 校准失败不能拖垮启动
        logger.warning("读取权重类别名失败，跳过场景校准：%s", exc)
        return
    ordered = [names[key] for key in sorted(names)]
    try:
        outcome = scenarios.reconcile_active_profile(ordered)
    except Exception as exc:  # noqa: BLE001 - 校准失败不能拖垮启动
        logger.warning("场景校准失败（沿用当前场景）：%s", exc)
        return
    if outcome.get("changed"):
        logger.warning(
            "生效场景与默认权重不一致：原 %s → 已按权重类别名(%s 类)切换为 %s（profile=%s）。"
            "原因通常是打包时 label_map/species 与 default_model 不同步。",
            outcome.get("previous"),
            outcome.get("class_count"),
            outcome.get("scenario"),
            outcome.get("profile"),
        )
        # 切换只换了 JSON 文件；库里的 Species 副本要重新播种，否则知识库仍是旧场景。
        # `app.state.session_factory` 是 sessionmaker（不是 Session），调用一次即得会话。
        maker = getattr(state, "session_factory", None)
        if maker is not None:
            session = maker()
            try:
                knowledge.seed_species(session)
            except Exception as exc:  # noqa: BLE001 - 播种失败不该阻止启动
                logger.warning("切换场景后重新播种物种失败：%s", exc)
            finally:
                session.close()
    elif outcome.get("matched"):
        logger.info(
            "场景与默认权重一致：%s（%s 类，profile=%s）",
            outcome.get("scenario"),
            outcome.get("class_count"),
            outcome.get("profile"),
        )
    else:
        logger.warning(
            "默认权重的类别名与任何场景 profile 都不匹配（%s 类），沿用当前场景 %s；"
            "自定义权重请在模型管理页确认标签映射。",
            outcome.get("class_count"),
            outcome.get("previous"),
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.ensure_dirs()
    # 前端产物只在这里解析一次：安全头里的 CSP 与 StaticFiles 挂载必须指向同一份
    # index.html（内联脚本的 sha256 依赖它）。
    frontend_dist = _resolve_frontend_dist(settings)
    csp = _content_security_policy(frontend_dist)
    # 场景数据（label_map/species/alert_rules/profiles）跟着配置走，
    # 不能各模块各自按代码位置拼路径 —— 测试与部署才会读到同一份。
    appdata.set_data_dir(settings.template_dir)

    # 启动时就把 JWT 密钥落定：resolved_jwt_secret 是惰性的（首个签发/校验时才生成），
    # 若等到并发请求时才创建，理论上两个请求可能各自生成一份。
    # 这里提前触发一次，让 .jwt_secret 的出现时机可预期。
    _ = settings.resolved_jwt_secret

    # 建库（幂等）。URL 已解析为绝对路径，不受启动目录影响。
    init_engine(settings.resolved_database_url)
    create_all()
    # 数据库里有账号口令哈希与设备令牌哈希：POSIX 下收成仅属主可读写
    if settings.sqlite_path is not None:
        harden_permissions(settings.sqlite_path)
    # 给**已经存在**的库补上模型里新加的可空列。缺列会让整行查询报
    # `no such column`，设备列表整个 500 —— 而这套系统是靠"拷文件夹 + 重启"
    # 部署的，不能指望有人先跑迁移脚本。见 db.add_missing_columns 的说明。
    add_missing_columns()
    # 轻量 schema 版本迁移：索引的增删必须对**已经存在的库**也生效（create_all 只补
    # 缺失的表/索引，不会删旧索引，也不保证新索引真的建出来了）。见 db.apply_migrations。
    try:
        applied = apply_migrations()
        if applied:
            logger.info("数据库 schema 迁移已应用到版本 %s", applied)
    except Exception as exc:  # noqa: BLE001 - 迁移失败要喊出来，但不该让服务起不来
        logger.error("数据库 schema 迁移失败：%s", exc)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        """启动/收尾本机摄像头定时抓拍。

        只在配置里启用时才启动；未启用（或没有摄像头）时服务照常运行，
        只是这一路不产生图像 —— 不该因为没插摄像头就让整个后端起不来。
        """
        service = getattr(application.state, "local_camera", None)
        agent = getattr(application.state, "agent", None)
        # 启用边缘代理时**不启动**本机定时抓拍：摄像头只有一个，
        # 两个调度器各抓各的会让同一帧推理两次、每个间隔产出两条任务。
        # 代理的抓拍循环就是那唯一的调度器，只是把结果发给了中心而不是本机。
        local_scheduler_active = settings.local_camera.enabled and not (
            agent is not None and agent.enabled
        )
        if service is not None and local_scheduler_active:
            try:
                service.start()
            except Exception as exc:  # noqa: BLE001 - 摄像头问题不能拖垮服务启动
                logger.warning("本机摄像头定时抓拍启动失败：%s", exc)

        if agent is not None and agent.enabled:
            try:
                agent.start()
            except Exception as exc:  # noqa: BLE001 - 代理起不来不能拖垮服务
                logger.warning("边缘代理启动失败：%s", exc)

        env_sampler = None
        if getattr(settings, "environment", None) and settings.environment.enabled:
            try:
                from app.services.environment import EnvironmentSampler

                env_sampler = EnvironmentSampler(settings, session_factory)
                env_sampler.start()
                logger.info(
                    "环境采样已启动：sensor=%s interval=%ss device=%s",
                    settings.environment.sensor,
                    settings.environment.sample_interval_s,
                    settings.environment.device_id,
                )
            except Exception as exc:  # noqa: BLE001 - 没传感器不能拖垮服务
                logger.warning("环境采样启动失败：%s", exc)

        # 设备画面的过期清扫（半开连接的兜底，见 _sweep_stale_frames）
        sweeper = asyncio.create_task(_sweep_stale_frames(application))

        # 启动清理：**默认什么都不删**。
        # 旧代码每次启动都无条件 purge，并用"当前库的 Task.id 集合"判断孤儿目录 ——
        # 曾因此在用空临时库启动时，把 outputs/ 下 16 个历史任务产物当成孤儿全删掉。
        # 现在必须显式打开 storage.purge_on_startup 才可能删，且默认只演练。
        if settings.storage.purge_on_startup:
            try:
                if settings.storage.backup_before_purge:
                    backup = backup_database(settings)
                    logger.info("启动清理前已备份数据库：%s", backup["path"])
                session = session_factory()()
                try:
                    summary = purge_artifacts(
                        settings, session, dry_run=bool(settings.storage.purge_dry_run)
                    )
                finally:
                    session.close()
                if summary.get("enabled") and (
                    summary["tasks"] or summary["orphan_dirs"] or summary["uploads"]
                ):
                    if summary.get("dry_run"):
                        logger.warning(
                            "启动清理**演练**（未删除）：将清任务产物 %s 个、孤儿目录 %s 个、"
                            "上传 %s 个，约 %.1f MB。确认数字无误后把 "
                            "storage.purge_dry_run 设为 false。",
                            summary["tasks"],
                            summary["orphan_dirs"],
                            summary["uploads"],
                            summary["bytes"] / 1e6,
                        )
                    else:
                        logger.info(
                            "启动清理完成：任务产物 %s 个、孤儿目录 %s 个、上传 %s 个，"
                            "释放 %.1f MB（失败 %s 项）",
                            summary["tasks"],
                            summary["orphan_dirs"],
                            summary["uploads"],
                            summary["bytes"] / 1e6,
                            summary.get("failed", 0),
                        )
                else:
                    logger.info("启动清理：没有需要清理的过期产物")
            except Exception as exc:  # noqa: BLE001 - 清理失败不影响启动
                logger.warning("启动清理失败（已忽略）：%s", exc)
        else:
            logger.info("启动清理已关闭（storage.purge_on_startup=false，这是安全默认）")

        # 无主数据（user_id/owner_id IS NULL）按"设备级数据"处理：所有登录账号可见
        # （典型来源是本机摄像头定时抓拍）。数量与预期不符时打印，便于发现漏写归属。
        try:
            session = session_factory()()
            try:
                unowned = warn_legacy_unowned(session)
            finally:
                session.close()
            if any(unowned.values()):
                logger.info(
                    "无主（设备级）数据统计：%s —— 按当前口径对所有登录账号可见；"
                    "若数量异常增长，检查是否有写库路径漏写 user_id/owner_id。",
                    unowned,
                )
        except Exception as exc:  # noqa: BLE001 - 检查失败不影响启动
            logger.warning("检查历史无主数据失败（已忽略）：%s", exc)

        # 后台维护：定期备份 + 按 retention_days 限量清理（<=0 时直接返回）。
        maintenance_task = asyncio.create_task(_maintenance_loop(application))

        try:
            yield
        finally:
            if maintenance_task is not None:
                maintenance_task.cancel()
                try:
                    await maintenance_task
                except (asyncio.CancelledError, Exception):  # noqa: BLE001 - 关停时不抛
                    pass
            sweeper.cancel()
            try:
                await sweeper
            except (asyncio.CancelledError, Exception):  # noqa: BLE001 - 关停时不抛
                pass
            if agent is not None:
                try:
                    agent.shutdown()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("边缘代理收尾失败：%s", exc)
            if env_sampler is not None:
                try:
                    env_sampler.stop()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("环境采样收尾失败：%s", exc)
            if service is not None:
                try:
                    service.shutdown()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("本机摄像头收尾失败：%s", exc)

    app = FastAPI(
        title="害虫与病虫害识别监测系统 API",
        version=__version__,
        lifespan=lifespan,
        description="MCU 采集 → 边缘推理 → 看板；三层共用同一套接口契约。",
    )
    app.state.settings = settings
    app.state.session_factory = session_factory()
    app.state.bg_jobs = set()          # 持有后台任务引用，防止被 GC 回收
    app.state.detector = DetectorService(settings)
    # 本机（树莓派）直连摄像头的定时抓拍。构造它不打开摄像头 ——
    # 只在真正抓拍时惰性打开，避免"没插摄像头就起不来服务"。
    app.state.local_camera = LocalCameraService(
        settings, app.state.session_factory, app.state.detector
    )
    # 边缘代理（只在 `agent.enabled` 时才真正启动，见 lifespan）。
    # 总是构造：`GET /api/system/agent` 未启用时也要能看一眼配置与硬件标识。
    # 构造它不会连网、不会开摄像头 —— 那些都发生在线程里。
    app.state.agent = EdgeAgentService(
        settings, app.state.detector, app.state.local_camera
    )
    # 流式会话配额：同时只允许 N 个（见 ws/detection.py 的说明）
    app.state.active_streams = 0
    app.state.stream_lock = asyncio.Lock()
    # 已绑定设备推上来的**最新一帧**，供网页以 MJPEG 观看（见 services/frame_hub.py）。
    # 纯内存、只留一帧：这是"看现场直播"，不是录像。
    # 必须在注册路由之前构造 —— routers/devices.py 与 ws/agent.py 都要读它。
    app.state.frame_hub = FrameHub()

    # 上次异常退出留下的 running/pending 任务标记为失败，否则前端进度条永远转圈
    try:
        reset_stale_tasks(app.state.session_factory)
    except Exception as exc:  # noqa: BLE001 - 清理失败不应阻止服务启动
        logger.warning("清理残留任务失败：%s", exc)

    if settings.inference.preload:
        try:
            app.state.detector.load()
            logger.info("已预加载模型：%s", settings.inference.default_model)
            _reconcile_scenario_with_model(app.state)
        except Exception as exc:  # noqa: BLE001 - 权重缺失也要能启动，便于先看接口
            logger.warning("预加载模型失败（可稍后在模型页手动选择）：%s", exc)

    # `/media/outputs` 的媒体票据闸门。**必须加在 CORSMiddleware 之前**：
    # `add_middleware` 是往栈顶插，后加的在外层 —— 这样 CORS 仍包在最外面，
    # 闸门回的 401 也能带上 CORS 头。否则浏览器只报 "CORS error"，
    # 真正的原因（票据过期）被藏起来，现场很难查。
    app.add_middleware(
        TaskMediaGuard,
        secret=settings.resolved_jwt_secret,
        algorithm=settings.auth.algorithm,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_DEV_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # 压缩放在最外层（最后 add 的在外层）：单端口模式下前端那 1.5MB 产物
    # 由 FastAPI 自己吐，不压缩的话 Pi 的百兆口首屏要多传几百 KB。
    # 阈值 1KB：更小的响应压缩收益不抵 CPU（Pi 的 CPU 留给推理）。
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # 安全响应头放最外层（最后 add 的在外层）：401/404/405、StaticFiles 的响应
    # 也会带上这些头。纯 ASGI 实现不缓冲媒体流；`setdefault` 不会覆盖内层已经
    # 设过的头（media_guard 给 /media/outputs 设的 referrer-policy 仍然生效）。
    app.add_middleware(SecurityHeadersMiddleware, csp=csp)

    @app.middleware("http")
    async def _request_id(request: Request, call_next):
        """给每个请求一个可追踪的 id：回显请求头里的，或新生成。"""
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = rid
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        """错误体统一为 {detail, error_code, request_id}，前端能直接弹提示。"""
        rid = getattr(request.state, "request_id", "-")
        body = {"detail": exc.detail, "error_code": f"HTTP_{exc.status_code}", "request_id": rid}
        return JSONResponse(body, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(405)
    async def _method_not_allowed(request: Request, exc: Exception):  # noqa: ARG001
        """把 405 的默认文案换成可执行的提示，并纠正"路径其实不存在"的情况。

        背景：SPA 回退路由只声明了 GET，因此**任何方法**打到不存在的路径时，
        Starlette 会认为"路径匹配了但方法不允许"，返回
        405 {"detail":"Method Not Allowed"}。这个提示会把人引向
        "方法用错了"的错误方向 —— 真机上就为此排查了很久
        （实际原因是前端某个请求漏了 /api 前缀）。

        这里用路由表本身判断路径是否真实存在：
        - 存在但方法不对 -> 405，并说明是哪个方法不支持
        - 路径根本不存在 -> 404，并提示去检查前缀/路径
        """
        path = request.url.path
        exists, allowed = _lookup_route(request.app, path)
        if exists:
            allow_text = "/".join(sorted(allowed)) or "其它方法"
            detail = f"该路径不支持 {request.method} 方法：{path}（该路径允许：{allow_text}）"
        else:
            detail = (
                f"接口不存在：{path}（请检查请求路径是否写错，"
                "例如前端漏了 /api 前缀、或多写了结尾斜杠）"
            )
        return JSONResponse(status_code=405 if exists else 404, content={"detail": detail})

    app.include_router(health_router.router, prefix="/api")
    app.include_router(auth_router.router, prefix="/api")
    app.include_router(models_router.router, prefix="/api")
    app.include_router(species_router.router, prefix="/api")
    app.include_router(detection_router.router, prefix="/api")
    app.include_router(tasks_router.router, prefix="/api")
    app.include_router(stats_router.router, prefix="/api")
    # 告警
    app.include_router(local_camera_router.router, prefix="/api")
    app.include_router(alerts_router.router, prefix="/api")
    app.include_router(environment_router.router, prefix="/api")
    # 绑定设备（账号下的树莓派）：配对码绑定、结果查询、实时画面。
    # 里面既有面向盒子的匿名接口，也有面向用户的登录接口，见该模块 docstring。
    app.include_router(devices_router.router, prefix="/api")
    app.include_router(audit_router.router, prefix="/api")
    # 主机状态（「设备状态」页）—— 与不鉴权的 /api/health 分开，见 routers/system.py
    app.include_router(system_router.router, prefix="/api")
    app.include_router(lora_router.router, prefix="/api")

    # WebSocket 不挂 /api 前缀：路径自带 /ws/detection、/ws/agent
    app.include_router(ws_detection.router)
    app.include_router(ws_agent.router)

    _mount_media(app, settings)
    _mount_frontend(app, settings, frontend_dist)
    return app


def _mount_media(app: FastAPI, settings: Settings) -> None:
    """把头像与检测产物以静态文件暴露给前端。

    两者待遇不同：头像是展示物，公开；检测产物是账号数据，由
    `media_guard.TaskMediaGuard` 在 ASGI 层验 `?mt=` 票据
    （挂载不经过 FastAPI 依赖，所以闸门只能做在中间件里 —— 见该模块的说明）。
    """
    avatars = settings.data_dir / "avatars"
    avatars.mkdir(parents=True, exist_ok=True)
    app.mount("/media/avatars", StaticFiles(directory=avatars), name="avatars")
    app.mount("/media/outputs", StaticFiles(directory=settings.abs_outputs_dir), name="outputs")


def _within(dist: Path, full_path: str) -> Path | None:
    """把 URL 路径映射成 dist 内的真实路径；越界一律返回 None。

    **必须校验，不能直接 `dist / full_path`**：`full_path` 整段来自 URL，
    `dist / "../../config.yaml"` 会逃出 dist，于是未授权就能读任意文件
    （实测 `GET /%2e%2e/%2e%2e/config.yaml` 曾返回 200 与真实内容）。
    Windows 上还有第二种逃逸：`dist / "C:/Windows/win.ini"` 会因为右操作数是
    绝对路径而**整体替换**掉左操作数，连 `..` 都不用。故统一走 resolve + 前缀校验，
    顺带把指向 dist 之外的符号链接也挡掉。
    """
    if not full_path:
        return None
    try:
        candidate = (dist / full_path).resolve()
    except (OSError, ValueError):
        # 非法路径（超长、含 NUL 等）：当作不存在，不要漏成 500
        return None
    return candidate if candidate.is_relative_to(dist) else None


class _HashedAssets(StaticFiles):
    """给带内容哈希的构建产物加长缓存头。

    Vite 产出的文件名形如 `DevicesView-gVxcuZDj.js` —— **内容变了文件名就变**，
    所以可以放心缓存一年（`immutable`），浏览器第二次进页面不再请求这些文件。
    `index.html` 不能用这条规则（它文件名不变、内容会变），所以它走 no-cache，
    见下面的 `_spa_headers()`。
    """

    def file_response(  # type: ignore[override]
        self, full_path, stat_result, scope, status_code: int = 200
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        return response


def _spa_headers() -> dict[str, str]:
    """首页/深链接：每次都要问一次。缓存住就会出现"发了新版但页面还是旧的"。"""
    return {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"}


def _mount_frontend(app: FastAPI, settings: Settings, dist: Path | None) -> None:
    """生产模式：同源托管前端构建产物，并做 SPA 回退。

    `dist` 已在 `create_app` 里解析过，这里复用，
    保证挂载的静态资源与安全头 CSP 里的内联脚本哈希来自同一份 index.html。
    `dist is None` 表示 `serve_frontend=false` 或产物缺失（已告警），直接跳过。
    """
    if dist is None:
        return
    dist_root = dist.resolve()

    assets = dist_root / "assets"
    if assets.is_dir():
        app.mount("/assets", _HashedAssets(directory=assets), name="assets")

    @app.get("/", include_in_schema=False)
    async def spa_root() -> FileResponse:
        """首页。**必须单独声明**，不能指望 `/{full_path:path}` 兜住它。

        `/` 确实会被下面那条兜底路由以空串命中，但 `_within()` 一律拒绝空路径
        （那是它挡越界的一部分），于是首页拿到 404 `{"detail":"页面不存在"}`。
        实测：`GET /` → 404，而 `GET /detect`、`GET /device/1` 都正常。

        开发时用 Vite（`:3000`）完全碰不到这里 —— **只有单端口模式会中招**，
        而树莓派上跑的正是单端口模式（盒子上没有 dev server），
        表现就是"打开 http://<Pi 的 IP>:8000 只看到 404"。
        """
        return FileResponse(dist_root / "index.html", headers=_spa_headers())

    @app.get("/__role.js", include_in_schema=False)
    async def role_js() -> Response:
        """运行期角色标记：前端据此选择页面集合（单一构建产物）。"""
        flag = "true" if settings.server.edge_mode else "false"
        return Response(
            f"window.__EDGE__={flag};",
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str, request: Request):  # noqa: ARG001
        if full_path.startswith(_API_PREFIXES):
            raise HTTPException(status_code=404, detail=f"接口不存在：/{full_path}")
        # 空路径（即 `/`）在这里也回首页：与上面显式的 `/` 路由互为兜底，
        # 免得将来路由匹配规则一变，首页又悄悄变成 404。
        candidate = _within(dist_root, full_path) if full_path else dist_root / "index.html"
        # 越界的路径不是"未知前端路由"，而是攻击尝试：直接 404，
        # 不要回退到 index.html 让它看起来像一次正常访问
        if candidate is None:
            raise HTTPException(status_code=404, detail="页面不存在")
        if candidate.is_file():
            return FileResponse(candidate, headers=_spa_headers())
        # 正常的 SPA 深链接（/device、/history… 磁盘上没有对应文件）交给前端路由
        return FileResponse(dist_root / "index.html", headers=_spa_headers())


def main() -> None:
    """`python -m app.main` 直接启动开发服务器。"""
    import uvicorn

    settings = load_settings()
    uvicorn.run(
        create_app(settings),
        host=settings.server.host,
        port=settings.server.port,
        reload=settings.server.reload,
    )


if __name__ == "__main__":
    main()
