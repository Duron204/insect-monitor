# Deployment Guide

[简体中文](部署文档.md) | English

## 1. Environment

- PC: Python 3.10+; Node.js 20.19+ or 22.12+ is required to build the frontend.
- Raspberry Pi: Pi OS 64-bit, Python 3.10+ (`setup-pi.sh` creates a `.venv` for that interpreter).

## 2. Install Dependencies

- Default model (`weights/insect-yolo11s.pt`, PyTorch): `python -m pip install -r requirements-torch.txt`
- Lightweight ONNX runtime (no PyTorch, recommended for Raspberry Pi): `python -m pip install -r requirements.txt`, then set `inference.default_model` in `config.yaml` to `weights/edge/insect-yolo11s-640.onnx`
- Development/tests: `python -m pip install -r requirements-dev.txt`
- Raspberry Pi: `sudo bash deploy/setup-pi.sh --center-url http://<center-ip>:8000`
  (`setup-pi.sh` uses the ONNX defaults in `deploy/config.pi.yaml` and installs `deploy/requirements-edge.txt`; see §4.)

## 3. Prepare Frontend and Weights

- For source runs, build the frontend first: `cd vue-frontend && npm ci && npm run build && cd ..`
- Weights are not tracked in git: download `weights-<date>.zip` from Releases and extract it into the repository root (the offline package already includes it).

## 4. Start

- Center (local machine): `python start_all.py` (backend + hosted frontend + local camera).
- Raspberry Pi edge: `cd deploy && sudo bash setup-pi.sh --center-url http://<center-ip>:8000` — the script creates `.venv`, installs dependencies, and writes and **starts** the `insect-backend` systemd service; view logs with `journalctl -u insect-backend -f`. For a manual foreground run use `./.venv/bin/python start_all.py --edge` (stop the service first).
- Open <http://127.0.0.1:8000> in a browser (on the Raspberry Pi use `http://<Pi-IP>:8000`; edge mode logs in automatically).

## 5. Verify

- Health check: `curl http://127.0.0.1:8000/api/health` should return `"status":"ok"` and `"model_loaded":true`.
- Web UI: open the login page, register or log in, and upload an image to complete a detection.
- Tests: `python -m pytest -q tests` should pass (coverage is listed in [Module Map §7](module-map.en.md#7-tests-and-quality-checks)); lint: `ruff check --select E4,E7,E9,F backend/app scripts tests start_all.py` (both tools are in `requirements-dev.txt`).
- Raspberry Pi preflight: `./.venv/bin/python scripts/pi_preflight.py` (use the venv interpreter; system Python is missing dependencies).
- Environmental sensor: `environment.sensor: sht31` needs `smbus2` (installed with `requirements*.txt`, importable on Linux only; use `mock` on a Windows development machine).

## 6. Packaging a Release

- `python scripts/pack_release.py` → `release/insect-monitor-<date>.zip`.
