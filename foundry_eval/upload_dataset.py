"""eval_data.jsonl を Foundry プロジェクトのデータセットとして登録する。

assets 系の権限（assets/read, assets/write）が必要かどうかを切り分けるためのスクリプト。
この登録を省き、インライン方式で評価を回すこともできる（run_evaluation.py を --dataset-id なしで実行）。
"""

from __future__ import annotations

import argparse
from pathlib import Path

from foundry_eval._common import build_client, read_jsonl, step


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-file", default="eval_data.jsonl", help="評価データのJSONL")
    parser.add_argument("--name", required=True, help="Foundry上でのデータセット名")
    parser.add_argument("--version", default="1", help="データセットのバージョン")
    parser.add_argument(
        "--auth",
        default="azure-cli",
        choices=("azure-cli", "device-code"),
        help="認証方式。az login が使えない環境では device-code",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    path = Path(args.data_file)
    records = read_jsonl(path)
    print(f"{path} を読み込みました（{len(records)}件）。")

    client = build_client(args.auth)

    with step(f"datasets.upload_file(name={args.name}, version={args.version})"):
        dataset = client.datasets.upload_file(
            name=args.name,
            version=args.version,
            file_path=str(path),
        )

    print(f"\nデータセットID: {dataset.id}")
    print("このIDを run_evaluation.py の --dataset-id に渡してください。")


if __name__ == "__main__":
    main()
