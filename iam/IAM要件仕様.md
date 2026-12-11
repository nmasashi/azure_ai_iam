# AI Foundry Evaluator — 最小権限の実測結果と IAM 要件

- 作成日: 2026-12-11
- 検証環境: `aifoundry-evaliam-2026`（AIServices / japaneast）/ プロジェクト `eval-iam-probe`
- 検証 ID: `ai-eval-test@masasa920gmail.onmicrosoft.com`（objectId `cd37c4e1-f195-4494-8d50-cc671d4d6c51`）
- 構築したリソースは [../構築報告.md](../構築報告.md)、実行手順は [../README.md](../README.md) を参照

**結論を先に**: `builtin.groundedness` と `builtin.f1_score` の両方が動く最小権限を実測で確定しました。
ロール定義は [role-foundry-eval-minimal.json](role-foundry-eval-minimal.json) です。

---

## 1. 確定した最小権限

### 1.1 ロール定義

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

**割り当てスコープ: Foundry アカウント**（`Microsoft.CognitiveServices/accounts/<name>`）

### 1.2 各 action の役割

| action | 種別 | 必要な理由 |
| --- | --- | --- |
| `Resources/subscriptions/read`<br>`Resources/subscriptions/resourceGroups/read` | Actions | ARM でリソースを解決するため |
| `CognitiveServices/accounts/read`<br>`CognitiveServices/accounts/projects/read` | Actions | アカウント・プロジェクトの参照 |
| **`MachineLearningServices/workspaces/evaluations/*`** | Actions | **LLM-judge 系 evaluator に必須**。ビルトインロール `Azure AI Safety Evaluator` が供給するのと同じ action |
| `AIServices/evaluations/*` | DataActions | 評価定義・ランの作成と参照。不足すると作成時に名指しで 403 |
| `AIServices/assets/*` | DataActions | 評価データ・結果の読み書き |
| `AIServices/providers/action` | DataActions | evaluator プロバイダの解決 |
| `AIServices/connections/read` | DataActions | プロジェクト接続の解決 |
| `OpenAI/deployments/chat/completions/action` | DataActions | judge モデルの推論（LLM-judge 系のみ） |

### 1.3 evaluator 種別による差

| evaluator | `MachineLearningServices` | judge 推論 | 備考 |
| --- | --- | --- | --- |
| `builtin.groundedness` / `relevance` / `coherence` / `fluency` / `similarity` | **必須** | **必須** | LLM-judge 系 |
| `builtin.f1_score` / `bleu_score` / `gleu_score` / `meteor_score` / `rouge_score` | 不要 | 不要 | NLP 系。トークン/n-gram 計算のみ |

NLP 系だけで足りるなら、`MachineLearningServices/workspaces/evaluations/*` と
`OpenAI/deployments/chat/completions/action` を削った **Actions 4 / DataActions 4** が最小です。

### 1.4 検証結果

アカウントスコープに割り当てた状態で、データの渡し方2通り × evaluator 2種を確認しました。

| evaluator | データ指定 | 結果 | スコア内訳 |
| --- | --- | --- | --- |
| `builtin.groundedness` | インライン（`file_content`） | ✅ completed | errored 0 / passed 5 / failed 1 |
| `builtin.groundedness` | データセット登録（`file_id`） | ✅ completed | errored 0 / passed 5 / failed 1 |
| `builtin.f1_score` | インライン | ✅ completed | errored 0 / failed 6（しきい値未満。権限とは無関係） |

`groundedness` のスコア内訳:

| 行 | query | score | 判定 |
| --- | --- | --- | --- |
| 1 | 日本の首都はどこですか？ | 5.0 | passed |
| 2 | 富士山の標高は？ | 5.0 | passed |
| 3 | What is machine learning? | 5.0 | passed |
| 4 | Azure AI Foundry とは何ですか？ | 5.0 | passed |
| 5 | RBAC の最小権限の原則とは？ | 5.0 | passed |
| 6 | 地球から月までの距離は？ | **2.0** | **failed** |

6件目は `context`「約38万4400km」に対し `response`「約100万キロメートル」という
**意図的に仕込んだ誤答**です。これだけが低スコアになり理由文も返っているため、
評価が実際に計算されていることが確認できます。

`errored` は judge モデル推論の失敗件数です。**全件 errored ならスコープや権限の問題**
（3.1 参照）ですが、**一部の行だけ errored になるのは断続的な事象**で権限とは無関係です
（2.3 参照）。上記は複数回実行して `errored: 0` を確認した結果です。

---

## 2. ビルトインロールとの比較

### 2.1 `Foundry User` では足りない

