#!/usr/bin/env python3
"""树莓派（边缘端）上机自检：一条命令看清“能不能上场”。

用法（在项目根目录执行，树莓派上用 setup-pi.sh 建的 venv）：
    ./.venv/bin/python scripts/pi_preflight.py     # 树莓派（推荐）
    python3 scripts/pi_preflight.py                # 依赖已装进系统 Python 时

不会启动或停止任何服务；除磁盘检查会在 backend/data、outputs、uploads 写删一个
探针文件、摄像头出一张临时图后立即删除外，不修改任何东西。
检查项：
    1 解释器与依赖      2 edge 权重      3 ONNX 模型能否加载并推理
    4 摄像头出图        5 systemd 服务   6 中心端连通性
    7 磁盘与目录权限    8 端口占用

退出码：0 = 全部通过（允许 SKIP）；1 = 有 FAIL。
"""

from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FALLBACK_MODEL = ROOT / "weights" / "edge" / "insect-yolo11s-640.onnx"

OK, FAIL, WARN, SKIP = "[OK]  ", "[FAIL]", "[WARN]", "[SKIP]"
results: list[tuple[str, str, str]] = []  # (level, name, detail)


def add(level: str, name: str, detail: str = "") -> None:
    results.append((level, name, detail))
    line = f"{level} {name}"
    if detail:
        line += f"  —  {detail}"
    print(line, flush=True)


def is_windows() -> bool:
    return os.name == "nt"


# ---------------------------------------------------------------- 1 解释器与依赖
def check_python() -> None:
    major, minor = sys.version_info[:2]
    detail = f"Python {major}.{minor} @ {sys.executable}"
    if (major, minor) >= (3, 10):
        add(OK, "解释器版本", detail)
    else:
        add(FAIL, "解释器版本", f"{detail}（需要 3.10+，与 start_all.py 一致）")

    required = {
        "cv2": "opencv（apt: python3-opencv 或 pip: opencv-python-headless）",
        "numpy": "numpy",
        "onnxruntime": "onnxruntime（deploy/requirements-edge.txt）",
        "fastapi": "fastapi",
        "uvicorn": "uvicorn",
        "sqlalchemy": "sqlalchemy",
        "yaml": "pyyaml",
        "cryptography": "cryptography（设备签名）",
        "jwt": "PyJWT（令牌）",
        "bcrypt": "bcrypt（口令）",
        "multipart": "python-multipart（上传）",
        "websockets": "websockets（推流/实时检测）",
        "PIL": "Pillow（画框/写报告）",
    }
    missing = []
    for mod, hint in required.items():
        try:
            __import__(mod)
        except Exception as exc:  # noqa: BLE001 - 缺依赖的原因五花八门，统一记录
            missing.append(f"{mod}（{hint}，{type(exc).__name__}）")
    if missing:
        add(FAIL, "运行依赖", "；".join("缺少 " + m for m in missing))
    else:
        add(OK, "运行依赖", "cv2 / numpy / onnxruntime / fastapi / uvicorn / sqlalchemy / yaml / 鉴权与上传依赖")


def load_config() -> dict:
    try:
        import yaml  # noqa: PLC0415 - 只有这里需要，缺 yaml 时上面已经报过

        with (ROOT / "config.yaml").open("r", encoding="utf-8") as fp:
            data = yaml.safe_load(fp) or {}
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


# ---------------------------------------------------------------- 2 权重
def _display_path(path: Path) -> str:
    """项目内的路径显示相对路径；项目外的绝对路径（允许配置）原样显示。"""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def check_weights(cfg: dict) -> Path | None:
    """优先用 config.yaml 指定的 .onnx；中心端配置常是 .pt，此时退回 weights/edge/。"""
    candidates: list[Path] = []
    model = (cfg.get("inference") or {}).get("default_model") or ""
    if model:
        configured = (ROOT / model).resolve()
        if configured.suffix.lower() == ".onnx":
            candidates.append(configured)
        else:
            add(
                WARN,
                "config 的模型",
                f"inference.default_model={model} 不是 ONNX（中心端正常）；"
                "树莓派上应复制 deploy/config.pi.yaml 为 config.yaml",
            )
    candidates.append(FALLBACK_MODEL.resolve())

    for path in candidates:
        if path.is_file() and path.stat().st_size > 1024 * 1024:
            size_mb = path.stat().st_size / (1024 * 1024)
            add(OK, "edge 权重", f"{_display_path(path)}（{size_mb:.1f} MB）")
            return path
    add(
        FAIL,
        "edge 权重",
        "找不到 ONNX 模型；把 weights/edge/*.onnx 一起拷到树莓派，"
        "或改 config.yaml 的 inference.default_model",
    )
    return None


