# azure-ai-iam: AI Foundry evaluator の最小権限を実測で洗い出す

AI Foundry のクラウド評価（`builtin.groundedness` ほか）を実行するのに
**本当に必要な RBAC の action だけ**を、カスタムロールを実際に付け替えながら実測で特定する。

ビルトインロール `Foundry User` は `dataActions: Microsoft.CognitiveServices/*`
（データプレーン全権）と `accounts/listkeys/action`（APIキー取得）を含むため、
評価を回すだけの用途には過剰。その差分を実測で埋めるのがこのリポジトリの目的。

---

## まずここ

### `builtin.groundedness` を動かしたい

→ **[iam/groundedness-必要条件.md](iam/groundedness-必要条件.md)**

必要な RBAC・judge モデル・ネットワーク設定・入力データ形式・ハマりどころが
1ファイルにまとまっている。これだけ読めば動かせる。

**最短手順**:

```bash
# 1. ロールを作成して対象 ID に付与（スコープは Foundry アカウント。プロジェクトでは不足）
az role definition create --role-definition iam/role-foundry-eval-minimal.json
ACC="/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<account>"
az role assignment create --assignee-object-id <objectId> --assignee-principal-type User \
  --role "Foundry Eval Probe" --scope "$ACC"

# 2. 反映を3〜5分待つ（160秒では足りなかった事例がある）

# 3. 実行
cp .env.example .env   # エンドポイントと judge モデルのデプロイ名を設定
poetry install --no-root && az login
poetry run python -m foundry_eval.run_evaluation --evaluators groundedness --wait
```

`result_counts` が `errored 0` なら成功。`errored` が一部の行だけ出る場合は
権限ではなく断続事象なので再実行する（詳細は必要条件の 6.1）。

### そのほか

| 知りたいこと | 参照先 |
| --- | --- |
| 最小権限の導出過程・全実測ログ・切り分けノウハウ | [iam/IAM要件仕様.md](iam/IAM要件仕様.md) |
| ロール定義そのもの | [iam/role-foundry-eval-minimal.json](iam/role-foundry-eval-minimal.json) |
| 検証環境として何を作ったか・片付け手順 | [構築報告.md](構築報告.md) |
| 権限の洗い出しを自分でやる方法 | 本ファイル「権限洗い出しの進め方」 |
| ポータルで評価一覧が見えない | [iam/IAM要件仕様.md](iam/IAM要件仕様.md) 2.4 |
| ネットワーク分離（VNet 注入・IP フィルタ）環境で評価を動かす | **[network-injection/](network-injection/)**（別調査） |

---

## 結論

`builtin.groundedness` と `builtin.f1_score` を実行できる最小権限を実測で確定しました。
ロール定義は [iam/role-foundry-eval-minimal.json](iam/role-foundry-eval-minimal.json)。

```text
Actions:
  Microsoft.Resources/subscriptions/read
  Microsoft.Resources/subscriptions/resourceGroups/read
  Microsoft.CognitiveServices/accounts/read
  Microsoft.CognitiveServices/accounts/projects/read
  Microsoft.MachineLearningServices/workspaces/evaluations/*      ← LLM-judge 系に必須
DataActions:
  Microsoft.CognitiveServices/accounts/AIServices/evaluations/*
  Microsoft.CognitiveServices/accounts/AIServices/assets/*
  Microsoft.CognitiveServices/accounts/AIServices/providers/action
  Microsoft.CognitiveServices/accounts/AIServices/connections/read
  Microsoft.CognitiveServices/accounts/OpenAI/deployments/chat/completions/action
```

スコープは **Foundry アカウント**。サブスクリプションや RG への付与は不要です。

### 押さえておくべき3点

**1. `Owner` だけでは評価が動かない**

`Owner` は `actions: ["*"]` だが `dataActions: []`。Cognitive Services のデータプレーン権限を
持たないため、評価定義の作成すら 403 で失敗します。

**2. `Foundry User` だけでも LLM-judge 系は動かない**

`Foundry User` はデータプレーン権限を持つ一方、`Microsoft.MachineLearningServices` の action を
持ちません。`builtin.groundedness` のような LLM-judge 系 evaluator には後者が必要です。
**公式ドキュメントは「`Foundry User` を付与せよ」としか書いていません。**

この問題は `Owner` を持つ開発者の手元では再現しません（`*` が MachineLearningServices を包含）。
CI/CD のサービスプリンシパルに権限を絞った途端に壊れます。

**3. API キー取得権限（`listkeys`）は不要**

`Foundry User` は `accounts/listkeys/action` を含みます。キーを取得できれば RBAC を迂回して
データプレーン全操作が可能になるため、最小権限ロールからは外すべき権限です。
本仕様のロールはこれを含まずに動作します。

**4. ビルトインロールで代用するなら2つ必要**

`Foundry User` + `Azure AI Safety Evaluator` の併用で動く。片方だけでは不可。
ただし `Foundry User` はデータプレーン全権と `listkeys` を含むため、
最小権限を重視するならカスタムロールを使う。

**5. `errored` が一部の行だけ出るのは権限不足ではない**

judge モデル推論が断続的に認可エラーで失敗することがある。同一ラン内で一部の行だけ
失敗し、ロール構成も capacity も関係なく、同条件の連続実行で結果が揺れる。
**全件 errored なら権限・スコープの問題**、一部なら再実行で解消する。原因は未特定。

詳細・実測ログ・切り分けノウハウは [iam/IAM要件仕様.md](iam/IAM要件仕様.md) を参照。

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
│   ├── groundedness-必要条件.md          # ★ groundedness を動かすのに必要なもの一式
│   ├── IAM要件仕様.md                    # 導出過程・全実測ログ・切り分けノウハウ
│   ├── role-foundry-eval-minimal.json   # 確定した最小ロール定義
│   ├── probe.py                         # 権限探索用のロール定義ジェネレータ
│   └── run-probe.sh                     # 探索1サイクル（ロール更新→反映待ち→評価）
├── network-injection/                   # 別調査: VNet注入 + IPフィルタ環境での評価
│   ├── README.md                        # 背景・事前要件・結論
│   └── 調査報告.md                       # 検証マトリクスと設定例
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
