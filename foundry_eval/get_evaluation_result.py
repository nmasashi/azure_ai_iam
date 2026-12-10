"""評価ランの状態とスコアを取得する（ポーリングはしない）。

eval_data.jsonl の6件目（月までの距離）は意図的な誤答で、
context「約38万4400km」に対して response「約100万キロメートル」と矛盾している。
groundedness がそこだけ明確に低く出れば、評価が実際に計算されている証拠になる。
全件同じようなスコアなら、評価が機能していないか入力マッピングが誤っている。
"""

from __future__ import annotations

import argparse
import json

from foundry_eval._common import build_client, step


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--eval-id", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--items", action="store_true", help="行ごとのスコアも表示する")
    parser.add_argument(
        "--auth",
        default="azure-cli",
        choices=("azure-cli", "device-code"),
        help="認証方式。az login が使えない環境では device-code",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    openai_client = build_client(args.auth).get_openai_client()

    with step("evals.runs.retrieve（ランの状態取得）"):
        run = openai_client.evals.runs.retrieve(eval_id=args.eval_id, run_id=args.run_id)

    print(f"\n=== ラン状態 ===")
    print(f"status = {run.status}")

    results = run.per_testing_criteria_results or []
    if results:
        print("\n=== 集計 ===")
        for item in results:
            print(f"  {item.testing_criteria}: passed={item.passed} failed={item.failed} errored={item.errored}")
    else:
        print("\n集計結果はまだありません（実行中か、失敗しています）。")

    if getattr(run, "report_url", None):
        print(f"\nポータルで確認:\n  {run.report_url}")

    if args.items:
        with step("evals.runs.output_items.list（行ごとの結果取得）"):
            items = openai_client.evals.runs.output_items.list(
                eval_id=args.eval_id, run_id=args.run_id
            )
        print("\n=== 行ごとの結果 ===")
        for i, item in enumerate(items, 1):
            payload = item.model_dump() if hasattr(item, "model_dump") else dict(item)
            scores = payload.get("results") or payload.get("score")
            print(f"  [{i}] {json.dumps(scores, ensure_ascii=False, default=str)[:300]}")


if __name__ == "__main__":
    main()