# ---------------------------------------------------------------- 3 ONNX 推理
def check_onnx(model: Path | None) -> None:
    if model is None:
        add(SKIP, "ONNX 推理", "没有权重文件，跳过")
        return
    try:
        import cv2  # noqa: PLC0415
        import numpy as np  # noqa: PLC0415
        import onnxruntime as ort  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        add(FAIL, "ONNX 推理", f"导入失败：{type(exc).__name__}: {exc}")
        return

    try:
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.intra_op_num_threads = 3
        session = ort.InferenceSession(str(model), sess_options=so, providers=["CPUExecutionProvider"])
        inp = session.get_inputs()[0]
        shape = [d if isinstance(d, int) else 1 for d in inp.shape]
        if len(shape) == 4:
            shape[2] = shape[2] if shape[2] > 0 else 640
            shape[3] = shape[3] if shape[3] > 0 else 640
        dummy = np.zeros(shape, dtype=np.float32)
        start = time.perf_counter()
        outputs = session.run(None, {inp.name: dummy})
        first = time.perf_counter() - start
        # 第二帧更接近稳态耗时
        start = time.perf_counter()
        session.run(None, {inp.name: dummy})
        second = time.perf_counter() - start
        out_shape = getattr(outputs[0], "shape", "?")
        add(
            OK,
            "ONNX 推理",
            f"{inp.shape} → {out_shape}，首帧 {first * 1000:.0f} ms，次帧 {second * 1000:.0f} ms"
            f"（cv2 {cv2.__version__} / ort {ort.__version__}）",
        )
    except Exception as exc:  # noqa: BLE001
        add(FAIL, "ONNX 推理", f"{type(exc).__name__}: {exc}")


# ---------------------------------------------------------------- 4 摄像头
def check_camera() -> None:
    if is_windows():
        add(SKIP, "摄像头", "Windows 上跳过硬件的树莓派摄像头检查")
        return
    tool = shutil.which("rpicam-still") or shutil.which("libcamera-still")
    if tool is None:
        add(
            WARN,
            "摄像头",
            "找不到 rpicam-still / libcamera-still；若只用 USB 摄像头可忽略，CSI 摄像头请装 libcamera-apps",
        )
        return
    tmp = Path(tempfile.mkstemp(prefix="pi_preflight_", suffix=".jpg")[1])
    try:
        proc = subprocess.run(
            [tool, "-n", "--immediate", "-t", "1500", "-o", str(tmp)],
            capture_output=True,
            text=True,
            timeout=40,
        )
        size = tmp.stat().st_size if tmp.exists() else 0
        if proc.returncode == 0 and size > 1024:
            add(OK, "摄像头", f"{Path(tool).name} 出图 {size // 1024} KB")
        else:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or [""]
            add(FAIL, "摄像头", f"{Path(tool).name} 失败：{tail[0][:160]}")
    except Exception as exc:  # noqa: BLE001
        add(FAIL, "摄像头", f"{type(exc).__name__}: {exc}")
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------- 5 systemd
def check_service() -> None:
    if not shutil.which("systemctl"):
        add(SKIP, "systemd 服务", "没有 systemctl（Windows 或容器内）")
        return
    unit = "insect-backend"
    enabled = subprocess.run(
        ["systemctl", "is-enabled", unit], capture_output=True, text=True
    ).stdout.strip() or "unknown"
    active = subprocess.run(
        ["systemctl", "is-active", unit], capture_output=True, text=True
    ).stdout.strip() or "unknown"
    if enabled in {"enabled", "enabled-runtime"}:
        add(OK, "systemd 自启", f"is-enabled={enabled} is-active={active}")
    else:
        add(
            FAIL,
            "systemd 自启",
            f"is-enabled={enabled}；在项目根执行 sudo ./deploy/setup-pi.sh --center-url http://<电脑IP>:8000",
        )


