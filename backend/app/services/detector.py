# -*- coding: utf-8 -*-
"""推理服务编排层。

职责：
- 按 `config.yaml` 选择并持有推理后端（换平台只改一行配置）
- 持有当前 conf/iou 参数，并**显式传给后端**（不再依赖共享可变 dict 的巧合）
- 用 `label_map.json` 补全中文类别名（类别命名是业务概念，不散落到各后端）
- 提供线程安全的推理入口

关于线程：推理是阻塞的（CPU/GPU 都在等），调用方应放到线程池执行，
这里只用一把 `RLock` 串行化设备访问 —— 本机单实例下串行即最优，
也避免多请求并发抢 GPU 导致显存抖动。
"""
from __future__ import annotations

import json
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from ..config import Settings
from . import appdata
from .backends.base import BackendUnavailableError, InferenceResult
from .quality import assess as assess_quality


# ---------------------------------------------------------------- 类别映射
@lru_cache(maxsize=1)
def _label_data() -> tuple[dict[int, str], dict[str, str]]:
    """返回 (按 class_id 索引的中文名, 按英文名小写索引的中文名)。"""
    by_id: dict[int, str] = {}
    by_en: dict[str, str] = {}
    path = appdata.data_dir() / "label_map.json"
    if not path.exists():
        return by_id, by_en
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return by_id, by_en
    for item in raw.get("classes", []):
        try:
            class_id = int(item["class_id"])
        except (KeyError, TypeError, ValueError):
            continue
        en = str(item.get("en", "")).strip()
        zh = str(item.get("zh") or en).strip()
        by_id[class_id] = zh
        if en:
            by_en[en.lower()] = zh
    return by_id, by_en


def reset_labels() -> None:
    """清空类别映射缓存。切换场景后必须调用，否则中文名仍是旧场景的。"""
    _label_data.cache_clear()


def zh_name_for(class_id: int, class_name: str) -> str:
    """给定类别 id/英文名，返回中文名；查不到则原样返回（不隐藏未知类别）。"""
    by_id, by_en = _label_data()
    if class_id in by_id:
        return by_id[class_id]
    return by_en.get((class_name or "").strip().lower(), class_name or "")


def known_class_count() -> int:
    by_id, _ = _label_data()
    return len(by_id)


def supported_classes() -> list[dict]:
    """能力边界声明：本模型认识哪些类（来自 label_map.json，与模型无关）。"""
    path = appdata.data_dir() / "label_map.json"
    classes: list[dict] = []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        classes = [
            {
                "class_id": int(item["class_id"]),
                "zh": str(item.get("zh", "")),
                "en": str(item.get("en", "")),
            }
            for item in raw.get("classes", [])
            if isinstance(item.get("class_id"), int)
        ]
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    return classes


def out_of_scope_policy() -> str:
    """超范围行为说明。读不到时返回兜底文案，绝不让接口因此失败。"""
    try:
        raw = json.loads((appdata.data_dir() / "label_map.json").read_text(encoding="utf-8"))
        policy = str(raw.get("out_of_scope_policy") or "")
        return policy
    except (OSError, json.JSONDecodeError):
        return "本系统仅识别训练集内的有限类别，超出范围的害虫请人工复核。"


#: 加载失败后，多快允许再真正尝试一次。太小等于没有缓存（每帧都超时），
#: 太大会让"把权重传上去就能用"变成要改配置。30 秒是排障时等得起的量级。
_LOAD_RETRY_INTERVAL_S = 30.0


