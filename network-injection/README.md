# 別調査: network injection + IP フィルタ環境で評価が動くか

**この調査は [../iam/](../iam/) の最小権限調査とは別物です。** 混同しないよう分離しています。

| | 最小権限調査（[../iam/](../iam/)） | 本調査（このフォルダ） |
| --- | --- | --- |
| 目的 | evaluator 実行に必要な最小 RBAC の特定 | **ネットワーク分離環境で評価が動くか** |
| 対象アカウント | `aifoundry-evaliam-2026`（ネットワーク制限なし） | `aifoundry-netinj-2026`（VNet 注入 + IP フィルタ） |
| 回す evaluator | `groundedness` / `f1_score` | `groundedness` のみ |

## 調査の背景

最小権限調査の過程で、公式ドキュメントとコミュニティ報告に以下の既知問題があることが分かりました。

> Foundry アカウントを `publicNetworkAccess=Disabled` または Selected Networks（IP フィルタ）に
> すると、RBAC が正しくても評価が 403 で失敗する。評価バックエンド（`raisvc`）が
> 信頼されたサービスとして扱われないため。
> — [Microsoft Q&A](https://learn.microsoft.com/answers/a/12820472)

一方で公式には**ネットワーク分離下で評価を動かす手順**も用意されています。

> Virtual network support for evaluation requires **network injection through subnet delegation**.
> — [Configure virtual network support for evaluation](https://learn.microsoft.com/azure/foundry/concepts/evaluation-virtual-network)

**IP フィルタだけ掛けると壊れるが、network injection を正しく構成すれば動く**のではないか、
というのが本調査の仮説です。

## 事前に判明している要件

公式ドキュメントから、非 VNet 構成とは異なる追加要件があります。

| 要件 | 内容 | 出典 |
| --- | --- | --- |
| サブネット委任 | `/27` 以上、`Microsoft.App/environments` に委任 | [configure-private-link](https://learn.microsoft.com/azure/foundry/how-to/configure-private-link) |
| IP アドレス空間 | RFC1918 のみ（`10.0.0.0/8` 等）。パブリック IP 範囲は不可 | [agents-networking-deep-dive](https://learn.microsoft.com/azure/foundry/agents/concepts/agents-networking-deep-dive) |
| リージョン一致 | Foundry アカウントと VNet は同一リージョン | [virtual-networks](https://learn.microsoft.com/azure/foundry/agents/how-to/virtual-networks) |
| 作成タイミング | **network injection はアカウント作成時のみ設定可能。後から追加できない** | [networking-options](https://learn.microsoft.com/azure/foundry/agents/concepts/networking-options) |
| capability host | **アカウントとプロジェクトの両方**に必要 | [evaluation-virtual-network](https://learn.microsoft.com/azure/foundry/concepts/evaluation-virtual-network) |
| プロジェクト MI の権限 | **`Foundry User` をアカウントスコープで付与**（非 VNet 構成では不要だった） | 同上 |
| リージョン対応 | japaneast は BYO VNet 評価の対応リージョン | 同上 |

最後の2つが重要です。**最小権限調査では「マネージド ID への権限付与は不要」と結論しましたが、
VNet 構成では必要になります。** 構成によって必要権限が変わる例です。

## 結論（詳細は [調査報告.md](調査報告.md)）

| 問い | 答え |
| --- | --- |
| network injection 環境で評価は動くか | **動く。** network injection 自体は妨げにならない |
| IP フィルタを掛けると動くか | **IP ルールだけでは全件失敗する**（errored 6/6） |
| IP フィルタと評価を共存させられるか | **できる。委任サブネットを VNet ルールに追加する** |

### 共存させる設定

```bash
az network vnet subnet update -g <rg> --vnet-name <vnet> -n <subnet> \
  --service-endpoints Microsoft.CognitiveServices
```

```json
"networkAcls": {
  "defaultAction": "Deny",
  "ipRules": [ { "value": "<クライアントの IP>" } ],
  "virtualNetworkRules": [
    { "id": "<委任サブネットの ARM ID>", "ignoreMissingVnetServiceEndpoint": false }
  ]
}
```

ACL だけを切り替えた検証マトリクス:

| `defaultAction` | IP ルール | VNet ルール | 実行 | errored |
| --- | --- | --- | --- | --- |
| Deny | ✅ | ❌ | 3回 | **6 / 6** |
| Allow | — | — | 3回 | 0 |
| Deny | ✅ | ✅ | 2回 | 0 |
| Deny | ✅ | ❌（否定対照） | 2回 | **6 / 6** |

否定対照で失敗が再現したため、VNet ルールの有無が原因と確定しています。

公式ドキュメントが案内する「プライベートエンドポイント + `publicNetworkAccess=Disabled`」
よりも軽量に、IP フィルタと評価を共存させられます。
