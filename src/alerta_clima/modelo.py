from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Alerta:
    fonte: str
    identifier: str
    msg_type: str
    evento: str
    severidade: str
    urgencia: str
    certeza: str
    inicio: datetime | None
    fim: datetime
    emissor: str = ""
    titulo: str = ""
    descricao: str = ""
    instrucao: str = ""
    area: str = ""
    link: str = ""
    references: list[str] = field(default_factory=list)
    poligonos: list[list[tuple[float, float]]] = field(default_factory=list)

    @property
    def id(self) -> str:
        return f"{self.fonte}:{self.identifier}"
