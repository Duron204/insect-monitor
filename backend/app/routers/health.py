# -*- coding: utf-8 -*-
"""健康检查。

刻意写成「对 app.state 宽容」：推理服务尚未挂载时也要能返回，
便于先验证 Web 骨架，再接入模型。
"""
from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, Request

from .. import __version__
from ..schemas import HealthOut
from ..services import knowledge
from ..services.detector import out_of_scope_policy, supported_classes

router = APIRouter(tags=["system"])

#: 绝对路径里的目录结构不该出现在一个**无鉴权**的公开接口里：现场机器的用户名、
#: 权重存放位置、盘符都可能从中读出来。fallback_reason 里常常夹着异常原文
#: （"No such file: D:\...\model.onnx"），一并打码。
_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s，,；;）)]*|/[^\s，,；;）)]+")


def _public_model_path(raw: object) -> str | None:
    """只回文件名（basename），不回绝对路径。"""
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    name = Path(text).name
    return name or None


def _short_fallback_reason(raw: object) -> str | None:
    """把回退原因压成一句：去掉路径、折叠空白、限制长度。"""
    if not raw:
        return None
    text = _PATH_RE.sub("<path>", " ".join(str(raw).split()))
    return text[:200] + ("…" if len(text) > 200 else "")


@router.get("/health", response_model=HealthOut)
def health(request: Request) -> HealthOut:
    settings = request.app.state.settings
    detector = getattr(request.app.state, "detector", None)

    if detector is None:
        return HealthOut(
            status="ok",
            version=__version__,
            device="unloaded",
            gpu_available=False,
            backend=settings.inference.backend,
            model_loaded=False,
            model_path=None,
            class_count=None,
            fallback_reason=None,
            # 能力边界不依赖模型是否加载（来自 label_map.json）
            supported_classes=supported_classes(),
            out_of_scope_policy=out_of_scope_policy(),
            edge_mode=bool(settings.server.edge_mode),
            active_scenario=knowledge.active_scenario(),
        )

    info = detector.info()
    return HealthOut(
        status="ok",
        version=__version__,
        device=info.get("device", "unknown"),
        gpu_available=bool(info.get("gpu_available", False)),
        # 取后端**实际**的名字（info() 的键是 name），而不是配置里的期望值 ——
        # 否则配了 onnx 却回退到 torch 时会谎报成 onnx，而部署时正是靠这个接口
        # 确认现场跑的到底是哪个后端。
        backend=info.get("name", settings.inference.backend),
        model_loaded=bool(info.get("loaded", False)),
        # 公开接口：只给权重文件名，绝对路径留在服务端日志里。
        model_path=_public_model_path(info.get("model_path")),
        class_count=info.get("num_classes"),
        fallback_reason=_short_fallback_reason(info.get("fallback_reason")),
        supported_classes=supported_classes(),
        out_of_scope_policy=out_of_scope_policy(),
        edge_mode=bool(settings.server.edge_mode),
        active_scenario=knowledge.active_scenario(),
    )