# ---------------------------------------------------------------- 6 中心端
def check_center(cfg: dict) -> None:
    url = ((cfg.get("agent") or {}).get("center_url") or "").strip().rstrip("/")
    if not url:
        add(SKIP, "中心端地址", "config.yaml 没有 agent.center_url（纯单机演示时正常）")
        return
    if "192.168.1.10" in url:
        add(
            FAIL,
            "中心端地址",
            f"还是模板占位 {url}；改成电脑实际地址（如 http://192.168.5.69:8000），"
            "并同步 deploy/insect-backend.service 的 INSECT_AGENT_CENTER_URL",
        )
        return
    health = url + "/api/health"
    try:
        with urllib.request.urlopen(health, timeout=4) as resp:
            body = resp.read(200).decode("utf-8", "replace")
        add(OK, "中心端连通", f"GET {health} → {resp.status} {body[:80]}")
    except urllib.error.URLError as exc:
        add(FAIL, "中心端连通", f"连不上 {health}：{exc.reason}")
    except Exception as exc:  # noqa: BLE001
        add(FAIL, "中心端连通", f"{type(exc).__name__}: {exc}")


# ---------------------------------------------------------------- 7 磁盘与目录
def check_disk() -> None:
    usage = shutil.disk_usage(ROOT)
    free_gb = usage.free / (1024**3)
    if free_gb >= 2:
        add(OK, "磁盘空间", f"剩余 {free_gb:.1f} GB（≥2 GB 才够存图与报告）")
    else:
        add(FAIL, "磁盘空间", f"只剩 {free_gb:.1f} GB；清 outputs/ 或换卡")

    problems = []
    for rel in ("backend/data", "outputs", "uploads"):
        target = ROOT / rel
        try:
            target.mkdir(parents=True, exist_ok=True)
            probe = target / ".pi_preflight_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{rel}（{type(exc).__name__}）")
    if problems:
        add(FAIL, "目录可写", "；".join(problems) + " —— 检查属主，运行用户需是服务用户（pi）")
    else:
        add(OK, "目录可写", "backend/data、outputs、uploads")


# ---------------------------------------------------------------- 8 端口
def check_port() -> None:
    port = int(((load_config().get("server") or {}).get("port")) or 8000)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", port))
        add(OK, "端口可用", f"{port} 没有被占用")
    except OSError:
        add(WARN, "端口可用", f"{port} 已被占用（服务已经在跑就正常）")
    finally:
        sock.close()


def main() -> int:
    print("=" * 66)
    print("  树莓派（边缘端）上机自检")
    print(f"  项目根：{ROOT}")
    print(f"  机器  ：{platform.node()} / {platform.machine()} / {platform.system()}")
    print("=" * 66)
    cfg = load_config()
    check_python()
    model = check_weights(cfg)
    check_onnx(model)
    check_camera()
    check_service()
    check_center(cfg)
    check_disk()
    check_port()

    failed = sum(1 for level, _, _ in results if level == FAIL)
    warned = sum(1 for level, _, _ in results if level == WARN)
    skipped = sum(1 for level, _, _ in results if level == SKIP)
    print("-" * 66)
    print(f"  结果：{len(results)} 项，通过 {len(results) - failed - warned - skipped}，"
          f"失败 {failed}，警告 {warned}，跳过 {skipped}")
    if failed:
        print("  有 FAIL：按上面的提示修完再重跑本脚本。")
    else:
        print("  没有 FAIL：现场可以正式上线了（建议再用 journalctl -u insect-backend -f 观察一轮抓拍）。")
    print("=" * 66)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
