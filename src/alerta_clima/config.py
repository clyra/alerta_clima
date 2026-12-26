import json
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    cache_ttl: int
    db_path: str
    http_timeout: float
    api_tokens: dict[str, str] | None


def _tokens(raw: str) -> dict[str, str] | None:
    if not raw.strip():
        return None
    try:
        tokens = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"API_TOKENS não é JSON válido: {e}") from e
    if not isinstance(tokens, dict) or not tokens:
        raise ValueError('API_TOKENS deve ser um objeto JSON não vazio: {"app": "token"}')
    if not all(isinstance(k, str) and isinstance(v, str) and v for k, v in tokens.items()):
        raise ValueError("API_TOKENS: cada app deve ter um token string não vazio")
    return tokens


def load_settings(env: Mapping[str, str]) -> Settings:
    return Settings(
        cache_ttl=int(env.get("CACHE_TTL", "900")),
        db_path=env.get("DB_PATH", "/data/alerta_clima.db"),
        http_timeout=float(env.get("HTTP_TIMEOUT", "60")),
        api_tokens=_tokens(env.get("API_TOKENS", "")),
    )
