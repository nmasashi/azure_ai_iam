# AI Foundry Evaluator — IAM 要件仕様 / 権限洗い出し手順

- 作成日: 2026-12-11
- 対象: `aifoundry-evaliam-2026`（AIServices / japaneast）/ プロジェクト `eval-iam-probe`
- **当面のゴール: `builtin.groundedness` が動く最小権限を確定する**
- 構築済みリソースは [../構築報告.md](../構築報告.md) を参照
- 実行スクリプトは [../README.md](../README.md) を参照
- 方針: **カスタムロールに action を1つずつ追加し、評価が通る境界を実測して最小セットを確定する**

---

## 0. 最重要の実測結果（2026-12-11）

**サブスクリプションの `Owner` を持つ管理者アカウントでも、評価は1回も実行できない。**

```text
Identity(object id: a1dfa8aa-026a-48f2-b6b3-13bd9c30c921) does not have permissions for
Microsoft.CognitiveServices/accounts/AIServices/evaluations/write actions.
componentName: raisvc / statusCode: 403 / location: japaneast
```

`az role assignment list` で確認したこの ID の割り当ては `Owner`（`/subscriptions/75c2...`）のみ。

### なぜ Owner で足りないのか

`evaluations/write` は **dataActions**（データプレーン）の action です。`Owner` と `Contributor` は
`Microsoft.CognitiveServices` の dataActions を**一切含みません**。制御プレーンの最上位権限を
持っていてもデータプレーンの操作は認可されません。

この一点が本検証の出発点です。「管理者だから動くはず」という前提は成り立たず、
評価を実行する ID には**必ず dataActions を含むロールが必要**です。

---

## 1. 登場する ID と役割

| 分類 | 実体 | 本検証での値 | 役割 |
| --- | --- | --- | --- |
| 検証ユーザー | 使い捨ての Entra ID ユーザー | `ai-eval-test@masasa920gmail.onmicrosoft.com`<br>objectId `cd37c4e1-f195-4494-8d50-cc671d4d6c51` | **洗い出しの主対象** |
| 管理者 | 既存の管理アカウント | `masasa920_gmail.com#EXT#@masasa920gmail.onmicrosoft.com`<br>objectId `a1dfa8aa-026a-48f2-b6b3-13bd9c30c921` | 環境構築・ロール付与。`Owner` のみ保有 |
| プロジェクト MI | プロジェクトのシステム割り当て MI | `18c3cce0-8eb9-4e62-be6f-8032302e40a7` | 接続先リソースへのアクセス用 |
| アカウント MI | アカウントのシステム割り当て MI | `a52d53bf-1bb7-417d-b617-a8d76693801b` | アカウントレベルの接続解決用 |

BYO ストレージを使わないため、**マネージド ID 側の権限付与は不要**です（[../構築報告.md](../構築報告.md) 3章）。洗い出し対象はユーザー ID に絞られます。

---

## 2. ゴールの定義

### 2.1 `builtin.groundedness` の要件

| 項目 | 内容 |
| --- | --- |
| 種別 | **LLM-judge 系**（judge モデルの推論が走る） |
| 必要入力 | `response`、`context`（任意だが推奨）、`query`（任意・精度向上用） |
| 必須パラメータ | judge モデルのデプロイ名 |
| 本検証での judge | `gpt-4.1-mini`（GlobalStandard） |

出典: [RAG evaluators](https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/rag-evaluators)

judge モデルを呼ぶため、評価サービスの権限に加えて**モデル推論の権限**が必要になる見込みです。

> パラメータ名について: 公式ドキュメントは `deployment_name` と記載していますが、
> 既に稼働実績のある既存スクリプト（`/home/noguchi/git/azure-ai`）は `model` を使っています。
> [run_evaluation.py](../foundry_eval/run_evaluation.py) は既定 `model`、`--judge-param-key deployment_name` で切替可能にしています。

### 2.2 NLP 系との対比（権限の切り分けに使う）

