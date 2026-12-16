#!/usr/bin/env bash
# 快速发布当前提交：本地检查 → 推送 GitHub → 源码经 SSH 交给服务器构建并切换。
# 目标主机取自 HUB_SSH 或 .local/deploy-target（SSH 别名，不入库）。从仓库根目录运行：
#   bash deploy/quick.sh            运行 Ruff、JS 语法检查和 pytest 后发布
#   bash deploy/quick.sh --no-test  跳过 pytest，CI 仍会在推送后完整测试
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
target=${HUB_SSH:-$(cat .local/deploy-target 2>/dev/null || true)}
[[ -n "$target" ]] || { echo "请设置 HUB_SSH 或写入 .local/deploy-target" >&2; exit 2; }
[[ -z "$(git status --porcelain)" ]] || { echo "工作区有未提交改动，只发布已提交的版本" >&2; exit 1; }
[[ "$(git branch --show-current)" == main ]] || { echo "只从 main 发布" >&2; exit 1; }
py=.venv/Scripts/python.exe
[[ -x "$py" ]] || py=.venv/bin/python
"$py" -m ruff check -q services tests database scripts migration deploy
for file in apps/inventory/*.js; do node --input-type=module --check < "$file"; done
if [[ "${1:-}" != --no-test ]]; then
    # 本机测试库地址可放在 .local/test.env：export TEST_DATABASE_URL=...
    if [[ -z "${TEST_DATABASE_URL:-}" && -f .local/test.env ]]; then source .local/test.env; fi
    "$py" -m pytest -q -x
fi
sha=$(git rev-parse HEAD)
git push -q origin main
start=$SECONDS
echo "发布 ${sha:0:10} → $target"
git archive --format=tar.gz HEAD | ssh -o BatchMode=yes "$target" \
    "bash /opt/foxhole-hub/runner/control.sh build $sha"
echo "服务器构建与切换用时 $((SECONDS - start)) 秒"
