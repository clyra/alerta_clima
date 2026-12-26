import csv
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path

CSV = Path(__file__).parent / "data" / "municipios.csv"
UFS = {
    11: "RO", 12: "AC", 13: "AM", 14: "RR", 15: "PA", 16: "AP", 17: "TO",
    21: "MA", 22: "PI", 23: "CE", 24: "RN", 25: "PB", 26: "PE", 27: "AL", 28: "SE", 29: "BA",
    31: "MG", 32: "ES", 33: "RJ", 35: "SP",
    41: "PR", 42: "SC", 43: "RS",
    50: "MS", 51: "MT", 52: "GO", 53: "DF",
}


@dataclass(frozen=True)
class Municipio:
    ibge: int
    nome: str
    uf: str
    lat: float
    lon: float


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


@cache
def _todos() -> list[tuple[str, Municipio]]:
    with CSV.open(encoding="utf-8") as f:
        return [
            (
                _normalizar(l["nome"]),
                Municipio(int(l["codigo_ibge"]), l["nome"], UFS[int(l["codigo_uf"])], float(l["latitude"]), float(l["longitude"])),
            )
            for l in csv.DictReader(f)
        ]


def buscar(nome: str, uf: str | None = None) -> list[Municipio]:
    alvo, uf = _normalizar(nome), uf.strip().upper() if uf else None
    return [m for n, m in _todos() if n == alvo and (uf is None or m.uf == uf)]
