"""Foundry のクラウド評価を実行する（権限洗い出し用）。

既定は builtin.groundedness。context に対して response が忠実かを
judge モデルに採点させる LLM-judge 系 evaluator なので、
評価サービスの権限に加えて**モデル推論の権限**が必要になる。

judge モデルを使わない NLP 系（f1_score など）も選べる。
両者を切り替えて試すと「どの権限が評価サービス由来で、
どの権限が推論由来か」を分離して特定できる。

  # groundedness（judge モデル必要）
  poetry run python -m foundry_eval.run_evaluation

  # f1_score（judge モデル不要。推論権限を変数から外したいとき）
  poetry run python -m foundry_eval.run_evaluation --evaluators f1_score

データの渡し方も2通りある。
  （既定）     評価リクエストにデータを直接埋め込む（データセット登録が不要）
  --dataset-id 事前に upload_dataset.py で登録したデータセットを参照する
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from azure.ai.projects.models import TestingCriterionAzureAIEvaluator

from foundry_eval._common import (
    EVALUATORS,
    ITEM_SCHEMA,
    build_client,
    data_mapping_for,
    load_judge_deployment,
    read_jsonl,
    step,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-file", default="eval_data.jsonl", help="評価データのJSONL")
    parser.add_argument(
        "--evaluators",
        default="groundedness",
        help="カンマ区切り。選択可能: " + ", ".join(EVALUATORS),
    )
    parser.add_argument("--evaluation-name", default=None, help="Foundryポータルに表示される評価名")
    parser.add_argument("--dataset-id", default=None, help="登録済みデータセットのID（省略時はインライン）")
    parser.add_argument("--wait", action="store_true", help="完了までポーリングして結果を表示する")
    parser.add_argument(
        "--auth",
        default="azure-cli",
        choices=("azure-cli", "device-code"),
        help="認証方式。az login が使えない環境では device-code",
    )
    parser.add_argument(
        "--judge-param-key",
        default="model",
        choices=("model", "deployment_name"),
        help="judge モデルを渡すパラメータ名。公式ドキュメントは deployment_name だが "
        "実績のある既存スクリプトは model を使っているため既定は model",
    )
    return parser.parse_args()


def build_criteria(names: list[str], judge_param_key: str) -> list[TestingCriterionAzureAIEvaluator]:
    criteria = []
    judge_deployment = None

    for name in names:
        spec = EVALUATORS.get(name)
        if spec is None:
            sys.exit(f"未知の evaluator: {name}\n選択可能: " + ", ".join(EVALUATORS))

        init_params = dict(spec["params"])
        if spec["judge"]:
            if judge_deployment is None:
                judge_deployment = load_judge_deployment()
            init_params[judge_param_key] = judge_deployment

        criteria.append(
            TestingCriterionAzureAIEvaluator(
                type="azure_ai_evaluator",
                name=name,
                evaluator_name=f"builtin.{name}",
                initialization_parameters=init_params,
                data_mapping=data_mapping_for(name),
            )
        )
    return criteria


def main() -> None:
    args = parse_args()
    names = [n.strip() for n in args.evaluators.split(",") if n.strip()]
    records = read_jsonl(Path(args.data_file))

    judge_used = [n for n in names if EVALUATORS.get(n, {}).get("judge")]
    print(f"evaluator: {', '.join(names)}")
    if judge_used:
        print(f"  LLM-judge 系: {', '.join(judge_used)}")
        print("  → judge モデルの推論権限が必要です")
        print("     Microsoft.CognitiveServices/accounts/OpenAI/deployments/chat/completions/action")
    else:
        print("  すべて NLP 系です。judge モデルの推論権限は不要な想定です。")

    for name in names:
        print(f"  {name}: data_mapping = {data_mapping_for(name)}")

    evaluation_name = args.evaluation_name or f"{names[0]}-probe-{datetime.now():%Y%m%d-%H%M%S}"

    client = build_client(args.auth)
    openai_client = client.get_openai_client()

    with step("evals.create（評価定義の作成）"):
        eval_object = openai_client.evals.create(
            name=evaluation_name,
            data_source_config={"type": "custom", "item_schema": ITEM_SCHEMA},
            testing_criteria=build_criteria(names, args.judge_param_key),
        )
    print(f"  eval_id = {eval_object.id}")

    if args.dataset_id:
        data_source = {"type": "jsonl", "source": {"type": "file_id", "id": args.dataset_id}}
        print(f"\nデータ指定: 登録済みデータセット（{args.dataset_id}）")
    else:
        data_source = {
            "type": "jsonl",
            "source": {"type": "file_content", "content": [{"item": r} for r in records]},
        }
        print(f"\nデータ指定: インライン（{len(records)}件を直接埋め込み）")

    with step("evals.runs.create（評価ランの作成）"):
        eval_run = openai_client.evals.runs.create(
            eval_id=eval_object.id,
            name=evaluation_name,
            data_source=data_source,
        )

    print("\n=== 作成完了 ===")
    print(f"eval_id = {eval_object.id}")
    print(f"run_id  = {eval_run.id}")
    print(f"status  = {eval_run.status}")
    if not args.wait:
        print("\n結果の取得:")
        print("  poetry run python -m foundry_eval.get_evaluation_result \\")
        print(f"    --eval-id {eval_object.id} --run-id {eval_run.id} --items")
        return

    import json as _json
    import time as _time

    print("\n完了を待っています...")
    for _ in range(40):
        if eval_run.status not in ("queued", "in_progress"):
            break
        _time.sleep(5)
        eval_run = openai_client.evals.runs.retrieve(eval_id=eval_object.id, run_id=eval_run.id)

    d = eval_run.model_dump() if hasattr(eval_run, "model_dump") else dict(eval_run)
    print(f"\n=== 最終状態: {d.get('status')} ===")
    if d.get("error"):
        print("error:", _json.dumps(d["error"], ensure_ascii=False, default=str))
    print("result_counts:", _json.dumps(d.get("result_counts"), ensure_ascii=False, default=str))
    for item in d.get("per_testing_criteria_results") or []:
        print(f"  {item}")
    if d.get("report_url"):
        print(f"\nポータル: {d['report_url']}")


if __name__ == "__main__":
    main()
