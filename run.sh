#!/usr/bin/env bash
# 每日内容策展工作流 - 统一入口
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Production deploys create this persistent state outside the rsync target. The
# re-entrant marker prevents daily-brief's nested run.sh calls from deadlocking.
# Local development remains unchanged, while production fails closed if its
# reboot-persistent lock cannot be used.
DEPLOY_STATE_DIR="/var/lib/noisefilter"
DEPLOY_WRITE_LOCK="$DEPLOY_STATE_DIR/write.lock"
DEPLOY_MAINTENANCE_FLAG="$DEPLOY_STATE_DIR/maintenance"
if [ "$SCRIPT_DIR" = "/srv/noisefilter" ]; then
  if ! command -v flock >/dev/null 2>&1 \
    || [ ! -d "$DEPLOY_STATE_DIR" ] \
    || [ ! -e "$DEPLOY_WRITE_LOCK" ]; then
    printf '[lock] production writer lock is unavailable; refusing to run\n' >&2
    exit 75
  fi
fi
if command -v flock >/dev/null 2>&1 && [ -e "$DEPLOY_WRITE_LOCK" ]; then
  if [ -n "${NOISEFILTER_LOCK_HELD:-}" ]; then
    NOISEFILTER_LOCK_FD="${NOISEFILTER_LOCK_FD:-9}"
    case "$NOISEFILTER_LOCK_FD" in
      ''|*[!0-9]*)
        printf '[lock] inherited writer lock is unavailable; refusing to run\n' >&2
        exit 75
        ;;
    esac
    if [ -x "$SCRIPT_DIR/blog/.venv/bin/python" ]; then
      lock_check_python="$SCRIPT_DIR/blog/.venv/bin/python"
    elif command -v python3 >/dev/null 2>&1; then
      lock_check_python="$(command -v python3)"
    elif command -v python >/dev/null 2>&1; then
      lock_check_python="$(command -v python)"
    else
      printf '[lock] inherited writer lock is unavailable; refusing to run\n' >&2
      exit 75
    fi
    if ! "$lock_check_python" -c \
      'import fcntl, os, stat, sys
descriptor = int(sys.argv[1])
lock_path = sys.argv[2]
opened = os.fstat(descriptor)
current = os.stat(lock_path, follow_symlinks=False)
if not (stat.S_ISREG(opened.st_mode) and stat.S_ISREG(current.st_mode)
        and (opened.st_dev, opened.st_ino) == (current.st_dev, current.st_ino)):
    raise SystemExit(1)
flags = os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
probe = os.open(lock_path, flags)
try:
    try:
        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        pass
    else:
        fcntl.flock(probe, fcntl.LOCK_UN)
        raise SystemExit(1)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, OSError):
        raise SystemExit(1)
finally:
    os.close(probe)' \
      "$NOISEFILTER_LOCK_FD" "$DEPLOY_WRITE_LOCK" 2>/dev/null \
      || ! flock -n "$NOISEFILTER_LOCK_FD"; then
      printf '[lock] inherited writer lock is unavailable; refusing to run\n' >&2
      exit 75
    fi
  else
    if [ -e "$DEPLOY_MAINTENANCE_FLAG" ]; then
      printf '[maintenance] deployment in progress; retry later\n' >&2
      exit 75
    fi
    exec 9>>"$DEPLOY_WRITE_LOCK"
    flock -x 9
    if [ -e "$DEPLOY_MAINTENANCE_FLAG" ]; then
      printf '[maintenance] deployment in progress; retry later\n' >&2
      exit 75
    fi
    export NOISEFILTER_LOCK_HELD=1
    export NOISEFILTER_LOCK_FD=9
  fi
fi

