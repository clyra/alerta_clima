from datetime import datetime

from alerta_clima.modelo import Alerta

_PESO = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}


def vigentes(presentes: list[Alerta], referenciados: set[tuple[str, str]], agora: datetime) -> list[Alerta]:
    """referenciados: (fonte, identifier) citados em `references` por alertas do histórico."""
    referenciados = referenciados | {(a.fonte, ref) for a in presentes for ref in a.references}
    ativos = [
        a
        for a in presentes
        if a.fim > agora and a.msg_type != "Cancel" and (a.fonte, a.identifier) not in referenciados
    ]
    return sorted(ativos, key=lambda a: (_PESO.get(a.severidade, 4), a.inicio.timestamp() if a.inicio else float("-inf")))
