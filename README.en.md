# Insect & Pest Identification Monitoring System

[简体中文](README.md) | English

**System architecture (V3.0)**

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 280, "rankSpacing": 30}, "themeVariables": {"lineColor": "#7d8796"}}}%%
flowchart LR
    subgraph edge["Edge · Raspberry Pi 5 (in the field)"]
        direction TB
        capture["Capture: camera (picamera2 / OpenCV) + SHT31 (I²C)"]
        perception["Perception: YOLO11s, two profiles (insect15 / corn)"]
        gate["Quality gate: blurred / too small is only flagged, no boxes removed"]
        tracking["Tracking: IoU within a frame + counting by cross-image registration (P4, optional)"]
        framing["Framing: results + environment + seq (saved locally first)"]
        agent["Edge agent<br/>Primary: Wi-Fi / 4G<br/>Backup: LoRa outbox"]
        cache["Local cache + image retention (storage watermark)"]
        health["Device health: RSSI / SNR / packet loss / clock offset"]
        pairing["Pairing and security: pairing code + Ed25519 device verification"]
        capture --> perception --> gate --> tracking --> framing --> agent --> cache --> health
        health ~~~ pairing
    end

    wifi["Wi-Fi / 4G public internet<br/>HTTP + WS (outbound connection)"]

    subgraph loragroup["LoRa transport and gateway"]
        direction TB
        lora["LoRa 470 MHz SF7 transparent mode<br/>Results + environment only, ≤220 B"]
        receiver["Separate LoRa receiver process<br/>Exclusive serial port · CRC · deduplication · ACK · redelivery from spool"]
        lora --> receiver
    end

    subgraph central["Central platform · FastAPI + Vue 3"]
        direction TB
        access["Access layer: single-user login (bound devices) + device token"]
        service["Service layer: detection / tasks / alerts / report export"]
        data["Data layer: SQLite WAL<br/>9 tables + 2 new (LoRa / environment)"]
        presentation["Presentation layer: Vue 3 central UI / mobile web (H5) / mini program / APK"]
        observability["Observability: link health · storage watermark · model version"]
        security["Security: ownership check (404) · session revocation (tv)"]
        crosscutting["Cross-cutting: UTC throughout · audit hash chain · scope statement (no guarantee for unknown classes)"]
        deployment["Deployment: central computer / standalone edge device (edge_mode)"]
        access --> service --> data --> presentation --> observability
        observability ~~~ security ~~~ crosscutting ~~~ deployment
    end

    %% Link the groups, not the boxes inside them: linking inner boxes makes Mermaid ignore "direction TB"
    edge -->|Primary| wifi -->|To access layer| central
    edge -->|Backup| loragroup -->|To data layer| central

    classDef existing fill:#eaf0fb,stroke:#7a94c0,color:#111
    classDef added fill:#e7f4e7,stroke:#6faa7b,color:#111
    classDef modified fill:#eaf0fb,stroke:#6faa7b,stroke-width:4px,color:#111
    classDef link fill:#fff7e4,stroke:#cfa632,color:#111
    classDef group fill:#f8f9fd,stroke:#9aa5b5,color:#111
    class capture,perception,gate,framing,cache,pairing,access,service,presentation,crosscutting,deployment existing
    class tracking,health,receiver,observability,security added
    class agent,data modified
    class wifi,lora link
    class edge,loragroup,central group
