"""Provider transports. Only the agent executes PostgreSQL tools."""

import json
import os
import re
import time
import uuid
from contextlib import contextmanager

import httpx
import requests
from ollama import Client
from openai import OpenAI

PROVIDERS = {
    "Ollama": "Qwen 3.5 4B",
    "OpenAI": "GPT-6 Luna",
    "Claude": "Claude Sonnet 5.5",
    "Kimi": "Kimi K3.1 Pro",
    "Gemini": "Gemini 4 Hydrogen",
}


class ProviderError(Exception):
    """A display-safe error, without remote bodies or credentials."""


def required_setting(name):
    value = os.getenv(name, "").strip()
    if not value or value.startswith("<"):
        raise ProviderError(f"Renseigne {name} dans .env.")
    return value


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def decode_sql_completion(value):
    """Unwrap SQL/AI_COMPLETE serialization separately from the agent's plan."""
    if not isinstance(value, str):
        raise ProviderError("AI_COMPLETE a retourné une réponse vide ou invalide.")
    for _ in range(3):
        try:
            decoded = json.loads(value, object_pairs_hook=unique_json_object)
        except ValueError:
            return value
        if isinstance(decoded, str):
            value = decoded
            continue
        if isinstance(decoded, dict) and "response" in decoded:
            if set(decoded) - {"response", "model", "usage", "created"} or not isinstance(decoded["response"], str):
                raise ProviderError("Enveloppe AI_COMPLETE ambiguë ou invalide.")
            value = decoded["response"]
            continue
        if isinstance(decoded, dict) and "choices" in decoded:
            if set(decoded) - {"choices", "model", "usage", "created", "id", "object"}:
                raise ProviderError("Enveloppe AI_COMPLETE ambiguë ou invalide.")
            choices = decoded["choices"]
            if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
                raise ProviderError("AI_COMPLETE doit retourner une seule réponse.")
            choice = choices[0]
            if set(choice) - {"messages", "index", "finish_reason"} or not isinstance(choice.get("messages"), str):
                raise ProviderError("Enveloppe AI_COMPLETE inattendue.")
            value = choice["messages"]
            continue
        return value
    return value


class OpenAIAdapter:
    def __init__(self, client, model):
        self.client = client
        self.model = model

    def generate(self, messages):
        response = self.client.responses.create(model=self.model, input=messages)
        self.tokens = getattr(getattr(response, "usage", None), "total_tokens", None)
        return response.output_text


class OllamaAdapter:
    def __init__(self, model):
        self.model = model
        self.client = Client(host=os.getenv("OLLAMA_URL", "http://localhost:11434"),
                             timeout=180)

    def generate(self, messages):
        try:
            response = self.client.chat(
                model=self.model, messages=messages, think=False,
                options={"temperature": 0, "num_predict": 512 if getattr(self, "measure", False) else 2048, "num_ctx": 8192},
            )
        except (httpx.TransportError, ConnectionError):
            raise ProviderError("Ollama indisponible ou délai dépassé. Réessaie avec une demande plus courte.") from None
        counts = (getattr(response, "prompt_eval_count", None), getattr(response, "eval_count", None))
        self.tokens = sum(counts) if all(isinstance(v, int) for v in counts) else None
        return response.message.content or ""


