# Module Map

[简体中文](模块地图.md) | English

A map for first-time readers: where files live, what they are responsible for, and how data flows.

## 1. Two Runtime Modes

- **Center (default)**: `python start_all.py` → FastAPI + SQLite + the backend serves the built frontend from `vue-frontend/dist/`.
- **Edge (Raspberry Pi)**: `python start_all.py --edge` (or `INSECT_EDGE_MODE=1`) → same codebase, with `server.edge_mode=true`: the backend injects `window.__EDGE__` via `/__role.js` and the frontend narrows the available pages; the backend enables the device agent `edge_agent`.
- Both modes share one frontend build output; there are no separate `dist` / `dist-edge` builds anymore.

## 2. Backend `backend/app/`

### Entry Points and Infrastructure

| File | Responsibility |
|---|---|
| `main.py` | `create_app()` factory: middleware (CORS/GZip/security headers), router mounting, SPA and static asset hosting, startup/shutdown lifecycle, background maintenance loop, `/__role.js` |
| `config.py` | `Settings` and config section dataclasses, `config.yaml` loading and unknown-key warnings |
| `db.py` | SQLAlchemy engine/session, SQLite PRAGMAs (WAL, foreign keys, busy_timeout), `create_all`, `add_missing_columns`, `apply_migrations` |
| `models.py` / `schemas.py` | ORM table models / Pydantic request and response models |
| `deps.py` | Dependency injection: DB session, current user (including `tv` token version checks and initial password gate), device token, center-only guard `require_center` |
| `security.py` | Password hashing (bcrypt), JWT issuing/validation (login token / MJPEG ticket / media ticket), Ed25519 device signature |
| `ws/detection.py` | Browser real-time detection WebSocket (frame capture, inference, annotated result response; long-lived connection re-validates token; model switch shares the common flow) |
| `ws/agent.py` | Edge device WebSocket channel (video stream, heartbeat, status self-report; pairing and result upload go through HTTP `/api/devices/*`) |

### Routers `routers/` (mounted under `/api`)

| Router | Prefix | Responsibility |
|---|---|---|
| `health.py` | `/health` | Health check (returns even when no model is loaded) |
| `auth.py` | `/auth` | Register, login, edge auto-login `/auth/edge`, current user, password change, avatar, logout |
| `models.py` | `/models` | Model list, switch, upload/validation |
| `species.py` | `/species` | Species knowledge base and sample images |
| `detection.py` | `/detection` | Single image / batch / video / real-time stream detection entry points |
| `tasks.py` | `/tasks` | Detection task history, details, results, report export |
| `stats.py` | `/stats` | Dashboard summary statistics |
| `alerts.py` | `/alerts` | Alert list and acknowledgement |
| `devices.py` | `/devices` | Device pairing, binding, status, upload ingestion |
| `local_camera.py` | `/local-camera` | Local camera status and manual snapshots |
| `environment.py` | `/environment` | Temperature/humidity and other environment data queries/writes (center only; login required) |
| `lora.py` | `/lora` | LoRa receiver: ingest deliveries (requires `enabled` + `X-LoRa-Token`) and link status query (login required, center only) |
| `system.py` | `/system` | Host health (login required), edge agent status (login required; the edge can show its pairing code) |

### Services `services/` (grouped by responsibility)

| Group | Files | Responsibility |
|---|---|---|
| Inference | `detector.py`, `backends/` (`base.py` / `onnx_backend.py` / `torch_backend.py`), `quality.py`, `imaging.py` | Model loading and inference backends (ONNX / PyTorch; including the model-switch mutex gate), input quality gate, image processing and persistence |
| Camera and streams | `local_camera.py`, `capture.py`, `frame_hub.py`, `video.py`, `tracker.py`, `session.py` | Local scheduled snapshots, per-frame persistence, frame cache, real-time stream sessions, video and tracking |
| Edge and devices | `edge_agent.py`, `edge_agent_transport.py`, `edge_agent_state.py`, `device_ingest.py`, `device_signature.py`, `registry.py`, `presence.py` | Raspberry Pi outbound connection to the center (pairing, heartbeat, stream, upload, offline outbox), state persistence and transport wrapper, device upload ingestion and signature verification |
| Business | `alerts.py`, `environment.py`, `report.py`, `knowledge.py`, `species_samples.py`, `scenarios.py`, `model_switch.py`, `taskmeta.py`, `ownership.py`, `hostinfo.py`, `storage.py`, `maintenance.py`, `throttle.py`, `appdata.py` | Alert rules (`evaluate_task_safe` side-channel evaluation so failures do not affect detection results), environment sampling (mock / SHT31 + CRC), PDF/XLSX/DOCX reports, species knowledge, scenario file bootstrap, shared model-switch flow (used by HTTP and WebSocket, including rollback), storage and cleanup, rate limiting |
| LoRa | `routers/lora.py` | Receive-side-only endpoints (device-side codec/transmitter are not part of this repository; disabled by default) |

### Data Directories

- `backend/app/data/`: read-only package baseline (`label_map.json`, `species.json`, `alert_rules.yaml`, `profiles/`).
- `backend/data/`: writable runtime directory (`app.db`, `.jwt_secret`, device private keys, avatars, etc.), **not tracked in git**.

## 3. Frontend `vue-frontend/src/`

