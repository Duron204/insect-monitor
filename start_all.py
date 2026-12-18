# -*- coding: utf-8 -*-
"""一键启动害虫与病虫害识别监测系统（后端 + 已构建的前端页面）。

用法（任选其一）：
    PyCharm 里右键运行本文件      # 用它配置的解释器
    python start_all.py                # 用当前解释器；依赖缺失时只提示，不换解释器
    python start_all.py --port 8080    # 临时换端口
    python start_all.py --no-browser   # 不自动打开浏览器

做三件事：
1. 用**当前解释器**跑（不新建、不切换虚拟环境）：缺依赖时按提示装到该环境即可；
2. 按 config.yaml 的 server.host / server.port 启动 uvicorn；
3. 等 /api/health 通过后自动打开浏览器（模型预加载可能要十几秒）。
按 Ctrl+C 停止。
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8000


BASE_MODULES = (
    "fastapi",
    "uvicorn",
    "yaml",
    "sqlalchemy",
    "pydantic",
    "numpy",
    "PIL",
    "cv2",
    "jwt",
    "bcrypt",
    "multipart",
)
# 报告导出（PDF 表格 + 二维码）只有中心端用；树莓派上装 reportlab/segno 纯属浪费，
# 边缘端镜像（deploy/requirements-edge.txt）也就不再被这两个包卡住启动。
REPORT_MODULES = ("reportlab", "segno")
TORCH_MODULES = ("torch", "torchvision", "ultralytics")
ONNX_MODULES = ("onnxruntime",)
MIN_PYTHON = (3, 10)


def config_data() -> dict:
    """轻量读 config.yaml（启动阶段，坏配置不该拦住启动）。"""
    cfg = ROOT / "config.yaml"
    if not cfg.exists():
        return {}
    try:
        import yaml

        data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # 配置坏了不该拦住启动
        print(f"[启动] 读取 config.yaml 失败，用默认值：{exc}")
        return {}


def inference_backend() -> str:
    """当前该装哪套推理依赖：torch（PC）.pt 还是 onnxruntime（树莓派）.onnx。

    边缘端不装 torch/ultralytics，所以不能再用「有没有 torch」判断环境是否可用，
    否则树莓派上会被误判成"依赖缺失"。

    `auto` 必须在这里就解析成具体后端：依赖检查发生在导入推理模块之前，
    不能等后端工厂再按权重后缀决定。否则默认的 `auto + .pt` 会被当成
    "需要 torch"，而 README 让用户装的是不含 torch 的轻量 requirements.txt。
    """
    section = config_data().get("inference") or {}
    backend = str(section.get("backend", "torch")) if isinstance(section, dict) else "torch"
    backend = (os.environ.get("INSECT_INFERENCE_BACKEND", backend) or "torch").strip().lower()
    if backend == "auto":
        model = os.environ.get("INSECT_INFERENCE_MODEL") or (
            str(section.get("default_model", "")) if isinstance(section, dict) else ""
        )
        backend = "onnx" if model.strip().lower().endswith(".onnx") else "torch"
    return backend


def _env_bool(name: str) -> bool | None:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return None
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _is_edge_mode() -> bool:
    """与后端 config.py 同一优先级：环境变量 > config.yaml 的 server.edge_mode > 默认 false。

    只看环境变量的话，树莓派上按 config.pi.yaml 配了 edge_mode: true 却不带 --edge
    启动时，会被当成中心端去检查 reportlab/segno 等边缘端不装的依赖，直接退出。
    """
    env = _env_bool("INSECT_EDGE_MODE")
    if env is not None:
        return env
    section = config_data().get("server") or {}
    return bool(section.get("edge_mode", False)) if isinstance(section, dict) else False


def required_modules() -> tuple[str, ...]:
    modules: tuple[str, ...]
    if inference_backend() == "onnx":
        modules = BASE_MODULES + ONNX_MODULES
    else:
        modules = BASE_MODULES + TORCH_MODULES
    if not _is_edge_mode():
        modules = modules + REPORT_MODULES
    return modules


def missing_modules() -> list[str]:
    import importlib.util

    return [name for name in required_modules() if importlib.util.find_spec(name) is None]


def dependency_hint() -> str:
    if inference_backend() == "onnx":
        if _is_edge_mode():
            return "pip install -r deploy/requirements-edge.txt"
        return "pip install -r requirements.txt（已含 onnxruntime）"
    return "pip install -r requirements-torch.txt"


def has_dependencies() -> bool:
    """当前解释器是否够用：Python 版本达标且装齐本端推理依赖（PyCharm 配好的环境通常满足）。"""
    return sys.version_info >= MIN_PYTHON and not missing_modules()


def _enable_utf8_console() -> None:
    """Windows 控制台默认 GBK，日志里的中文/符号会花屏；能切就切到 UTF-8。"""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
    except Exception:  # noqa: BLE001 - 拿不到控制台就保持原样
        pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - 非 TextIOWrapper 时忽略
            pass


def relaunch_if_needed(argv: list[str]) -> None:
    """依赖不全时不换解释器，只说明缺什么、该往哪个环境装。

    本项目**不再自带 .venv**：换一台电脑就用那台电脑自己的 Python 环境
    （例如 D:\\python\\envs\\mynve），把 requirements.txt 装进该环境即可。
    真的想切到别的解释器时，显式设置环境变量 INSECT_PYTHON。
    """
    if "--edge" in argv:
        # 必须在依赖检查之前生效：后面所有判断都按边缘端（onnx）来解释。
        # 直接赋值而不是 setdefault：环境里已有 INSECT_EDGE_MODE=0 时 --edge 也要生效。
        os.environ["INSECT_EDGE_MODE"] = "1"
    if has_dependencies():
        return

    env_python = os.environ.get("INSECT_PYTHON", "").strip()
    target = Path(env_python) if env_python else None
    if target is not None and target.exists():
        try:
            if target.resolve() != Path(sys.executable).resolve():
                print(f"[启动] 按 INSECT_PYTHON 切到：{target}")
                code = subprocess.call([str(target), str(Path(__file__).resolve()), *argv])
                sys.exit(code)
        except OSError:
            pass

    missing = ", ".join(missing_modules()) or "（未知）"
    print(f"[启动] 当前解释器缺少依赖：{missing}")
    print(f"       解释器：{sys.executable}")
    print(f"       装到当前环境即可：{dependency_hint()}")
    print("       本项目不新建 .venv；换机器时用那台机器自己的 Python 环境。")
    sys.exit(1)


def server_conf() -> tuple[str, int]:
    """读 config.yaml 的 server 段，环境变量优先（与后端保持一致）。"""
    host, port = DEFAULT_HOST, DEFAULT_PORT
    server = config_data().get("server") or {}
    if isinstance(server, dict):
        try:
            host = str(server.get("host", host))
            port = int(server.get("port", port))
        except (TypeError, ValueError):
            print("[启动] server.host/port 配置无效，用默认值")
    host = os.environ.get("INSECT_HOST", host)
    try:
        port = int(os.environ.get("INSECT_PORT", port))
    except ValueError:
        pass
    return host, port


def lan_ip() -> str:
    """拿一个能对外的本机地址，给树莓派/手机连接用。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def open_browser_when_ready(port: int, timeout_s: int = 180) -> None:
    url = f"http://127.0.0.1:{port}/api/health"
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                if resp.status == 200:
                    webbrowser.open(f"http://127.0.0.1:{port}/")
                    print(f"[启动] 已就绪，浏览器打开 http://127.0.0.1:{port}/")
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(1.5)
    print(f"[启动] 等了 {timeout_s} 秒后端仍未响应，请查看上面的日志")