| | 制御プレーン<br>(`MachineLearningServices`) | データプレーン<br>(`CognitiveServices`) | 評価の実行 |
| --- | --- | --- | --- |
| `Owner` | ✅（`actions: ["*"]`） | ❌（`dataActions: []`） | ❌ |
| `Foundry User` | ❌ | ✅（`dataActions: ["Microsoft.CognitiveServices/*"]`） | ❌（LLM-judge 系） |
| `Owner` + `Foundry User` | ✅ | ✅ | ✅ |
| **本仕様の最小ロール** | ✅ | ✅ | ✅ |

**公式ドキュメントは「`Foundry User` を付与せよ」としか書いていませんが、それだけでは
LLM-judge 系 evaluator は動きません。** `MachineLearningServices` の action が別途必要です。

この問題は `Owner` を持つ開発者の手元では再現しません（`Owner` の `*` が
`MachineLearningServices` を包含するため）。**CI/CD のサービスプリンシパルなど、
権限を絞った ID に移した途端に壊れます。**

実測の裏付け: 稼働中の別環境 `nmasashi-lerning-ai-fou-resource`（learning-subscription / eastus2）で
評価が動いていた理由は、実行 ID が `Owner` と `Foundry User` の**両方**を持っていたことでした。
同じ ID が `Owner` のみの `ai-subscription` では、評価の作成すら 403 で失敗します。

### 2.2 ビルトインロールで代用する場合

カスタムロールを作りたくない場合、以下の2つを**併せて**付与します。

| ロール | 供給するもの |
| --- | --- |
| `Foundry User` | `dataActions: Microsoft.CognitiveServices/*`（評価のデータプレーンと judge 推論） |
| `Azure AI Safety Evaluator` | `MachineLearningServices/workspaces/evaluations/*` と `simulations/*` |

**片方だけでは動きません。** `Foundry User` だけでは `MachineLearningServices` の action が
なく、LLM-judge 系 evaluator が失敗します。

この構成でも評価は実行できます。ただし `Foundry User` には以下の過剰な権限が含まれます。

- `dataActions: Microsoft.CognitiveServices/*` — **データプレーン全権**。エージェントの作成・削除、
  fine-tuning、全モデルへの推論まで通る
- `Microsoft.CognitiveServices/accounts/listkeys/action` — **API キーの取得**。
  キーを取れれば RBAC を迂回して何でもできる
- `Microsoft.Resources/deployments/*`、`Microsoft.Support/*` — 評価に無関係

### 2.3 `errored` は断続的に発生する（権限とは無関係）

judge モデルの推論が以下のエラーで失敗し、`result_counts.errored` が増えることがあります。

```text
Error during evaluation with GroundednessEvaluator:
(UserError) OpenAI API hits AuthenticationError: Principal does not have access to API/Operation.
```

**これは権限不足ではありません。** 根拠:

1. **同一ランの中で一部の行だけ失敗する。** 同じ ID・同じ権限・同じランで評価されているため、
   権限が欠けていれば6件すべてが決定的に失敗します。実際には
   「1,2,5,6件目は採点成功、3,4件目だけ失敗」のような結果になります
2. **ロール構成に依存しない。** カスタムロールでもビルトイン併用でも発生します
3. **judge モデルの capacity に依存しない。** capacity 10 でも 100 でも発生します
4. **同じ条件の連続実行で結果が揺れる。** capacity 100 で1回目 `errored 2`、
   2回目 `errored 0` という結果が出ています

実測の分布（すべて同じ最小ロール・アカウントスコープ）:

| 実行 | errored | passed | failed |
| --- | --- | --- | --- |
| 複数回 | 0 | 5 | 1 |
| 複数回 | 2 | 3 | 1 |
| 1回 | 2 | 4 | 0 |

**リージョン依存であることが判明しました。** 同じ evaluator・同じデータで比較した結果:

| リージョン | judge モデル | 実行 | `errored` |
| --- | --- | --- | --- |
| japaneast | `gpt-4.1-mini` | 6回 | 0, 2, 2, 2, 0, 2 |
| japaneast | `gpt-5.4-mini` | 4回 | 0, 1, 0, 1 |
| **eastus2** | `gpt-5.4-mini` | 4回 | **0, 0, 0, 0** |

japaneast は10回中7回でエラーが出た一方、eastus2 は4回すべてクリーンでした。
**judge モデルを `gpt-5.4-mini` に揃えても japaneast では発生する**ため、
モデル差ではなくリージョン差です。

