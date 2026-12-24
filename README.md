# 害虫与病虫害识别监测系统

[English](README.en.md) | 简体中文

![项目预览](docs/docimg/hero.png)

**一台树莓派，看住一片田。** 树莓派 5 在田间定时拍照，YOLO11s 在本地识别 15 类害虫，把结果与照片上报到中心端；中心端负责任务、告警、统计、报告与设备管理。可选温湿度采集与 LoRa 470MHz 接收端接口（默认关闭，设备到货后启用；LoRa 设备侧编解码/发送端不在本仓库）。

- 定位：面向小农户的低成本、弱网/断网可用的虫情监测**开源工程参考**；不是 SaaS、不做植保决策。
- 形态：中心端单机部署（FastAPI + SQLite + Vue 3），树莓派边缘端同一套代码用 `--edge` 启动。

> ⚠️ 本项目是学习与研究用的工程原型。识别结果只作辅助参考，不替代人工复核与专业测报，不构成植保用药建议。

## 1. 快速开始

### 方式 A：离线包（推荐，解压即用）

1. 在 GitHub Releases 下载 `insect-monitor-<日期>.zip` 并解压。
   离线包已包含后端源码、前端构建产物 `vue-frontend/dist/`、模型权重 `weights/` 与启动脚本。
2. 安装依赖：
   - 默认模型 `weights/insect-yolo11s.pt`（PyTorch）：

     ```powershell
     python -m pip install -r requirements-torch.txt
     ```

   - 或改用轻量 ONNX 模型（约 38 MB，不需要 PyTorch）：安装 `python -m pip install -r requirements.txt`，并把 `config.yaml` 的 `inference.default_model` 改为 `weights/edge/insect-yolo11s-640.onnx`（树莓派模板 `deploy/config.pi.yaml` 默认就是该 ONNX 模型）

3. 启动：

   ```powershell
   python start_all.py
   ```

   浏览器打开 <http://127.0.0.1:8000>（首次加载模型需要几秒）。`serve_frontend: true` 时后端同源托管 `vue-frontend/dist`，不需要另起前端服务。

### 方式 B：从源码运行（开发者）

前提：Python 3.10+；Node.js 20.19+ 或 22.12+（仅构建前端时需要）。

```powershell
# 1) 后端依赖：默认 .pt 模型需要 PyTorch；若改用轻量 ONNX，改装 requirements.txt 并修改 config.yaml 的 default_model
python -m pip install -r requirements-torch.txt

# 2) 前端构建（仓库不含 dist/，只需一次；改前端后重跑）
cd vue-frontend
npm ci
npm run build
cd ..

# 3) 模型权重（仓库不含 weights/，约 75 MB）
#    从 Releases 下载 weights-<日期>.zip 解压到项目根目录，或把自己的 YOLO 权重放进 weights/

# 4) 启动（后端 + 托管前端 + 本机摄像头）
python start_all.py
```

- 命令里的 `python` 指你自己选定的解释器；本项目不强制虚拟环境，用别的解释器时换成对应路径即可。
- `start_all.py` 会先检查依赖和端口，缺什么直接给出安装命令。
- 开发/测试依赖：`python -m pip install -r requirements-dev.txt`（含 pytest / httpx / ruff），然后 `python -m pytest -q tests`；静态检查：`ruff check --select E4,E7,E9,F backend/app scripts tests start_all.py`。
- `tests/manual_smoke.py` 是面向“已启动服务”的集成冒烟脚本，不属于 pytest 用例：`python tests/manual_smoke.py`（可用 `BASE` 指定地址）。

### 树莓派 5（边缘端）

> 部署前先在开发机构建一次前端，确认 `vue-frontend/dist/index.html` 存在（中心/边缘共用同一份构建产物）。

```bash
cd deploy && sudo bash setup-pi.sh --center-url http://<中心IP>:8000
```

脚本会装好 `.venv` 依赖、写入并**自动启动** systemd 服务 `insect-backend`，浏览器打开 `http://<Pi 的 IP>:8000` 会自动登录本机边缘账号。查看状态：`systemctl status insect-backend` / `journalctl -u insect-backend -f`。

`setup-pi.sh` 默认**保留现场 `config.yaml`**（修改前先备份为 `config.yaml.bak.<时间戳>`），只就地改 `center_url`/`agent.name`；确需用 `deploy/config.pi.yaml` 重置才加 `--force-config`。装完用 venv 里的解释器做上机自检：`./.venv/bin/python scripts/pi_preflight.py`（系统 python 缺依赖，会误报）。

- 想手工前台运行（例如调试）：先 `sudo systemctl stop insect-backend`，再 `./.venv/bin/python start_all.py --edge`。

边缘模式由后端 `edge_mode`（或 `INSECT_EDGE_MODE=1`）决定：前端只有一份构建产物，`/__role.js` 注入 `window.__EDGE__` 后运行期收窄页面集合。

## 2. 目录

| 路径 | 作用 |
|---|---|
| `backend/app/` | FastAPI：路由、服务、SQLite、推理、报告 |
| `vue-frontend/` | Vue 3 前端；`dist` 由后端托管 |
| `deploy/` | 树莓派安装脚本、systemd、`config.pi.yaml` |
| `scripts/` | 上机预检与发布打包脚本 |
| `tests/` | pytest 离线回归：配置/限流、API 冒烟、LoRa、模型切换、环境采样、设备上报与告警旁路、边缘代理上报语义；`manual_smoke.py` 需先启动服务 |
| `docs/` | [模块地图](docs/模块地图.md)、[部署文档](docs/部署文档.md) 与项目预览图 |
| `weights/` | 模型权重（`.pt` / `.onnx`），不进 git，随 Releases / 离线包分发 |
| `datasets/` | 训练/验证数据，约 1.3 GB，不分发 |
| `config.yaml` | 端口、数据库、推理、摄像头、边缘代理、LoRa、环境、安全 |