# ---------------------------------------------------------------- 服务
class DetectorService:
    """进程内共享的推理服务。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        # _lock 保护推理（torch 会话不能并发跑）与参数读写；
        # _load_lock 只串行化**加载**。两者分开的原因：torch/onnx 加载要 2–10 秒，
        # 共用一把锁会让首帧加载期间所有推理请求排在同一把锁后面；
        # 而且 ensure_loaded 的锁外判断会放大成"并发首帧各加载一份"（Pi 内存翻倍）。
        self._lock = threading.RLock()
        self._load_lock = threading.RLock()
        self._backend: Any = None
        self._backend_name: str = settings.inference.backend
        self._model_path: str | None = None
        # 加载失败的缓存：让 ensure_loaded 在短时间内快速失败，而不是每帧都
        # 重新等一次同样的超时（权重缺失/依赖没装都是确定性的失败）。
        self._load_error: Exception | None = None
        self._load_error_at: float = 0.0
        # 切换模型时置位：推理先等"权重+标签"一起换完再进锁，避免用新权重
        # 配旧标签这类错位。只在模型管理接口里短暂置位，正常推理几乎不等待。
        self._switch_gate = threading.Event()
        # 同一时刻只允许一路切换（HTTP /api/models/select 与 WebSocket select_model
        # 共用）：try_begin_model_switch 非阻塞抢锁，抢不到返回 False，由调用方提示稍后重试。
        # 没有它时两路切换会交错 load/switch_profile/seed，出现"新权重 + 旧标签"。
        self._switch_lock = threading.Lock()
        self._conf: float = float(settings.inference.conf)
        self._iou: float = float(settings.inference.iou)
        self._fallback_reason: str | None = None

    # ---------------------------------------------------------------- 模型
    def _create_backend(self, name: str) -> Any:
        """按名称创建后端。未实现/缺依赖时回退 TorchBackend 并记录原因。

        注意：这里**必须同时检查运行期依赖**。onnx_backend 把
        `import onnxruntime` 放在 load() 里（这样主环境不装它也能 import 本模块），
        若这里只 import 类本身，缺依赖就要等到加载权重时才炸 ——
        而 load() 是硬失败、不回退，于是"缺失时自动回退 torch"这句话就成了空话。
        """
        wanted = (name or "torch").strip().lower()

        if wanted == "onnx":
            try:
                import onnxruntime  # noqa: F401 - 仅用于确认依赖存在

                from .backends.onnx_backend import OnnxBackend

                return OnnxBackend()
            except Exception as exc:  # noqa: BLE001
                # 轻量安装（requirements.txt）里没有 torch，回退不了就别说"已回退"，
                # 直接给一条能照做的安装提示，比加载到一半抛 traceback 有用。
                try:
                    import torch  # noqa: F401
                except Exception:  # noqa: BLE001
                    raise BackendUnavailableError(
                        "ONNX 后端不可用：请先 pip install -r requirements.txt（含 onnxruntime）；"
                        "若要用 .pt 权重，再装 requirements-torch.txt"
                    ) from exc
                self._fallback_reason = f"ONNX 后端不可用（{exc}），已回退 torch"
        elif wanted in ("ncnn", "rknn", "hailo"):
            self._fallback_reason = f"后端 {wanted} 将在阶段C实现，已回退 torch"

        from .backends.torch_backend import TorchBackend

        return TorchBackend()

    def _resolve_backend_name(self, path: Path) -> str:
        """`backend: auto` 时按权重后缀选后端；显式配置时尊重配置。

        这样"中心端轻量安装（只有 onnxruntime）"与"装了 torch 的机器"共用一份
        配置：选 .onnx 走 ONNX，选 .pt 走 torch，不需要改 config.yaml。
        """
        configured = str(self._settings.inference.backend or "").strip().lower()
        if configured and configured != "auto":
            return configured
        return "onnx" if path.suffix.lower() == ".onnx" else "torch"

    def load(self, model_path: str | None = None) -> None:
        """加载（或切换）权重。路径可为相对项目根的相对路径。

        只在 `_load_lock` 内做加载，**不占推理锁**；加载成功后才在 `_lock` 内
        一次性替换共享状态，因此失败不会把旧模型弄丢。
        """
        raw = model_path or self._settings.inference.default_model
        path = Path(raw)
        if not path.is_absolute():
            path = (self._settings.project_root / path).resolve()
        if not path.exists():
            raise BackendUnavailableError(f"权重文件不存在：{path}")

        with self._load_lock:
            # double-check：并发首帧时只有一个线程真正加载，其余等它加载完直接复用。
            if self._backend is not None:
                if model_path is None or self._model_path == str(path):
                    return
            backend: Any = None
            reason: str | None = None
            try:
                self._fallback_reason = None
                backend = self._create_backend(self._resolve_backend_name(path))
                reason = self._fallback_reason
                backend.load(
                    str(path),
                    device=self._settings.inference.device,
                    imgsz=self._settings.inference.imgsz,
                )
            except Exception as exc:
                # 缓存异常：ensure_loaded 短时间内直接复用它，不再重复等超时；
                # 过 _LOAD_RETRY_INTERVAL_S 或显式 load() 后允许重试。
                self._load_error = exc
                self._load_error_at = time.monotonic()
                self._fallback_reason = reason
                raise
            # 加载成功后才替换，避免失败时把旧模型也弄丢
            with self._lock:
                self._backend = backend
                self._backend_name = backend.name
                self._model_path = str(path)
                self._fallback_reason = reason
                self._load_error = None
                self._load_error_at = 0.0

    def ensure_loaded(self) -> None:
        # 热路径：已加载就无锁返回，不抢任何锁
        if self._backend is not None:
            return
        with self._load_lock:
            # 进锁后再判一次：并发首帧只会有一份加载
            if self._backend is not None:
                return
            error = self._load_error
            if error is not None:
                if time.monotonic() - self._load_error_at < _LOAD_RETRY_INTERVAL_S:
                    raise error
                self._load_error = None
            self.load()

    def try_begin_model_switch(self) -> bool:
        """非阻塞地取得切换互斥并拦住新推理；已有另一路在切换时返回 False。

        不阻塞等待是为了不在事件循环里死等：慢的是权重加载（秒级），
        第二个切换请求直接得到 409「正在切换，稍后重试」比排队更友好。
        """
        if not self._switch_lock.acquire(blocking=False):
            return False
        self._switch_gate.set()
        return True

    def end_model_switch(self) -> None:
        """清切换门并释放互斥；无论切换成功失败都必须调用（调用方放 finally）。"""
        try:
            self._switch_gate.clear()
        finally:
            self._switch_lock.release()

    def unload(self) -> None:
        """卸载当前权重（回到「未加载」状态）。

        切换前本就没加载任何模型时，写回配置失败的回滚要回到这个状态；
        否则"新权重 + 已切回旧标签"会留在内存里。
        """
        with self._load_lock, self._lock:
            self._backend = None
            self._model_path = None
            # 回到"未加载"时展示名也回到配置的后端名，不残留旧模型的 name
            self._backend_name = self._settings.inference.backend
            self._load_error = None
            self._load_error_at = 0.0
            self._fallback_reason = None

    @property
    def loaded(self) -> bool:
        return self._backend is not None

    # ---------------------------------------------------------------- 参数
    @property
    def conf(self) -> float:
        return self._conf

    @property
    def iou(self) -> float:
        return self._iou

    def set_params(self, conf: float | None = None, iou: float | None = None) -> None:
        """更新阈值。这是滑块生效的**唯一**入口，下一帧立即生效。"""
        with self._lock:
            if conf is not None:
                self._conf = min(max(float(conf), 0.0), 1.0)
            if iou is not None:
                self._iou = min(max(float(iou), 0.0), 1.0)

    def params(self) -> dict[str, float]:
        return {"conf": self._conf, "iou": self._iou}

    # ---------------------------------------------------------------- 推理
    def infer(
        self,
        bgr: np.ndarray,
        conf: float | None = None,
        iou: float | None = None,
    ) -> InferenceResult:
        """线程安全的单帧推理；conf/iou 显式传入，不读共享状态。"""
        while self._switch_gate.is_set():
            time.sleep(0.01)
        self.ensure_loaded()
        use_conf = self._conf if conf is None else float(conf)
        use_iou = self._iou if iou is None else float(iou)

        with self._lock:
            result: InferenceResult = self._backend.infer(
                bgr,
                use_conf,
                use_iou,
                max_det=int(self._settings.inference.max_det),
            )

        # 边界显式化：低置信度预测标记为存疑。闭集分类器遇到训练集外
        # 的目标时会"挑最像的类"给出结果，灰区标记让这种结果可被识别，
        # 前端与报告据此提示"超出 15 类范围时请人工复核"。
        conf_gray = float(getattr(self._settings.inference, "conf_gray", 0.45))
        gate = bool(getattr(self._settings.inference, "quality_gate", True))
        min_px = int(getattr(self._settings.inference, "min_target_px", 16))
        for det in result.detections:
            det.uncertain = det.score < conf_gray
            det.zh_name = zh_name_for(det.class_id, det.class_name)
            # 短边比面积更保守：一条细长的虫，面积可能不小，但短边只有几像素，
            # 这时模型看到的信息量依然不足。
            if gate:
                det.too_small = min(det.width, det.height) < min_px

        if gate:
            result.quality = assess_quality(
                bgr,
                result.detections,
                min_target_px=min_px,
                blur_threshold=float(
                    getattr(self._settings.inference, "blur_threshold", 60.0)
                ),
            )
        return result

    # ---------------------------------------------------------------- 信息
    def names(self) -> dict[int, str]:
        if self._backend is None:
            return {}
        return dict(getattr(self._backend, "names", {}) or {})

    def info(self) -> dict[str, Any]:
        if self._backend is None:
            return {
                "name": self._backend_name,
                "device": "unloaded",
                "gpu_available": False,
                "loaded": False,
                "model_path": None,
                "num_classes": known_class_count(),
                "conf": self._conf,
                "iou": self._iou,
            }
        data = dict(self._backend.info())
        data["conf"] = self._conf
        data["iou"] = self._iou
        if self._fallback_reason:
            data["fallback_reason"] = self._fallback_reason
        return data