usage() {
  echo ""
  echo "用法: ./run.sh <命令> [选项]"
  echo ""
  echo "命令:"
  echo "  auto [--limit N]         【定时任务用】全自动：抓取→改写→同步，无需人工干预"
  echo "  batch [--limit N]        扫描所有订阅源，列出新内容供交互选择"
  echo "  url <URL> [URL2 ...]     直接处理指定 URL，无需确认"
  echo "  rewrite <archive_dir>    对已归档内容重新运行 AI 改写"
  echo "  sync                     将已改写但未同步的内容推送到飞书多维表格"
  echo "  sync-doc [archive_dir]   将已改写内容创建为飞书文档（长文阅读视图）"
  echo "  all [--limit N]          执行 batch（交互），完成后同步多维表格 + 飞书文档"
  echo "  embed                    构建语义搜索向量索引（智谱 embedding-3）"
  echo "  signals                  后台生成「今日必读」缓存（网页只读）"
  echo "  publish-daily            带闸门自动发布今日简报（配合 signals）"
  echo "  daily-brief              【每日定时】signals → publish-daily → 飞书通知结果"
  echo "  hot-watch [--dry-run]    【盘中定时】轮询 AI HOT，巨热点即时推飞书"
  echo "  enrich-guests [--force]  为已归档内容生成嘉宾介绍（头衔/背景/本期角色）"
  echo "  select-quotes [--n 3]    从已有金句中精选最精华的 N 条"
  echo "  refresh                  新归档后一把补全：嘉宾+金句精选+索引+今日必读"
  echo "  daily [--limit N]        【每日定时】抓取→补全→索引→今日必读（不同步飞书）"
  echo ""
  echo "示例:"
  echo "  ./run.sh auto                         # 每日定时任务用这个"
  echo "  ./run.sh auto --limit 3"
  echo "  ./run.sh batch"
  echo "  ./run.sh url https://www.youtube.com/watch?v=xxxxxxx"
  echo "  ./run.sh sync"
  echo ""
}

CMD="${1:-}"
shift || true

case "$CMD" in
  auto)
    echo "=== [自动模式] $(date '+%Y-%m-%d %H:%M:%S') 开始 ==="
    python scripts/fetch.py --batch --auto "$@"
    echo ""
    echo "--- 同步到飞书多维表格 ---"
    node scripts/sync-feishu.js
    echo ""
    echo "--- 同步到飞书文档 ---"
    node scripts/sync-feishu-doc.js
    echo ""
    echo "=== 完成 $(date '+%Y-%m-%d %H:%M:%S') ==="
    ;;
  batch)
    python scripts/fetch.py --batch "$@"
    ;;
  url)
    if [ $# -eq 0 ]; then
      echo "[ERROR] 请提供至少一个 URL"
      usage
      exit 1
    fi
    python scripts/fetch.py --url "$@"
    ;;
  rewrite)
    if [ $# -eq 0 ]; then
      echo "[ERROR] 请提供归档目录路径"
      usage
      exit 1
    fi
    node scripts/rewrite.js "$@"
    ;;
  sync)
    node scripts/sync-feishu.js
    ;;
  sync-doc)
    node scripts/sync-feishu-doc.js "$@"
    ;;
  embed)
    # 优先用博客 venv（已装 numpy/flask 等），否则退回系统 python
    if [ -x "blog/.venv/bin/python" ]; then
      blog/.venv/bin/python blog/embeddings.py build
    else
      python blog/embeddings.py build
    fi
    ;;
  signals)
    # 后台生成「今日必读」缓存（网页只读它，不阻塞）
    if [ -x "blog/.venv/bin/python" ]; then
      blog/.venv/bin/python blog/today_signal.py
    else
      python blog/today_signal.py
    fi
    ;;
  publish-daily)
    # 带闸门自动发布今日简报：闸门不过宁可不发（先跑 signals 生成草稿）
    if [ -x "blog/.venv/bin/python" ]; then
      blog/.venv/bin/python blog/auto_publish.py
    else
      python blog/auto_publish.py
    fi
    ;;
  daily-brief)
    # 【每日定时】signals 生成 → 带闸门自动发布 → 飞书通知结果（未配机器人则静默）
    # 注意 set -e：赋值必须挂 || 捕获，否则失败分支永远不执行、❌ 通知永远发不出
    brief_status=0
    brief_out=$( { ./run.sh signals && ./run.sh publish-daily; } 2>&1 ) || brief_status=$?
    echo "$brief_out"
    brief_summary=$(echo "$brief_out" | grep -E '^\[auto-publish\]' | tail -1) || true
    if [ $brief_status -eq 0 ]; then
      # 第九个 Agent：终审官（提醒模式）——只附带 ✅/⚠️ 结论行；诊断走 stderr 进 cron 日志，不再丢弃
      if [ -x "blog/.venv/bin/python" ]; then review_py="blog/.venv/bin/python"; else review_py="python"; fi
      review_line=$("$review_py" blog/issue_review.py | grep -E '^\[issue-review\] (✅|⚠️)' | tail -1 | sed 's/^\[issue-review\] //') || true
      # 手记习惯回路：机器发布成功时提醒补人工手记（手记只能在发布后经修订写入）
      note_line=""
      case "$brief_summary" in *已发布*) note_line="✍️ 手记还空着，读完顺手写一段 → https://www.yishucc.top/admin/login" ;; esac
      ./scripts/notify-feishu.sh "✅ 降噪日报 $(date '+%m-%d')
