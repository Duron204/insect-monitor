#!/usr/bin/env bash
# ==========================================================
# 害虫与病虫害识别监测系统 · 树莓派（边缘端）一键安装 / 升级脚本
#
# 用法：
#   sudo ./deploy/setup-pi.sh --center-url http://192.168.1.20:8000
#   sudo ./deploy/setup-pi.sh                 # 不改 center_url（沿用模板占位，暂不启动服务）
#   sudo ./deploy/setup-pi.sh --skip-apt --no-start
#   sudo ./deploy/setup-pi.sh --help
#
# 它做的事（可反复执行，幂等）：
#   1. apt 安装 python3-venv / python3-picamera2 / libopenblas-dev / libjpeg-dev
#      （libatlas-base-dev 在 Bookworm 上已从 Debian 移除，装不上只告警）
#   2. 创建带 --system-site-packages 的 .venv（picamera2 由 apt 提供，必须能看见系统包）
#   3. pip install -r deploy/requirements-edge.txt（不含 torch/ultralytics）
#   4. deploy/config.pi.yaml 复制成 config.yaml；已有 config.yaml 先备份为
#      config.yaml.bak.<时间戳>
#   5. 检查前端构建产物 vue-frontend/dist/index.html 是否存在
#      （单一构建产物：中心/边缘共用 dist，边缘端由后端 /__role.js 在运行期收窄页面）
#   6. 生成并安装 /etc/systemd/system/insect-backend.service，enable 开机自启
#   7. 把运行用户加入 video/plugdev 组，补好 backend/data、outputs、uploads 目录权限
#
# 约定：脚本只支持从「项目根/deploy/」运行（会以脚本位置反推项目根）。
# ==========================================================
set -euo pipefail

# 记住原始参数：参数在下面解析时会被 shift 掉，但非 root 自动 sudo 重执行时需要用原始参数
ORIG_ARGS=("$@")

SCRIPT_PATH="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || printf '%s' "${BASH_SOURCE[0]}")"
DEPLOY_DIR="$(cd -- "$(dirname -- "$SCRIPT_PATH")" && pwd)"
REPO_DIR="$(dirname -- "$DEPLOY_DIR")"

SERVICE_NAME="insect-backend.service"
UNIT_SRC="$DEPLOY_DIR/insect-backend.service"
CONFIG_TEMPLATE="$DEPLOY_DIR/config.pi.yaml"
CONFIG_TARGET="$REPO_DIR/config.yaml"
VENV_DIR="$REPO_DIR/.venv"
VENV_PY="$VENV_DIR/bin/python"
HEALTH_URL="http://127.0.0.1:8000/api/health"

# config.pi.yaml / insect-backend.service 里的示例中心地址（必须被替换掉才能启动）
CENTER_PLACEHOLDER="http://192.168.1.10:8000"

CENTER_URL=""
AGENT_NAME=""
SERVICE_USER=""
SKIP_APT=0
START_SERVICE=1
FORCE_CONFIG=0

TMP_UNIT=""
cleanup() { [ -n "$TMP_UNIT" ] && rm -f "$TMP_UNIT" || true; }
trap cleanup EXIT

# ---------------------------------------------------------------- 输出
if [ -t 1 ] && [ "${NO_COLOR:-}" = "" ]; then
    C_BLUE=$'\033[1;34m'; C_YELLOW=$'\033[1;33m'; C_RED=$'\033[1;31m'; C_RESET=$'\033[0m'
else
    C_BLUE=""; C_YELLOW=""; C_RED=""; C_RESET=""
fi
log()  { printf '%s[setup]%s %s\n' "$C_BLUE" "$C_RESET" "$*"; }
warn() { printf '%s[setup][warn]%s %s\n' "$C_YELLOW" "$C_RESET" "$*" >&2; }
die()  { printf '%s[setup][error]%s %s\n' "$C_RED" "$C_RESET" "$*" >&2; exit 1; }

OUTER_CENTER_URL="$CENTER_URL"