**残る交絡**: eastus2 の実行は管理者 ID（`Owner` + `Foundry User`）、japaneast の実行は
検証ユーザー（カスタムロール）で行っています。ただし japaneast では
ビルトイン併用（`Foundry User` + `Azure AI Safety Evaluator`）でも同じ症状が出ているため、
ロール構成では説明できません。

**根本原因は未特定**です。japaneast の評価バックエンドが judge モデルへの認可で
断続的に失敗していると見られます。

**運用上の対処**: `errored` が出た行は再実行してください。CI/CD に組み込む場合は
`errored` を許容するか、リトライを実装する必要があります。
`errored` が**全件**であれば権限または構成の問題なので、そこで切り分けてください。

### 2.3.1 どちらを選ぶか

| | カスタムロール | `Foundry User` + `Azure AI Safety Evaluator` |
| --- | --- | --- |
| データプレーンの範囲 | 評価に必要な5 action のみ | **`Microsoft.CognitiveServices/*` 全権** |
| API キー取得（`listkeys`） | 含まない | **含む（RBAC 迂回が可能）** |
| 評価に無関係な権限 | なし | `Microsoft.Resources/deployments/*`、`Microsoft.Support/*` |
| 運用の手間 | ロール定義の管理が必要 | 付与するだけ |

**最小権限を重視するならカスタムロール**を推奨します。特に `listkeys` を外せる点は、
キー経由で RBAC を迂回される経路を塞げるため本番環境で意味があります。
どちらを選んでも評価自体は動きます。

### 2.4 症状: ポータルで評価一覧が見えない

同じ管理者アカウントでも、サブスクリプションによって評価一覧が見える／見えないが分かれます。
実測で確認した結果:

| プロジェクト | サブスクリプション | 評価一覧の列挙 |
| --- | --- | --- |
| `ai-foundry-2026-eval-test-prj` | `ai-subscription` | ❌ **403** |
| `nmasashi-lerning-ai-foundry` | `learning-subscription` | ✅ **16件を列挙** |

403 の内容:

```text
Identity(object id: a1dfa8aa-026a-48f2-b6b3-13bd9c30c921) does not have permissions for
Microsoft.CognitiveServices/accounts/AIServices/evaluations/read actions.
```

原因は**サブスクリプションごとに持っているロールが違う**ことです。

| サブスクリプション | 管理者のロール割当 | `evaluations/read`（dataAction） |
| --- | --- | --- |
| `ai-subscription` | `Owner` のみ | ❌ `Owner` の `dataActions` は空 |
| `learning-subscription` | `Owner` + **`Foundry User`** | ✅ `Foundry User` の `dataActions: Microsoft.CognitiveServices/*` に含まれる |

**評価一覧の表示はデータプレーンの読み取り操作**（`AIServices/evaluations/read`）です。
制御プレーンの最上位権限である `Owner` を持っていても、データプレーンの権限は
一切付いてこないため一覧が読めません。

ポータルで「評価タブが空」「評価が見えない」という症状が出たら、
**まず `Owner` 以外にデータプレーン権限を持つロール（`Foundry User` や本仕様の
カスタムロール）が付与されているかを確認してください。** リソースが見えているのに
評価だけ見えない場合はほぼこれです。

なお `ai-foundry-2026-eval-test-prj` では評価を1度も実行していないため、
権限があっても一覧は空になります。ただし**権限がない場合は「空」ではなく 403**
になる点が区別のポイントです。

---

## 3. その他の確定事項

1. **アカウントスコープが必要。プロジェクトスコープでは不足。**
   judge モデルを呼ぶ evaluator はプロジェクトスコープの割当では認可されません（3.1 参照）
2. **`disableLocalAuth=true` でも動く。** API キー認証を無効にしたまま評価が完走する
3. **マネージド ID への権限付与は不要。** プロジェクト MI・アカウント MI にロール割当ゼロで動く
   （継続評価ルールを使う場合は公式ドキュメントどおり別途必要）
4. **ストレージアカウントは不要。** BYO ストレージは任意（[../構築報告.md](../構築報告.md) 3章）
5. **データセット登録方式でも追加権限は不要。** `datasets.upload_file` による登録
   （`file_id` 方式）は `AIServices/assets/*` で足り、Blob のデータプレーン権限や
   ストレージ接続は要りません。インライン（`file_content`）方式と必要権限は同じです
6. **`deployments/read`（dataAction）は不要。** judge モデルの解決には使われない
7. **以下はすべて不要**（引き算探索で確定）

   ```text
   agents / agent_sessions / agentInsights / agentInsightMonitors / rl_environments
   routines / optimization / fine_tuning / fine_tuning_deployments / managed-deployments
   managedAgentIdentityBlueprints / managedComputeDeployments / connections/listSecrets
   tasks / notifications / responses / usage / jobs / index / data_generation_jobs
   endpoints / applications / deployments
   ```

