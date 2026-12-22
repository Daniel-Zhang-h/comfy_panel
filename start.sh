#!/usr/bin/env bash
# ============================================================
# ComfyUI 配置台 · Linux 启动脚本
#
# 用法：
#   ./start.sh            # 后台启动（默认）
#   ./start.sh start      # 后台启动
#   ./start.sh fg         # 前台运行（Ctrl+C 停止；适合 systemd / Docker）
#   ./start.sh stop       # 停止
#   ./start.sh restart    # 重启
#   ./start.sh status     # 查看运行状态 + 健康检查
#   ./start.sh log        # 实时查看日志
# ============================================================

# ===================== 配置区：按目标机器修改 =====================
# ComfyUI 项目目录（models / user/workflows 所在）
COMFYUI_ROOT="${COMFYUI_ROOT:-/opt/ComfyUI}"

# 监听地址：127.0.0.1 仅本机访问（推荐，可配 SSH 隧道）；0.0.0.0 允许远程直连（面板无登录，注意安全）
COMFY_PANEL_HOST="${COMFY_PANEL_HOST:-127.0.0.1}"

# 监听端口
COMFY_PANEL_PORT="${COMFY_PANEL_PORT:-8189}"

# Python 解释器（留空自动查找 python3 / python）
PYTHON_BIN="${PYTHON_BIN:-}"
# =================================================================

set -u

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR" || exit 1

HOST="$COMFY_PANEL_HOST"
PORT="$COMFY_PANEL_PORT"
PID_FILE="$DIR/.panel.pid"
LOG_FILE="$DIR/panel.log"
export COMFYUI_ROOT

PY="$PYTHON_BIN"
if [ -z "$PY" ]; then
  for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
  done
fi

is_running() {
  [ -f "$PID_FILE" ] || return 1
  local pid
  pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

do_start() {
  if [ -z "$PY" ]; then
    echo "[错误] 找不到 python3，请先安装 Python 3.8+"
    exit 1
  fi
  if is_running; then
    echo "[提示] 配置台已在运行 (PID $(cat "$PID_FILE")) · http://$HOST:$PORT/"
    return 0
  fi
  if [ ! -f "$DIR/server.py" ]; then
    echo "[错误] 当前目录下找不到 server.py：$DIR"
    exit 1
  fi
  export COMFY_PANEL_HOST="$HOST" COMFY_PANEL_PORT="$PORT"
  nohup "$PY" -u "$DIR/server.py" >> "$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"
  sleep 1.2
  if is_running; then
    echo "[OK] ComfyUI 配置台已启动 (PID $(cat "$PID_FILE"))"
    echo "     ComfyUI 项目目录: $COMFYUI_ROOT"
    echo "     本机访问 : http://127.0.0.1:$PORT/"
    echo "     模型下载 : http://127.0.0.1:$PORT/?view=dl"
    if [ "$HOST" = "0.0.0.0" ] || [ "$HOST" = "::" ]; then
      echo "     远程访问 : http://<服务器IP>:$PORT/   (监听 $HOST，注意面板无登录保护)"
    else
      echo "     远程访问 : ssh -L $PORT:127.0.0.1:$PORT <用户>@<服务器IP> 后开 http://127.0.0.1:$PORT/"
    fi
    echo "     日志文件 : $LOG_FILE   （./start.sh log 实时查看）"
    if ! "$PY" -c "import paramiko" >/dev/null 2>&1; then
      echo "     提示     : 未检测到 paramiko，SSH 上传模型不可用；需要时执行 pip install paramiko"
    fi
  else
    echo "[失败] 启动失败，最后 20 行日志："
    tail -n 20 "$LOG_FILE" 2>/dev/null || true
    rm -f "$PID_FILE"
    exit 1
  fi
}

do_stop() {
  if is_running; then
    local pid
    pid="$(cat "$PID_FILE")"
    kill "$pid" 2>/dev/null || true
    local i
    for i in 1 2 3 4 5 6 7 8 9 10; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.3
    done
    kill -9 "$pid" 2>/dev/null || true
    echo "[OK] 已停止 (PID $pid)"
  else
    if pkill -f "$DIR/server.py" >/dev/null 2>&1; then
      echo "[OK] 已停止残留的配置台进程"
    else
      echo "[提示] 配置台未在运行"
    fi
  fi
  rm -f "$PID_FILE"
}

do_status() {
  if is_running; then
    echo "[运行中] PID $(cat "$PID_FILE") · 监听 $HOST:$PORT · ComfyUI 目录 $COMFYUI_ROOT · 日志 $LOG_FILE"
    if command -v curl >/dev/null 2>&1; then
      local code
      code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" 2>/dev/null || true)"
      echo "         健康检查 HTTP $code"
    fi
  else
    echo "[未运行]"
    [ -f "$PID_FILE" ] && rm -f "$PID_FILE"
  fi
  return 0
}

do_fg() {
  if [ -z "$PY" ]; then
    echo "[错误] 找不到 python3，请先安装 Python 3.8+"
    exit 1
  fi
  export COMFY_PANEL_HOST="$HOST" COMFY_PANEL_PORT="$PORT"
  echo "[fg] ComfyUI 项目目录: $COMFYUI_ROOT · 监听 $HOST:$PORT"
  exec "$PY" -u "$DIR/server.py"
}

case "${1:-start}" in
  start)   do_start ;;
  fg|foreground) do_fg ;;
  stop)    do_stop ;;
  restart) do_stop; do_start ;;
  status)  do_status ;;
  log|logs)
    touch "$LOG_FILE"
    tail -n 100 -f "$LOG_FILE"
    ;;
  *)
    echo "用法: $0 [start|fg|stop|restart|status|log]"
    exit 1
    ;;
esac
