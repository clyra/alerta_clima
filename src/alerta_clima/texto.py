from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from alerta_clima.modelo import Alerta

BRT = ZoneInfo("America/Sao_Paulo")
_DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
_SEV_DEFESACIVIL = {"Extreme": "extrema", "Severe": "alta", "Moderate": "moderada", "Minor": "baixa"}
_SEV_INMET = {"Extreme": "grande perigo", "Severe": "perigo", "Moderate": "perigo potencial"}


def _quando(d: datetime, agora: datetime) -> str:
    d, hoje = d.astimezone(BRT), agora.astimezone(BRT).date()
    if d.date() == hoje:
        dia = "hoje"
    elif d.date() == hoje + timedelta(days=1):
        dia = "amanhã"
    else:
        dia = _DIAS[d.weekday()]
    hora = f"{d.hour}h" if d.minute == 0 else f"{d.hour}h{d.minute:02d}"
    return f"{dia} às {hora}"


def texto_curto(a: Alerta, agora: datetime) -> str:
    if a.fonte == "inmet":
        fonte, tipo, sev = "INMET", "aviso", _SEV_INMET.get(a.severidade, "severidade desconhecida")
    else:
        fonte, tipo = "Defesa Civil", "alerta"
        sev = f"severidade {_SEV_DEFESACIVIL.get(a.severidade, 'desconhecida')}"
    periodo = f"até {_quando(a.fim, agora)}"
    if a.inicio and a.inicio > agora:
        periodo = f"de {_quando(a.inicio, agora)} {periodo}"
    return f"{fonte}: {tipo} de {a.evento.lower()}, {sev}, {periodo}."
