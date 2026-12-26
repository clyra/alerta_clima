from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from alerta_clima.api import create_app
from alerta_clima.config import Settings
from helpers import BRT, FakeFetcher

AGORA = datetime(2026, 12, 26, 7, 0, tzinfo=BRT)
RS = {"lat": -29.8, "lon": -55.5}


def cliente(tmp_path, respostas, tokens=None):
    s = Settings(cache_ttl=900, db_path=str(tmp_path / "a.db"), http_timeout=5, api_tokens=tokens)
    return TestClient(create_app(s, FakeFetcher(respostas), lambda: AGORA))


def test_alertas_ponto_rs(tmp_path, respostas):
    with cliente(tmp_path, respostas) as c:
        r = c.get("/alertas", params=RS)
    assert r.status_code == 200
    corpo = r.json()
    assert [a["id"] for a in corpo["alertas"]] == ["defesacivil:205888/2026"]
    a = corpo["alertas"][0]
    assert a["texto_curto"] == "Defesa Civil: alerta de vendaval, severidade alta, até hoje às 8h."
    assert a["fim"] == "2026-12-26T08:00:00-03:00"
    assert "poligonos" not in a and "references" not in a
    assert corpo["atualizado_em"] == "2026-12-26T07:00:00-03:00"
    assert corpo["fontes"] == {"defesacivil": "2026-12-26T07:00:00-03:00", "inmet": "2026-12-26T07:00:00-03:00"}


def test_alertas_sem_alerta(tmp_path, respostas):
    with cliente(tmp_path, respostas) as c:
        assert c.get("/alertas", params={"lat": -30.0, "lon": -40.0}).json()["alertas"] == []


def test_503_sem_fontes(tmp_path, respostas):
    with cliente(tmp_path, {u: OSError("off") for u in respostas}) as c:
        r = c.get("/alertas", params=RS)
    assert r.status_code == 503


@pytest.mark.parametrize("params", [{"lat": 100, "lon": 0}, {"lat": 0, "lon": 200}, {"lat": 0, "lon": 0, "raio_km": -1}, {"lat": 0}])
def test_validacao(tmp_path, respostas, params):
    with cliente(tmp_path, respostas) as c:
        assert c.get("/alertas", params=params).status_code == 422


def test_fontes_null(tmp_path, respostas):
    from alerta_clima.coleta import URL_INMET

    respostas[URL_INMET] = OSError("off")
    with cliente(tmp_path, respostas) as c:
        r = c.get("/alertas", params=RS)
    assert r.status_code == 200
    assert r.json()["fontes"]["inmet"] is None
    assert r.json()["atualizado_em"] == "2026-12-26T07:00:00-03:00"


def test_municipios(tmp_path, respostas):
    with cliente(tmp_path, respostas) as c:
        r = c.get("/municipios", params={"nome": "curitiba", "uf": "pr"})
    assert r.json() == [{"ibge": 4106902, "nome": "Curitiba", "uf": "PR", "lat": -25.4195, "lon": -49.2646}]


def test_status_e_atualizar(tmp_path, respostas):
    with cliente(tmp_path, respostas) as c:
        assert c.get("/status").json()["defesacivil"]["ultimo_sucesso"] is None
        r = c.post("/atualizar")
        st = c.get("/status").json()
    assert r.status_code == 200
    assert r.json() == st
    assert st["defesacivil"]["ok"] is True and st["defesacivil"]["alertas_vigentes"] == 3
    assert st["inmet"]["sem_detalhe"] == 0
    assert st["atualizando"] is False and st["cache_ttl_segundos"] == 900


def test_auth(tmp_path, respostas):
    with cliente(tmp_path, respostas, tokens={"ha": "abc"}) as c:
        assert c.get("/status").status_code == 401
        assert c.get("/status", headers={"Authorization": "Bearer x"}).status_code == 401
        assert c.get("/status", headers={"Authorization": "abc"}).status_code == 401
        assert c.get("/status", headers={"Authorization": "Bearer abc"}).status_code == 200
        assert c.get("/docs").status_code == 200
        assert c.get("/openapi.json").status_code == 200


def test_sem_auth(tmp_path, respostas):
    with cliente(tmp_path, respostas) as c:
        assert c.get("/status").status_code == 200


def test_filtro_fonte(tmp_path, respostas):
    with cliente(tmp_path, respostas) as c:
        dc = c.get("/alertas", params={**RS, "fonte": "defesacivil"}).json()
        inmet = c.get("/alertas", params={**RS, "fonte": "inmet"}).json()
        assert c.get("/alertas", params={**RS, "fonte": "x"}).status_code == 422
    assert [a["id"] for a in dc["alertas"]] == ["defesacivil:205888/2026"]
    assert dc["fontes"] == {"defesacivil": "2026-12-26T07:00:00-03:00"}
    assert inmet["alertas"] == []
    assert inmet["fontes"] == {"inmet": "2026-12-26T07:00:00-03:00"}


def test_filtro_fonte_indisponivel(tmp_path, respostas):
    from alerta_clima.coleta import URL_INMET

    respostas[URL_INMET] = OSError("off")
    with cliente(tmp_path, respostas) as c:
        assert c.get("/alertas", params={**RS, "fonte": "inmet"}).status_code == 503
        assert c.get("/alertas", params={**RS, "fonte": "defesacivil"}).status_code == 200
