import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from alerta_clima.modelo import Alerta

_SCHEMA = """
CREATE TABLE IF NOT EXISTS alertas (
    fonte TEXT NOT NULL,
    chave TEXT NOT NULL,
    dados TEXT,
    presente INTEGER NOT NULL,
    rss_inicio TEXT,
    rss_fim TEXT,
    refs TEXT,
    PRIMARY KEY (fonte, chave)
);
CREATE TABLE IF NOT EXISTS fontes (
    fonte TEXT PRIMARY KEY,
    ultima_tentativa TEXT,
    ultimo_sucesso TEXT,
    ok INTEGER,
    erro TEXT,
    sem_detalhe INTEGER NOT NULL DEFAULT 0
);
"""


def _dt(texto: str | None) -> datetime | None:
    return datetime.fromisoformat(texto) if texto else None


def _para_json(a: Alerta) -> str:
    d = asdict(a)
    d["inicio"] = a.inicio.isoformat() if a.inicio else None
    d["fim"] = a.fim.isoformat()
    return json.dumps(d, ensure_ascii=False)


def _de_json(texto: str) -> Alerta:
    d = json.loads(texto)
    d["inicio"], d["fim"] = _dt(d["inicio"]), _dt(d["fim"])
    d["poligonos"] = [[tuple(p) for p in pol] for pol in d["poligonos"]]
    return Alerta(**d)


class Store:
    def __init__(self, db_path: str):
        self._path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as c:
            c.executescript(_SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path)

    def gravar_fonte(
        self,
        fonte: str,
        alertas: dict[str, Alerta | None],
        rss: dict[str, tuple[datetime, datetime]] | None,
        quando: datetime,
        sem_detalhe: int = 0,
    ) -> None:
        rss = rss or {}
        with closing(self._conn()) as c, c:
            c.execute("UPDATE alertas SET presente = 0 WHERE fonte = ?", (fonte,))
            for chave, alerta in alertas.items():
                ini, fim = rss.get(chave, (None, None))
                c.execute(
                    """INSERT INTO alertas (fonte, chave, dados, presente, rss_inicio, rss_fim, refs)
                       VALUES (?, ?, ?, 1, ?, ?, ?)
                       ON CONFLICT (fonte, chave) DO UPDATE SET
                         dados = COALESCE(excluded.dados, dados), presente = 1,
                         rss_inicio = excluded.rss_inicio, rss_fim = excluded.rss_fim,
                         refs = COALESCE(excluded.refs, refs)""",
                    (fonte, chave, _para_json(alerta) if alerta else None,
                     ini.isoformat() if ini else None, fim.isoformat() if fim else None,
                     json.dumps(alerta.references) if alerta and alerta.references else None),
                )
            q = quando.isoformat()
            c.execute(
                """INSERT INTO fontes (fonte, ultima_tentativa, ultimo_sucesso, ok, erro, sem_detalhe)
                   VALUES (?, ?, ?, 1, NULL, ?)
                   ON CONFLICT (fonte) DO UPDATE SET ultima_tentativa = excluded.ultima_tentativa,
                     ultimo_sucesso = excluded.ultimo_sucesso, ok = 1, erro = NULL, sem_detalhe = excluded.sem_detalhe""",
                (fonte, q, q, sem_detalhe),
            )

    def registrar_falha(self, fonte: str, quando: datetime, erro: str) -> None:
        with closing(self._conn()) as c, c:
            c.execute(
                """INSERT INTO fontes (fonte, ultima_tentativa, ok, erro) VALUES (?, ?, 0, ?)
                   ON CONFLICT (fonte) DO UPDATE SET ultima_tentativa = excluded.ultima_tentativa, ok = 0, erro = excluded.erro""",
                (fonte, quando.isoformat(), erro),
            )

    def alertas(self, fonte: str) -> tuple[list[Alerta], set[tuple[str, str]]]:
        """(alertas presentes no último download, (fonte, identifier) referenciados por qualquer alerta gravado).

        Só os presentes são carregados inteiros: o histórico cresce sem limite."""
        with closing(self._conn()) as c:
            presentes = c.execute(
                "SELECT dados FROM alertas WHERE fonte = ? AND presente = 1 AND dados IS NOT NULL ORDER BY chave", (fonte,)
            ).fetchall()
            refs = c.execute("SELECT refs FROM alertas WHERE fonte = ? AND refs IS NOT NULL", (fonte,)).fetchall()
        return [_de_json(d) for (d,) in presentes], {(fonte, r) for (j,) in refs for r in json.loads(j)}

    def alertas_por_chave(self, fonte: str, chaves: list[str]) -> dict[str, Alerta]:
        if not chaves:
            return {}
        with closing(self._conn()) as c:
            linhas = c.execute(
                f"SELECT chave, dados FROM alertas WHERE fonte = ? AND dados IS NOT NULL AND chave IN ({','.join('?' * len(chaves))})",
                (fonte, *chaves),
            ).fetchall()
        return {k: _de_json(d) for k, d in linhas}

    def rss_gravado(self, fonte: str) -> dict[str, tuple[datetime, datetime, bool]]:
        with closing(self._conn()) as c:
            linhas = c.execute(
                "SELECT chave, rss_inicio, rss_fim, dados IS NOT NULL FROM alertas WHERE fonte = ?", (fonte,)
            ).fetchall()
        return {k: (_dt(i), _dt(f), bool(t)) for k, i, f, t in linhas}

    def status(self) -> dict[str, dict]:
        with closing(self._conn()) as c:
            linhas = c.execute("SELECT fonte, ultima_tentativa, ultimo_sucesso, ok, erro, sem_detalhe FROM fontes").fetchall()
        return {
            f: {"ultima_tentativa": _dt(t), "ultimo_sucesso": _dt(s), "ok": bool(ok), "erro": e, "sem_detalhe": n}
            for f, t, s, ok, e, n in linhas
        }
