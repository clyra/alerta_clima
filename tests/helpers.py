from datetime import datetime
from zoneinfo import ZoneInfo

from alerta_clima.modelo import Alerta

BRT = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 26, 10, 0, tzinfo=BRT)


def mk(**kw) -> Alerta:
    base = dict(
        fonte="defesacivil",
        identifier="1",
        msg_type="Alert",
        evento="VENDAVAL",
        severidade="Severe",
        urgencia="Expected",
        certeza="Observed",
        inicio=datetime(2026, 12, 26, 9, 0, tzinfo=BRT),
        fim=datetime(2026, 12, 26, 18, 0, tzinfo=BRT),
    )
    base.update(kw)
    return Alerta(**base)