${brief_summary:-signals 完成}${review_line:+
${review_line}}${note_line:+
${note_line}}" || true
    else
      ./scripts/notify-feishu.sh "❌ 降噪日报 $(date '+%m-%d') 失败
${brief_summary:-$(echo "$brief_out" | tail -2)}" || true
    fi
    exit $brief_status
    ;;
  hot-watch)
    # 【盘中定时】轮询 AI HOT，讨论度跨过阈值的新条目即时推飞书（HOT_WATCH_* env 可调）
    if [ -x "blog/.venv/bin/python" ]; then
      blog/.venv/bin/python blog/hot_watch.py "$@"
    else
      python blog/hot_watch.py "$@"
    fi
    ;;
  materials)
    # 【每日定时】AI HOT + AGI Hunt 各Top10 原始榜单推飞书卡片，供人工判断（零 LLM）
    if [ -x "blog/.venv/bin/python" ]; then
      blog/.venv/bin/python blog/daily_materials.py "$@"
    else
      python blog/daily_materials.py "$@"
    fi
    ;;
  enrich-guests)
    # 为已归档内容生成嘉宾介绍（头衔/背景/本期角色）
    if [ -x ".venv/bin/python" ]; then
      .venv/bin/python scripts/enrich-guests.py "$@"
    else
      python scripts/enrich-guests.py "$@"
    fi
    ;;
  select-quotes)
    # 从已有金句中精选最精华的 N 条（默认 3）
    if [ -x ".venv/bin/python" ]; then
      .venv/bin/python scripts/select-quotes.py "$@"
    else
      python scripts/select-quotes.py "$@"
    fi
    ;;
  refresh)
    # 新归档后一把补全：嘉宾卡 → 金句精选 → 重建向量索引 → 生成今日必读
    .venv/bin/python scripts/enrich-guests.py || true
    .venv/bin/python scripts/select-quotes.py --n 3 || true
    blog/.venv/bin/python blog/embeddings.py build
    blog/.venv/bin/python blog/today_signal.py
    ;;
  daily)
    # 每日定时用：抓白名单新内容 → 补全 → 索引 → 今日必读
    # （博客已改为读本地 archive，不再同步飞书，避免重复记录）
    echo "=== [每日] $(date '+%Y-%m-%d %H:%M:%S') 开始 ==="
    .venv/bin/python scripts/fetch.py --batch --auto "$@" || true
    .venv/bin/python scripts/enrich-guests.py || true
    .venv/bin/python scripts/select-quotes.py --n 3 || true
    blog/.venv/bin/python blog/embeddings.py build || true
    blog/.venv/bin/python blog/today_signal.py || true
    echo "=== [每日] 完成 $(date '+%Y-%m-%d %H:%M:%S') ==="
    ;;
  all)
    python scripts/fetch.py --batch --auto "$@"
    echo ""
    echo "批量处理完成，开始同步到飞书多维表格..."
    echo ""
    node scripts/sync-feishu.js
    echo ""
    echo "开始同步到飞书文档..."
    echo ""
    node scripts/sync-feishu-doc.js
    ;;
  -h|--help|help)
    usage
    ;;
  *)
    echo "[ERROR] 未知命令: '${CMD}'"
    usage
    exit 1
    ;;
esac
