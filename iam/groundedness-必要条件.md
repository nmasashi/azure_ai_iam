# `builtin.groundedness` を動かすのに最低限必要なもの

Foundry のクラウド評価で `builtin.groundedness` を実行するための前提条件を、
実測で確認した内容だけに絞ってまとめたものです。
導出過程・他の evaluator との比較は [IAM要件仕様.md](IAM要件仕様.md) を参照。

---

## 1. RBAC（これが本題）

### 1.1 ロール定義

[role-foundry-eval-minimal.json](role-foundry-eval-minimal.json) をそのまま使えます。

```json
{
  "Actions": [
    "Microsoft.Resources/subscriptions/read",
    "Microsoft.Resources/subscriptions/resourceGroups/read",
    "Microsoft.CognitiveServices/accounts/read",
    "Microsoft.CognitiveServices/accounts/projects/read",
    "Microsoft.MachineLearningServices/workspaces/evaluations/*"
  ],
  "DataActions": [
    "Microsoft.CognitiveServices/accounts/AIServices/evaluations/*",
    "Microsoft.CognitiveServices/accounts/AIServices/assets/*",
    "Microsoft.CognitiveServices/accounts/AIServices/providers/action",
    "Microsoft.CognitiveServices/accounts/AIServices/connections/read",
    "Microsoft.CognitiveServices/accounts/OpenAI/deployments/chat/completions/action"
  ]
}
```

### 1.2 どれを削るとどうなるか

| action | 欠けると | 種別 |
| --- | --- | --- |
| `AIServices/evaluations/*` | 評価定義の**作成時に 403**（action 名が返る） | DataActions |
| `AIServices/assets/*` | ランが `UnauthorizedUserAction` で失敗 | DataActions |
| `AIServices/providers/action` | ランが `UnauthorizedUserAction` で失敗 | DataActions |
| `AIServices/connections/read` | ランが `UnauthorizedUserAction` で失敗 | DataActions |
| `OpenAI/deployments/chat/completions/action` | judge モデルの推論が認可されず採点されない | DataActions |
| `MachineLearningServices/workspaces/evaluations/*` | ランが失敗（`Microsoft.Ma...` と名指しされる） | Actions |

`AIServices/assets/*`、`providers/action`、`connections/read` の3つは**どれが欠けても
同じ `UnauthorizedUserAction` になり、不足 action 名が返りません**。
引き算探索で特定したものです（[IAM要件仕様.md](IAM要件仕様.md) 4.2）。

### 1.3 スコープ

**Foundry アカウント**（`/subscriptions/.../providers/Microsoft.CognitiveServices/accounts/<name>`）に
割り当てます。

```bash
ACC="/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<account>"
az role assignment create \
  --assignee-object-id <objectId> --assignee-principal-type User \
  --role "Foundry Eval Probe" --scope "$ACC"
```

**プロジェクトスコープでは足りません。** judge モデルのデプロイは
`accounts/<name>/deployments/<dep>` にあり、`accounts/<name>/projects/<prj>` の
子ではなく**兄弟**なので、プロジェクトスコープの割当では推論に到達しません。

### 1.4 ビルトインロールで代用する場合

| ロール | 供給するもの |
| --- | --- |
| `Foundry User` | `dataActions: Microsoft.CognitiveServices/*` |
| `Azure AI Safety Evaluator` | `MachineLearningServices/workspaces/evaluations/*` |

**両方が必要です。** `Foundry User` だけでは `MachineLearningServices` の action が
なく動きません。公式ドキュメントは `Foundry User` のみを案内しているため、
`Owner`（`actions:["*"]`）を持たない ID に移した時点で壊れます。

ただし `Foundry User` はデータプレーン全権と
`accounts/listkeys/action`（API キー取得＝RBAC 迂回）を含みます。
**最小権限を重視するならカスタムロールを使ってください。**

---

## 2. リソース側の前提

| 項目 | 必要なもの | 備考 |
| --- | --- | --- |
| Foundry アカウント | `kind=AIServices`、`allowProjectManagement=true` | |
| プロジェクト | 1つ以上 | |
| **judge モデルのデプロイ** | チャット補完対応モデル（例 `gpt-4.1-mini`） | **必須**。`groundedness` は LLM に採点させる |
| `publicNetworkAccess` | **`Enabled`** | Selected Networks にすると RBAC が正しくても 403 で落ちる |
| ストレージアカウント | **不要** | BYO ストレージは任意 |
| マネージド ID へのロール割当 | **不要** | 単発のランでは不要（継続評価ルールでは必要） |
| `disableLocalAuth` | どちらでも可 | `true`（API キー無効）でも動作する |
| リージョン | バッチ評価対応リージョン | japaneast で動作確認済み。`Groundedness **Pro**` は East US 2 / Sweden Central のみで別物 |

---

## 3. 入力データ

`builtin.groundedness` が使うフィールド:

| フィールド | 必須 | 用途 |
| --- | --- | --- |
| `response` | **必須** | 採点対象の回答 |
| `context` | 任意だが**実質必須** | 回答の根拠。これと矛盾していないかを採点する |
| `query` | 任意 | 渡すと採点精度が上がる |