judge モデルを使わない ground truth 系 evaluator も用意してあります。

| evaluator | judge モデル | 必要入力 |
| --- | --- | --- |
| `builtin.groundedness` | **必要** | `query`, `context`, `response` |
| `builtin.f1_score` | **不要** | `ground_truth`, `response` |
| `builtin.bleu_score` / `gleu_score` / `meteor_score` / `rouge_score` | **不要** | `ground_truth`, `response` |

出典: [Textual similarity evaluators](https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/textual-similarity-evaluators)

**使い分け**: `f1_score` で通って `groundedness` で落ちたなら、差分は推論権限だと確定できます。
逆に `f1_score` でも落ちるなら、評価サービス自体の権限が不足しています。
`--evaluators` で切り替えて二分探索できるようにしてあります。

### 2.3 リージョン適合性

`groundedness`（自前の judge モデルを使う LLM-judge 系）はバッチ評価として実行され、
**japaneast は対応リージョン**です。問題ありません。

一方で以下は japaneast 非対応です。これらまで広げる場合は East US 2 への作り直しが必要です。

- リスク・安全性 evaluator（violence / sexual / self_harm / hate_unfairness など）
- **Groundedness Pro**（`groundedness` とは別物。Microsoft ホストのモデルを使い East US 2 / Sweden Central のみ）
- Protected material、AI red teaming、safety rubric evaluator

