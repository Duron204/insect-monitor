"""设备上报落库失败/重试与告警旁路回归。

关键不变量：
- 落库失败时任务落 FAILED、释放 (device_id, seq) 占位，同一 seq 立刻重试能成功
  （否则代理 1 秒后的重试会撞 60 秒租约拿到 409，并被当成永久拒绝移进 dead/）；
- 告警评估是旁路：评估失败不能把已 DONE 的任务改写，也不能阻塞幂等台账回填。
"""
from __future__ import annotations

import base64
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.config import DatabaseConfig, InferenceConfig, ServerConfig, Settings
from app.main import create_app
from app.models import Device, DeviceIngest, DeviceStatus, Task, TaskStatus, utcnow
from app.schemas import DeviceTaskIn
from app.services import device_ingest as ingest_mod


def _jpeg_b64() -> str:
    ok, buf = cv2.imencode(".jpg", np.zeros((16, 16, 3), dtype=np.uint8))
    assert ok
    return base64.b64encode(buf.tobytes()).decode("ascii")


@pytest.fixture()
def ctx(tmp_path: Path):
    settings = Settings(
        project_root=tmp_path,
        config_file=tmp_path / "config.yaml",
        data_dir=tmp_path / "runtime-data",
        template_dir=tmp_path / "scene",
        server=ServerConfig(serve_frontend=False),
        database=DatabaseConfig(url=f"sqlite:///{(tmp_path / 'app.db').as_posix()}"),
        inference=InferenceConfig(preload=False),
    )
    app = create_app(settings)
    db = app.state.session_factory()
    dev = Device(hardware_id="hw-ingest-test", name="box", status=DeviceStatus.ACTIVE)
    db.add(dev)
    db.commit()
    db.refresh(dev)
    try:
        yield settings, db, dev
    finally:
        db.close()


def _payload(seq: int) -> DeviceTaskIn:
    return DeviceTaskIn(
        seq=seq, image_base64=_jpeg_b64(), detections=[], conf=0.25, iou=0.5
    )


def test_persist_failure_marks_failed_releases_claim_and_retry_succeeds(ctx, monkeypatch) -> None:
    settings, db, dev = ctx
    payload = _payload(5)
    real_persist = ingest_mod.persist_frame_task

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(ingest_mod, "persist_frame_task", boom)
    with pytest.raises(HTTPException) as ei:
        ingest_mod.ingest_device_task(db, settings, dev, payload)
    assert ei.value.status_code == 500

    db.expire_all()
    claim = db.scalars(
        select(DeviceIngest).where(DeviceIngest.device_id == dev.id, DeviceIngest.seq == 5)
    ).first()
    assert claim is None, "失败后必须释放 seq 占位，否则代理的自动重试会拿到 409"
    failed = (
        db.query(Task).filter(Task.device_id == dev.id).order_by(Task.id.desc()).first()
    )
    assert failed is not None and failed.status == TaskStatus.FAILED

    # 故障恢复后同一 seq 立刻重试：不应撞租约（409），而是正常落库
    monkeypatch.setattr(ingest_mod, "persist_frame_task", real_persist)
    out = ingest_mod.ingest_device_task(db, settings, dev, payload)
    assert out.duplicate is False
    assert out.task_id != failed.id
    # 再发一次才走幂等
    again = ingest_mod.ingest_device_task(db, settings, dev, payload)
    assert again.duplicate is True and again.task_id == out.task_id


def test_evaluate_failure_is_side_channel_only(ctx, monkeypatch) -> None:
    settings, db, dev = ctx
    payload = _payload(8)

    def boom(*args, **kwargs):
        raise RuntimeError("alert rules broken")

    monkeypatch.setattr("app.services.alerts.evaluate_task", boom)
    out = ingest_mod.ingest_device_task(db, settings, dev, payload)
    db.expire_all()
    task = db.get(Task, out.task_id)
    assert task is not None and task.status == TaskStatus.DONE
    # 台账照常回填：同一 seq 再来一次是 duplicate，不会重复建任务
    again = ingest_mod.ingest_device_task(db, settings, dev, payload)
    assert again.duplicate is True and again.task_id == out.task_id


def test_exception_after_done_commit_keeps_done_and_backfills_ledger(ctx, monkeypatch) -> None:
    """极罕见：任务已 commit 为 DONE 后才抛异常。不能把它改回 FAILED，也不能释放占位
    （否则重试会再建一条重复任务），而应回填台账让重试拿到 duplicate。"""
    settings, db, dev = ctx
    payload = _payload(9)

    def commit_then_raise(db_arg, settings_arg, task, frame, detections, inference_ms):
        task.status = TaskStatus.DONE
        task.frame_count = 1
        task.finished_at = utcnow()
        db_arg.commit()
        raise OSError("boom after commit")

    monkeypatch.setattr(ingest_mod, "persist_frame_task", commit_then_raise)
    with pytest.raises(HTTPException) as ei:
        ingest_mod.ingest_device_task(db, settings, dev, payload)
    assert ei.value.status_code == 500

    db.expire_all()
    task = (
        db.query(Task).filter(Task.device_id == dev.id).order_by(Task.id.desc()).first()
    )
    assert task is not None and task.status == TaskStatus.DONE
    ledger = db.scalars(
        select(DeviceIngest).where(DeviceIngest.device_id == dev.id, DeviceIngest.seq == 9)
    ).first()
    assert ledger is not None and ledger.task_id == task.id

    monkeypatch.undo()
    again = ingest_mod.ingest_device_task(db, settings, dev, payload)
    assert again.duplicate is True and again.task_id == task.id