`ground_truth` は使いません（それが必要なのは `f1_score` や `similarity`）。

```jsonl
{"query": "...", "context": "...", "response": "..."}
```

データの渡し方は2通りあり、**どちらでも必要権限は同じ**です。

| 方式 | 内容 |
| --- | --- |
| インライン（`file_content`） | 評価リクエストに直接埋め込む |
| データセット登録（`file_id`） | `datasets.upload_file` で登録してから参照 |

---

## 4. コード側の前提

| 項目 | 内容 |
| --- | --- |
| 認証 | `DefaultAzureCredential`（`disableLocalAuth=true` なら API キーは使えない） |
| SDK | `azure-ai-projects` >= 2.4.0 |
| judge モデルの指定 | `initialization_parameters` に渡す。キー名は `model` で動作確認済み（公式ドキュメントは `deployment_name` と記載） |
| data_mapping | `{"query": "{{item.query}}", "context": "{{item.context}}", "response": "{{item.response}}"}` |

```python
TestingCriterionAzureAIEvaluator(
    type="azure_ai_evaluator",
    name="groundedness",
    evaluator_name="builtin.groundedness",
    initialization_parameters={"model": "gpt-4.1-mini"},
    data_mapping={
        "query": "{{item.query}}",
        "context": "{{item.context}}",
        "response": "{{item.response}}",
    },
)
```

実装は [../foundry_eval/run_evaluation.py](../foundry_eval/run_evaluation.py) にあります。

---

## 5. 動作確認のしかた

`result_counts` の3つの値を分けて見てください。

| 値 | 意味 |
| --- | --- |
| `errored` | **採点できなかった件数**。judge モデルの呼び出しに失敗している |
| `failed` | 採点はできたが**しきい値未満**（既定 3）だった件数 |
| `passed` | しきい値以上だった件数 |

`failed` が出るのは正常です。`errored` が出ている場合は judge モデル周りを疑います。

[../eval_data.jsonl](../eval_data.jsonl) は6件目だけ `context` と矛盾する回答を
意図的に入れてあります。**6件目だけが低スコアになれば評価は正しく動いています。**

実測例:

```text
result_counts: {"errored": 0, "failed": 1, "passed": 5, "total": 6}
行1-5: score 5.0 (passed)
行6:   score 2.0 (failed)  ← 仕込んだ誤答
```

---

## 6. ハマりどころ

### 6.1 `errored` は断続的に出る（権限不足ではない）

judge モデルの推論が以下のエラーで失敗し、`errored` が増えることがあります。

```text
OpenAI API hits AuthenticationError: Principal does not have access to API/Operation.
```

**一部の行だけ errored になるのは権限不足ではありません。** 根拠:

- 同一ランの中で一部の行だけ失敗する（同じ ID・同じ権限なら全件失敗するはず）
- ロール構成に依存しない（カスタムロールでもビルトイン併用でも出る）
- judge モデルの capacity に依存しない（10 でも 100 でも出る）
- 同条件の連続実行で結果が揺れる（1回目 `errored 2` → 2回目 `errored 0`）

**リージョン依存です。** 同じ evaluator・同じデータ・同じ judge モデル（`gpt-5.4-mini`）で比較すると、
japaneast では10回中7回で発生、**eastus2 では4回すべて発生しませんでした**。

**対処**:

- 本番で `errored` を避けたいなら **eastus2 などのリージョンを選ぶ**
- japaneast を使う場合は `errored` の行を再実行する。CI/CD ではリトライを実装する
- **全件 errored の場合は権限・スコープの問題**なので 1章と 6.4 を確認する

根本原因は未特定です（[IAM要件仕様.md](IAM要件仕様.md) 2.3）。

### 6.2 権限変更の直後は結果を信用しない

- **広げた直後**: 反映に3〜5分かかる。160秒では足りなかった事例がある
- **狭めた直後**: 認可がキャッシュされており、失敗すべき実行が成功する

判定は時間を空けて複数回実行してください。

### 6.3 評価を連続実行すると2本目が落ちることがある

間を置かずに2本投げると片方が `UnauthorizedUserAction` で失敗する現象を複数回
観測しました。単独で実行し直すと成功します。1本ずつ間隔を空けてください。

### 6.4 ポータルで評価一覧が見えないとき

評価一覧の表示は**データプレーンの読み取り**（`AIServices/evaluations/read`）です。
`Owner` は `dataActions` を持たないため、**`Owner` だけでは評価一覧が 403 で読めません**。
リソースは見えるのに評価タブだけ空／エラーになる場合はほぼこれです。

詳細と実測結果は [IAM要件仕様.md](IAM要件仕様.md) 2.4 を参照。

### 6.5 ランの実行時エラーは不足 action 名を返さない

作成時の 403 は action 名を返しますが、ランの実行時は返しません。
**ワイルドカードで広く許可して動く状態を作り、そこから削る**方式で探索してください。
ツールは [probe.py](probe.py) と [run-probe.sh](run-probe.sh) にあります。
