from datetime import datetime

from alerta_clima.texto import texto_curto
from helpers import AGORA, BRT, mk


def test_defesacivil_ate_hoje():
    a = mk()
    assert texto_curto(a, AGORA) == "Defesa Civil: alerta de vendaval, severidade alta, até hoje às 18h."


def test_inmet_futuro():
    a = mk(
        fonte="inmet",
        evento="Tempestade",
        severidade="Moderate",
        inicio=datetime(2026, 12, 30, 0, 0, tzinfo=BRT),
        fim=datetime(2026, 12, 30, 23, 59, tzinfo=BRT),
    )
    assert texto_curto(a, AGORA) == "INMET: aviso de tempestade, perigo potencial, de quarta às 0h até quarta às 23h59."


def test_amanha():
    a = mk(fim=datetime(2026, 12, 27, 8, 0, tzinfo=BRT))
    assert "até amanhã às 8h" in texto_curto(a, AGORA)


def test_fuso_convertido():
    # fim em UTC deve ser falado em horário de Brasília
    from datetime import timezone

    a = mk(fim=datetime(2026, 12, 26, 21, 0, tzinfo=timezone.utc))
    assert "até hoje às 18h" in texto_curto(a, AGORA)