### 3.1 スコープはアカウントでなければならない（実測）

プロジェクトスコープに付け替えて検証した結果:

| 実行 | 結果 |
| --- | --- |
| 付け替え直後（約4分後）の `groundedness` | ✅ 6件すべて採点された |
| `f1_score`（推論なし） | ✅ completed |
| さらに後の `groundedness` | ⚠️ completed だが **6件中4件が `errored`** |

`errored` の中身は judge モデル推論の認可失敗でした。

```text
Error during evaluation with GroundednessEvaluator:
OpenAI API hits AuthenticationError: Error code: 401 - PermissionDenied
```

**RBAC の階層で説明がつきます。** モデルデプロイのリソース ID は

```text
.../accounts/aifoundry-evaliam-2026/deployments/gpt-4.1-mini
```

で、プロジェクト

```text
.../accounts/aifoundry-evaliam-2026/projects/eval-iam-probe
```

の**子ではなく兄弟**です。プロジェクトスコープの割当はデプロイに到達しません。

付け替え直後の実行が成功したのは、**アカウントスコープの認可がまだキャッシュされていた**ためと
考えられます。時間が経つにつれ 401 が増えました。

この挙動は公式ドキュメントの記述と一致します。

> If an evaluation invokes a model deployment, assign **Foundry User** at the Foundry account scope.
> **A project-only role assignment doesn't authorize model inference.**
> — [Set up permissions for Foundry evaluation workflows](https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions)

**注意点**: 権限を狭めた直後の成功は信用できません。認可キャッシュが切れた後に
壊れるため、**時間を空けて複数回実行**して確認する必要があります。
推論を伴わない evaluator（`f1_score` 等）だけならプロジェクトスコープでも動きます。

## 4. 切り分けのノウハウ

### 4.1 作成時と実行時でエラーの質が違う

| タイミング | エラー | 不足 action 名 |
| --- | --- | --- |
| 評価定義・ランの**作成** | `403` / `UserError` | **返る**（例: `evaluations/write`） |
| ランの**実行**（サーバー側） | `UnauthorizedUserAction` / `PermissionDenied` | **ほぼ返らない** |

実行時エラーは原因を教えてくれません。まれに先頭だけ返ることがあり
（`does not have permissions for Microsoft.Ma` → `MachineLearningServices` と判明）、
これが突破口になりました。

### 4.2 足し算ではなく引き算で探索する

必須 action が**複数ある**場合、候補を足していく方式ではどの組み合わせも失敗し続けて
原因が分かりません。実際この検証では必須 action が5つあり、足し算では7サイクル空振りしました。

正しい手順:

1. ワイルドカードで広く許可し、**動く状態を作る**
2. `NotDataActions` / `NotActions` で候補を除外する
3. `completed` なら除外したものは不要、`failed` ならその中に必須がある
4. 二分探索で絞る

この手順は [probe.py](probe.py) と [run-probe.sh](run-probe.sh) に実装してあります。

```bash
python3 iam/probe.py groups                                  # 候補グループ一覧
iam/run-probe.sh f1_score tasks notifications responses usage # 除外して1サイクル実行
```

### 4.3 権限変更の前後は結果を信用しない

**権限を広げた直後**: ロール定義を更新しても反映に時間がかかります。160秒待っても
間に合わなかった事例があり、同じロールで1本目が `failed`、約40秒後の2本目が
`completed`、さらに後の再実行で1本目の evaluator も `completed` になりました。

**権限を狭めた直後**: 逆に、認可がキャッシュされているため**失敗すべき実行が成功します**。
プロジェクトスコープへ付け替えた直後の `groundedness` は6件すべて採点されましたが、
時間が経つと judge モデル推論が 401 で落ち始めました（3.1 参照）。

対策:

- 権限変更後は **3〜5分待つ**
- 判定は**時間を空けて複数回**実行して再現性を確認する
- 疑わしい結果はロールを変えずに再実行する

**反映待ち不足やキャッシュによる結果を実測値として記録すると、探索結果が汚れます。**

### 4.3.1 評価を連続実行すると2本目が落ちることがある

評価ランを間を置かずに2本投げると、**片方が `UnauthorizedUserAction` で失敗する**現象が
3回発生しました。いずれも単独で実行し直すと `completed` になります。

```text
{"code": "UnauthorizedUserAction", "message": "The action cannnot be finished with reason PermissionDenied"}
```