出典: [Rate limits, region support, and enterprise features for evaluation](https://learn.microsoft.com/azure/foundry/concepts/evaluation-regions-limits-virtual-network)

---

## 3. 公式ドキュメントが要求するロール（出典付き）

出典: [Set up permissions for Microsoft Foundry evaluation workflows](https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions)

### 3.1 基本

| 付与先 | ロール | スコープ |
| --- | --- | --- |
| ユーザー ID またはアプリ ID | **Foundry User**（または同等権限のロール） | Foundry リソースまたはプロジェクト |

> **Foundry User** は旧称 **Azure AI User**。ロール ID と権限内容は改名後も不変。
> 本サブスクリプションでの定義 ID: `53ca6127-db72-4b80-b1b0-d745d6d5456d`

**重要な制約**（出典同上）:

> Evaluation jobs use Microsoft Entra ID. If an evaluation invokes a model deployment, assign **Foundry User** at the Foundry account scope. **A project-only role assignment doesn't authorize model inference.**

→ `groundedness` は judge モデルを呼ぶため、**アカウントスコープでの割り当てが必要**な見込みです。
本検証もアカウントスコープで割り当てています。NLP 系ならプロジェクトスコープで足りる可能性があり、
それを確かめる手順を 4.2 に用意しました。

### 3.2 自前ストレージを使う場合（**本検証は非該当**）

BYO ストレージを構成した場合のみ、プロジェクト MI に `Storage Blob Data Contributor` が必要です。

なお出典が2箇所で食い違っています。[evaluation-permissions](https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions) は **Storage Blob Data Contributor** をプロジェクト MI に、[evaluation-regions-limits-virtual-network](https://learn.microsoft.com/azure/foundry/concepts/evaluation-regions-limits-virtual-network) は **Storage Blob Data Owner** をアカウントとプロジェクトの両方に、と書いています。採用する場合は Contributor から試し、失敗したら Owner に上げるのが妥当です。

### 3.3 Foundry User の中身（粒度の粗さ）

```text
actions:
  Microsoft.Authorization/*/read
  Microsoft.CognitiveServices/*/read
  Microsoft.CognitiveServices/accounts/listkeys/action
  Microsoft.CognitiveServices/accounts/projects/connections/listsecrets/action
  Microsoft.Insights/alertRules/read
  Microsoft.Insights/diagnosticSettings/read
  Microsoft.Insights/logDefinitions/read
  Microsoft.Insights/metricdefinitions/read
  Microsoft.Insights/metrics/read
  Microsoft.PolicyInsights/*/read
  Microsoft.ResourceHealth/availabilityStatuses/read
  Microsoft.Resources/deployments/*
  Microsoft.Resources/subscriptions/operationresults/read
  Microsoft.Resources/subscriptions/read
  Microsoft.Resources/subscriptions/resourceGroups/read
  Microsoft.Support/*
dataActions:
  Microsoft.CognitiveServices/*          ← データプレーン全権
```

**カスタムロールで絞る価値が大きい理由がここです。**

- `dataActions: Microsoft.CognitiveServices/*` は**データプレーン全操作**を許可します。groundedness を採点させたいだけなのに、エージェントの作成・削除、fine-tuning、全モデルへの推論まで通ります。
- `Microsoft.CognitiveServices/accounts/listkeys/action` は**API キーの取得**を許可します。キーを取れる＝RBAC を迂回して何でもできるため、最小権限の観点では外したい権限です。
- `Microsoft.Resources/deployments/*` と `Microsoft.Support/*` は評価に無関係です。

---

## 4. 検証段階表

カスタムロール: **`Foundry Eval Probe`** / 定義 ID `8bfabd64-aedf-463e-9fb3-59ab1aea9bc1`
定義ファイル: [role-probe-v1.json](role-probe-v1.json)
割り当て先: `ai-eval-test`（objectId `cd37c4e1-...`）/ スコープ: **Foundry アカウント**

action 名は実測で取得したものです（`az provider operation show --namespace Microsoft.CognitiveServices`、全1779 operation から抽出）。

| # | 権限セット | `f1_score` | `groundedness` | 示すこと |
| --- | --- | --- | --- | --- |
| A | `Owner` のみ（サブスクリプション） | ❌ 作成不可 | ❌ 作成不可 | `Owner` は dataActions を含まない |
| B | 制御4件 + `evaluations/read` `write` | ⚠️ 作成のみ | ⚠️ 作成のみ | 作成と実行で必要権限が違う |
| C | B + jobs/assets/deployments/推論を明示列挙<br>（Actions 8 / DataActions 16） | ❌ 実行失敗 | ❌ | 個別列挙では不足 |
| D | 制御4件 + dataActions `.../AIServices/*` | ✅ **completed** | 未測定 | NLP 系はこれで足りる |
| E | 制御4件 + `evaluations/*` + 推論 | — | ❌ `Microsoft.Ma...` と名指し | **MachineLearningServices の action が必要** |
| F | E + `MachineLearningServices/workspaces/evaluations/*` | — | ❌ 別要因で失敗 | まだ足りない |
| G | `MachineLearningServices/workspaces/*` + dataActions `CognitiveServices/*` | — | ❌ | 制御プレーンの read が不足 |
| H | **`Foundry User` 相当の read + `MachineLearningServices/*`**<br>+ dataActions `CognitiveServices/*` | ✅ | ✅ **completed** | **既知良好点** |
| I | 絞り込み候補（Actions 6 / DataActions 2） | 検証中 | 検証中 | 最小の確定を狙う |

### H（既知良好点）での groundedness 実測スコア

| 行 | query | score | 判定 |
| --- | --- | --- | --- |
| 1 | 日本の首都はどこですか？ | 5.0 | passed |
| 2 | 富士山の標高は？ | 5.0 | passed |
| 3 | What is machine learning? | 5.0 | passed |
| 4 | Azure AI Foundry とは何ですか？ | 5.0 | passed |
| 5 | RBAC の最小権限の原則とは？ | 5.0 | passed |
| 6 | 地球から月までの距離は？ | **2.0** | **failed** |

仕込んだ誤答（6件目）だけが低スコアで、理由文も返っています。
**評価が実際に計算されていることが確認できました。** 判定基準としてこのデータセットは有効です。

### 確定した事実

1. **`Owner` では評価が動かない。** `evaluations/write` は dataActions で、`Owner`/`Contributor` は
   `Microsoft.CognitiveServices` の dataActions を一切含まない
2. **`listkeys`（APIキー取得）は不要。** 全実験で意図的に除外したまま成功している。
   `Foundry User` から確実に削れる最大の権限
3. **アカウントスコープで足りる。** 稼働中環境は `Foundry User` をサブスクリプション／RG スコープに
   付与しているが、アカウントスコープでも動く
4. **`disableLocalAuth=true` でも動く。** APIキー認証を無効にしたまま評価が完走した
5. **evaluator 種別で必要な provider が変わる**
   - `f1_score`（NLP系）: `Microsoft.CognitiveServices` のみ
   - `groundedness`（LLM-judge系）: **`Microsoft.MachineLearningServices` の action も必要**
6. **稼働中環境が動く理由**: `Foundry User`（CognitiveServices の dataActions）
   **と `Owner`（`*` なので MachineLearningServices も包含）の組み合わせ**。
   公式ドキュメントは「`Foundry User` を付与」としか書いていないため、
   **`Owner` を持たない ID に `Foundry User` だけを付けると LLM-judge 系 evaluator は動かない**。
   これはドキュメントに記載のない挙動

### 作成と実行のエラーの違い（切り分けの要点）

| タイミング | エラー | action 名 |
| --- | --- | --- |
| 評価定義・ランの**作成** | `403` / `UserError` | **返る**（例: `evaluations/write`） |
| ランの**実行**（サーバー側） | `UnauthorizedUserAction` / `PermissionDenied` | **返らないことが多い**（まれに先頭だけ返る） |

実行時エラーは原因 action を教えてくれないため、**ワイルドカードで広く許可して動く状態を作り、
そこから削る**アプローチが必要です。下から足す方式では詰まります。

### 4.3 作成と実行で必要権限が異なる

評価定義とランの**作成**は `evaluations/read` + `evaluations/write` で成功しますが、
ランの**実行**（サーバー側処理）は別の権限を要求します。作成時の 403 と違い、
実行時のエラーは**不足している action 名を返しません**。

```json
{
  "code": "UnauthorizedUserAction",
  "message": "The action cannnot be finished with reason PermissionDenied"
}
```

切り分けのために行った実験:

| 実験 | 結果 | 示すこと |
| --- | --- | --- |
| `builtin.groundedness`（judge使用）で実行 | failed | — |
| `builtin.f1_score`（judge不要）で実行 | **同じく failed** | **judge モデル推論の権限不足ではない**。evaluator 種別に依存しない |
| DataActions を16件に明示列挙（jobs/assets/deployments/推論） | 同じく failed | 個別列挙では不足 |
| DataActions を `Microsoft.CognitiveServices/*` に | ✅ **completed** | 列挙漏れの data action が存在する |

`f1_score` でも落ちたことが決定的で、**推論権限は原因から除外**できました。

**実務上の注意**: 実行時エラーは action 名を返さないため、作成時のように
エラーメッセージから不足権限を読み取れません。ワイルドカードから段階的に
絞り込む（上から削る）アプローチが必要です。

### 4.1 データ入力方式による分岐（S6 の必要性）

| 方式 | 内容 | S6（assets）の必要性 |
| --- | --- | --- |
| インライン（`file_content`）**既定** | 評価リクエストにデータを直接埋め込む | **不要な見込み** |
| データセット登録（`file_id`） | `datasets.upload_file` で登録してから参照 | 必要な見込み |

出典: [Evaluate existing datasets with Microsoft Foundry SDK](https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-datasets#prepare-input-data)（`jsonl`/`csv` ともに `file_id` と `file_content` の両方に対応）

6件という小さなデータセットなので、[run_evaluation.py](../foundry_eval/run_evaluation.py) は**既定でインライン方式**です。これで通れば assets 系は最小セットから外せます。

### 4.2 スコープを下げる追試

S4 が通ったら、同じロールを**プロジェクトスコープ**に付け替えて再試行してください。

- 通る → 3.1 の制約の実際の適用範囲が分かる
- 通らない → アカウントスコープが必須。その事実を記録

さらに `--evaluators f1_score`（judge モデル不要）でプロジェクトスコープを試すと、
「推論を伴わない評価ならプロジェクトスコープで足りるか」まで切り分けられます。

---

## 5. 判定方法

1. **リソース可視性**: 検証ユーザーで `az login` 後、

   ```bash
   az cognitiveservices account show -n aifoundry-evaliam-2026 -g ai-resourcegroup
   ```

2. **評価の実行**:

   ```bash
   poetry run python -m foundry_eval.run_evaluation
   ```

3. **スコアの妥当性**: [../eval_data.jsonl](../eval_data.jsonl) の6件目（月までの距離）は
   context「約38万4400km」に対し response「約100万キロメートル」と矛盾しています。
   **groundedness がそこだけ明確に低く出れば**、評価が実際に計算されている証拠です。
   全件高スコアなら評価が機能していないか、入力マッピングが誤っています。

   ```bash
   poetry run python -m foundry_eval.get_evaluation_result --eval-id <id> --run-id <id> --items
   ```

4. **失敗時の読み取り**: スクリプトは 403/401 のときレスポンス本文をそのまま表示します。
   Foundry は**不足している action 名を本文に含めて返す**ので、それを段階表の「実測結果」列に記録します。

SDK 使用時、アカウントは `disableLocalAuth=true` のため **API キーは使えません**。`DefaultAzureCredential` で Entra ID 認証してください。

---

## 6. 実行コマンド

### 6.1 検証ユーザーの初期パスワード設定（**未実施 / 管理者の手元で実行**）

初期パスワードは生成後に破棄しており、誰も知らない状態です。認証情報を出力する操作は
このセッションの権限ポリシーで拒否されるため、**管理者ご自身の端末で実行してください**。

```bash
az ad user update --id ai-eval-test@masasa920gmail.onmicrosoft.com \
  --password '<自分で決めるパスワード>' \
  --force-change-password-next-sign-in true
```

Azure ポータルの Entra ID → ユーザー → 「パスワードのリセット」でも同じです。
初回サインイン時にパスワード変更が要求されます（ポータルで先に済ませておくと `az login` が楽）。

### 6.2 検証ユーザーでサインインして評価を実行

```bash
az login --allow-no-subscriptions -u ai-eval-test@masasa920gmail.onmicrosoft.com
cd /home/noguchi/work/azure_ai_iam
poetry run python -m foundry_eval.run_evaluation
```

> `--allow-no-subscriptions` は、このユーザーがサブスクリプションスコープのロールを
> 持たないため必要です（アカウントスコープのみ割り当て）。

### 6.3 カスタムロールの割り当て状況

**済**: `Foundry Eval Probe` を `ai-eval-test` にアカウントスコープで割り当て済み。

```bash
az role assignment list --assignee cd37c4e1-f195-4494-8d50-cc671d4d6c51 --all \
  --query "[].{role:roleDefinitionName, scope:scope}" -o table
```

### 6.4 各段での action 追加

```bash
cd /home/noguchi/work/azure_ai_iam
# iam/role-probe-v1.json の Actions / DataActions に段階表の action を追記してから
az role definition update --role-definition iam/role-probe-v1.json
# 反映確認
az role definition list --name "Foundry Eval Probe" --query "[0].permissions[0]" -o json
```

### 6.5 プロジェクトスコープへの付け替え（4.2 の追試）

```bash
ACC="/subscriptions/75c21c49-96c2-4421-8ff4-872deb8db409/resourceGroups/ai-resourcegroup/providers/Microsoft.CognitiveServices/accounts/aifoundry-evaliam-2026"
PRJ="$ACC/projects/eval-iam-probe"

az role assignment delete --assignee cd37c4e1-f195-4494-8d50-cc671d4d6c51 \
  --role "Foundry Eval Probe" --scope "$ACC"
az role assignment create --assignee-object-id cd37c4e1-f195-4494-8d50-cc671d4d6c51 \
  --assignee-principal-type User --role "Foundry Eval Probe" --scope "$PRJ"
```

---

## 7. 既知の落とし穴

### 7.1 制御プレーンのロールはデータプレーンを認可しない

0章のとおりです。`Owner`/`Contributor` を持っていても `evaluations/write` は通りません。
`Microsoft.CognitiveServices` の dataActions を含むロールが別途必要です。
**切り分けの最初にここを疑ってください。**

### 7.2 ネットワーク制限で評価が落ちる

Foundry アカウントを `publicNetworkAccess=Disabled` または Selected Networks にすると、
**RBAC が正しくても評価が 403 で失敗**します。評価バックエンド（`raisvc`）が信頼されたサービスとして
扱われないためです。`AzureServices` のバイパス設定でも回避できません。

出典: [Azure AI Foundry evaluation run fails with 403 UnauthorizedUserAction when account networking is restricted](https://learn.microsoft.com/answers/a/12820472)

本検証環境は `publicNetworkAccess=Enabled` なので該当しません。**権限不足と誤認しないよう、検証中はこの設定を変更しないこと。** 403 の本文に `componentName: raisvc` が出ていても、action 名が明示されていれば権限問題です。

### 7.3 API キー取得権限は最小権限の穴になる

`Microsoft.CognitiveServices/accounts/listkeys/action` を持つと API キーを取得できます。
キーを持てば RBAC を迂回してデータプレーン全操作が可能になるため、**最小権限ロールにこの action を含めてはいけません**。`Foundry User` はこれを含んでいます。

本検証環境は **`disableLocalAuth=true`**（キー認証無効）で作成しているため、この迂回経路は塞いであります。
キーが使える状態だと「権限が足りているから通った」のか「キーで迂回したから通った」のか区別できず、段階表が意味をなさなくなります。

### 7.4 ロール反映の時間差

新規ロール割り当て・ロール定義更新は即時反映されません。**変更後に数分待つ**こと。
待たずに失敗を「権限不足」と記録すると段階表が汚れます。

### 7.5 ドキュメントの要件記述は条件付きのことがある

「storage account is required」のような断定的な記述が、実際には特定構成（BYO ストレージ採用時）に
限った話であるケースがありました（[../構築報告.md](../構築報告.md) 3章）。
**要件は実環境で突き合わせて確認する**のが確実です。稼働中の
`nmasashi-lerning-ai-fou-resource`（`learning-subscription` / eastus2）が比較対象として使えます。

---

## 8. 成果物の記録欄

検証完了後、ここに最小セットを確定記載してください。

### 8.1 `builtin.groundedness` を動かす最小 Actions（制御プレーン）

```text
（検証後に記入）
```

### 8.2 同 最小 DataActions（データプレーン）

```text
（検証後に記入。現時点の候補:
   Microsoft.CognitiveServices/accounts/AIServices/evaluations/read
   Microsoft.CognitiveServices/accounts/AIServices/evaluations/write
   Microsoft.CognitiveServices/accounts/OpenAI/deployments/chat/completions/action
 ）
```

### 8.3 確定した割り当てスコープ

```text
（アカウント / プロジェクトのどちらで足りたかを記入。4.2 の追試結果）
```

### 8.4 judge モデル不要な場合の差分（`f1_score` との比較）

```text
（groundedness と f1_score で必要権限がどう違ったかを記入）
```

### 8.5 Foundry User との差分

| 観点 | Foundry User | 実測最小セット |
| --- | --- | --- |
| dataActions の範囲 | `Microsoft.CognitiveServices/*`（全権） | （記入） |
| API キー取得 | 可能（`listkeys/action` 含む） | （記入） |
| action 総数 | 16 actions + 1 dataAction（ワイルドカード） | （記入） |

### 8.6 本番適用時の推奨

```text
（検証後に記入。カスタムロールをそのまま使うか、Foundry User で妥協するかの判断を含む）
```
