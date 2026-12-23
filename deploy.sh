#!/usr/bin/env bash
# ============================================================
# comfy-panel-deploy
# 从 GitHub 拉取 comfy_panel 最新代码并重启 systemd 服务
#
# 用法:
#   comfy-panel-deploy             拉取 origin/main 并重启（保留服务器运行状态）
#   comfy-panel-deploy --clean     拉取并重启，完全以 GitHub 为准（覆盖状态 JSON）
#   comfy-panel-deploy --no-restart  只拉取代码，不重启服务
#   comfy-panel-deploy --help      查看帮助
#
# 可用环境变量覆盖:
#   COMFY_PANEL_REPO     仓库地址（默认 https://github.com/Daniel-Zhang-h/comfy_panel.git）
#   COMFY_PANEL_BRANCH   分支（默认 main）
#   COMFY_PANEL_DIR      应用目录（默认 /opt/comfy_panel）
#   COMFY_PANEL_SERVICE  systemd 服务名（默认 comfy-panel）
#   COMFY_PANEL_URL      健康检查地址（默认 http://127.0.0.1:8189/）
#   COMFY_PANEL_BACKUP_DIR 备份目录（默认 /var/backups/comfy-panel）
# ============================================================
set -euo pipefail

REPO_URL="${COMFY_PANEL_REPO:-https://github.com/Daniel-Zhang-h/comfy_panel.git}"
BRANCH="${COMFY_PANEL_BRANCH:-main}"
APP_DIR="${COMFY_PANEL_DIR:-/opt/comfy_panel}"
SERVICE="${COMFY_PANEL_SERVICE:-comfy-panel}"
HEALTH_URL="${COMFY_PANEL_URL:-http://127.0.0.1:8189/}"
BACKUP_ROOT="${COMFY_PANEL_BACKUP_DIR:-/var/backups/comfy-panel}"

# 面板运行时会在服务器上改写这些状态文件。拉取代码时默认保留服务器本地版本，
# 除非这次上游提交本身也修改了该文件（那种情况以上游为准）。
STATE_FILES=(
  prompts.json history.json custom_groups.json group_names.json
  settings.json sync_cache.json group_configs.json dl_state.json model_links.json
)

DO_RESTART=1
PRESERVE_STATE=1
for arg in "$@"; do
  case "$arg" in
    --clean) PRESERVE_STATE=0 ;;
    --no-restart) DO_RESTART=0 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $arg（用 --help 查看用法）" >&2; exit 2 ;;
  esac
done

log() { printf '[comfy-panel-deploy] %s\n' "$*"; }
die() { printf '[comfy-panel-deploy] 错误: %s\n' "$*" >&2; exit 1; }

[ -d "$APP_DIR" ] || die "目录不存在: $APP_DIR"
command -v git >/dev/null 2>&1 || die "未找到 git，请先执行: dnf install -y git-core"
cd "$APP_DIR"

if [ ! -d .git ]; then
  log "初始化 git 仓库并关联 $REPO_URL"
  git init -q -b "$BRANCH"
  git config core.quotepath false || true
  git remote add origin "$REPO_URL"
fi
if ! git remote get-url origin >/dev/null 2>&1; then
  git remote add origin "$REPO_URL"
fi

OLD_HEAD="$(git rev-parse --verify HEAD 2>/dev/null || true)"

log "从 GitHub 拉取 $BRANCH ..."
git fetch --prune origin "$BRANCH"
TARGET="$(git rev-parse "origin/$BRANCH")"
TARGET_SHORT="$(git rev-parse --short "$TARGET")"

if [ "$OLD_HEAD" = "$TARGET" ]; then
  log "代码已是最新 ($TARGET_SHORT)，跳过代码同步（保留服务器上的本地修改/数据）"
else
  if [ -n "$OLD_HEAD" ]; then
    OLD_SHORT="$(git rev-parse --short "$OLD_HEAD")"
    log "发现新提交: $OLD_SHORT -> $TARGET_SHORT"
    CHANGED="$(git diff --name-only "$OLD_HEAD" "$TARGET" || true)"
  else
    log "首次部署: -> $TARGET_SHORT"
    CHANGED="$(git ls-tree -r --name-only "$TARGET")"
  fi

  TS="$(date +%Y%m%d-%H%M%S)"
  BKDIR="$BACKUP_ROOT/$TS"
  if [ -e "$BKDIR" ]; then BKDIR="$BKDIR-$$"; fi
  mkdir -p "$BKDIR"
  if [ -n "$OLD_HEAD" ]; then
    git diff "$OLD_HEAD" > "$BKDIR/local.patch" 2>/dev/null || true
  fi

  # 1) 备份“上游未改动”的状态文件，reset 后再恢复回服务器
  RESTORE_LIST=()
  if [ "$PRESERVE_STATE" = "1" ]; then
    for f in "${STATE_FILES[@]}"; do
      if grep -Fxq -- "$f" <<< "$CHANGED"; then
        continue  # 上游改了这个文件，以上游为准
      fi
      if [ -f "$f" ]; then
        mkdir -p "$BKDIR/state/$(dirname "$f")"
        cp -p -- "$f" "$BKDIR/state/$f"
        RESTORE_LIST+=("$f")
      fi
    done
  fi

  # 2) 上游改动/将跟踪的状态文件：先备份，若是服务器本地未跟踪文件需移走以免 reset 冲突
  for f in "${STATE_FILES[@]}"; do
    if grep -Fxq -- "$f" <<< "$CHANGED"; then
      if [ -f "$f" ]; then
        cp -p -- "$f" "$BKDIR/$(basename "$f").before"
        rm -f -- "$f"
      fi
    fi
  done

  # 3) 硬重置到远端提交
  git reset --hard "$TARGET"

  # 4) 恢复服务器状态文件
  if [ "${#RESTORE_LIST[@]}" -gt 0 ]; then
    for f in "${RESTORE_LIST[@]}"; do
      cp -p -- "$BKDIR/state/$f" "$f"
    done
  fi

  log "已同步到 $TARGET_SHORT（部署前状态备份: $BKDIR）"
fi

if [ "$DO_RESTART" = "1" ]; then
  log "重启服务 $SERVICE ..."
  systemctl restart "$SERVICE"
  ok=0
  for _ in $(seq 1 10); do
    if systemctl is-active --quiet "$SERVICE" && curl -fsS -m 2 -o /dev/null "$HEALTH_URL" 2>/dev/null; then
      ok=1
      break
    fi
    sleep 1
  done
  if [ "$ok" = "1" ]; then
    log "服务已重启并健康检查通过: $HEALTH_URL (commit $(git rev-parse --short HEAD))"
  else
    log "服务启动异常，最近日志："
    systemctl --no-pager -l status "$SERVICE" | head -30 || true
    journalctl -u "$SERVICE" -n 30 --no-pager || true
    exit 1
  fi
else
  log "已跳过重启（--no-restart）"
fi