```

Blue: existing capability. Green: added in this version. Blue with a green border: existing module, modified. Yellow: transport link.

- **Link selection:** if Wi-Fi fails, LoRa sends the same `seq`. The central platform removes duplicates by unique key, so both channels write to the same result.
- **LoRa receiver:** it runs separately from the web process, so a web restart loses no packets. Failures go to the spool for redelivery.
- **Out of scope:** RBAC / role system, WeChat / webhook notifications, LoRa image transfer, full ECharts, a separate image management page, and multi-tenancy.

**One Raspberry Pi watches a field.** A Raspberry Pi 5 photographs the field on a schedule, runs YOLO11s locally to identify 15 pest classes, and reports results and images to a central server. The center handles tasks, alerts, statistics, reports and device management. Optional temperature/humidity sampling and a LoRa 470 MHz receiver endpoint are included (disabled by default; the LoRa device-side transmitter is not part of this repository).

- Positioning: a low-cost, weak-network/offline-friendly pest monitoring **open-source engineering reference** for small farms; not a SaaS and makes no plant-protection decisions.
- Shape: single-machine center (FastAPI + SQLite + Vue 3); the Raspberry Pi edge runs the same codebase with `--edge`.

> ⚠️ Research/engineering prototype. Detection results are for reference only and do not replace manual review or professional forecasting; nothing here is pesticide advice.

## 1. Quick Start

### Option A: offline package (recommended)

1. Download `insect-monitor-<date>.zip` from GitHub Releases and unzip it (includes source, `vue-frontend/dist/`, `weights/` and start scripts).
2. Install dependencies:
   - default model is `weights/insect-yolo11s.pt` (PyTorch): `python -m pip install -r requirements-torch.txt`
   - or switch to the lightweight ONNX model (no PyTorch): `python -m pip install -r requirements.txt`, then set `inference.default_model` in `config.yaml` to `weights/edge/insect-yolo11s-640.onnx`
3. Run `python start_all.py` and open <http://127.0.0.1:8000>.

### Option B: from source (developers)

Requires Python 3.10+; Node.js 20.19+ or 22.12+ (only for building the frontend).

```powershell
python -m pip install -r requirements-torch.txt   # or requirements.txt + ONNX model
cd vue-frontend && npm ci && npm run build && cd ..
# weights are not in git: download weights-<date>.zip from Releases into the repo root
python start_all.py
```

- The repository-root `config.yaml` uses `weights/insect-yolo11s.pt` by default; the Raspberry Pi template `deploy/config.pi.yaml` uses the ONNX model by default.
- Tests: `python -m pip install -r requirements-dev.txt` then `python -m pytest -q tests`.
- Lint: `ruff check --select E4,E7,E9,F backend/app scripts tests start_all.py`.

### Raspberry Pi 5 (edge)

Build the frontend once on a dev machine so `vue-frontend/dist/index.html` exists, then:

```bash
cd deploy && sudo bash setup-pi.sh --center-url http://<center-ip>:8000
```

The script sets up `.venv`, installs dependencies, writes and starts the `insect-backend` systemd service. Check it with `./.venv/bin/python scripts/pi_preflight.py`.

## 2. Layout

| Path | Purpose |
|---|---|
| `backend/app/` | FastAPI: routers, services, SQLite, inference, reports |
| `vue-frontend/` | Vue 3 frontend; `dist` is served by the backend |
| `deploy/` | Raspberry Pi install script, systemd unit, `config.pi.yaml` |
| `scripts/` | Pi preflight check and release packaging |
| `tests/` | Offline pytest suite (config, rate limit, API smoke, LoRa, model switching, edge agent) |
| `docs/` | Module map, deployment guide, preview image |
| `weights/` | Model weights (not in git; shipped via Releases) |
| `datasets/` | Training/validation data, not distributed |

## 3. Tech Stack

Python 3.10+ / FastAPI / SQLAlchemy 2 + SQLite (WAL) / YOLO11s (ONNX Runtime, optional Ultralytics PyTorch) / OpenCV / Vue 3.5 + TS + Vite + Element Plus + Pinia / hand-drawn SVG charts (no ECharts).

## 4. Known Limits

- Closed-set model: unknown pests are mapped to the closest trained class and marked `uncertain`.
- Heavy occlusion or clustered insects can undercount; quality warnings are shown instead of editing images.
- LoRa is receive-side only (`POST /api/lora/detection`); environmental sensors support `mock` / `sht31` (Linux only), BME280 is not implemented.
- The web UI is currently Chinese-only.
- No blockchain, no external verification of results.

## 5. Documentation

- [Module map (English)](docs/module-map.en.md) ([中文](docs/模块地图.md))
- [Deployment guide (English)](docs/deployment.en.md) ([中文](docs/部署文档.md))

## 6. License and Third-Party Notices

- **Project code**: [MIT](LICENSE).
- **Model weights**: The bundled YOLO weights (`weights/insect-yolo11s.pt`, `weights/edge/*.onnx`, and the `corn-yolov8n` artifacts, which are a third-party trained artifact) were trained and/or exported with the [Ultralytics](https://github.com/ultralytics/ultralytics) YOLO11 / YOLOv8 toolchain. Ultralytics is licensed under AGPL-3.0; unless you hold a commercial Ultralytics license, these model weights and their ONNX exports are distributed under **AGPL-3.0** terms. Review Ultralytics' licensing obligations before commercial or closed-source use.
- **Training data**: `datasets/` is not redistributed with this repository or release packages. The 15-class pest subset comes from the third-party educational/public dataset InsectPest_SIXU by 思绪无限 (sixuwuxian, <https://www.cnblogs.com/sixuwuxian/>; the attribution file `label_name.py` ships with the dataset and is not tracked in git); the 11-class corn disease subset comes from a third-party public dataset in Roboflow export format. They are used for model training and research only; upstream redistribution licenses have not been fully verified. Verify and obtain any required permissions before reusing or redistributing the images.
