#!/usr/bin/env python3
"""権限洗い出し用のロール定義ジェネレータ。

AIServices/* を許可した状態から、不要と判明した候補を NotDataActions で
引いていく。足し算ではなく引き算で探索するのは、必須 action が複数ある場合に
足し算では永遠に当たらないため。

使い方:
    python3 iam/probe.py exclude A B C ...   # 指定グループを除外した定義を出力
    python3 iam/probe.py groups              # グループ一覧
"""
from __future__ import annotations

import json
import sys

SUB = "75c21c49-96c2-4421-8ff4-872deb8db409"
P = "Microsoft.CognitiveServices/accounts/AIServices"

# 不要と確定済み（引き算探索1で completed）
PROVEN_UNNEEDED = [
    f"{P}/agents/*",
    f"{P}/agent_sessions/*",
    f"{P}/agentInsights/*",
    f"{P}/agentInsightMonitors/*",
    f"{P}/rl_environments/*",
    f"{P}/routines/*",
    f"{P}/optimization/*",
    f"{P}/fine_tuning/*",
    f"{P}/fine_tuning_deployments/write",
    f"{P}/managed-deployments/action",
    f"{P}/managedAgentIdentityBlueprints/*",
    f"{P}/managedComputeDeployments/*",
    f"{P}/connections/listSecrets/action",
]

# 探索対象のグループ名 -> action パターン
CANDIDATES = {
    "jobs": [f"{P}/jobs/*"],
    "assets": [f"{P}/assets/*"],
    "tasks": [f"{P}/tasks/*"],
    "notifications": [f"{P}/notifications/*"],
    "responses": [f"{P}/responses/*"],
    "usage": [f"{P}/usage/read"],
    "providers": [f"{P}/providers/action"],
    "index": [f"{P}/index/entities/read"],
    "datagen": [f"{P}/data_generation_jobs/*"],
    "endpoints": [f"{P}/endpoints/invoke/action", f"{P}/endpoints/interact/action"],
    "connections": [f"{P}/connections/read"],
    "deployments": [f"{P}/deployments/read"],
    "applications": [f"{P}/applications/invoke/action"],
}
# evaluations は作成に必須と判明しているので常に許可する


def build(excluded: list[str]) -> dict:
    unknown = [g for g in excluded if g not in CANDIDATES]
    if unknown:
        sys.exit(f"未知のグループ: {unknown}\n指定可能: {', '.join(CANDIDATES)}")

    not_data = list(PROVEN_UNNEEDED)
    for g in excluded:
        not_data.extend(CANDIDATES[g])

    return {
        "Name": "Foundry Eval Probe",
        "IsCustom": True,
        "Description": "権限洗い出し用。除外中: " + (", ".join(excluded) or "なし") + "。検証後に削除する。",
        "Actions": [
            "Microsoft.Resources/subscriptions/read",
            "Microsoft.Resources/subscriptions/resourceGroups/read",
            "Microsoft.CognitiveServices/accounts/read",
            "Microsoft.CognitiveServices/accounts/projects/read",
        ],
        "NotActions": [],
        "DataActions": [f"{P}/*"],
        "NotDataActions": not_data,
        "AssignableScopes": [f"/subscriptions/{SUB}"],
    }


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] == "groups":
        print("探索対象グループ:", ", ".join(CANDIDATES))
        print("不要確定済み:", len(PROVEN_UNNEEDED), "件")
        return
    if sys.argv[1] != "exclude":
        sys.exit(__doc__)
    print(json.dumps(build(sys.argv[2:]), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
