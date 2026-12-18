# -*- coding: utf-8 -*-
"""检测接口：图片 / 批量（文件夹）/ 视频。

设计取舍（见实施计划 §3.4）：
- **图片与批量：同步返回，框由前端 canvas 叠加**，不把框烧进返回图。
  这样前端可以缩放/悬停/切换显示，传输量也更小；需要烧框版本时另有
  `annotated_url` 供下载与报告使用。
- **视频：转后台任务**，立即返回 `task_id`；进度从 `GET /api/tasks/{id}`
  或 WebSocket 订阅获取，避免长 HTTP 请求超时。
- 推理一律放线程池（`to_thread`），否则会阻塞事件循环 ——
  原桌面端的 WebSocket 服务 正是同步推理导致 stop 消息得不到及时处理。
"""
from __future__ import annotations

import asyncio
import logging
import time
from functools import partial
from pathlib import Path
from typing import Any

from anyio import to_thread
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from ..config import Settings
from ..deps import get_current_user, get_db, require_center
from ..models import Detection as DetectionRow
from ..models import Task, TaskMode, TaskStatus, User, utcnow
from ..schemas import (
    BatchDetectionOut,
    BatchItemOut,
    DetectionOut,
    ImageDetectionOut,
    ImageQualityOut,
    VideoAcceptedOut,
)
from ..services.alerts import evaluate_task_safe
from ..services.detector import DetectorService
from ..services.imaging import count_by_class, decode_image, draw_detections, save_image
from ..services.quality import coverage as coverage_metrics
from ..services.storage import (
    UploadTooLarge,
    read_upload_limited,
    save_upload_stream,
    sign_task_media,
    task_dir,
    url_for_output,
)
from ..services.taskmeta import detection_to_row_kwargs, dump_counts, mark_task_failed
from ..services.video import process_video_task

logger = logging.getLogger("insect")

router = APIRouter(prefix="/detection", tags=["detection"])


def _detector(request: Request) -> DetectorService:
    detector = getattr(request.app.state, "detector", None)
    if detector is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="推理服务未初始化"
        )
    return detector


def _resolve_thresholds(detector: DetectorService, conf: float | None, iou: float | None) -> tuple[float, float]:
    use_conf = detector.conf if conf is None else min(max(float(conf), 0.0), 1.0)
    use_iou = detector.iou if iou is None else min(max(float(iou), 0.0), 1.0)
    return use_conf, use_iou


async def _read_limited(file: UploadFile, settings: Settings) -> bytes:
    # 分块读、超限即停 —— **不能**先 read() 再比大小，那样内存早就吃完了。
    try:
        data = await read_upload_limited(file, settings.storage.max_upload_mb)
    except UploadTooLarge as exc:
        raise HTTPException(
            status_code=413,  # 直接用字面量：HTTP_413_* 常量名随 Starlette 版本变化
            detail=str(exc),
        ) from None
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="文件为空")
    return data


def _discard_upload(path: Path) -> None:
    """删掉已处理完的上传文件；失败只记日志，绝不影响任务结果。"""
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:  # pragma: no cover - 权限/占用等边缘情况
        logger.warning("删除上传文件失败：%s（%s）", path, exc)


def _save_single_media(directory: Path, image: Any, detections: list[Any]) -> None:
    """落盘原图与烧框图。cv2 编解码是纯 CPU（Pi 上一帧上百毫秒），
    只允许在线程池里调用。任一文件写失败（盘满/目录不可写）直接抛错。"""
    saved = save_image(directory / "original.jpg", image) and save_image(
        directory / "annotated.jpg", draw_detections(image, detections)
    )
    if not saved:
        raise OSError("保存检测产物失败（磁盘空间不足或输出目录不可写）")


def _process_batch_image(
    detector: DetectorService,
    agent: Any,
    data: bytes,
    directory: Path,
    stem: str,
    original_name: str,
    use_conf: float,
    use_iou: float,
) -> tuple[list[Any], Any, int, int, bool]:
    """批量里单张图的完整 CPU 路径：解码 → 推理 → 落盘两图 → 设备上报。

    整段都在 worker 线程里跑（含 `report_web_upload` 里的 JPEG 编码 + base64）：
    这些是这条链路上最重的部分，放进事件循环会让并发上传直接串行化。
    返回的全是纯数据（detections / result / 尺寸 / forwarded），
    不把 SQLAlchemy Session 或 ORM 对象带出线程。
    """
    image = decode_image(data)
    if image is None:
        raise ValueError("不是有效的图片文件")

    result = detector.infer(image, use_conf, use_iou)
    detections = result.detections
    saved = save_image(directory / f"{stem}_orig.jpg", image) and save_image(
        directory / f"{stem}_anno.jpg", draw_detections(image, detections)
    )
    if not saved:
        raise OSError("保存检测产物失败（磁盘空间不足或输出目录不可写）")

    forwarded = False
    if agent is not None:
        forwarded = agent.report_web_upload(
            image,
            detections,
            source_name=f"树莓派批量上传（{original_name}）",
            inference_ms=result.inference_ms,
            conf=use_conf,
            iou=use_iou,
        )
    height, width = image.shape[:2]
    return detections, result, width, height, forwarded