def port_in_use(host: str, port: int) -> bool:
    probe_host = "127.0.0.1" if host in {"0.0.0.0", ""} else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.6)
        return sock.connect_ex((probe_host, port)) == 0


PAIRING_NOTICE = BACKEND / "data" / "agent_pairing.txt"
AGENT_STATE = BACKEND / "data" / "agent.json"


def agent_enabled() -> bool:
    """边缘端是否启用了上报代理（决定要不要在命令行等配对码）。"""
    section = config_data().get("agent") or {}
    enabled = bool(section.get("enabled", False)) if isinstance(section, dict) else False
    env = os.environ.get("INSECT_AGENT_ENABLED", "").strip().lower()
    if env:
        enabled = env in {"1", "true", "yes", "on"}
    return enabled


def _agent_bound() -> bool:
    """已经绑定过中心（agent.json 里有 device_token）就不用配对码了。"""
    import json

    try:
        data = json.loads(AGENT_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(data.get("device_token"))


def watch_pairing_code(timeout_s: int = 900, interval_s: float = 2.0) -> None:
    """边缘端启动后，把中心分配的配对码直接打印在命令提示符里。

    启动一次就能看到码；5 分钟过期后边缘代理会自动换新码，这里会把新码再打印一遍，
    直到配对成功（或 timeout_s 到）。所以不用再 `cat backend/data/agent_pairing.txt`。
    """
    started = time.time()
    shown = ""
    while time.time() - started < timeout_s:
        if _agent_bound():
            print("\n[提示] 配对成功，本机已绑定中心服务器。\n", flush=True)
            return
        code = ""
        try:
            if PAIRING_NOTICE.stat().st_mtime >= started - 2:
                raw = PAIRING_NOTICE.read_text(encoding="utf-8")
                code = "".join(ch for ch in raw if ch.isdigit())
        except OSError:
            code = ""
        if code and code != shown:
            shown = code
            print("", flush=True)
            print("=" * 60, flush=True)
            print(f"  树莓派配对码： {code}", flush=True)
            print("  在中心端网页「我的设备」→「添加设备」里输入这 6 位数字", flush=True)
            print("  5 分钟内有效；过期会自动换新码，这个窗口里会直接刷新出新码", flush=True)
            print("=" * 60, flush=True)
            print("", flush=True)
        time.sleep(interval_s)
    if not _agent_bound():
        print(
            "[提示] 仍未完成配对：请确认中心服务器地址可达、agent.enabled=true；"
            "稍后也可查看 backend/data/agent_pairing.txt",
            flush=True,
        )


def main(argv: list[str]) -> int:
    _enable_utf8_console()
    relaunch_if_needed(argv)

    conf_host, conf_port = server_conf()
    parser = argparse.ArgumentParser(description="一键启动害虫与病虫害识别监测系统")
    parser.add_argument("--host", default=conf_host, help=f"监听地址，默认 {conf_host}")
    parser.add_argument("--port", type=int, default=conf_port, help=f"端口，默认 {conf_port}")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--reload", action="store_true", help="改代码自动重载（开发用）")
    parser.add_argument(
        "--no-watch-pairing",
        action="store_true",
        help="不在命令行等待并打印树莓派配对码（默认边缘端会打印）",
    )
    parser.add_argument(
        "--edge",
        action="store_true",
        help="以树莓派（边缘端）模式启动，等价于设置 INSECT_EDGE_MODE=1",
    )
    args = parser.parse_args(argv)
    if args.edge:
        os.environ["INSECT_EDGE_MODE"] = "1"
    edge_mode = _is_edge_mode()

    if not (BACKEND / "app" / "main.py").exists():
        print(f"[启动] 找不到 {BACKEND / 'app' / 'main.py'}，请在项目根目录运行本文件")
        return 1

    # 单一构建产物 dist（中心/边缘共用，边缘端运行期按 __EDGE__ 收窄页面）；
    # 启动时就把缺件说清楚，免得起来以后只看到一个 404 的首页。
    dist_dir = ROOT / "vue-frontend" / "dist"
    if not (dist_dir / "index.html").is_file():
        print(
            f"[启动] 警告：找不到 {dist_dir.relative_to(ROOT)}/index.html，页面将无法访问；"
            f"请先在 vue-frontend 下构建（npm run build）。"
        )

    if port_in_use(args.host, args.port):
        print(f"[启动] 端口 {args.port} 已被占用。可能已有一个后端在跑，")
        print(f"       直接打开 http://127.0.0.1:{args.port}/ 试试；否则先关掉占用的程序。")
        return 1

    try:
        import uvicorn
    except ImportError:
        print("[启动] 缺少 uvicorn，请先执行：pip install -r requirements.txt")
        return 1

    sys.path.insert(0, str(BACKEND))
    os.chdir(ROOT)  # config.yaml、outputs、uploads 都相对项目根

    # ---- 建 app ------------------------------------------------------------
    # reload 模式必须传 import 字符串给 uvicorn，非 reload 模式直接建对象。
    app = None
    if not args.reload:
        from app.main import create_app  # noqa: PLC0415 - 必须在 sys.path 注入之后

        app = create_app()

    shown_host = "127.0.0.1" if args.host in {"0.0.0.0", ""} else args.host
    print("=" * 58)
    print("  害虫与病虫害识别监测系统")
    print(f"  解释器   : {sys.executable}")
    print(f"  运行模式 : {'边缘端（树莓派）' if edge_mode else '中心端'}")
    print(f"  推理后端 : {inference_backend()}")
    print(f"  本机访问 : http://{shown_host}:{args.port}/")
    if args.host in {"0.0.0.0", ""}:
        print(f"  局域网   : http://{lan_ip()}:{args.port}/   （树莓派填这个）")
    print(f"  接口文档 : http://{shown_host}:{args.port}/docs")
    if edge_mode:
        print("  浏览器打开后会自动登录本机边缘账号（无需注册）；按 Ctrl+C 停止")
    else:
        print("  浏览器打开后注册一个账号即可使用；按 Ctrl+C 停止")
    print("=" * 58)

    if not args.no_browser:
        threading.Thread(
            target=open_browser_when_ready, args=(args.port,), daemon=True
        ).start()

    # 边缘端（树莓派）：把配对码直接打在命令提示符里，省得再 cat 文件
    if (edge_mode or agent_enabled()) and not args.no_watch_pairing:
        threading.Thread(target=watch_pairing_code, daemon=True).start()

    try:
        if app is not None:
            uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        else:
            # reload 模式：uvicorn 在**子进程**里重新 import 目标模块。
            # 光设 PYTHONPATH 不够可靠（实测子进程没带上），必须再用
            # `app_dir` 把它插进子进程的 sys.path。
            uvicorn.run(
                "app.main:create_app",
                factory=True,
                host=args.host,
                port=args.port,
                reload=True,
                log_level="info",
                app_dir=str(BACKEND),
            )
    except KeyboardInterrupt:
        pass
    print("[启动] 已停止")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
