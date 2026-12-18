# -*- coding: utf-8 -*-
"""WebSocket 实时检测：`/ws/detection`。

**对原桌面端的 WebSocket 服务 的关键修正**：旧实现把 `current_task` / `stop_flag`
放在模块级全局变量里，第二个客户端一连入就会打断第一个的任务。
这里每个连接持有自己的 `DetectionSession`（跟踪器、参数、计数器全隔离），
并用应用内的计数锁限制**同时只允许 1 个流式会话**（本机单实例场景），
既避免 GPU 争抢，也避免多人同时推流把显存打满。

协议（首条必须是 auth）：
  客户端 -> 服务端
    {"type":"auth","token":"<JWT>"}
    {"type":"update_params","conf":0.25,"iou":0.5}
    {"type":"select_model","id":3}
    {"type":"frame","image":"<base64 jpeg>","seq":12}
    {"type":"stop"} / {"type":"ping"}
  服务端 -> 客户端
    {"type":"ready","user":{...},"detector":{...},"params":{...}}
    {"type":"frame_result", detections:[...], seq, frame_total, unique_objects, ...}
    {"type":"task_started"|"task_finished", ...}
    {"type":"pong"} / {"type":"error","code":"...","message":"..."}

刻意**不回传图片**：摄像头场景客户端本来就有原始帧，框在 canvas 上画即可，
相比旧实现的「收图 → 回图」双向 base64 往返，带宽降一个数量级。
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any

from anyio import to_thread
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..models import Detection as DetectionRow
from ..models import ModelInfo, Task, TaskMode, TaskStatus, User, utcnow
from ..security import decode_access_token
from ..services.alerts import evaluate_task_safe
from ..services.imaging import from_base64_image
from ..services.model_switch import (
    ModelSwitchError,
    check_selectable,
    switch_to_model,
)
from ..services.session import DetectionSession
from ..services.taskmeta import dump_counts

logger = logging.getLogger("insect.ws")
router = APIRouter()

_AUTH_TIMEOUT_S = 15.0
_CLOSE_AUTH_REQUIRED = 4401
_CLOSE_BAD_MESSAGE = 4400

#: 长连接建立后的复核间隔（秒）：登出/改密会让 token_version +1，已打开的连接
#: 也要在下一个周期内断开，不能靠握手时校验一次就永久有效。
_AUTH_RECHECK_S = 10.0

# 摄像头会话的框级明细抽样：每 N 帧记录一次，并设总行数上限。
# 摄像头 10fps 长时间开着，若每帧都写，几分钟就是几万行；
# 聚合计数单独存进 counts_json，因此抽样不会影响汇总数字。
CAMERA_RECORD_EVERY = 5
CAMERA_ROW_CAP = 20_000


def _create_camera_task(
    app: Any, user_id: int, conf: float, iou: float, source_name: str
) -> int:
    """为一次摄像头会话建任务，让它的结果也能进历史 / 看板 / 报告。"""
    db = app.state.session_factory()
    try:
        task = Task(
            mode=TaskMode.CAMERA,
            status=TaskStatus.RUNNING,
            source_name=source_name,
            user_id=user_id,
            conf=conf,
            iou=iou,
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        return task.id
    finally:
        db.close()


def _infer_frame_job(
    session: DetectionSession, image: Any
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """在 worker 线程里只做「推理 + 跟踪」，不碰数据库。

    worker 线程不持有 SQLAlchemy Session（Session 的事件循环线程约束），
    所以抽样落库单独拆成 `_record_camera_rows`，回到事件循环线程执行。
    跨线程传递的是纯 dict 列表，代价远小于让 ORM 跨线程。
    """
    return session.process(image)


def _record_camera_rows(
    app: Any,
    task_id: int,
    payload: list[dict[str, Any]],
    summary: dict[str, Any],
    state: dict[str, int],
) -> None:
    """按抽样把框级明细写库。只在事件循环线程调用。"""
    seq = int(summary["seq"])
    if seq % CAMERA_RECORD_EVERY != 0 or state.get("rows", 0) >= CAMERA_ROW_CAP:
        return
    db = app.state.session_factory()
    try:
        written = state.get("rows", 0)
        for det in payload:
            if written >= CAMERA_ROW_CAP:
                break
            bbox = det["bbox"]
            db.add(
                DetectionRow(
                    task_id=task_id,
                    frame_index=seq,
                    class_id=int(det["class_id"]),
                    class_name=str(det["class_name"]),
                    score=float(det["score"]),
                    x1=int(bbox[0]),
                    y1=int(bbox[1]),
                    x2=int(bbox[2]),
                    y2=int(bbox[3]),
                    track_id=det.get("track_id"),
                )
            )
            written += 1
        db.commit()
        state["rows"] = written
    finally:
        db.close()


def _finalize_camera_task(app: Any, task_id: int, session: DetectionSession) -> int:
    """会话结束：把累计统计写回任务表。返回命中的告警条数。"""
    db = app.state.session_factory()
    try:
        task = db.get(Task, task_id)
        if task is None:
            return 0
        task.status = TaskStatus.DONE
        task.frame_count = session.frame_index
        task.total_objects = session.total_objects
        task.unique_objects = session.unique_objects if session.tracking else 0
        task.counts_json = dump_counts(dict(session.class_total))
        task.duration_ms = int((time.time() - session.started_at) * 1000)
        task.finished_at = utcnow()
        db.commit()
        # 与其他模式保持一致：任务完成后评估一次告警规则
        return len(evaluate_task_safe(db, task))
    finally:
        db.close()


def _authenticate(token: str | None, app: Any) -> User | None:
    if not token:
        return None
    settings = app.state.settings
    try:
        # decode_access_token 而不是 decode_token：票据这类带 `purpose` 的令牌
        # 不能当登录态用（它按设计要进 query string，会泄漏）。见 security.py。
        payload = decode_access_token(
            token, settings.resolved_jwt_secret, settings.auth.algorithm
        )
        user_id = int(payload.get("sub", ""))
        token_tv = int(payload.get("tv", 0) or 0)
    except Exception:  # noqa: BLE001 - 令牌问题一律视为未认证
        return None
    db = app.state.session_factory()
    try:
        user = db.get(User, user_id)
        if user is None or not user.is_active:
            return None
        # 初始口令未改的账号与 HTTP 侧同口径：只允许改密/登出/看自己，不能开检测连接
        if bool(user.must_reset_password):
            return None
        # 与 deps.get_current_user 同一口径：登出后 token_version 自增，
        # 旧令牌（含其 tv）立即失效，不能靠长连接绕过去。
        if int(user.token_version or 0) != token_tv:
            return None
        return user
    finally:
        db.close()


def _session_still_valid(app: Any, user_id: int, token_version: int) -> bool:
    """长连接期间的轻量复核：账号仍启用、没被登出/改密吊销（tv 未变）。

    查询失败按"仍有效"处理：一次瞬时数据库错误不该把正在推流的页面踢下线。
    """
    db = app.state.session_factory()
    try:
        user = db.get(User, user_id)
        if user is None or not user.is_active or bool(user.must_reset_password):
            return False
        return int(user.token_version or 0) == token_version
    except Exception:  # noqa: BLE001
        return True
    finally:
        db.close()


async def _acquire_stream_slot(app: Any) -> bool:
    async with app.state.stream_lock:
        if app.state.active_streams >= app.state.settings.stream.max_sessions:
            return False
        app.state.active_streams += 1
        return True


async def _release_stream_slot(app: Any) -> None:
    async with app.state.stream_lock:
        app.state.active_streams = max(0, app.state.active_streams - 1)


async def _send_error(websocket: WebSocket, code: str, message: str) -> None:
    await websocket.send_json({"type": "error", "code": code, "message": message})


@router.websocket("/ws/detection")
async def detection_socket(websocket: WebSocket) -> None:
    # 树莓派没有实时预览（它是采集端，不是监控大屏），这条通道直接关掉；
    # 只关前端入口不够 —— 协议入口同样要封。
    if websocket.app.state.settings.server.edge_mode:
        await websocket.close(code=1008, reason="实时检测只在主机端提供")
        return
    await websocket.accept()
    app = websocket.app
    detector = app.state.detector
    settings = app.state.settings

    # ---------------------------------------------------------- 鉴权
    #
    # 刻意用 `receive()` 自己判消息类型，而不是 `receive_text()`：首帧若是**二进制**
    # （任何人不必持有令牌就能发），Starlette 的 `receive_text()` 会去取
    # `message["text"]` 抛 KeyError —— 未捕获的异常日志会刷屏，客户端也等不到
    # 约定好的 4400。与 ws/agent.py 的鉴权段保持同一写法。
    try:
        message = await asyncio.wait_for(websocket.receive(), timeout=_AUTH_TIMEOUT_S)
    except (asyncio.TimeoutError, WebSocketDisconnect):
        await websocket.close(code=_CLOSE_BAD_MESSAGE, reason="需要先发送 auth 消息")
        return
    if message.get("type") == "websocket.disconnect":
        return
    raw = message.get("text")
    if not raw:
        await websocket.close(code=_CLOSE_BAD_MESSAGE, reason="首条消息必须是 auth 文本帧")
        return
    try:
        first = json.loads(raw)
    except json.JSONDecodeError:
        await websocket.close(code=_CLOSE_BAD_MESSAGE, reason="需要先发送 auth 消息")
        return

    if not isinstance(first, dict) or first.get("type") != "auth":
        await _send_error(websocket, "auth_required", "首条消息必须是 auth")
        await websocket.close(code=_CLOSE_AUTH_REQUIRED)
        return

    # 鉴权只做一次 DB 读：留在事件循环线程（Session 不跨线程），
    # 一次主键查询的代价远小于把 ORM 对象丢进线程池再带回来。
    user = _authenticate(first.get("token"), app)
    if user is None:
        await _send_error(websocket, "unauthorized", "令牌无效或已过期")
        await websocket.close(code=_CLOSE_AUTH_REQUIRED)
        return

    await websocket.send_json(
        {
            "type": "ready",
            "user": {"id": user.id, "username": user.username},
            "detector": detector.info(),
            "params": detector.params(),
            "stream": {
                "target_fps": settings.stream.target_fps,
                "jpeg_quality": settings.stream.jpeg_quality,
                "max_sessions": settings.stream.max_sessions,
            },
        }
    )

    session: DetectionSession | None = None
    holds_slot = False
    # 摄像头会话对应的任务 id 与明细写入进度（抽样用）
    camera_task_id: int | None = None
    camera_state: dict[str, int] = {"rows": 0}
    # 长连接期间的会话复核：记下握手时的 token_version，定期比对
    auth_tv = int(getattr(user, "token_version", 0) or 0)
    next_auth_check = time.monotonic() + _AUTH_RECHECK_S
    # update_params 可能先于首帧到达：先记住**本连接**的选择，建会话时生效。
    # 不再写 detector 的全局默认值 —— 否则一个连的滑块会改掉其它连、
    # 以及之后所有 HTTP 上传的阈值（全局污染）。
    pending_conf: float | None = None
    pending_iou: float | None = None

    async def close_session(reason: str) -> None:
        nonlocal session, holds_slot, camera_task_id
        if session is not None:
            alerts = 0
            if camera_task_id is not None:
                alerts = _finalize_camera_task(app, camera_task_id, session)
            await websocket.send_json(
                {
                    "type": "task_finished",
                    "reason": reason,
                    "session_id": session.session_id,
                    "task_id": camera_task_id,
                    "frame_count": session.frame_index,
                    "total_objects": session.total_objects,
                    "unique_objects": session.unique_objects if session.tracking else None,
                    "alerts": alerts,
                    "elapsed_s": round(time.time() - session.started_at, 1),
                }
            )
            session = None
            camera_task_id = None
        if holds_slot:
            await _release_stream_slot(app)
            holds_slot = False

    try:
        while True:
            event = await websocket.receive()
            if event.get("type") == "websocket.disconnect":
                break
            if time.monotonic() >= next_auth_check:
                next_auth_check = time.monotonic() + _AUTH_RECHECK_S
                if not _session_still_valid(app, user.id, auth_tv):
                    await _send_error(websocket, "unauthorized", "登录状态已失效，请重新登录")
                    await websocket.close(code=_CLOSE_AUTH_REQUIRED)
                    break
            text = event.get("text")
            if text is None:
                await _send_error(websocket, "bad_message", "只接受文本 JSON 帧")
                continue
            try:
                message = json.loads(text)
            except json.JSONDecodeError:
                await _send_error(websocket, "bad_json", "消息不是合法 JSON")
                continue
            if not isinstance(message, dict):
                continue
            message_type = message.get("type")

            if message_type == "ping":
                await websocket.send_json({"type": "pong"})
                continue

            if message_type == "update_params":
                conf = message.get("conf")
                iou = message.get("iou")
                try:
                    new_conf = None if conf is None else min(max(float(conf), 0.0), 1.0)
                    new_iou = None if iou is None else min(max(float(iou), 0.0), 1.0)
                except (TypeError, ValueError):
                    await _send_error(websocket, "bad_params", "conf/iou 必须是 0~1 的数字")
                    continue
                if session is not None:
                    session.set_params(new_conf, new_iou)
                    use_conf, use_iou = session.conf, session.iou
                else:
                    # 会话还没建（首帧之前就拖了滑块）：只记本连接的选择，
                    # 建会话时用它初始化；不改全局 detector 默认值。
                    if new_conf is not None:
                        pending_conf = new_conf
                    if new_iou is not None:
                        pending_iou = new_iou
                    use_conf = pending_conf if pending_conf is not None else detector.conf
                    use_iou = pending_iou if pending_iou is not None else detector.iou
                await websocket.send_json(
                    {
                        "type": "params_updated",
                        "params": {"conf": use_conf, "iou": use_iou},
                    }
                )
                continue

            if message_type == "select_model":
                # 与 HTTP /api/models/select 走**同一条流程**（services/model_switch.py）：
                # 校验 → 权重重载 → 场景/知识库切换 → 写回 config，避免"新权重 + 旧标签"。
                try:
                    row_id = int(message.get("id"))
                except (TypeError, ValueError):
                    row_id = None
                if row_id is None:
                    await _send_error(websocket, "model_not_found", "模型不存在或文件已丢失")
                    continue
                db = app.state.session_factory()
                try:
                    row = db.get(ModelInfo, row_id)
                    current_settings = app.state.settings
                    try:
                        check_selectable(row, current_settings)
                        app.state.settings = await switch_to_model(
                            settings=current_settings, detector=detector, db=db, row=row
                        )
                    except ModelSwitchError as exc:
                        await _send_error(
                            websocket, exc.code or "model_load_failed", str(exc)
                        )
                        continue
                    if session is not None:
                        # 会话中途换模型：只清旧模型的跟踪轨迹与「类别 id → 名称」缓存，
                        # 保留累计帧号与计数（同一任务里已抽样的明细仍按原 frame_index）。
                        session.on_model_changed()
                finally:
                    db.close()
                await websocket.send_json(
                    {"type": "model_changed", "detector": detector.info()}
                )
                continue

            if message_type == "frame":
                if not detector.loaded:
                    await _send_error(websocket, "model_not_loaded", "模型尚未加载")
                    continue

                # base64 + imdecode 是纯 CPU：Pi 上一帧可达上百毫秒，
                # 必须离开事件循环，否则同一进程里所有 HTTP/WS 都被它卡住。
                image = await to_thread.run_sync(
                    from_base64_image, message.get("image") or ""
                )
                if image is None:
                    await _send_error(websocket, "bad_frame", "帧数据无法解码")
                    continue

                if session is None:
                    if not await _acquire_stream_slot(app):
                        await _send_error(
                            websocket,
                            "busy",
                            f"已有 {settings.stream.max_sessions} 个流式检测在进行中，请稍后重试",
                        )
                        continue
                    holds_slot = True
                    session = DetectionSession(
                        session_id=uuid.uuid4().hex[:12],
                        mode="camera",
                        detector=detector,
                        conf=pending_conf if pending_conf is not None else detector.conf,
                        iou=pending_iou if pending_iou is not None else detector.iou,
                        tracking=settings.tracking.enabled,
                        iou_thresh=settings.tracking.iou_thresh,
                        max_age=settings.tracking.max_age,
                        min_hits=int(getattr(settings.tracking, "min_hits", 2)),
                    )
                    # 建任务：否则摄像头的结果跑完就丢，进不了历史 / 看板 / 报告
                    # （一次插入，留在事件循环线程；不把 Session 带进线程池）
                    camera_task_id = _create_camera_task(
                        app,
                        user.id,
                        session.conf,
                        session.iou,
                        f"摄像头会话 {session.session_id}",
                    )
                    camera_state["rows"] = 0
                    await websocket.send_json(
                        {
                            "type": "task_started",
                            "session_id": session.session_id,
                            "task_id": camera_task_id,
                            "mode": "camera",
                        }
                    )

                detections, summary = await to_thread.run_sync(
                    _infer_frame_job, session, image
                )
                # 抽样落库回到事件循环线程：worker 线程不持有 SQLAlchemy Session
                _record_camera_rows(app, camera_task_id, detections, summary, camera_state)
                await websocket.send_json(
                    {"type": "frame_result", "detections": detections, **summary}
                )
                continue

            if message_type == "stop":
                await close_session("client_stop")
                continue

            if message_type == "reset":
                if session is not None:
                    session.reset()
                    await websocket.send_json({"type": "session_reset"})
                continue

            await _send_error(websocket, "unknown_type", f"未知消息类型：{message_type}")

    except WebSocketDisconnect:
        logger.info("WebSocket 客户端断开")
    except Exception as exc:  # noqa: BLE001 - 连接级异常不应影响其它连接
        logger.warning("WebSocket 会话异常：%s", exc)
    finally:
        # 客户端异常断线时不会走 stop，这里把任务收尾，避免留下永远 running 的记录
        if session is not None and camera_task_id is not None:
            try:
                _finalize_camera_task(app, camera_task_id, session)
            except Exception as exc:  # noqa: BLE001 - 收尾失败不应再抛
                logger.warning("收尾摄像头任务失败：%s", exc)
        if holds_slot:
            await _release_stream_slot(app)
