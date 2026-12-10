"""権限洗い出し用の共通処理。

このプロジェクトの目的は「評価を動かすこと」ではなく
「どの action が足りないと何が失敗するか」を記録することなので、
失敗したときに**原因 action が読める形で**例外を出すことを重視している。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from azure.ai.projects import AIProjectClient
from azure.identity import (
    DefaultAzureCredential,
    DeviceCodeCredential,
    TokenCachePersistenceOptions,
)
from dotenv import load_dotenv

# eval_data.jsonl の1行が満たすべき形
ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "context": {"type": "string"},
        "response": {"type": "string"},
        "ground_truth": {"type": "string"},
    },
    # eval_data.jsonl は4フィールドすべてを持つので全部必須にしておく。
    # どの evaluator を選んでも入力が揃っている状態にするため
    "required": ["query", "context", "response", "ground_truth"],
}

# evaluator の定義表。
#   judge  : LLM-judge かどうか（True なら judge モデルのデプロイ名が必要）
#   inputs : evaluator が要求する入力フィールド名。data_mapping はここから組み立てる
#   params : initialization_parameters に渡す固定値
#
# 出典:
#   RAG 系   https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/rag-evaluators
#   類似度系 https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/textual-similarity-evaluators
EVALUATORS: dict[str, dict] = {
    # --- LLM-judge 系（judge モデルの推論権限が必要） ---
    # groundedness: context に対して response が忠実かを採点する。
    # query は必須ではないが、渡すと採点精度が上がる（"optional for enhanced scoring"）
    "groundedness": {"judge": True, "inputs": ("query", "context", "response"), "params": {}},
    "relevance": {"judge": True, "inputs": ("query", "response"), "params": {}},
    "coherence": {"judge": True, "inputs": ("query", "response"), "params": {}},
    "fluency": {"judge": True, "inputs": ("response",), "params": {}},
    "similarity": {"judge": True, "inputs": ("query", "response", "ground_truth"), "params": {}},
    "response_completeness": {"judge": True, "inputs": ("ground_truth", "response"), "params": {}},
    # --- NLP 系（トークン/n-gram の計算のみ。judge モデル不要） ---
    "f1_score": {"judge": False, "inputs": ("ground_truth", "response"), "params": {}},
    "bleu_score": {"judge": False, "inputs": ("ground_truth", "response"), "params": {}},
    "gleu_score": {"judge": False, "inputs": ("ground_truth", "response"), "params": {}},
    "meteor_score": {"judge": False, "inputs": ("ground_truth", "response"), "params": {}},
    "rouge_score": {"judge": False, "inputs": ("ground_truth", "response"), "params": {"rouge_type": "rouge1"}},
}


def data_mapping_for(name: str) -> dict[str, str]:
    """evaluator の要求入力から data_mapping を組み立てる。"""
    return {field: f"{{{{item.{field}}}}}" for field in EVALUATORS[name]["inputs"]}


def load_project_endpoint() -> str:
    load_dotenv()
    endpoint = os.environ.get("AZURE_AI_PROJECT_ENDPOINT")
    if not endpoint:
        sys.exit("AZURE_AI_PROJECT_ENDPOINT が未設定です。.env を確認してください。")
    return endpoint


def load_judge_deployment() -> str:
    load_dotenv()
    name = os.environ.get("AZURE_OPENAI_DEPLOYMENT")
    if not name:
        sys.exit(
            "AZURE_OPENAI_DEPLOYMENT が未設定です。"
            "LLM-judge 系 evaluator を使う場合は .env に設定してください。"
        )
    return name


# Azure CLI の公開クライアントID。デバイスコード認証でそのまま使える
AZURE_CLI_CLIENT_ID = "04b07795-8ddb-461a-bbee-02f9e1bf7b46"

# トークンキャッシュの名前。login.py で認証すると以降は対話なしで使える
TOKEN_CACHE_NAME = "foundry-eval-probe"


def build_credential(mode: str = "azure-cli"):
    """検証したい ID の資格情報を作る。

    azure-cli: DefaultAzureCredential（= az login の資格情報）を使う（既定）。
    device-code: Python から直接デバイスコード認証する。
        この環境の az は Windows 版で、WSL から呼ぶとテナント列挙の段階で
        接続リセットが頻発しログインを完了できないため、az に依存しない。
        一度 login.py で認証すればトークンがキャッシュされ、以降は非対話で動く。
    """
    if mode == "azure-cli":
        return DefaultAzureCredential()

    load_dotenv()
    return DeviceCodeCredential(
        tenant_id=os.environ.get("AZURE_TENANT_ID"),
        client_id=AZURE_CLI_CLIENT_ID,
        cache_persistence_options=TokenCachePersistenceOptions(name=TOKEN_CACHE_NAME),
    )


def build_client(auth: str = "azure-cli") -> AIProjectClient:
    """Entra ID 認証でプロジェクトに接続する。

    検証対象のアカウントは disableLocalAuth=true なので API キーは使えない。
    """
    return AIProjectClient(
        endpoint=load_project_endpoint(),
        credential=build_credential(auth),
    )


def describe_token(token: str) -> dict:
    """アクセストークンの claims を表示用に取り出す（検証はしない）。

    どの ID として認証されたかを確認するためだけに使う。
    """
    import base64

    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    claims = json.loads(base64.urlsafe_b64decode(payload))
    return {
        "upn": claims.get("upn") or claims.get("preferred_username"),
        "oid": claims.get("oid"),
        "tid": claims.get("tid"),
        "name": claims.get("name"),
    }


def read_jsonl(path: Path) -> list[dict]:
    records = []
    with path.open(encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as e:
                sys.exit(f"{path}:{lineno} がJSONとして読めません: {e}")
    if not records:
        sys.exit(f"{path} に有効な行がありません。")
    return records


def step(label: str):
    """API呼び出しを1つの「検証ステップ」として囲むコンテキストマネージャ。

    失敗時に HTTP ステータスとレスポンス本文をそのまま出す。
    Foundry は権限不足のとき本文に不足している action 名を含めてくるので、
    それが段階表に記録すべき情報になる。
    """
    return _Step(label)


class _Step:
    def __init__(self, label: str) -> None:
        self.label = label

    def __enter__(self):
        print(f"[実行] {self.label}")
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc is None:
            print(f"[成功] {self.label}")
            return False

        print(f"\n[失敗] {self.label}", file=sys.stderr)
        print(f"  例外: {type(exc).__name__}", file=sys.stderr)

        status = getattr(exc, "status_code", None)
        if status is not None:
            print(f"  HTTPステータス: {status}", file=sys.stderr)

        body = _extract_body(exc)
        if body:
            print("  レスポンス本文:", file=sys.stderr)
            for line in body.splitlines():
                print(f"    {line}", file=sys.stderr)

        if status in (401, 403):
            print(
                "\n  → 権限不足の可能性があります。上の本文に出ている action 名を\n"
                "     iam/IAM要件仕様.md の段階表「実測結果」列に記録してください。",
                file=sys.stderr,
            )
        return False


def _extract_body(exc: BaseException) -> str:
    """azure-core / openai いずれの例外からも本文を取り出す。"""
    for attr in ("message", "body", "response"):
        value = getattr(exc, attr, None)
        if value is None:
            continue
        if attr == "response":
            try:
                return json.dumps(value.json(), ensure_ascii=False, indent=2)
            except Exception:
                text = getattr(value, "text", None)
                if callable(text):
                    try:
                        return text()
                    except Exception:
                        continue
                continue
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, indent=2)
        return str(value)
    return str(exc)
