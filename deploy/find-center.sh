#!/usr/bin/env bash
# ==========================================================
# find-center.sh —— 树莓派自动找到中心机，改地址并重启服务
#
# 解决什么问题：
#   用手机热点 / Windows 移动热点联调时，中心机（笔记本）的 IP 每次
#   重连都可能变（192.168.43.7 → 192.168.43.23 …）。手工改
#   config.yaml + systemd unit 里的两处地址再重启，容易漏改一处。
#
# 它做什么：
#   1. 扫描本机所在网段（以及 Windows 热点固定段 192.168.137.x）的
#      8000 端口，用 /api/health 里的 "app":"insect-monitor" 认出中心机；
#   2. 把 config.yaml 的 agent.center_url、
#      /etc/systemd/system/insect-backend.service 的
#      INSECT_AGENT_CENTER_URL 一起改成新地址；
#   3. daemon-reload + 重启 insect-backend，并本地验证健康接口。
#
# 用法（在 Pi 上，项目目录里）：
#   sudo ./deploy/find-center.sh              # 自动扫描并应用
#   sudo ./deploy/find-center.sh --dry-run    # 只扫描，不写文件
#   sudo ./deploy/find-center.sh --url http://192.168.43.7:8000   # 已知地址，直接应用
#   sudo ./deploy/find-center.sh --no-restart # 改完不重启（自己挑时间）
#
# 建议配合：
#   * Windows 移动热点：中心机固定是 192.168.137.1，脚本会优先试它；
#   * 手机热点：在手机热点管理页给中心机做 DHCP 保留（固定 IP），
#     否则每次重连仍需跑一次本脚本；
#   * 最稳：网线直连 + 两端静态 IP（见 docs/部署文档.md）。
# ==========================================================
set -uo pipefail

PORT=8000
TIMEOUT=1
DRY=0
RESTART=1
QUIET=0
URL=""

die()  { echo "错误：$*" >&2; exit 1; }
log()  { [ "$QUIET" = 1 ] || echo "==> $*"; }
warn() { echo "警告：$*" >&2; }

usage() {
  sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
}

while [ $# -gt 0 ]; do
  case "$1" in
    --url)        [ $# -ge 2 ] || die "--url 需要一个地址"; URL="${2%/}"; shift 2 ;;
    --url=*)      URL="${1#*=}"; URL="${URL%/}"; shift ;;
    --port)       [ $# -ge 2 ] || die "--port 需要端口号"; PORT="$2"; shift 2 ;;
    --dry-run)    DRY=1; shift ;;
    --no-restart) RESTART=0; shift ;;
    --quiet)      QUIET=1; shift ;;
    -h|--help)    usage ;;
    *)            die "不认识的参数：$1（--help 看用法）" ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
CONFIG="$REPO_DIR/config.yaml"
UNIT="/etc/systemd/system/insect-backend.service"

[ -f "$CONFIG" ] || die "找不到 $CONFIG（先在项目根放好 config.yaml）"

# ---------------------------------------------------------------- 1. 选地址
is_ours() {
  # $1 = 候选文件；本系统 /api/health 带 app=insect-monitor
  grep -q '"app"[[:space:]]*:[[:space:]]*"insect-monitor"' "$1" 2>/dev/null
}

