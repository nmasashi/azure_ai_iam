#!/usr/bin/env bash
# 権限洗い出しの1サイクルを実行する。
#   使い方: iam/run-probe.sh <evaluator> <除外グループ...>
# ロール定義を更新し、反映を待ってから評価を実行する。
set -u
cd "$(dirname "$0")/.."

EVAL="$1"; shift
EXCLUDED=("$@")

python3 iam/probe.py exclude "${EXCLUDED[@]}" > iam/role-probe-v1.json || exit 1
echo "除外: ${EXCLUDED[*]:-なし}"

for i in $(seq 1 12); do
  OUT=$(env -u AZURE_CONFIG_DIR -u WSLENV az role definition update --role-definition iam/role-probe-v1.json -o json 2>&1)
  if ! printf '%s' "$OUT" | LC_ALL=C grep -aq "Connection aborted"; then
    printf '%s' "$OUT" | grep -q '"roleName"' && echo "ロール更新OK" || { printf '%s\n' "$OUT" | head -4; exit 1; }
    break
  fi
done

echo "反映待ち..."
python3 -c "import time; time.sleep(150)"

export AZURE_CONFIG_DIR='C:\Users\masas\.azure-evaltest'
export WSLENV=AZURE_CONFIG_DIR
poetry run python -m foundry_eval.run_evaluation --evaluators "$EVAL" --wait 2>&1 \
  | grep -E "最終状態|result_counts|error:"