公式ドキュメントには評価ラン作成のレート制限（テナント・サブスクリプション・プロジェクト単位）が
記載されており、それが権限エラーの見た目で返っている可能性があります。
ただしレート制限時は `retry-after` ヘッダが返るとされているため、断定はできません。

> Evaluation run creations are rate-limited at the tenant, subscription, and project levels.
> — [Rate limits, region support, and enterprise features for evaluation](https://learn.microsoft.com/azure/foundry/concepts/evaluation-regions-limits-virtual-network)

**権限調査では評価を1本ずつ、間隔を空けて実行してください。** この現象で3回誤判定しかけました。

### 4.4 ネットワーク制限は権限不足と区別できない

Foundry アカウントを `publicNetworkAccess=Disabled` または Selected Networks にすると、
**RBAC が正しくても評価が 403 で失敗**します。評価バックエンド（`raisvc`）が
信頼されたサービスとして扱われないためで、`AzureServices` バイパスでも回避できません。

出典: [Azure AI Foundry evaluation run fails with 403 UnauthorizedUserAction when account networking is restricted](https://learn.microsoft.com/answers/a/12820472)

本検証環境は `publicNetworkAccess=Enabled` です。**検証中はこの設定を変更しないこと。**

### 4.5 ドキュメントの要件記述は実環境で突き合わせる

この検証で、公式ドキュメントの記述と実際の挙動が食い違う箇所が3つありました。

| ドキュメントの記述 | 実際 |
| --- | --- |
| 「評価にはストレージアカウントの接続が必須」 | **任意**。BYO ストレージを構成した場合のみ必要 |
| 「`Foundry User` を付与すればよい」 | **不足**。`MachineLearningServices` の action も必要 |
| judge モデルのパラメータ名は `deployment_name` | `model` でも動く（本検証は `model` で成功） |

---

## 5. リージョン制約

本検証は japaneast で、バッチ評価（`groundedness` / `f1_score` 等）は問題なく動きます。
一方で以下は japaneast 非対応です。

| 機能 | japaneast | 対応リージョン |
| --- | --- | --- |
| バッチ評価（品質系・ground truth 系） | ✅ | Japan East を含む多数 |
| リスク・安全性 evaluator | ❌ | Asia Pacific は Australia East のみ |
| Groundedness **Pro** | ❌ | East US 2 / Sweden Central |
| Protected material | ❌ | East US 2 |
| AI red teaming | ❌ | East US 2 / France Central / North Central US / Sweden Central |
| safety rubric evaluator | ❌ | japaneast 非対応 |

出典: [Rate limits, region support, and enterprise features for evaluation](https://learn.microsoft.com/azure/foundry/concepts/evaluation-regions-limits-virtual-network)

`builtin.groundedness`（自前の judge モデルを使う）と `Groundedness Pro`（Microsoft ホスト）は
別物です。前者は japaneast で動きます。

安全性系 evaluator の権限まで洗い出す場合は East US 2 に環境を作り直す必要があります。
`Azure AI Safety Evaluator` ロールが持つ `simulations/*` の必要性も、
そこで初めて検証できます（本検証では未確認）。

---

## 6. 残っている未検証項目

| 項目 | 内容 | 優先度 |
| --- | --- | --- |
| 制御プレーン Actions の削減 | `accounts/read` `projects/read` `subscriptions/read` `resourceGroups/read` が評価実行自体に必要か（ポータル表示には必要） | 低 |
| `evaluations/*` の細分化 | `delete` が不要なら `read` + `write` に絞れる | 低 |
| `assets/*` の細分化 | `read` + `write` で足りるか（`delete` の要否） | 低 |
| 安全性系 evaluator | `Azure AI Safety Evaluator` が持つ `simulations/*` の必要性。East US 2 環境が必要 | 中 |
| 断続的な `errored` の原因 | judge 推論が一部の行だけ認可失敗する原因。ロール構成・capacity に依存せず再現する（2.3 参照） | 中 |
| 同症状の根本原因 | リージョン依存は確定（japaneast で発生、eastus2 で未発生）。なぜ japaneast で起きるかは未特定 | 中 |
| 連続実行時の失敗の正体 | レート制限か別要因か。`retry-after` ヘッダの有無を確認すれば切り分けられる | 低 |

### 検証済みで追加権限が不要だったもの

- データセット登録方式（`datasets.upload_file` / `file_id`）— `assets/*` で足りる
- インライン方式（`file_content`）
- `disableLocalAuth=true` 環境での動作
- マネージド ID へのロール割当なしでの動作

## 7. 片付け

検証用リソースの削除手順は [../構築報告.md](../構築報告.md) 7章にあります。
固定費が発生するリソースはないため、残しておいても課金は発生しません。