scan() {
  local tmp; tmp="$(mktemp -d)"
  local -a nets=()
  local ip

  # 本机所有全局 IPv4 的 /24
  while read -r cidr; do
    [ -n "$cidr" ] || continue
    nets+=("$(echo "$cidr" | cut -d/ -f1 | awk -F. '{print $1"."$2"."$3}')")
  done < <(ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}')

  # 默认网关所在网段（中心机常常就是网关本机 / 同段）
  while read -r gw; do
    [ -n "$gw" ] || continue
    nets+=("$(echo "$gw" | awk -F. '{print $1"."$2"."$3}')")
  done < <(ip route 2>/dev/null | awk '/^default/ {print $3}')

  # Windows 移动热点固定段 + 常见安卓热点段
  nets+=("192.168.137" "192.168.43")

  # 去重
  local -a uniq=()
  local n existing skip
  for n in "${nets[@]}"; do
    [ -n "$n" ] || continue
    skip=0
    for existing in "${uniq[@]:-}"; do
      [ "$existing" = "$n" ] && skip=1 && break
    done
    [ "$skip" = 1 ] || uniq+=("$n")
  done

  log "扫描网段：${uniq[*]}（端口 $PORT，超时 ${TIMEOUT}s）"
  for n in "${uniq[@]}"; do
    local i
    for i in $(seq 1 254); do
      # 并发上限 64，避免一次 fork 254 个 curl
      curl -fsS -m "$TIMEOUT" "http://$n.$i:$PORT/api/health" \
        -o "$tmp/$n.$i.json" 2>/dev/null &
      while [ "$(jobs -rp | wc -l)" -ge 64 ]; do wait -n 2>/dev/null || break; done
    done
    wait
  done

  FOUND=""
  local f
  for f in "$tmp"/*.json; do
    [ -f "$f" ] || continue
    if is_ours "$f"; then
      FOUND="$(basename "$f" .json)"
      log "找到中心机：$FOUND"
      break
    fi
  done
  rm -rf "$tmp"
}

FOUND=""
if [ -z "$URL" ]; then
  log "自动发现中心机…"
  scan
  [ -n "$FOUND" ] || die "没有找到中心机。
  - 确认 Pi 和中心机连的是同一个热点/路由器；
  - 确认中心后端已启动、端口 $PORT 未被防火墙拦（Windows 首次运行要允许专用网络）；
  - 已知 IP 时可直接：sudo $0 --url http://<中心IP>:$PORT"
  URL="http://$FOUND:$PORT"
fi

case "$URL" in
  http://*|https://*) ;;
  *) die "地址必须以 http:// 或 https:// 开头：$URL" ;;
esac

log "中心地址：$URL"

if [ "$DRY" = 1 ]; then
  log "--dry-run：不写文件、不重启"
  echo "将写入：$CONFIG  agent.center_url = $URL"
  echo "将写入：$UNIT  Environment=INSECT_AGENT_CENTER_URL=$URL"
  exit 0
fi

# ---------------------------------------------------------------- 2. 改配置
need_root() { [ "$(id -u)" = 0 ] || die "要改 systemd unit 并重启服务，请用 sudo 运行"; }

need_root

# 写进 sed 替换串（分隔符 |）：依次转义 \、&、|，顺序不能换
esc_url="${URL//\\/\\\\}"
esc_url="${esc_url//&/\\&}"
esc_url="${esc_url//|/\\|}"
if grep -q '^  center_url:' "$CONFIG"; then
  cp -a "$CONFIG" "$CONFIG.bak.$(date +%Y%m%d%H%M%S)"
  sed -i "s|^  center_url: .*|  center_url: ${esc_url}   # 由 find-center.sh 自动写入|" "$CONFIG"
  log "已更新 config.yaml 的 agent.center_url"
else
  warn "config.yaml 里没有 '  center_url:' 这一行，请确认用的是边缘端配置模板"
fi

if [ -f "$UNIT" ]; then
  if grep -q '^Environment=INSECT_AGENT_CENTER_URL=' "$UNIT"; then
    sed -i "s|^Environment=INSECT_AGENT_CENTER_URL=.*|Environment=INSECT_AGENT_CENTER_URL=${esc_url}|" "$UNIT"
    log "已更新 $UNIT 的 INSECT_AGENT_CENTER_URL"
  elif grep -q '^#Environment=INSECT_AGENT_CENTER_URL=' "$UNIT"; then
    # setup-pi.sh 在 config.yaml 里没有有效地址时会把这一行注释掉：这里把它重新启用
    sed -i "s|^#Environment=INSECT_AGENT_CENTER_URL=.*|Environment=INSECT_AGENT_CENTER_URL=${esc_url}|" "$UNIT"
    log "已启用并设置 $UNIT 的 INSECT_AGENT_CENTER_URL"
  else
    warn "$UNIT 里找不到 INSECT_AGENT_CENTER_URL 行，未写入；请手工检查该 unit"
  fi
  systemctl daemon-reload
else
  warn "没找到 $UNIT（还没跑 setup-pi.sh？），只改了 config.yaml"
fi

# ---------------------------------------------------------------- 3. 重启 + 自检
if [ "$RESTART" = 1 ] && [ -f "$UNIT" ]; then
  systemctl restart insect-backend || warn "systemctl restart 失败，看：journalctl -u insect-backend -n 80 --no-pager"
  sleep 3
  if curl -fsS -m 3 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then
    log "本地健康检查通过"
  else
    warn "本地健康检查未通过，稍等几秒再试：curl http://127.0.0.1:$PORT/api/health"
  fi
  log "代理状态：systemctl status insect-backend --no-pager | head -20"
  log "配对码（如未绑定）：cat $REPO_DIR/backend/data/agent_pairing.txt"
fi

log "完成。中心地址：$URL"