| Path | Responsibility |
|---|---|
| `main.ts` / `App.vue` / `role.ts` | Entry point and runtime role (`window.__EDGE__` → `APP_ROLE` / `IS_EDGE`) |
| `api/` | Backend API wrappers |
| `types/index.ts` | Global type definitions |
| `stores/` | Pinia state (`session.ts`, etc.) |
| `composables/` | `useDetectionSocket.ts` (real-time detection WebSocket), `useAnnotatedCanvas.ts` (annotated canvas), etc. |
| `router/` | `routes.center.ts` / `routes.edge.ts` / `routes.active.ts` (selected by `IS_EDGE`) |
| `views/` | Center-side views (dashboard, detect, history, alerts, devices, models, species, etc.; settings is only in the edge route table) |
| `views/mobile/` | Compact mobile views |
| `layouts/`, `components/`, `styles/` | Layouts, shared components and design tokens |

All charts are hand-written inline SVG; no ECharts dependency.

## 4. Startup, Deployment and Scripts

| Path | Responsibility |
|---|---|
| `start_all.py` | One-command local startup: dependency/port checks → uvicorn → open browser |
| `deploy/setup-pi.sh` | One-command Raspberry Pi install/upgrade (idempotent): apt dependencies, venv, systemd, permissions, `dist` check |
| `deploy/insect-backend.service` | Raspberry Pi systemd service unit |
| `deploy/config.pi.yaml` | Raspberry Pi edge config template (`onnx`, `edge_mode=true`, `agent.enabled=true`) |
| `deploy/find-center.sh` | LAN discovery of the center address |
| `scripts/pack_release.py` | Build offline delivery package `release/insect-monitor-<date>.zip` (excludes secrets/data/dependencies) |
| `scripts/pi_preflight.py` | Raspberry Pi preflight check (interpreter, weights, camera, service, connectivity, disk) |
| `tests/` | Offline pytest regression suite (see §7); `manual_smoke.py` requires a running service |

## 5. Three Main Data Flows

1. **Web detection**: the frontend uploads an image / opens a real-time stream → `routers/detection.py` → `services/detector.py` → results written to the database (`tasks`) → frontend queries/exports reports.
2. **Raspberry Pi edge**: `edge_agent.py` pairs and uploads results via HTTP (`/api/devices/*`), and streams/heartbeats via WebSocket (`/ws/agent`); inference runs locally with ONNX → center `device_ingest.py` idempotently stores results (using `(device_id, seq)` reservation; failed uploads release the reservation so retries can run immediately) → alerts and statistics.
3. **LoRa / environmental sensing**: a separate receiver process delivers detection results via `POST /api/lora/detection` (requires `lora.enabled=true` and `X-LoRa-Token`), stored in the `lora_detections` table; `environment.py` samples periodically and writes to the database (disabled by default; supports `mock` / `sht31`; if the configured `device_id` does not exist, records are stored without an owner).

## 6. Recommended Reading Order

For a first pass through the code, read from the outside in, thin to thick:

1. `create_app()` in `backend/app/main.py`: see how the app is assembled (middleware → routers → static assets → lifecycle)
2. `backend/app/routers/species.py`: the thinnest router; shows "routers only do validation and authorization, logic lives in services"
3. `backend/app/services/detector.py` + `services/backends/`: model loading and ONNX / PyTorch backend switching
4. `backend/app/ws/detection.py`: the full path of one real-time detection from frame receipt to result
5. `backend/app/services/edge_agent.py` (with `edge_agent_transport.py`, `edge_agent_state.py`): the edge agent state machine
6. Frontend: `src/main.ts` → `src/router/index.ts` → `src/views/DetectView.vue` → `src/composables/useDetectionSocket.ts`

One convention to remember before reading the code: **comments explain "why"; names explain "what"**. When something looks redundant (for example, the module-style access required in `edge_agent.py` instead of `from ... import`), look for the comment above it — it usually describes a pitfall that was hit before.

## 7. Tests and Quality Checks

```bash
python -m pytest -q tests
ruff check --select E4,E7,E9,F backend/app scripts tests start_all.py
```

| Test file | Coverage |
|---|---|
| `tests/test_core.py` | Rate limiting, inference backend resolution, config sections and unknown keys, runtime data directory bootstrap |
| `tests/test_api_smoke.py` | App startup/health check, register/login, auth boundaries, password-change revocation with a new token, edge auto-login still working after logout/token version changes, task deletion |
| `tests/test_model_switch.py` | Model switch static validation (existence/format/role), switch mutex, `unload` |
| `tests/test_lora_api.py` | LoRa gating, fail-closed token, device validation, payload limits, idempotency, `/link` login requirement and UTC output |
| `tests/test_environment.py` | Environment sampling upsert, mock ranges, SHT31 CRC decoding, explicit BME280 rejection, missing `device_id` degradation |
| `tests/test_device_ingest.py` | Device upload failure releases reservation and allows immediate retry, idempotency, DONE tasks are not overwritten, alert side-channel failures do not affect results |
| `tests/test_edge_agent.py` | Edge agent upload status-code semantics: 409/408/429/5xx retryable, other 4xx permanently rejected |
| `tests/manual_smoke.py` | Integration smoke test against a running service (not a pytest case) |
| `tests/conftest.py` | pytest path fixture: adds `backend/` to `sys.path` so tests can `import app.*` directly |
