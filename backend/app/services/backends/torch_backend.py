# -*- coding: utf-8 -*-
"""PyTorch / ultralytics 推理后端（PC 与 Jetson 用）。

相对于原桌面端的检测封装，这里只保留两处修正：

1. **参数靠巧合生效**：旧实现把 `self.params` 指向模块级 `ini_params` 同一个 dict，
   而 `predict()` 用的是 `ini_params` —— 外部一旦传入自定义参数就静默失效。
   这里 conf/iou 一律由调用方显式传入，不依赖任何共享可变状态。
2. **不依赖 GUI**：Web 后端进程不应拖入 GUI 依赖。

同时**不依赖任何 GUI 框架**：Web 后端进程不应拖入 GUI 依赖，
热力图也自己实现（复用推理时捕获的激活，不额外做一次前向）。
"""
from __future__ import annotations

import time
from typing import Any

import numpy as np

from .base import BackendUnavailableError, Detection, InferenceResult

def resolve_torch_device(preference: str = "auto") -> str:
    """把配置里的 auto/cuda:0/cpu 解析成 ultralytics 可用的设备字符串。"""
    try:
        import torch
    except ImportError as exc:  # pragma: no cover
        raise BackendUnavailableError("未安装 torch") from exc

    pref = (preference or "auto").strip().lower()
    if pref in ("cpu",):
        return "cpu"
    if pref.startswith("cuda"):
        if not torch.cuda.is_available():
            # 明确要求 GPU 但不可用：退回 CPU，而不是直接崩
            return "cpu"
        return "cuda:0" if pref == "cuda" else pref
    return "cuda:0" if torch.cuda.is_available() else "cpu"


class TorchBackend:
    """基于 ultralytics YOLO 的推理后端。"""

    name = "torch"

    def __init__(self) -> None:
        self._model: Any = None
        self._loaded = False
        self.model_path: str | None = None
        self.device: str = "cpu"
        self.imgsz: int = 640
        self.names: dict[int, str] = {}

    # ---------------------------------------------------------------- 加载
    def load(self, model_path: str, device: str = "auto", imgsz: int = 640) -> None:
        try:
            from ultralytics import YOLO
        except ImportError as exc:
            raise BackendUnavailableError("未安装 ultralytics，无法使用 TorchBackend") from exc

        self.device = resolve_torch_device(device)
        self.imgsz = int(imgsz)
        try:
            self._model = YOLO(model_path)
        except Exception as exc:
            raise BackendUnavailableError(f"加载权重失败：{model_path} ({exc})") from exc

        raw_names = getattr(self._model, "names", None) or {}
        self.names = {int(k): str(v) for k, v in dict(raw_names).items()}
        self.model_path = model_path
        self._loaded = True

        self.warmup()

    def warmup(self) -> None:
        """用一张空图跑一次完整前向，避免首帧耗时异常。"""
        if self._model is None:
            return
        blank = np.zeros((self.imgsz, self.imgsz, 3), dtype=np.uint8)
        self._model.predict(
            source=blank,
            imgsz=self.imgsz,
            device=self.device,
            verbose=False,
        )

    # ---------------------------------------------------------------- 推理
    def infer(
        self,
        bgr: np.ndarray,
        conf: float,
        iou: float,
        max_det: int = 300,
    ) -> InferenceResult:
        if not self._loaded or self._model is None:
            raise BackendUnavailableError("模型尚未加载")

        started = time.perf_counter()
        results = self._model.predict(
            source=bgr,
            conf=float(conf),
            iou=float(iou),
            imgsz=self.imgsz,
            device=self.device,
            max_det=int(max_det),
            verbose=False,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000.0

        detections: list[Detection] = []
        if results:
            boxes = getattr(results[0], "boxes", None)
            if boxes is not None and len(boxes) > 0:
                xyxy = boxes.xyxy.cpu().numpy()
                classes = boxes.cls.cpu().numpy().astype(int)
                scores = boxes.conf.cpu().numpy()
                for box, class_id, score in zip(xyxy, classes, scores):
                    x1, y1, x2, y2 = (int(v) for v in box[:4])
                    detections.append(
                        Detection(
                            class_id=int(class_id),
                            class_name=self.names.get(int(class_id), str(class_id)),
                            score=float(score),
                            bbox=(x1, y1, x2, y2),
                        )
                    )

        return InferenceResult(detections=detections, inference_ms=elapsed_ms)

    # ---------------------------------------------------------------- 信息
    def info(self) -> dict[str, Any]:
        gpu_available = False
        try:
            import torch

            gpu_available = bool(torch.cuda.is_available())
        except ImportError:  # pragma: no cover
            pass
        return {
            "name": self.name,
            "device": self.device,
            "gpu_available": gpu_available,
            "loaded": self._loaded,
            "model_path": self.model_path,
            "num_classes": len(self.names),
        }
