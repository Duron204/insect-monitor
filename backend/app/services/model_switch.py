# -*- coding: utf-8 -*-
"""模型切换的共享流程：`POST /api/models/select` 与 WebSocket `select_model` 共用。

两处入口以前是两套实现：HTTP 走完整的「校验 → 门控 → 加载权重 → 切场景 →
播种知识库 → 写回 config.yaml」，WebSocket 只做 `detector.load`，于是从 WebSocket
切到另一个场景的权重会得到「新权重 + 旧 label_map / 旧物种 / 旧告警规则」。
这里把流程收拢到一处，两边不会再分叉。
"""
from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

from anyio import to_thread
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import ModelInfo
from . import knowledge, scenarios

logger = logging.getLogger(__name__)


class ModelSwitchError(Exception):
    """切换失败的可读原因；`status_code` 供 HTTP 层映射，`code` 供 WebSocket 错误码使用。"""

    def __init__(self, message: str, status_code: int = 400, *, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def role_for(settings: Settings) -> str:
    """本端模型库的身份：主机只认 pc 权重，树莓派只认 edge 权重。"""
    return "edge" if settings.server.edge_mode else "pc"


def is_visible_row(row: ModelInfo, settings: Settings) -> bool:
    """本端模型列表里是否该出现这一行。

    判据是"当前推理后端能不能加载"，不是"权重放在哪个目录"：
    - onnx 后端（默认轻量安装）→ 所有 .onnx 都列出来（含 weights/edge/ 下的）；
    - torch 后端 → 只列本端角色目录下的 .pt，避免用户点了才发现没有 torch。
    """
    if not row.exists:
        return False
    is_onnx = row.path.lower().endswith(".onnx")
    backend = str(settings.inference.backend or "").strip().lower()
    if backend == "onnx":
        return is_onnx
    if backend == "auto":
        # auto 按后缀挑后端：两种格式都可能加载（缺 torch 时 .pt 会给出安装提示）
        return True
    return (not is_onnx) and row.profile == role_for(settings)


def format_error_for(row: ModelInfo, settings: Settings) -> str | None:
    """格式与当前后端不符时返回可照做的提示；相符返回 None。"""
    is_onnx = row.path.lower().endswith(".onnx")
    backend = str(settings.inference.backend or "").strip().lower()
    if backend == "auto":
        # auto 会按后缀自动匹配后端，不存在"格式不符"
        return None
    if is_onnx and backend != "onnx":
        return (
            "该权重是 ONNX 格式，需要把 inference.backend 设为 onnx 才能加载"
            "（树莓派部署即如此；本机开发环境用 torch 时请选 .pt 权重）。"
        )
    if not is_onnx and backend == "onnx":
        return (
            "该权重是 torch（.pt）格式，当前 inference.backend=onnx 只能加载 .onnx；"
            "请换成本端的 ONNX 权重。"
        )
    return None


def check_selectable(row: ModelInfo | None, settings: Settings) -> None:
    """切换前的静态校验；不通过抛 `ModelSwitchError`。"""
    if row is None:
        raise ModelSwitchError("模型不存在", status_code=404, code="model_not_found")
    if not row.exists:
        raise ModelSwitchError(
            "该权重文件已不存在，请刷新模型列表", status_code=409, code="model_not_found"
        )
    error = format_error_for(row, settings)
    if error is not None:
        raise ModelSwitchError(error, status_code=400)
    if not is_visible_row(row, settings):
        role_zh = "主机端" if row.profile == "pc" else "树莓派端"
        raise ModelSwitchError(f"该权重属于{role_zh}，本端不提供。", status_code=403)


async def switch_to_model(
    *, settings: Settings, detector: Any, db: Session, row: ModelInfo
) -> Settings:
    """加载 `row` 对应的权重并同步场景/知识库/配置，返回更新后的 Settings。

    调用方应先 `check_selectable(row, settings)`；失败抛 `ModelSwitchError`。
    """
    # 场景 = 类别名表 + 物种说明 + 告警规则这三份文件。
    # 权重内嵌的类别名决定它属于哪个场景；切换模型时同步换掉这三份文件，
    # 否则 15 类虫害模型会被套上 8 类叶片病的名字（id 0-7 全错）。
    weight_path = settings.project_root / row.path
    target = row.scenario or scenarios.scenario_for_weight(weight_path)
    if target is None:
        raise ModelSwitchError(
            "识别不到该权重内嵌的类别名，无法判断它属于哪个场景（叶片病害/虫害）。"
        )
    previous = knowledge.active_scenario()
    # 记下切换前的权重，写回 config 失败时要能退回去：否则进程里是新模型、
    # 文件里是旧模型，下次重启就"莫名其妙变回旧模型"，排查成本极高。
    previous_rel = ""
    try:
        current_path = detector.info().get("model_path") if detector.loaded else None
        if current_path:
            previous_rel = (
                Path(current_path).resolve().relative_to(settings.project_root).as_posix()
            )
    except (ValueError, OSError):
        previous_rel = ""

    # 切换期间拦住新推理：先换标签再换权重会出现"旧权重 + 新标签"，
    # 每个类别 id 都会对应错的虫名。门内完成加载、换标签、播种知识库、写回配置；
    # 任何一步失败都恢复旧权重 + 旧标签后再放行。同一时刻只允许一路切换。
    if not detector.try_begin_model_switch():
        raise ModelSwitchError(
            "另一个模型切换正在进行中，请稍后重试", status_code=409, code="model_busy"
        )

    loaded_new = False

    async def _restore() -> None:
        """把运行态退回切换前：场景文件 → 知识库 → 权重（或卸载）。各步独立容错。

        先 rollback：上一个失败若是数据库异常，会话会处于 PendingRollback，
        不先回滚的话后面重新播种知识库会直接抛错被吞。
        """
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        try:
            if previous and previous != target:
                scenarios.switch_profile(previous)
        except Exception:  # noqa: BLE001 - 回滚失败只记日志，不掩盖原始错误
            logger.exception("模型切换回滚：还原场景 %s 失败", previous)
        try:
            if previous and previous != target:
                # 场景文件还原后，把知识库副本一并换回旧场景
                knowledge.seed_species(db)
        except Exception:  # noqa: BLE001
            logger.exception("模型切换回滚：重新播种知识库 %s 失败", previous)
        try:
            if previous_rel:
                await to_thread.run_sync(detector.load, previous_rel)
            elif loaded_new:
                # 切换前本来就没加载模型：把新权重也卸掉，避免"新权重 + 旧标签"
                detector.unload()
        except Exception:  # noqa: BLE001
            logger.exception("模型切换回滚：还原权重 %s 失败", previous_rel or "（未加载）")

    try:
        try:
            # 加载权重是阻塞操作（读盘 + 预热前向），放线程池避免卡住事件循环
            await to_thread.run_sync(detector.load, row.path)
            loaded_new = True
            scenarios.switch_profile(target)
            # 与场景切换放在同一个 try 里：播种失败时权重/场景要一起回滚，
            # 且必须抛 ModelSwitchError（否则 WS 侧会当成连接级异常直接断线）。
            knowledge.seed_species(db)
        except Exception as exc:  # noqa: BLE001 - 需要把失败原因原样告诉用户
            await _restore()
            raise ModelSwitchError(f"模型加载/场景切换失败：{exc}") from exc

        try:
            # 重启后仍用这个权重：default_model 写回当前进程加载的那份 config.yaml
            scenarios.persist_default_model(settings.config_file, row.path)
        except Exception as exc:  # noqa: BLE001 - 已加载成功，只是没记住
            # 写不进去就把运行态退回旧权重，保证"进程里跑的"和"文件里记的"一致
            await _restore()
            raise ModelSwitchError(
                f"无法写回 {settings.config_file.name}（{exc}），"
                "已退回原来的模型；请检查文件权限后重试。"
            ) from exc
    finally:
        detector.end_model_switch()

    return replace(settings, inference=replace(settings.inference, default_model=row.path))
