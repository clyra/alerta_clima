import pytest

from alerta_clima.config import load_settings


def test_padroes():
    s = load_settings({})
    assert (s.cache_ttl, s.db_path, s.http_timeout, s.api_tokens) == (900, "/data/alerta_clima.db", 60, None)


def test_tokens():
    s = load_settings({"API_TOKENS": '{"homeassistant": "abc"}', "CACHE_TTL": "60"})
    assert s.api_tokens == {"homeassistant": "abc"}
    assert s.cache_ttl == 60


def test_tokens_vazio_e_aberto():
    assert load_settings({"API_TOKENS": ""}).api_tokens is None


@pytest.mark.parametrize("v", ["{nao json", "[]", "{}", '{"a": 1}'])
def test_tokens_invalidos(v):
    with pytest.raises(ValueError):
        load_settings({"API_TOKENS": v})
