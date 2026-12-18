# -*- coding: utf-8 -*-
"""边缘盒子（树莓派）本机直连摄像头的采集服务。

**为什么需要它**：给盒子直接插一个摄像头，不需要额外硬件；但后端必须自己能取图，
否则树莓派手里有摄像头也用不上（此前正是这个缺口）。
这是本项目唯一的自动采集路径（原先还支持远端采集节点拍照上传，已随设备层移除）。

三种图像源：
  * `picamera2`  —— 树莓派 CSI 排线摄像头（Pi Camera Module），Pi OS 官方栈
  * `opencv`     —— USB 摄像头 / V4L2 设备
  * `simulated`  —— 从目录循环读图。**不是玩具**：它让整条链路（定时器 →
                    推理 → 落库 → 历史/看板/报告）在没有摄像头的机器上也能
                    被自动化测试和人工验证，否则这个功能只能等硬件到货才敢说"能用"。

取图与推理都在**后台线程**里做：picamera2 打开设备要 1~2 秒、
推理又是重活，放到事件循环里会把整个后端卡住。
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Protocol

import cv2
import numpy as np

from ..config import LocalCameraConfig, Settings
from ..models import Task, TaskMode, TaskStatus, utcnow
from .capture import persist_frame_task
from .detector import DetectorService
from .hostinfo import describe_host

logger = logging.getLogger("insect.localcam")

# 一分钟的秒数。抽成模块级常量是为了让测试能把它改小，
# 从而**真实验证定时抓拍这条路径**（否则只能等满一分钟，或者干脆不测）。
SECONDS_PER_MINUTE = 60

#: 定时抓拍失败后的重试间隔上限（秒）。开机时摄像头可能还没就绪，
#: 让一次失败等满 interval（默认 30 分钟）在现场等同于"定时抓拍坏了"。
RETRY_AFTER_ERROR_S = 60.0


# ---------------------------------------------------------------- 探测
def _probe_picamera2() -> tuple[bool, str]:
    """探测 CSI 排线摄像头是不是**真的在**，返回 `(可用, 说明)`。

    **只看 `import picamera2` 是不够的**，这一点踩过：Pi OS 预装了这个包，
    于是"包能导入"和"盒子上真的插着排线摄像头"完全是两件事。之前 auto 只判
    前者，结果在没有 CSI 摄像头的盒子（比如只插了 USB 摄像头）上照样选
    picamera2，然后**每一帧**都在 `Picamera2()` 构造处抛错，推流永远黑着，
    而且没有任何回退 —— 从网页上看只是"盒子在线但没画面"，看不出原因。

    `global_camera_info()` 只枚举设备、不打开它，因此既安全又快，可以放心
    在每次状态查询时调用。
    """
    try:
        from picamera2 import Picamera2
    except Exception as exc:  # noqa: BLE001 - 没装、装坏、缺 libcamera 都归到这里
        return False, f"未安装（{type(exc).__name__}）；树莓派上执行 sudo apt install -y python3-picamera2"

    try:
        probe = getattr(Picamera2, "global_camera_info", None)
        if callable(probe):
            found = list(probe())
        else:  # pragma: no cover - 老版本没有这个接口
            camera = Picamera2()
            try:
                camera.close()
            except Exception:  # noqa: BLE001 - 探测成功就够了
                pass
            found = [{"Model": "unknown"}]
    except Exception as exc:  # noqa: BLE001 - 枚举失败等同"没有摄像头"
        return False, f"已安装但枚举摄像头失败（{type(exc).__name__}: {exc}）"

    if not found:
        return False, "已安装但未检测到 CSI 摄像头（排线没插好？或 raspi-config 里未启用？）"
    names = ", ".join(str(item.get("Model") or "CSI") for item in found)
    return True, f"检测到 {len(found)} 个 CSI 摄像头：{names}"


# ---------------------------------------------------------------- 图像源
class CameraSource(Protocol):
    name: str

    def open(self) -> None: ...
    def grab(self) -> np.ndarray | None: ...
    def close(self) -> None: ...
    def info(self) -> dict[str, Any]: ...


def _decode_file(path: Path) -> np.ndarray | None:
    """中文路径安全读图（cv2.imread 在含中文的路径上会静默失败）。"""
    try:
        buffer = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(buffer, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


class Picamera2Source:
    """树莓派 CSI 摄像头。需要 `python3-picamera2`（Pi OS 自带 libcamera 栈）。"""

    name = "picamera2"

    def __init__(self, width: int, height: int, warmup_frames: int) -> None:
        self._width = width
        self._height = height
        self._warmup = max(0, warmup_frames)
        self._camera: Any = None
        #: 采集到的数组是否需要 RGB->BGR 翻转；BGR888 原生输出时为 False。
        self._swap_channels = True
        self._pixel_format = "RGB888"

    def _configure(self, camera: Any) -> None:
        """选一个能用的 8bit RGB/BGR 输出格式。

        **不能按格式名推断字节序**：Pi 5 / PiSP（BCM2712）这条管线里两种
        命名和实际内存顺序是反的（实测与 picamera2 自己编码的 JPEG 逐通道
        比对，相关系数 1.0：报 RGB888 时内存里其实是 BGR，报 BGR888 时反而
        是 RGB）。旧代码"RGB888 + 翻转"因此在 Pi 5 上把 R/B 换位，用户看到
        "黄色拍成蓝色"。所以格式只决定能不能用，字节序在 `_detect_channel_order`
        里实测决定。
        """
        for pixel_format in ("BGR888", "RGB888"):
            try:
                camera.configure(
                    camera.create_still_configuration(
                        main={"size": (self._width, self._height), "format": pixel_format}
                    )
                )
            except Exception as exc:  # noqa: BLE001 - 该格式不支持就试下一个
                logger.info("picamera2 不支持 %s 输出（%s），尝试下一种", pixel_format, exc)
                continue
            self._pixel_format = pixel_format
            self._swap_channels = pixel_format == "BGR888"  # 兜底：检测失败时按 Pi5 实测值
            return
        raise RuntimeError("picamera2 既拿不到 BGR888 也拿不到 RGB888 输出")

    def _detect_channel_order(self, camera: Any) -> None:
        """用 picamera2 自己编码的 JPEG 当"颜色真值"，实测数组的通道顺序。

        同一台相机、连续两帧：`capture_file` 走 ISP 编码器（颜色一定正确），
        `capture_array` 拿原始字节。把原始数组的 3 个通道分别与真值图的
        R/G/B 通道算相关系数：
          * 对角线占优（ch0↔R、ch1↔G、ch2↔B）→ 数组是 RGB，喂 cv2 前要翻转；
          * 反对角（ch0↔B、ch2↔R）→ 数组已是 BGR，不翻转。
        任何一步失败都不致命：退回配置时的兜底假设并告警。
        """
        import tempfile

        tmp_dir = tempfile.mkdtemp(prefix="picam-order-")
        truth_path = Path(tmp_dir) / "truth.jpg"
        try:
            camera.capture_file(str(truth_path), name="main")
            if not truth_path.is_file():
                raise RuntimeError("未能取得参考帧")
            truth = self._decode_reference(truth_path)
            array = camera.capture_array("main")
            if array is None or array.ndim != 3 or array.shape[2] < 3 or truth is None:
                raise RuntimeError("取帧失败")
            scores: list[list[float]] = []
            for i in range(3):
                row = []
                for j in range(3):
                    a = np.asarray(array[:, :, i], dtype=np.float32).ravel()
                    b = np.asarray(truth[:, :, j], dtype=np.float32).ravel()
                    if a.size != b.size:
                        row.append(0.0)
                        continue
                    row.append(float(np.corrcoef(a, b)[0, 1]))
                scores.append(row)
            identity = scores[0][0] + scores[1][1] + scores[2][2]
            swapped = scores[0][2] + scores[1][1] + scores[2][0]
            self._swap_channels = identity >= swapped
            logger.info(
                "picamera2 通道顺序实测：%s（真值相关 对角=%.2f 反对角=%.2f，格式=%s）",
                "数组是 RGB → 读取时翻转为 BGR" if self._swap_channels else "数组已是 BGR → 不翻转",
                identity / 3.0,
                swapped / 3.0,
                self._pixel_format,
            )
        except Exception as exc:  # noqa: BLE001 - 检测失败沿用兜底假设
            logger.warning("picamera2 通道顺序检测失败，沿用兜底假设（%s）：%s", self._pixel_format, exc)
        finally:
            try:
                truth_path.unlink(missing_ok=True)
                Path(tmp_dir).rmdir()
            except OSError:
                pass

    @staticmethod
    def _decode_reference(path: Path) -> "np.ndarray | None":
        try:
            from PIL import Image  # Pillow 是硬依赖（imaging.py 已在用）

            with Image.open(path) as image:
                return np.asarray(image.convert("RGB"), dtype=np.uint8)
        except Exception:  # noqa: BLE001 - 没有 Pillow 时用 cv2 兜底
            try:
                import cv2

                raw = cv2.imread(str(path), cv2.IMREAD_COLOR)
                if raw is None:
                    return None
                return cv2.cvtColor(raw, cv2.COLOR_BGR2RGB)
            except Exception:  # noqa: BLE001
                return None

    def open(self) -> None:
        from picamera2 import Picamera2  # 惰性导入：非树莓派环境不该因它 import 失败

        camera = Picamera2()
        self._configure(camera)
        camera.start()
        # 等 AGC/AWB 收敛，否则首帧常偏色；再按 warmup_frames 丢几帧。
        # 之前这里只 sleep，配置里的 warmup_frames 对 CSI 实际没生效
        # （只有 USB 的 cv2.VideoCapture 才真的丢帧）——同一个配置项两套行为。
        time.sleep(1.0)
        for _ in range(max(2, self._warmup)):
            camera.capture_array()
        # AWB 收敛后再测通道顺序：过暗/过曝的帧通道相关性不可靠。
        time.sleep(0.2)
        self._detect_channel_order(camera)
        self._camera = camera

    def grab(self) -> np.ndarray | None:
        if self._camera is None:
            return None
        array = self._camera.capture_array()
        if array is None:
            return None
        if array.ndim != 3 or array.shape[2] < 3:
            return None
        bgr = array[:, :, ::-1] if self._swap_channels else array
        return np.ascontiguousarray(bgr)  # 统一成 cv2 的 BGR 顺序

    def close(self) -> None:
        if self._camera is not None:
            try:
                self._camera.stop()
                self._camera.close()
            except Exception as exc:  # noqa: BLE001 - 关闭失败不应影响停止流程
                logger.warning("关闭 picamera2 失败：%s", exc)
            self._camera = None

    def info(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "width": self._width,
            "height": self._height,
            "requires": "python3-picamera2",
            "pixel_format": self._pixel_format,
        }


class OpenCvSource:
    """USB 摄像头 / V4L2 设备。`device` 可为索引（"0"）或路径（"/dev/video0"）。"""

    name = "opencv"

    def __init__(self, device: str, width: int, height: int, warmup_frames: int) -> None:
        self._device = device
        self._width = width
        self._height = height
        self._warmup = max(0, warmup_frames)
        self._capture: cv2.VideoCapture | None = None

    def _target(self) -> Any:
        text = str(self._device).strip()
        return int(text) if text.isdigit() else text

    def open(self) -> None:
        capture = cv2.VideoCapture(self._target())
        if not capture.isOpened():
            capture.release()
            raise RuntimeError(f"无法打开摄像头设备：{self._device}")
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, self._width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self._height)
        # 丢掉前几帧：自动曝光/白平衡需要时间稳定，首帧常是全黑或偏色
        for _ in range(self._warmup):
            capture.read()
        self._capture = capture

    def grab(self) -> np.ndarray | None:
        if self._capture is None:
            return None
        ok, frame = self._capture.read()
        return frame if ok else None

    def close(self) -> None:
        if self._capture is not None:
            self._capture.release()
            self._capture = None

    def info(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "device": self._device,
            "width": self._width,
            "height": self._height,
        }


class SimulatedSource:
    """从目录循环读图，作为无硬件环境下的图像源。

    用途有两个，都很实际：
      1. 开发机/CI 上验证整条链路（定时抓拍 → 推理 → 落库 → 历史/看板/报告）
      2. 现场演示：没有摄像头时也能让系统跑起来给人看
    因此它**不是**只在测试里存在的桩，而是配置里可选的一等后端。
    """

    name = "simulated"

    def __init__(self, directory: Path, warmup_frames: int = 0) -> None:
        self._dir = directory
        self._warmup = max(0, warmup_frames)
        self._files: list[Path] = []
        self._cursor = 0

    def open(self) -> None:
        if not self._dir.is_dir():
            raise RuntimeError(f"模拟图像目录不存在：{self._dir}")
        files: list[Path] = []
        for pattern in ("*.jpg", "*.jpeg", "*.png", "*.bmp"):
            files.extend(sorted(self._dir.glob(pattern)))
        if not files:
            raise RuntimeError(f"模拟图像目录里没有图片：{self._dir}")
        self._files = files
        self._cursor = 0

    def grab(self) -> np.ndarray | None:
        if not self._files:
            return None
        # 轮转取图：每次抓拍换一张，这样连续几次抓拍能得到不同结果，
        # 否则任务列表里会出现一串完全相同的记录，看不出链路是否真的在工作。
        path = self._files[self._cursor % len(self._files)]
        self._cursor += 1
        frame = _decode_file(path)
        if frame is None:
            logger.warning("模拟图像解码失败：%s", path)
        return frame

    def close(self) -> None:
        self._files = []
        self._cursor = 0

    def info(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "directory": str(self._dir),
            "image_count": len(self._files),
            "note": "无硬件环境下的模拟图像源（开发/演示/自动化测试）",
        }


# ---------------------------------------------------------------- 服务
def _opencv_available() -> bool:
    """opencv 是否应进入 auto 候选链。

    opencv 的"可用"只代表 cv2 能导入，设备能否打开要开了才知道；
    但相对 simulated 它更接近真实部署，所以优先。
    Windows 开发机上 /dev 不存在 → 恒为 True；Linux 上只有真的有
    V4L2 节点（/dev/video*）才进链 —— CI 的无摄像头 runner 因此
    不试 opencv。提成模块级函数是为了让测试能注入（否则那几个
    "回退要报原因"的用例在 Linux 上测不到 opencv 这一级）。
    """
    return not Path("/dev").exists() or any(Path("/dev").glob("video*"))


class LocalCameraService:
    """本机摄像头的定时抓拍与状态管理。"""

    #: picamera2 探测结果的缓存时长（秒）。前端每 5 秒轮询状态，
    #: Pi 上枚举一次设备要几十到几百毫秒，不缓存等于把探测塞进取流锁。
    _PROBE_TTL_S = 10.0

    def __init__(
        self,
        settings: Settings,
        session_factory: Callable[[], Any],
        detector: DetectorService,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._detector = detector
        self._config: LocalCameraConfig = settings.local_camera

        self._lock = threading.RLock()
        self._source: CameraSource | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._capture_count = 0
        self._last_capture_at = None
        self._last_task_id: int | None = None
        self._last_error: str | None = None
        self._last_error_at = None
        #: auto 回退到非首选图像源时的常驻说明（见 `_ensure_open`）。
        #: 与 `_last_error` 分开存，是因为抓拍成功会清掉 `_last_error`，
        #: 而"画面其实来自 simulated"这件事在成功时也仍然要说清楚。
        self._fallback_note: str | None = None
        self._next_capture_at: float | None = None
        #: picamera2 探测缓存：(monotonic 时间, (可用, 说明))。
        self._probe_cache: tuple[float, tuple[bool, str]] | None = None

    # ---------------------------------------------------------------- 探测
    def _probe_picamera2_cached(self) -> tuple[bool, str]:
        """带 TTL 的 picamera2 探测，避免每次状态轮询都枚举一遍设备。"""
        now = time.monotonic()
        cached = self._probe_cache
        if cached is None or now - cached[0] > self._PROBE_TTL_S:
            cached = (now, _probe_picamera2())
            self._probe_cache = cached
        return cached[1]

    def _simulated_dir(self) -> Path:
        raw = Path(self._config.simulated_dir)
        return raw if raw.is_absolute() else (self._settings.project_root / raw).resolve()

    def available_backends(self) -> list[dict[str, Any]]:
        """探测本机可用的图像源，供页面展示与排障。"""
        result: list[dict[str, Any]] = []

        ok, detail = self._probe_picamera2_cached()
        result.append({"backend": "picamera2", "available": ok, "detail": detail})

        video_nodes = sorted(Path("/dev").glob("video*")) if Path("/dev").exists() else []
        result.append(
            {
                "backend": "opencv",
                "available": True,  # cv2 装了就可能用；具体设备能否打开要实际试
                "detail": "V4L2 设备：" + (", ".join(p.name for p in video_nodes) or "未发现 /dev/video*"),
            }
        )

        sim_dir = self._simulated_dir()
        sim_count = 0
        if sim_dir.is_dir():
            for pattern in ("*.jpg", "*.jpeg", "*.png", "*.bmp"):
                sim_count += len(list(sim_dir.glob(pattern)))
        result.append(
            {
                "backend": "simulated",
                "available": sim_count > 0,
                "detail": f"{sim_dir}（{sim_count} 张图片）",
            }
        )
        return result

    def candidate_backends(self) -> list[str]:
        """auto 解析出的**候选链**，按优先级排列；逐个试到能出图为止。

        为什么是"链"而不是一个值：摄像头这件事在盒子上经常是"看起来能打开、
        实际上读不出帧"（OpenCV 打 libcamera 建的 V4L2 节点就是这样），
        而排线摄像头又可能在开机后才被发现。只定一个后端，一旦它打不开就
        再也没有别的路 —— 推流会一直黑着。链上每个候选都必须**真读出一帧**
        才算数（`_ensure_open` 里判），打不开的和读不出帧的都会被跳过。

        auto 的优先级：picamera2（有 CSI）> opencv（有 V4L2 节点）> simulated。
        simulated 兜底是为了"没有摄像头也能先跑通整条链路"（开发/演示/测试），
        代价是真实摄像头坏掉时会拿测试图顶上 —— 因此回退原因一律记进
        `last_error`，页面上能一眼看出画面不是真的。
        """
        wanted = (self._config.backend or "auto").strip().lower()
        if wanted != "auto":
            # 显式指定时不自作主张换后端：用户选了什么就该拿到什么，
            # 错了就把错误原样报出来（"沉默地换一个"比报错更难查）。
            return [wanted]

        order: list[str] = []
        if self._probe_picamera2_cached()[0]:
            order.append("picamera2")
        if _opencv_available():
            order.append("opencv")
        order.append("simulated")
        return order

    def resolve_backend(self) -> str:
        """候选链的第一个（即 auto 下最优先的那个）。

        状态页用它回答"现在打算用谁"；真正用的是 `_ensure_open` 挑定的那一个。
        """
        return self.candidate_backends()[0]

    # ---------------------------------------------------------------- 图像源
    def _build_source(self, backend: str) -> CameraSource:
        if backend == "picamera2":
            return Picamera2Source(self._config.width, self._config.height, self._config.warmup_frames)
        if backend == "opencv":
            return OpenCvSource(
                self._config.device, self._config.width, self._config.height, self._config.warmup_frames
            )
        if backend == "simulated":
            return SimulatedSource(self._simulated_dir(), self._config.warmup_frames)
        raise RuntimeError(f"未知的摄像头后端：{backend}")

    def _ensure_open(self) -> CameraSource:
        """惰性打开并复用：picamera2 打开要 1~2 秒，每次都开代价太大。

        打开**按候选链逐个试**，并且每个候选都必须**真的读出一帧**才收下 ——
        "能打开但读不出帧"在 V4L2 节点上很常见，只判 `isOpened()` 会留下一个
        永远出不了图的假可用源。全部失败时把所有候选的失败原因拼在一起抛出，
        顺便记进 `last_error`：现场最需要的是"为什么没画面"，而不是一句
        "取帧失败"。

        注意调用方必须已持有 self._lock —— 定时线程与页面手动触发可能同时到达。
        """
        if self._source is not None:
            return self._source

        failures: list[str] = []
        for backend in self.candidate_backends():
            source = self._build_source(backend)
            try:
                source.open()
                if source.grab() is None:
                    raise RuntimeError("能打开但读不出帧（设备被占用或节点不可读？）")
            except Exception as exc:  # noqa: BLE001 - 换下一个候选继续试
                self._safe_close(source)
                failures.append(f"{backend}（{type(exc).__name__}: {exc}）")
                continue
            self._source = source
            if failures:
                reason = "；".join(failures)
                # 记成一份**常驻**说明而不是一次性的 last_error：回退到 simulated 时
                # 每一拍都会"成功"，若按成功清掉它，页面上就再也看不出
                # 画面其实来自 simulated_dir 里的样例图、不是田里的摄像头。
                self._fallback_note = f"已跳过不可用的图像源，当前画面来自 {backend}：{reason}"
                self._last_error = self._fallback_note
                logger.warning(
                    "本机摄像头回退到 %s（以下图像源不可用：%s）", backend, reason
                )
            else:
                self._fallback_note = None
                self._last_error = None
            logger.info("本机摄像头已打开：%s", source.info())
            return source

        reason = "；".join(failures) or "配置里没有可用的图像源"
        self._last_error = reason
        raise RuntimeError(f"没有可用的图像源：{reason}")

    @staticmethod
    def _safe_close(source: CameraSource) -> None:
        """关掉一个试了一半的图像源。失败无所谓 —— 它本来就是被放弃的那个。"""
        try:
            source.close()
        except Exception:  # noqa: BLE001
            pass

    def close_camera(self) -> None:
        with self._lock:
            if self._source is not None:
                self._source.close()
                self._source = None

    def grab_frame(self) -> tuple[np.ndarray, dict[str, Any]]:
        """取一帧，返回 `(BGR 图, 图像源信息)`。线程安全。

        抽出来是为了让**推流**与**定时推理**共用同一个 `CameraSource`。
        这两件事节奏差得很远（2fps 取帧 vs 每 30 分钟推理一次），
        但设备只有一个：CSI/USB 摄像头同一时刻只能被一个进程打开，
        而在进程内再开第二个 `CameraSource` 等于抢设备。所以取帧这件事
        必须收口到一处，由 `self._lock`（RLock）串行化。

        取帧失败时**关闭摄像头**再抛：失败通常是设备被占用或已被拔掉，
        关掉之后下一次调用会重新打开，比抱着一个坏句柄一直失败强。

        异常而非返回 None：调用方（定时抓拍、推流循环）对失败的处理不同，
        而"没有帧"在两边都是必须停下来的条件，用异常更难被忽略。
        """
        with self._lock:
            source = self._ensure_open()
            frame = source.grab()
            if frame is None:
                self.close_camera()
                raise RuntimeError("取帧失败（摄像头被占用或已断开？）")
            return frame, source.info()

    # ---------------------------------------------------------------- 抓拍
    def capture_once(
        self,
        *,
        trigger: str = "manual",
        on_result: Callable[[Any, list[Any], float, float, float], Any] | None = None,
    ) -> dict[str, Any]:
        """抓一拍 → 推理 → 落库。同步执行，调用方负责放到线程里跑。

        返回一条结果摘要；失败时 catch 由调用方决定（定时线程里只记日志不抛出）。
        """
        started = time.perf_counter()
        frame, source_info = self.grab_frame()
        # 直接取键而不是 `.get(...) or resolve_backend()`：三个图像源的
        # info() 都带 name，真缺了就该在出错的那一行炸出来，
        # 而不是悄悄换成一个"可能是另一个后端"的字符串。
        backend = str(source_info["name"])

        db = self._session_factory()
        try:
            task = Task(
                mode=TaskMode.LOCAL,
                status=TaskStatus.RUNNING,
                source_name=f"本机摄像头（{backend}）",
                # 只有 None 才算"没配"：conf=0 是合法配置（保留全部检测），
                # 用 `or` 会把它悄悄换成全局默认值，反而不受用户控制。
                conf=self._config.conf
                if self._config.conf is not None
                else self._settings.inference.conf,
                iou=self._config.iou
                if self._config.iou is not None
                else self._settings.inference.iou,
                total_frames=1,
            )
            db.add(task)
            db.commit()
            db.refresh(task)

            try:
                result = self._detector.infer(frame, task.conf, task.iou)
                counts = persist_frame_task(
                    db, self._settings, task, frame, result.detections, result.inference_ms
                )
                from .alerts import evaluate_task  # 局部导入避免模块级循环依赖

                triggered = evaluate_task(db, task)
            except Exception as exc:
                # 推理/写盘/落库任一步失败都要把任务落成 FAILED，不能留在 RUNNING
                db.rollback()
                failed = db.get(Task, task.id)
                if failed is not None:
                    failed.status = TaskStatus.FAILED
                    failed.error = f"{type(exc).__name__}: {exc}"[:500]
                    failed.finished_at = utcnow()
                    db.commit()
                raise

            forwarded = False
            if on_result is not None:
                try:
                    forwarded = bool(
                        on_result(
                            frame,
                            result.detections,
                            result.inference_ms,
                            task.conf,
                            task.iou,
                        )
                    )
                except Exception:  # noqa: BLE001 - 上报失败不该让抓拍失败
                    logger.exception("抓拍结果上报失败（trigger=%s）", trigger)

            elapsed = (time.perf_counter() - started) * 1000
            with self._lock:
                self._capture_count += 1
                self._last_capture_at = utcnow()
                self._last_task_id = task.id
                # 清掉上一次的失败，但**保留回退说明**：跑在 simulated 上时
                # 每一拍都是"成功"的，清掉它等于告诉用户画面来自真实摄像头。
                self._last_error = self._fallback_note
            logger.info(
                "本机抓拍完成（%s）：task=%s 检出=%d 耗时=%.0fms",
                trigger,
                task.id,
                len(result.detections),
                elapsed,
            )
            return {
                "task_id": task.id,
                "trigger": trigger,
                "backend": backend,
                "source": source_info,
                "total_objects": task.total_objects,
                "unique_objects": task.unique_objects,
                "counts": counts,
                "inference_ms": round(result.inference_ms, 2),
                "alerts": [a.message for a in triggered],
                "forwarded": forwarded,
            }
        finally:
            db.close()

    def _record_error(self, exc: Exception) -> None:
        with self._lock:
            self._last_error = f"{type(exc).__name__}: {exc}"
            self._last_error_at = utcnow()
        logger.warning("本机抓拍失败：%s", exc)

    # ---------------------------------------------------------------- 定时
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> dict[str, Any]:
        """启动定时抓拍。间隔为 0 时不启动线程（只允许手动触发）。"""
        with self._lock:
            if self.running:
                return self.status()
            interval = int(self._config.interval_min)
            if interval <= 0:
                return self.status()
            self._stop_event.clear()
            self._wake_event.clear()
            self._thread = threading.Thread(target=self._loop, name="local-camera", daemon=True)
            self._thread.start()
            logger.info("本机摄像头定时抓拍已启动，间隔 %d 分钟", interval)
        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            self._wake_event.set()
            thread = self._thread
            self._thread = None
            self._next_capture_at = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=10)
        # 一并释放摄像头：USB 摄像头的指示灯会灭掉，设备也让给别的程序用。
        # 之前只停线程不关设备，与接口文档写的"停止并释放"不符
        # （实测 stop 之后 camera_open 仍为 true）。
        self.close_camera()
        logger.info("本机摄像头定时抓拍已停止")
        return self.status()

    def _loop(self) -> None:
        interval_s = max(1, int(self._config.interval_min) * SECONDS_PER_MINUTE)
        # 失败后的重试窗口：开机时摄像头可能还没就绪（CSI 初始化、USB 还没枚举完），
        # 让一次失败等满 30 分钟，现场就会以为"定时抓拍坏了"。
        retry_s = max(1.0, min(interval_s, RETRY_AFTER_ERROR_S))
        # 第一拍立刻抓，不等 interval：部署完 30 分钟才出第一张图，谁都会当成故障。
        wait_s = 0.0
        while not self._stop_event.is_set():
            if wait_s > 0:
                # 用 Event.wait 而不是 time.sleep：停止时能立刻醒来，不必等满一个间隔
                self._next_capture_at = time.time() + wait_s
                if self._wake_event.wait(wait_s):
                    self._wake_event.clear()
                    continue
                if self._stop_event.is_set():
                    break
            try:
                self.capture_once(trigger="schedule")
                wait_s = interval_s
            except Exception as exc:  # noqa: BLE001 - 定时线程绝不能因单次失败而退出
                self._record_error(exc)
                wait_s = retry_s
        self._next_capture_at = None

    def shutdown(self) -> None:
        self.stop()
        self.close_camera()

    # ---------------------------------------------------------------- 状态
    def status(self) -> dict[str, Any]:
        # 探测放到锁外：它要枚举设备（几十到几百毫秒），不该堵住正在取帧的推流。
        available = self.available_backends()
        with self._lock:
            next_in: int | None = None
            if self._next_capture_at is not None and self.running:
                next_in = max(0, int(self._next_capture_at - time.time()))
            return {
                "enabled": bool(self._config.enabled),
                "running": self.running,
                "backend": self._source.name if self._source is not None else self.resolve_backend(),
                "configured_backend": self._config.backend,
                "device": self._config.device,
                "interval_min": int(self._config.interval_min),
                "camera_open": self._source is not None,
                "capture_count": self._capture_count,
                "last_capture_at": self._last_capture_at,
                "last_task_id": self._last_task_id,
                "last_error": self._last_error,
                "last_error_at": self._last_error_at,
                "next_capture_in_s": next_in,
                "available": available,
                # 让前端能说明"这个面板控制的是哪台设备"（现场＝树莓派）
                "host": describe_host(),
            }
