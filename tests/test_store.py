from datetime import timedelta

from alerta_clima.store import Store
from helpers import AGORA, mk


def test_gravar_e_ler(tmp_path):
    s = Store(str(tmp_path / "a.db"))
    a = mk(identifier="1", poligonos=[[(-50.0, -25.0), (-49.0, -25.0), (-49.0, -24.0), (-50.0, -25.0)]])
    s.gravar_fonte("defesacivil", {"1": a}, None, AGORA)
    presentes, todos = s.alertas("defesacivil")
    assert presentes == [a] and todos == [a]
    st = s.status()["defesacivil"]
    assert st["ok"] and st["ultimo_sucesso"] == AGORA and st["ultima_tentativa"] == AGORA and st["erro"] is None


def test_sumiu_do_feed_nao_presente_mas_em_todos(tmp_path):
    s = Store(str(tmp_path / "a.db"))
    a, b = mk(identifier="1"), mk(identifier="2")
    s.gravar_fonte("defesacivil", {"1": a, "2": b}, None, AGORA)
    s.gravar_fonte("defesacivil", {"2": b}, None, AGORA + timedelta(minutes=15))
    presentes, todos = s.alertas("defesacivil")
    assert presentes == [b]
    assert sorted(x.identifier for x in todos) == ["1", "2"]


def test_falha_preserva_dados_e_marca_erro(tmp_path):
    s = Store(str(tmp_path / "a.db"))
    a = mk(identifier="1")
    s.gravar_fonte("defesacivil", {"1": a}, None, AGORA)
    depois = AGORA + timedelta(minutes=15)
    s.registrar_falha("defesacivil", depois, "timeout")
    assert s.alertas("defesacivil")[0] == [a]
    st = s.status()["defesacivil"]
    assert not st["ok"] and st["erro"] == "timeout"
    assert st["ultima_tentativa"] == depois and st["ultimo_sucesso"] == AGORA


def test_sem_detalhe_e_rss(tmp_path):
    s = Store(str(tmp_path / "a.db"))
    fim = AGORA + timedelta(days=1)
    s.gravar_fonte("inmet", {"10": mk(fonte="inmet"), "11": None}, {"10": (AGORA, fim), "11": (AGORA, fim)}, AGORA, sem_detalhe=1)
    assert s.rss_gravado("inmet") == {"10": (AGORA, fim, True), "11": (AGORA, fim, False)}
    assert [a.fonte for a in s.alertas("inmet")[0]] == ["inmet"]
    assert set(s.alertas_por_chave("inmet")) == {"10"}
    assert s.status()["inmet"]["sem_detalhe"] == 1
