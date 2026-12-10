# azure-ai-iam: AI Foundry evaluator の最小権限を実測で洗い出す

AI Foundry のクラウド評価（`builtin.groundedness` ほか）を実行するのに
**本当に必要な RBAC の action だけ**を、カスタムロールに1つずつ足しながら特定する。

ビルトインロール `Foundry User` は `dataActions: Microsoft.CognitiveServices/*`
（データプレーン全権）と `accounts/listkeys/action`（APIキー取得）を含むため、
評価を回すだけの用途には過剰。その差分を実測で埋めるのがこのリポジトリの目的。

- 構築したリソースの一覧 → [構築報告.md](構築報告.md)
- IAM 設計・権限段階表・判定手順 → [iam/IAM要件仕様.md](iam/IAM要件仕様.md)

## 判明していること

`Owner`（サブスクリプションスコープ）を持つ管理者アカウントでも評価は実行できない。
`evaluations/write` は dataActions であり、`Owner`/`Contributor` は
Cognitive Services の dataActions を一切含まないため。

```text
Identity(object id: a1dfa8aa-...) does not have permissions for
Microsoft.CognitiveServices/accounts/AIServices/evaluations/write actions
```

## セットアップ

```bash
poetry install --no-root
cp .env.example .env   # 必要なら編集
az login               # 検証したい ID でサインインする
```

`.env` の既定値は検証環境を指している。

| 変数 | 既定値 |
| --- | --- |
| `AZURE_AI_PROJECT_ENDPOINT` | `https://aifoundry-evaliam-2026.services.ai.azure.com/api/projects/eval-iam-probe` |
| `AZURE_OPENAI_DEPLOYMENT` | `gpt-4.1-mini` |

検証対象の Foundry アカウントは `disableLocalAuth=true`（APIキー認証無効）なので、
認証は `DefaultAzureCredential`（= `az login` の資格情報）のみ。

## 使い方

### 評価を実行する

```bash
# builtin.groundedness（既定）。judge モデルが必要
poetry run python -m foundry_eval.run_evaluation

# judge モデル不要の NLP 系に切り替える（推論権限を変数から外したいとき）
poetry run python -m foundry_eval.run_evaluation --evaluators f1_score

# 複数指定
poetry run python -m foundry_eval.run_evaluation --evaluators groundedness,relevance
```

データは既定でリクエストに直接埋め込む（インライン）。データセット登録を経由したい場合:

```bash
poetry run python -m foundry_eval.upload_dataset --name eval-probe --version 1
poetry run python -m foundry_eval.run_evaluation --dataset-id <出力されたID>
```

インラインなら assets 系の権限が不要なはずで、ここが「削れる権限」の判定ポイントになる。

### 結果を取得する

```bash
poetry run python -m foundry_eval.get_evaluation_result \
  --eval-id <eval_id> --run-id <run_id> --items
```

## 権限不足の読み取り方

各 API 呼び出しは「検証ステップ」として囲まれており、403/401 のときは
レスポンス本文をそのまま表示する。Foundry は**不足している action 名を本文に含めて返す**ので、
それをそのまま [iam/IAM要件仕様.md](iam/IAM要件仕様.md) の段階表に記録する。

## 構成

```text
azure_ai_iam/
├── eval_data.jsonl                      # 評価データ6件（6件目は意図的な誤答）
├── foundry_eval/
│   ├── _common.py                       # 接続・evaluator定義表・権限エラー報告
│   ├── upload_dataset.py                # データセット登録（assets権限の切り分け用）
│   ├── run_evaluation.py                # 評価定義＋ランの作成
│   └── get_evaluation_result.py         # ランの状態・スコア取得
├── iam/
│   ├── IAM要件仕様.md                    # 権限段階表・出典・落とし穴
│   └── role-probe-v1.json               # カスタムロール定義（段階ごとに編集する）
└── 構築報告.md                           # 作成したリソースと片付け手順
```

## 参考

- [Set up permissions for Foundry evaluation workflows](https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions)
- [RAG evaluators（groundedness の必要入力）](https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/rag-evaluators)
- [Textual similarity evaluators（ground truth 系）](https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/textual-similarity-evaluators)
- [Rate limits, region support, and enterprise features](https://learn.microsoft.com/azure/foundry/concepts/evaluation-regions-limits-virtual-network)

## 権限洗い出しの進め方

実行時エラーは不足 action 名を返さないため、**広く許可して引き算で絞る**。
足し算では必須 action が複数ある場合に当たらない。

```bash
# 候補グループの一覧
python3 iam/probe.py groups

# 指定グループを除外したロールで1サイクル実行（ロール更新→反映待ち→評価）
iam/run-probe.sh f1_score tasks notifications responses usage
```

`completed` なら除外したグループは不要、`failed` ならその中に必須 action がある。