usage() {
    cat <<'EOF'
用法：sudo ./deploy/setup-pi.sh [选项]

选项：
  --center-url URL   中心机地址，例如 http://192.168.1.20:8000
                     会同时写入 config.yaml 的 agent.center_url 和 systemd unit 的
                     INSECT_AGENT_CENTER_URL（环境变量优先，两处不能不一致）
  --agent-name NAME  设备显示名（写 config.yaml 的 agent.name，默认沿用模板）
  --user USER        运行服务的系统用户（默认自动找 pi / sudo 调用者）
  --skip-apt         跳过 apt 安装（离线/已手动装好依赖时用）
  --no-start         只安装和 enable，不立刻启动/重启服务
  --force-config     用 deploy/config.pi.yaml 覆盖现有 config.yaml
                     （默认保留现场配置，只备份并就地修改 center_url/name）
  -h, --help         显示本帮助
EOF
}

# ---------------------------------------------------------------- 参数
while [ $# -gt 0 ]; do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        --center-url) [ $# -ge 2 ] || die "--center-url 需要一个 URL 参数"; CENTER_URL="${2%/}"; shift 2 ;;
        --center-url=*) CENTER_URL="${1#*=}"; CENTER_URL="${CENTER_URL%/}"; shift ;;
        --agent-name) [ $# -ge 2 ] || die "--agent-name 需要一个名字参数"; AGENT_NAME="$2"; shift 2 ;;
        --agent-name=*) AGENT_NAME="${1#*=}"; shift ;;
        --user) [ $# -ge 2 ] || die "--user 需要一个用户名参数"; SERVICE_USER="$2"; shift 2 ;;
        --user=*) SERVICE_USER="${1#*=}"; shift ;;
        --skip-apt) SKIP_APT=1; shift ;;
        --no-start) START_SERVICE=0; shift ;;
        --force-config) FORCE_CONFIG=1; shift ;;
        *) die "未知参数：$1（用 --help 查看用法）" ;;
    esac
done