def _new_task(
    db: Session,
    *,
    mode: str,
    source_name: str | None,
    conf: float,
    iou: float,
    user: User,
    total_frames: int | None = None,
) -> Task:
    task = Task(
        mode=mode,
        status=TaskStatus.RUNNING,
        source_name=source_name,
        conf=conf,
        iou=iou,
        user_id=user.id,
        total_frames=total_frames,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _mark_task_failed(db: Session, task_id: int, error: str) -> None:
    """把卡在 RUNNING 的任务落成 FAILED（失败路径专用，自身出错只记日志）。

    判据在 `taskmeta.mark_task_failed`（已 DONE 不改写）；以前单图/批量检测中途
    抛异常（模型未加载、盘满、写库失败）时，任务行会一直停在 running。
    """
    try:
        db.rollback()
        if mark_task_failed(db, task_id, error):
            db.commit()
        else:
            db.rollback()
    except Exception:  # noqa: BLE001 - 兜底失败不能盖住原始异常
        logger.exception("标记任务 %s 失败时出错", task_id)
        db.rollback()


# ---------------------------------------------------------------- 单图
@router.post("/image", response_model=ImageDetectionOut)
async def detect_image(
    request: Request,
    file: UploadFile = File(...),
    conf: float | None = Form(None),
    iou: float | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImageDetectionOut:
    settings: Settings = request.app.state.settings
    detector = _detector(request)

    data = await _read_limited(file, settings)
    # 解码是纯 CPU（cv2，Pi 上单帧可达 100ms+）：必须离开事件循环，
    # 否则同一进程里所有其它请求都排在它后面。
    image = await to_thread.run_sync(decode_image, data)
    if image is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="不是有效的图片文件（支持 jpg/jpeg/png/bmp/webp）",
        )

    use_conf, use_iou = _resolve_thresholds(detector, conf, iou)
    task = _new_task(
        db,
        mode=TaskMode.IMAGE,
        source_name=file.filename,
        conf=use_conf,
        iou=use_iou,
        user=user,
        total_frames=1,
    )

    started = time.perf_counter()
    try:
        result = await to_thread.run_sync(lambda: detector.infer(image, use_conf, use_iou))
        detections = result.detections

        directory = task_dir(settings, task.id)
        # 原图 + 烧框图两次 cv2 编码落盘，同样只在线程池里做
        await to_thread.run_sync(_save_single_media, directory, image, detections)

        for det in detections:
            db.add(DetectionRow(**detection_to_row_kwargs(det, task.id, 1)))

        counts = count_by_class(detections)
        height, width = image.shape[:2]
        coverage_value, coverage_level = coverage_metrics(detections, width, height)

        task.status = TaskStatus.DONE
        task.frame_count = 1
        task.total_objects = len(detections)
        # 单张图像内每个框都是独立个体，去重数即框数
        task.unique_objects = len(detections)
        task.counts_json = dump_counts(counts)
        task.duration_ms = int((time.perf_counter() - started) * 1000)
        task.result_image_path = url_for_output(task.id, "annotated.jpg")
        task.finished_at = utcnow()
        db.commit()
        # 与设备上报路径保持一致：任务完成后评估一次告警规则
        evaluate_task_safe(db, task)

        # 统一链路：Pi 上的网页上传也走设备上报队列，让中心看到同一条结果。
        # 中心机 agent.enabled=false，report_web_upload 会直接返回 False。
        forwarded = False
        agent = getattr(request.app.state, "agent", None)
        if agent is not None:
            # report_web_upload 里要整帧 JPEG 编码 + base64（同步、重），丢线程池；
            # 此时 DB 事务已 commit，线程里不碰 Session。
            forwarded = await to_thread.run_sync(
                partial(
                    agent.report_web_upload,
                    image,
                    detections,
                    source_name=f"树莓派网页上传（{file.filename or 'image'}）",
                    inference_ms=result.inference_ms,
                    conf=use_conf,
                    iou=use_iou,
                )
            )

        # 库里的 `result_image_path` 仍是裸地址（见 storage.py），只有**回给浏览器**的
        # 地址才带票据 —— 这是上传后立刻回显的那两张图，漏签就是破图。
        return ImageDetectionOut(
            task_id=task.id,
            image_url=sign_task_media(
                url_for_output(task.id, "original.jpg"),
                task_id=task.id, user_id=user.id, settings=settings,
            ),
            annotated_url=sign_task_media(
                url_for_output(task.id, "annotated.jpg"),
                task_id=task.id, user_id=user.id, settings=settings,
            ),
            width=width,
            height=height,
            detections=[DetectionOut(**det.to_dict()) for det in detections],
            counts=counts,
            frame_total=len(detections),
            unique_objects=len(detections),
            inference_ms=round(result.inference_ms, 2),
            quality=result.quality,
            coverage=coverage_value,
            coverage_level=coverage_level,
            forwarded=forwarded,
        )
    except HTTPException:
        _mark_task_failed(db, task.id, "单图检测请求被中断")
        raise
    except Exception as exc:  # noqa: BLE001 - 失败也要把任务落成 FAILED，不能卡在 RUNNING
        logger.exception("单图检测失败：task=%s", task.id)
        _mark_task_failed(db, task.id, f"{type(exc).__name__}: {exc}")
        raise HTTPException(status_code=500, detail=f"检测失败：{exc}") from exc


# ---------------------------------------------------------------- 批量（文件夹）
@router.post("/batch", response_model=BatchDetectionOut)
async def detect_batch(
    request: Request,
    files: list[UploadFile] = File(...),
    conf: float | None = Form(None),
    iou: float | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BatchDetectionOut:
    settings: Settings = request.app.state.settings
    detector = _detector(request)

    if not files:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="未收到任何文件")
    if len(files) > settings.storage.max_batch_files:
        raise HTTPException(
            status_code=413,  # 直接用字面量：HTTP_413_* 常量名随 Starlette 版本变化
            detail=f"单次最多 {settings.storage.max_batch_files} 个文件",
        )

    use_conf, use_iou = _resolve_thresholds(detector, conf, iou)
    task = _new_task(
        db,
        mode=TaskMode.FOLDER,
        source_name=f"{len(files)} 个文件",
        conf=use_conf,
        iou=use_iou,
        user=user,
        total_frames=len(files),
    )

    started = time.perf_counter()
    try:
        directory = task_dir(settings, task.id) / "batch"
        directory.mkdir(parents=True, exist_ok=True)
    except Exception as exc:  # noqa: BLE001 - 初始化失败也要把任务落成 FAILED
        logger.exception("批量检测目录创建失败：task=%s", task.id)
        _mark_task_failed(db, task.id, f"{type(exc).__name__}: {exc}")
        raise HTTPException(status_code=500, detail=f"批量检测初始化失败：{exc}") from exc

    items: list[BatchItemOut] = []
    aggregate: dict[str, int] = {}
    total_objects = 0
    succeeded = 0
    failed = 0
    agent = getattr(request.app.state, "agent", None)

    for index, upload in enumerate(files):
        original_name = upload.filename or f"file_{index}"
        entry = BatchItemOut(filename=original_name)
        try:
            # 同样分块读：一张超限的图不该先把内存吃光再报错。
            # `UploadTooLarge` 是 `ValueError`，由下面那个 `except Exception` 接住，
            # 错误文本与原来逐字一致。
            data = await read_upload_limited(upload, settings.storage.max_upload_mb)
            if not data:
                raise ValueError("文件为空")

            stem = f"{index:03d}_{Path(original_name).stem[:40] or 'image'}"
            # 解码 + 推理 + 两图落盘 + 设备上报（含 JPEG/base64）整段在 worker
            # 线程；返回纯数据，DB 写入仍在下面的事件循环线程里做。
            detections, result, width, height, forwarded = await to_thread.run_sync(
                partial(
                    _process_batch_image,
                    detector,
                    agent,
                    data,
                    directory,
                    stem,
                    original_name,
                    use_conf,
                    use_iou,
                )
            )

            for det in detections:
                db.add(DetectionRow(**detection_to_row_kwargs(det, task.id, index + 1)))

            counts = count_by_class(detections)
            for name, value in counts.items():
                aggregate[name] = aggregate.get(name, 0) + value
            total_objects += len(detections)

            coverage_value, coverage_level = coverage_metrics(detections, width, height)
            # 嵌套路径（`batch/...`）同样由媒体闸门按第一段任务号鉴权，
            # 票据只看任务、不看文件层级 —— 见 media_guard.py。
            entry.image_url = sign_task_media(
                url_for_output(task.id, f"batch/{stem}_orig.jpg"),
                task_id=task.id, user_id=user.id, settings=settings,
            )
            entry.width = width
            entry.height = height
            entry.detections = [DetectionOut(**det.to_dict()) for det in detections]
            entry.counts = counts
            entry.frame_total = len(detections)
            entry.inference_ms = round(result.inference_ms, 2)
            # 显式构造模型：直接赋 dict 会绕过校验，序列化时触发
            # PydanticSerializationUnexpectedValue，而且前端拿到的是裸 dict。
            entry.quality = ImageQualityOut(**result.quality) if result.quality else None
            entry.coverage = coverage_value
            entry.coverage_level = coverage_level
            # 设备上报已在 worker 线程里完成（见 _process_batch_image）
            entry.forwarded = forwarded
            succeeded += 1
        except Exception as exc:  # noqa: BLE001 - 单张失败不应中断整批
            entry.error = str(exc)
            failed += 1
        items.append(entry)

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    try:
        task.frame_count = len(files)
        task.total_objects = total_objects
        task.unique_objects = total_objects  # 每张图独立，不做跨图跟踪
        task.counts_json = dump_counts(aggregate)
        task.duration_ms = elapsed_ms
        task.finished_at = utcnow()
        task.status = TaskStatus.DONE if succeeded else TaskStatus.FAILED
        if failed:
            task.error = f"{failed} 个文件处理失败"
        db.commit()
        evaluate_task_safe(db, task)
    except Exception as exc:  # noqa: BLE001 - 落库失败也要把任务标成 FAILED
        logger.exception("批量检测落库失败：task=%s", task.id)
        _mark_task_failed(db, task.id, f"{type(exc).__name__}: {exc}")
        raise HTTPException(status_code=500, detail=f"批量检测收尾失败：{exc}") from exc

    return BatchDetectionOut(
        task_id=task.id,
        total=len(files),
        succeeded=succeeded,
        failed=failed,
        total_objects=total_objects,
        counts=aggregate,
        items=items,
        elapsed_ms=elapsed_ms,
    )


# ---------------------------------------------------------------- 视频
@router.post(
    "/video",
    response_model=VideoAcceptedOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_center)],
)
async def detect_video(
    request: Request,
    file: UploadFile = File(...),
    conf: float | None = Form(None),
    iou: float | None = Form(None),
    stride: int = Form(1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> VideoAcceptedOut:
    settings: Settings = request.app.state.settings
    detector = _detector(request)

    # 边读边写：不再把整段视频读进内存（500MB 上传曾足以把 1GB 树莓派拖进 swap）。
    try:
        saved_path = await save_upload_stream(settings, file.filename, file)
    except UploadTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from None
    if saved_path.stat().st_size == 0:
        _discard_upload(saved_path)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="文件为空")

    use_conf, use_iou = _resolve_thresholds(detector, conf, iou)
    task = _new_task(
        db,
        mode=TaskMode.VIDEO,
        source_name=file.filename,
        conf=use_conf,
        iou=use_iou,
        user=user,
    )

    # 后台执行。必须持有返回的 asyncio.Task 引用，否则可能被 GC 回收导致任务半途消失。
    job = asyncio.create_task(
        to_thread.run_sync(
            partial(
                process_video_task,
                session_factory=request.app.state.session_factory,
                settings=settings,
                detector=detector,
                task_id=task.id,
                video_path=saved_path,
                conf=use_conf,
                iou=use_iou,
                stride=max(1, int(stride)),
            )
        )
    )
    jobs: set[Any] = request.app.state.bg_jobs
    jobs.add(job)
    job.add_done_callback(jobs.discard)
    # 上传的原始视频处理完就删。此前 `storage.keep_uploads` 从未被读取，
    # 于是**一个 500MB 的视频会在树莓派上永久占 500MB**。
    # 上传目录不对外暴露（/media 只挂 avatars 与 outputs）、source_path 也无处读取，
    # 所以删除是安全的。
    if not settings.storage.keep_uploads:
        job.add_done_callback(lambda _job, path=saved_path: _discard_upload(path))

    return VideoAcceptedOut(
        task_id=task.id,
        status=task.status,
        source_name=task.source_name or "",
        total_frames=0,
    )
