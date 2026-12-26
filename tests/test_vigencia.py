from datetime import datetime

from alerta_clima.vigencia import vigentes
from helpers import AGORA, BRT, mk


def ids(alertas):
    return [a.identifier for a in alertas]


def test_expirado_sai():
    a = mk(fim=datetime(2026, 12, 26, 9, 59, tzinfo=BRT))
    assert vigentes([a], [a], AGORA) == []


def test_futuro_entra():
    a = mk(inicio=datetime(2026, 12, 30, tzinfo=BRT), fim=datetime(2026, 12, 31, tzinfo=BRT))
    assert vigentes([a], [a], AGORA) == [a]


def test_cancel_sai():
    a = mk(msg_type="Cancel")
    assert vigentes([a], [a], AGORA) == []


def test_update_substitui():
    a = mk(identifier="1")
    b = mk(identifier="2", msg_type="Update", references=["1"])
    assert ids(vigentes([a, b], [a, b], AGORA)) == ["2"]


def test_cancel_com_references_retira():
    a = mk(identifier="1")
    c = mk(identifier="3", msg_type="Cancel", references=["1"])
    assert vigentes([a, c], [a, c], AGORA) == []


def test_referencia_em_historico_retira():
    a = mk(identifier="1")
    c = mk(identifier="3", msg_type="Cancel", references=["1"])
    assert vigentes([a], [a, c], AGORA) == []


def test_referencia_de_outra_fonte_ignorada():
    a = mk(identifier="1")
    b = mk(identifier="2", fonte="inmet", msg_type="Update", references=["1"])
    assert ids(vigentes([a], [a, b], AGORA)) == ["1"]


def test_ordem():
    moderado = mk(identifier="m", severidade="Moderate")
    extremo = mk(identifier="e", severidade="Extreme", inicio=datetime(2026, 12, 27, tzinfo=BRT), fim=datetime(2026, 12, 28, tzinfo=BRT))
    sem_inicio = mk(identifier="s", severidade="Extreme", inicio=None)
    assert ids(vigentes([moderado, extremo, sem_inicio], [], AGORA)) == ["s", "e", "m"]