if [ -n "$CENTER_URL" ] && ! [[ "$CENTER_URL" =~ ^https?://[A-Za-z0-9._:-]+$ ]]; then
    die "--center-url 格式不对：$CENTER_URL（示例 http://192.168.1.20:8000）"
fi

# ---------------------------------------------------------------- 检查项目布局
[ -f "$REPO_DIR/start_all.py" ] || \
    die "在 $REPO_DIR 下找不到 start_all.py。请把整个项目放到同一目录，并从项目根的 deploy/ 里运行本脚本。"
[ -f "$REPO_DIR/deploy/requirements-edge.txt" ] || die "找不到 $REPO_DIR/deploy/requirements-edge.txt"
[ -f "$REPO_DIR/backend/app/main.py" ] || die "找不到 $REPO_DIR/backend/app/main.py"
[ -f "$UNIT_SRC" ] || die "找不到 systemd unit 模板：$UNIT_SRC"
[ -f "$CONFIG_TEMPLATE" ] || die "找不到 Pi 配置模板：$CONFIG_TEMPLATE"

# ---------------------------------------------------------------- 需要 root
if [ "$(id -u)" -ne 0 ]; then
    if command -v sudo >/dev/null 2>&1; then
        log "需要 root 权限，自动用 sudo 重新执行……"
        exec sudo -- "$SCRIPT_PATH" "${ORIG_ARGS[@]}"
    fi
    die "需要 root 权限：sudo $SCRIPT_PATH"
fi

# ---------------------------------------------------------------- 运行用户
resolve_service_user() {
    if [ -n "$SERVICE_USER" ]; then
        id "$SERVICE_USER" >/dev/null 2>&1 || die "--user 指定了不存在的用户：$SERVICE_USER"
        return
    fi
    local cand name
    for cand in pi "${SUDO_USER:-}"; do
        [ -n "$cand" ] || continue
        [ "$cand" = "root" ] && continue
        if id "$cand" >/dev/null 2>&1; then SERVICE_USER="$cand"; return; fi
    done
    for cand in /home/*; do
        [ -d "$cand" ] || continue
        name="$(basename "$cand")"
        if id "$name" >/dev/null 2>&1; then SERVICE_USER="$name"; return; fi
    done
    die "无法确定服务运行用户。请显式指定：--user <用户名>（例如 --user pi）"
}
resolve_service_user
SERVICE_GROUP="$(id -gn "$SERVICE_USER")"
[ "$SERVICE_USER" = "root" ] && warn "服务将以 root 运行（不推荐）：建议创建普通用户并用 --user 指定"

sed_escape() { # 转义 sed 替换串里的 \ & |（配合 | 作为分隔符）
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s//&/\\&}"
    s="${s//|/\\|}"
    printf '%s' "$s"
}

# ---------------------------------------------------------------- 环境检查
log "项目目录：$REPO_DIR"
log "运行用户：$SERVICE_USER（组 $SERVICE_GROUP）"

if [ ! -r /etc/os-release ]; then
    warn "读不到 /etc/os-release：本脚本面向 Raspberry Pi OS / Debian，其他系统请手工部署"
elif ! grep -qiE 'bookworm' /etc/os-release; then
    warn "未检测到 Debian 12 (Bookworm)。本项目只在 Bookworm 64-bit + Python 3.11 上验证；"
    warn "更老的系统（Bullseye）缺少新版 numpy/opencv/picamera2 组合，可能装不上。"
else
    log "系统：Debian 12 (Bookworm)"
fi

if [ "$(getconf LONG_BIT 2>/dev/null || echo 64)" != "64" ]; then
    warn "检测到 32 位用户态：onnxruntime / opencv 的 ARM64 wheel 用不了，请安装 64-bit 系统。"
fi

ARCH="$(uname -m)"
case "$ARCH" in
    aarch64|armv7l|armv8l|arm64) log "CPU 架构：$ARCH" ;;
    *) warn "CPU 架构是 $ARCH，不是树莓派常见的 arm64；脚本仍会继续，但 ARM64 wheel 的前提不成立。" ;;
esac

command -v python3 >/dev/null 2>&1 || die "缺少 python3：sudo apt install -y python3"
PY_VER="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || \
    die "Python 版本过低（$PY_VER）：start_all.py 要求 >= 3.10"
log "Python：$PY_VER"
case "$PY_VER" in
    3.11) : ;;
    *) warn "本项目在 Python 3.11 上验证；$PY_VER 上 onnxruntime/picamera2 的 ARM64 轮子可能还不存在。" ;;
esac

if command -v df >/dev/null 2>&1; then
    FREE_MB="$(df -Pm "$REPO_DIR" | awk 'NR==2 {print $4}')"
    if [ -n "$FREE_MB" ] && [ "$FREE_MB" -lt 2048 ] 2>/dev/null; then
        warn "磁盘剩余 ${FREE_MB}MB：依赖和模型加起来约 300~400MB，建议先清理出 2GB 空间。"
    fi
fi

# ---------------------------------------------------------------- 1. apt 依赖
if [ "$SKIP_APT" -eq 1 ]; then
    warn "已按 --skip-apt 跳过 apt 安装"
else
    log "apt 安装系统依赖（首次较慢，需联网）……"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    # 必需项：一次装完；失败就退出（缺 python3-venv 后面全做不了）
    apt-get install -y --no-install-recommends \
        python3-venv python3-picamera2 libopenblas-dev libjpeg-dev
    # libatlas-base-dev：Bullseye 有、Bookworm 已从 Debian 移除。装不上是正常的，
    # numpy/opencv 的 wheel 自带 BLAS（OpenBLAS），不需要 ATLAS。
    if apt-get install -y --no-install-recommends libatlas-base-dev; then
        log "libatlas-base-dev 已安装"
    else
        warn "libatlas-base-dev 装不上（Bookworm 起 Debian 已移除该包，属正常）；不影响运行。"
    fi
    # curl：排查/自检时会用到；缺了也能跑，但装上更方便
    apt-get install -y --no-install-recommends curl || warn "curl 安装失败，可稍后手动执行 apt install curl"
fi

# ---------------------------------------------------------------- 2. 摄像头权限
for grp in video plugdev render; do
    if getent group "$grp" >/dev/null 2>&1; then
        if usermod -aG "$grp" "$SERVICE_USER"; then
            log "已把 $SERVICE_USER 加入 $grp 组（重新登录后 shell 才生效；服务重启后生效）"
        else
            warn "把 $SERVICE_USER 加入 $grp 组失败"
        fi
    fi
done

# ---------------------------------------------------------------- 3. venv
if [ -x "$VENV_PY" ]; then
    if grep -q 'include-system-site-packages = true' "$VENV_DIR/pyvenv.cfg" 2>/dev/null; then
        log "复用现有 venv：$VENV_DIR"
    else
        OLD_VENV="$VENV_DIR.bak.$(date +%Y%m%d-%H%M%S)"
        warn "现有 .venv 不是 --system-site-packages 创建的（picamera2 会 import 失败），备份为 $OLD_VENV 后重建"
        mv "$VENV_DIR" "$OLD_VENV"
    fi
fi
if [ ! -x "$VENV_PY" ]; then
    log "创建 venv（--system-site-packages）：$VENV_DIR"
    python3 -m venv --system-site-packages "$VENV_DIR"
fi

log "安装边缘端 Python 依赖（deploy/requirements-edge.txt，不含 torch）……"
"$VENV_PY" -m pip install --no-input --upgrade pip wheel
"$VENV_PY" -m pip install --no-input -r "$REPO_DIR/deploy/requirements-edge.txt"

# 依赖自检：picamera2 来自 apt，若 venv 没继承系统包会在这里暴露出来
if "$VENV_PY" -c 'import picamera2' >/dev/null 2>&1; then
    log "picamera2 可用（apt 的 python3-picamera2 已被 venv 继承）"
else
    warn "venv 里 import picamera2 失败：确认已 sudo apt install -y python3-picamera2，"
    warn "并且 .venv 是用 --system-site-packages 创建的；否则摄像头会退化为不可用。"
fi

# ---------------------------------------------------------------- 4. config.yaml
if [ -f "$CONFIG_TARGET" ] && [ "$FORCE_CONFIG" -ne 1 ]; then
    # 升级场景：现场 config.yaml 里可能已经绑了 center_url、调过摄像头/阈值，
    # 直接覆盖会让盒子失联且没有明显报错。默认保留原文件，但改之前先备份一份。
    log "检测到现有 $CONFIG_TARGET，保留现场配置并先备份（需要重置请加 --force-config）"
    CONFIG_BACKUP="$CONFIG_TARGET.bak.$(date +%Y%m%d-%H%M%S)"
    cp -p "$CONFIG_TARGET" "$CONFIG_BACKUP"
    log "已备份现有 config.yaml → $CONFIG_BACKUP"
elif [ -f "$CONFIG_TARGET" ]; then
    CONFIG_BACKUP="$CONFIG_TARGET.bak.$(date +%Y%m%d-%H%M%S)"
    cp -p "$CONFIG_TARGET" "$CONFIG_BACKUP"
    log "已备份现有 config.yaml → $CONFIG_BACKUP"
    cp "$CONFIG_TEMPLATE" "$CONFIG_TARGET"
    log "已用模板覆盖 $CONFIG_TARGET（来自 deploy/config.pi.yaml）"
else
    cp "$CONFIG_TEMPLATE" "$CONFIG_TARGET"
    log "已写入 $CONFIG_TARGET（来自 deploy/config.pi.yaml）"
fi
# 防止通过 Windows 传输过、带 CRLF 的配置把 YAML 解析搞坏
sed -i 's/\r$//' "$CONFIG_TARGET"

if [ -n "$CENTER_URL" ]; then
    ESC_CENTER="$(sed_escape "$CENTER_URL")"
    sed -i "s|^  center_url: .*|  center_url: ${ESC_CENTER}|" "$CONFIG_TARGET"
    log "config.yaml 的 agent.center_url 已设为 $CENTER_URL"
fi
if [ -n "$AGENT_NAME" ]; then
    ESC_NAME="$(sed_escape "$AGENT_NAME")"
    sed -i "s|^  name: .*|  name: ${ESC_NAME}|" "$CONFIG_TARGET"
    log "config.yaml 的 agent.name 已设为 $AGENT_NAME"
fi
# sed -i 是写新文件再替换，权限会回落为默认值：所有 sed 改完之后再收紧权限
chmod 0600 "$CONFIG_TARGET"

# 读出最终生效的中心地址（用于 unit 同步与"是否启动"的判断）
CONFIGURED_CENTER="$(sed -n 's/^  center_url:[[:space:]]*//p' "$CONFIG_TARGET" | head -n 1 | sed 's/[[:space:]]*#.*$//; s/[[:space:]]*$//')"
if [ -z "$CONFIGURED_CENTER" ]; then
    warn "config.yaml 里没有 agent.center_url（agent.enabled=true 时连不上中心）"
fi

# ---------------------------------------------------------------- 5. 前端构建产物
# 单一构建产物：中心端和边缘端共用 vue-frontend/dist，边缘页面集合由后端在运行期
# 通过 /__role.js 注入 __EDGE__ 决定，不再需要单独的 dist-edge 构建。
DIST="$REPO_DIR/vue-frontend/dist"
if [ -f "$DIST/index.html" ]; then
    log "找到前端构建产物 vue-frontend/dist"
else
    warn "找不到 $DIST/index.html：页面将无法访问（接口仍可用）。"
    warn "请在开发机构建：cd vue-frontend && npm ci && npm run build，再把 dist 一起打包过来。"
fi

# ---------------------------------------------------------------- 6. 目录与权限
log "准备运行期目录并修正权限……"
mkdir -p "$REPO_DIR/backend/data" "$REPO_DIR/outputs" "$REPO_DIR/uploads"
# 整个部署目录归运行用户所有：网页「模型管理」切模型要写回 config.yaml、
# 上传模型要写入 weights/（都是同目录临时文件 + rename，需要目录写权限）。
# 只 chown 运行期子目录的话，项目目录若由 root 解压，切模型会直接 400。
chown -R "$SERVICE_USER:$SERVICE_GROUP" "$REPO_DIR"
# config.yaml 里可能写了 auth.jwt_secret / lora.token：只给属主读写（Web 切模型时由属主改写）
chmod 0600 "$CONFIG_TARGET"
# 项目根可读可执行（属主可写）
chmod 0755 "$REPO_DIR"

# ---------------------------------------------------------------- 7. systemd unit
UNIT_DST="/etc/systemd/system/$SERVICE_NAME"
REPO_ESC="$(sed_escape "$REPO_DIR")"
USER_ESC="$(sed_escape "$SERVICE_USER")"
GROUP_ESC="$(sed_escape "$SERVICE_GROUP")"

TMP_UNIT="$UNIT_DST.tmp.$$"
sed -e "s|/opt/insect|$REPO_ESC|g" \
    -e "s|^User=pi$|User=$USER_ESC|" \
    -e "s|^Group=pi$|Group=$GROUP_ESC|" \
    "$UNIT_SRC" > "$TMP_UNIT"

# unit 里的中心地址环境变量与 config.yaml 保持同步（环境变量优先，不同步就会连旧地址）
if [ -n "$CONFIGURED_CENTER" ]; then
    ENV_ESC="$(sed_escape "$CONFIGURED_CENTER")"
    sed -i "s|^Environment=INSECT_AGENT_CENTER_URL=.*|Environment=INSECT_AGENT_CENTER_URL=${ENV_ESC}|" "$TMP_UNIT"
else
    sed -i "s|^Environment=INSECT_AGENT_CENTER_URL=.*|#Environment=INSECT_AGENT_CENTER_URL=（留空则由 config.yaml 的 agent.center_url 决定）|" "$TMP_UNIT"
fi

chmod 0644 "$TMP_UNIT"
mv -f "$TMP_UNIT" "$UNIT_DST"
TMP_UNIT=""
log "已生成 $UNIT_DST"

systemctl daemon-reload
systemctl enable "$SERVICE_NAME" >/dev/null
log "已设置开机自启：$SERVICE_NAME"

# ---------------------------------------------------------------- 8. 启动
STARTED=0
if [ "$START_SERVICE" -eq 0 ]; then
    warn "已按 --no-start 跳过启动；稍后手动：sudo systemctl restart $SERVICE_NAME"
elif [ -z "$CONFIGURED_CENTER" ] || [ "$CONFIGURED_CENTER" = "$CENTER_PLACEHOLDER" ]; then
    warn "中心地址仍是占位值（$CENTER_PLACEHOLDER），暂不启动服务（否则只会对着错误地址重试配对）。"
    warn "改好地址后执行："
    warn "  sudo ./deploy/setup-pi.sh --center-url http://<中心IP>:8000"
    warn "或手工改 config.yaml + /etc/systemd/system/$SERVICE_NAME 后 sudo systemctl restart $SERVICE_NAME"
else
    log "启动服务：$SERVICE_NAME"
    if systemctl restart "$SERVICE_NAME"; then
        STARTED=1
        sleep 3
        if systemctl is-active --quiet "$SERVICE_NAME"; then
            log "服务运行中"
        else
            warn "服务未处于 active 状态，看日志：journalctl -u $SERVICE_NAME -n 80 --no-pager"
        fi
    else
        warn "systemctl restart 失败，看日志：journalctl -u $SERVICE_NAME -n 80 --no-pager"
    fi
fi

# 若服务已起来，顺手做一次健康检查（curl 缺失则跳过）
if [ "$STARTED" -eq 1 ] && command -v curl >/dev/null 2>&1; then
    if HEALTH_JSON="$(curl -fsS --max-time 8 "$HEALTH_URL" 2>/dev/null)"; then
        log "健康检查通过：$HEALTH_URL"
        printf '        %s\n' "${HEALTH_JSON:0:300}"
    else
        warn "健康检查失败（$HEALTH_URL）：模型加载可能需要十几秒，也可能是端口/权限问题。"
    fi
fi

# ------------------------------------------------- 8.5 直接打印配对码
# 服务启动后由边缘代理（edge_agent）向中心申请配对码，通常几秒到十几秒。
# 以前要用户自己去 journalctl / cat 文件里找，这里等到后直接打印在命令提示符。
if [ "$STARTED" -eq 1 ]; then
    PAIR_FILE="$REPO_DIR/backend/data/agent_pairing.txt"
    AGENT_STATE="$REPO_DIR/backend/data/agent.json"
    PAIR_WAIT_S="${PAIR_WAIT_S:-120}"
    CUTOFF=$(( $(date +%s) - 5 ))
    PAIR_CODE=""
    BOUND=0
    log "等待树莓派向中心注册（最多 ${PAIR_WAIT_S}s，拿到配对码会直接显示）..."
    i=0
    while [ "$i" -lt "$PAIR_WAIT_S" ]; do
        if [ -f "$AGENT_STATE" ] && grep -Eq '"device_token"[[:space:]]*:[[:space:]]*"[^"]+' "$AGENT_STATE" 2>/dev/null; then
            BOUND=1
            break
        fi
        if [ -s "$PAIR_FILE" ]; then
            MTIME="$(stat -c %Y "$PAIR_FILE" 2>/dev/null || echo 0)"
            if [ "$MTIME" -ge "$CUTOFF" ]; then
                PAIR_CODE="$(tr -cd '0-9' < "$PAIR_FILE" | head -c 12)"
                break
            fi
        fi
        sleep 1
        i=$((i + 1))
    done

    printf '\n'
    if [ "$BOUND" -eq 1 ]; then
        log "本机已绑定过中心服务器，无需配对码。"
    elif [ -n "$PAIR_CODE" ]; then
        printf '  ==========================================================\n'
        printf '    树莓派配对码： %s\n' "$PAIR_CODE"
        printf '    在中心端网页「我的设备」→「添加设备」中输入这 6 位数字\n'
        printf '    5 分钟内有效；过期会自动换新码，稍后重新运行本脚本即可看到\n'
        printf '  ==========================================================\n'
    else
        warn "暂未拿到配对码（中心地址不可达 / agent 未启用 / 已绑定）。稍后这样查看："
        warn "  cat $PAIR_FILE"
        warn "  sudo journalctl -u $SERVICE_NAME -n 120 --no-pager | grep -A4 配对码"
    fi
    printf '\n'
fi

# ---------------------------------------------------------------- 9. 下一步
printf '\n'
log "安装完成。下一步："
cat <<EOF
  1) 中心端：先在中心机上把中心后端跑起来（edge_mode=false，serve_frontend=true）。
  2) 本机中心地址：config.yaml 的 agent.center_url
     ${CONFIGURED_CENTER:-（未设置）}
     与 $UNIT_DST 里的 INSECT_AGENT_CENTER_URL 必须一致（环境变量优先）。
  3) 重启服务：sudo systemctl restart $SERVICE_NAME
  4) 配对码：安装结束时已在上方直接打印；没看到时用
       cat $REPO_DIR/backend/data/agent_pairing.txt
       sudo journalctl -u $SERVICE_NAME -n 120 --no-pager | grep -A4 配对码
  5) 在中心网页「我的设备 → 绑定设备」输入 6 位配对码；成功后 Pi 侧会打印「配对成功」。
  6) 验证：
       curl http://127.0.0.1:8000/api/health
       sudo systemctl status $SERVICE_NAME
  7) 排查与运维：$REPO_DIR/docs/部署文档.md
EOF