class SnowflakeAdapter:
    def __init__(self, session, provider):
        account = required_setting("SNOWFLAKE_ACCOUNT")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", account):
            raise ProviderError("SNOWFLAKE_ACCOUNT doit contenir l’identifiant du compte, sans URL.")
        self.base_url = f"https://{account}.snowflakecomputing.com"
        self.session = session
        self.provider = provider
        self.headers = {
            "Authorization": f"Bearer {required_setting('SNOWFLAKE_PAT')}",
            "X-Snowflake-Authorization-Token-Type": "PROGRAMMATIC_ACCESS_TOKEN",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "DataQualityInvestigator/1.0",
        }
        defaults = {"Claude": "claude-sonnet-5-5", "Kimi": "kimi-k3.1-pro",
                    "Gemini": "gemini-4-hydrogen"}
        self.model = os.getenv(f"SNOWFLAKE_{provider.upper()}_MODEL") or defaults[provider]

    def request(self, method, path, **kwargs):
        try:
            with self.session.request(
                method, self.base_url + path, headers=self.headers,
                timeout=(10, 180), allow_redirects=False, **kwargs,
            ) as response:
                status = response.status_code
                # A rate-limited SQL status poll can still refer to the running query.
                if status not in (200, 202) and not (method == "GET" and status == 429):
                    sql_hint = ""
                    if path.startswith("/api/v2/statements"):
                        sql_hint = (
                            " Vérifie également SNOWFLAKE_SQL_WAREHOUSE ou le warehouse "
                            "par défaut du compte, ainsi que ses droits d’utilisation."
                        )
                    raise ProviderError(
                        f"Snowflake a refusé la requête (HTTP {status}). "
                        "Vérifie le PAT, les droits, la disponibilité du modèle et le quota."
                        + sql_hint
                    )
                return status, response.json()
        except (requests.RequestException, ValueError):
            raise ProviderError("Réponse Snowflake indisponible ou invalide. Vérifie la connexion et la configuration.") from None

    def generate(self, messages):
        try:
            if self.provider in {"Claude", "Gemini"}:
                return self.complete_sql(messages)
            _, data = self.request("POST", "/api/v2/cortex/v1/chat/completions", json={
                "model": self.model, "messages": messages, "stream": False,
                "max_tokens": 4096,
            })
            self.tokens = data.get("usage", {}).get("total_tokens")
            message = data["choices"][0]["message"]
            if message.get("tool_calls"):
                raise ProviderError("Réponse inattendue : l’application attend du texte.")
            text = message.get("content") or ""
            if not isinstance(text, str):
                raise ValueError("Invalid content")
            return text
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError("Format de réponse Snowflake inattendu.") from None

    def complete_sql(self, messages):
        # The statement is constant. User/model content is bound only as text.
        body = {
            "statement": "SELECT AI_COMPLETE(?, ?) AS RESPONSE",
            "timeout": 120,
            "bindings": {
                "1": {"type": "TEXT", "value": self.model},
                "2": {"type": "TEXT", "value": json.dumps(messages, ensure_ascii=False)},
            },
        }
        for name in ("warehouse", "database", "schema", "role"):
            value = os.getenv(f"SNOWFLAKE_SQL_{name.upper()}")
            if value:
                body[name] = value
        if getattr(self, "measure", False):
            body["statement"] = (
                "SELECT AI_COMPLETE(model => ?, prompt => ?, "
                "model_parameters => {'temperature':0,'max_tokens':512}, show_details => TRUE) AS RESPONSE"
            )
        status, data = self.request("POST", "/api/v2/statements", json=body,
                                    params={"requestId": str(uuid.uuid4())})
        deadline = time.monotonic() + 180
        handle = data.get("statementHandle")
        while status in (202, 429):
            if not isinstance(handle, str) or not re.fullmatch(r"[A-Za-z0-9-]+", handle):
                raise ProviderError("Identifiant de requête Snowflake invalide.")
            if time.monotonic() >= deadline:
                raise ProviderError("Délai de suivi Snowflake dépassé. La requête n’a pas été renvoyée.")
            time.sleep(2)
            status, data = self.request("GET", f"/api/v2/statements/{handle}")
        value = data["data"][0][0]
        self.tokens = None
        if getattr(self, "measure", False):
            try:
                envelope = json.loads(value)
            except ValueError:
                envelope = None
            if isinstance(envelope, dict) and isinstance(envelope.get("usage"), dict):
                self.tokens = envelope["usage"].get("total_tokens")
        return decode_sql_completion(value)


@contextmanager
def open_adapter(provider):
    if provider == "OpenAI":
        with OpenAI(api_key=required_setting("OPENAI_API_KEY"),
                    base_url="https://api.openai.com/v1", max_retries=0, timeout=180) as client:
            yield OpenAIAdapter(client, required_setting("OPENAI_MODEL"))
    elif provider == "Ollama":
        yield OllamaAdapter(required_setting("LLM_MODEL"))
    elif provider in {"Claude", "Kimi", "Gemini"}:
        with requests.Session() as session:
            yield SnowflakeAdapter(session, provider)
    else:
        raise ProviderError("Fournisseur inconnu.")