## 3. 配置要点（`config.yaml`）

| 段 | 关键项 | 说明 |
|---|---|---|
| `server` | `host` / `port` / `serve_frontend` / `edge_mode` | 边缘端 `host` 用 `0.0.0.0`，手机才连得进 |
| `inference` | `backend: auto` / `default_model` | 默认指向 `.pt`；`auto` 按权重后缀选 onnx/torch |
| `database` | `url` | 默认 `sqlite:///./backend/data/app.db`，WAL 模式 |
| `storage` | `uploads_dir` / `outputs_dir` / `retention_days` | 产物留存与清理（启动清理默认关闭） |
| `security` / `agent` | JWT、设备配对、Ed25519 | 设备令牌与登出失效（`tv`） |
| `lora` / `environment` | `enabled` / `token`、传感器与采样间隔 | 默认关闭；LoRa 仅接收端（`enabled: true` 且 `token` 非空才接收投递；`/api/lora/link` 需登录）；环境传感器支持 `mock` / `sht31`（`sht31` 依赖 `smbus2`，已随 requirements 安装，仅 Linux 可导入） |

## 4. 技术栈

Python 3.10+ / FastAPI / SQLAlchemy 2 + SQLite(WAL) / YOLO11s（ONNX Runtime，可选 Ultralytics PyTorch）/ OpenCV / Vue 3.5 + TS + Vite + Element Plus + Pinia / 自绘 SVG 图表（无 ECharts）。

## 5. 已知边界（如实说明）

- 没有区块链、没有任务存证/对外验真，也没有操作审计日志；系统只做识别与监测。
- 识别只覆盖训练过的类；闭集模型会把未知虫种归到最像的一类并标 `uncertain`，不保证分类正确。
- 遮挡、粘连时计数会偏少，系统只提示质量，不硬修图。
- LoRa 仅保留接收端接口（`POST /api/lora/detection` 需 `lora.enabled=true` 且带 `X-LoRa-Token`；`GET /api/lora/link` 需登录），设备侧编解码/发送端不在本仓库；温湿度默认关闭（支持 `mock` / `sht31`，BME280 尚未实现）。

## 6. 发布与部署

- 打离线包：`python scripts/pack_release.py` → `release/insect-monitor-<日期>.zip`（含 `dist`、权重与启动脚本；自动排除 `.venv`、`node_modules`、`datasets`、`outputs`、`backend/data` 等）。
- 发到 GitHub Releases 时一并上传：`insect-monitor-<日期>.zip`，以及可选的 `weights-<日期>.zip`（仅 `weights/` 目录，供源码用户下载）。
- 发版前先跑：`python -m pytest -q tests` 与 `ruff check --select E4,E7,E9,F backend/app scripts tests start_all.py`。

## 7. 文档

- [模块地图](docs/模块地图.md)：代码结构导览（后端路由/服务、前端、部署脚本、数据流）｜[English](docs/module-map.en.md)
- [部署文档](docs/部署文档.md)：安装依赖、启动、验证的简明步骤｜[English](docs/deployment.en.md)

## 8. 常见问题

- **端口被占**：`start_all.py` 会先检查；Windows 上结束旧进程用 `powershell -c "Stop-Process -Id <pid> -Force"`。
- **前端改了没生效**：`npm run build` 后刷新；首页响应是 `no-cache`，静态资源带 hash。
- **推理很慢**：树莓派优先用 `.onnx`；`.pt` 需 torch，首次加载约数秒。
- **数据库锁**：只跑一个后端实例；备份时连 `app.db-wal` 一起拷。
- **提示模型未加载**：确认 `weights/` 下有对应权重文件；默认 `.pt` 需要 PyTorch（`requirements-torch.txt`），`.onnx` 需要 `onnxruntime`。

## 9. 许可证与第三方声明

- **项目代码**：[MIT](LICENSE)。
- **模型权重**：随 Releases / 离线包分发的 YOLO 权重（`weights/insect-yolo11s.pt`、`weights/edge/*.onnx` 及 `corn-yolov8n` 系列，其中玉米模型为第三方训练产物）由 [Ultralytics](https://github.com/ultralytics/ultralytics) YOLO11 / YOLOv8 工具链训练并导出。Ultralytics 采用 AGPL-3.0 授权；除非另行取得 Ultralytics 商业授权，这些模型权重及其 ONNX 导出版本按 **AGPL-3.0** 条款分发。商业或闭源使用前请先确认 Ultralytics 的许可义务。
- **训练数据**：`datasets/` 不随仓库或发布包分发。15 类害虫数据来自第三方教学/网络数据集 InsectPest_SIXU，原作者为「思绪无限」（sixuwuxian，博客园 <https://www.cnblogs.com/sixuwuxian/>；其 `label_name.py` 署名文件随数据集提供，因 `datasets/` 不入库故在此注明）；11 类玉米病害数据来自第三方网络数据集（Roboflow 导出格式）。这些图像仅用于本项目模型训练与研究，上游数据集的再分发许可尚未完全确认；如要重新分发或商用，请自行核实并取得相应授权。
