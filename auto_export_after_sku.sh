#!/usr/bin/env bash
# fetch_sku.py の本番スクレイピング完了を検知し、自動で Shopify CSV を書き出す。
# 完了シグナル: sku_run_20260624.log に「完了:」行が出力されること。
set -u
cd "$(dirname "$0")"

LOG="sku_run_20260624.log"
EXPORT_LOG="shopify_export_20260624.log"

echo "[watcher] $(date) 監視開始 — '$LOG' に「完了:」が出るまで待機" >> "$EXPORT_LOG"

# 5分毎に完了判定。最大24時間で打ち切り。
for i in $(seq 1 288); do
  if grep -q "^完了:" "$LOG" 2>/dev/null; then
    echo "[watcher] $(date) スクレイピング完了を検知" >> "$EXPORT_LOG"
    break
  fi
  sleep 300
done

if ! grep -q "^完了:" "$LOG" 2>/dev/null; then
  echo "[watcher] $(date) タイムアウト(24h)。書き出しを中止。" >> "$EXPORT_LOG"
  exit 2
fi

echo "[watcher] $(date) shopify_export.py 実行" >> "$EXPORT_LOG"
PYTHONIOENCODING=utf-8 python shopify_export.py >> "$EXPORT_LOG" 2>&1
echo "[watcher] $(date) 書き出し完了 (exit $?)" >> "$EXPORT_LOG"
