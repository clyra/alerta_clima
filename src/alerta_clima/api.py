import hmac
import logging
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request

from alerta_clima.coleta import BRT, FONTES, Coletor, Fetcher, HttpxFetcher
from alerta_clima.config import Settings, load_settings
from alerta_clima.modelo import Alerta
from alerta_clima.municipios import buscar
from alerta_clima.store import Store
from alerta_clima.texto import texto_curto

log = logging.getLogger("alerta_clima.api")


def _iso(d: datetime | None) -> str | None:
    return d.astimezone(BRT).isoformat() if d else None


def _alerta(a: Alerta, agora: datetime) -> dict:
    return {
        "id": a.id,
        "fonte": a.fonte,
        "evento": a.evento,
        "severidade": a.severidade,
        "urgencia": a.urgencia,
        "certeza": a.certeza,
        "inicio": _iso(a.inicio),
        "fim": _iso(a.fim),
        "emissor": a.emissor,
        "titulo": a.titulo,
        "descricao": a.descricao,
        "instrucao": a.instrucao,
        "area": a.area,
        "link": a.link,
        "texto_curto": texto_curto(a, agora),
    }


def create_app(
    settings: Settings, fetcher: Fetcher | None = None, agora: Callable[[], datetime] | None = None
) -> FastAPI:
    agora = agora or (lambda: datetime.now(BRT))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.api_tokens is None:
            log.warning("API sem autenticação: API_TOKENS não definido")
        proprio = None if fetcher else HttpxFetcher(settings.http_timeout)
        app.state.coletor = Coletor(Store(settings.db_path), fetcher or proprio, settings.cache_ttl, agora)
        app.state.coletor.carregar_indice()
        yield
        if proprio:
            await proprio.fechar()

    def autenticar(request: Request) -> None:
        if settings.api_tokens is None:
            return
        esquema, _, token = request.headers.get("Authorization", "").partition(" ")
        if esquema.lower() == "bearer" and token:
            for nome, valido in settings.api_tokens.items():
                if hmac.compare_digest(token.encode(), valido.encode()):
                    log.info("%s %s por %s", request.method, request.url.path, nome)
                    return
        raise HTTPException(401, "token ausente ou inválido", headers={"WWW-Authenticate": "Bearer"})

    app = FastAPI(title="alerta_clima", lifespan=lifespan, dependencies=[Depends(autenticar)])

    def status(coletor: Coletor) -> dict:
        st, vig = coletor.status(), coletor.vigentes_por_fonte()
        corpo = {}
        for f in FONTES:
            s = st.get(f, {})
            corpo[f] = {
                "ultima_tentativa": _iso(s.get("ultima_tentativa")),
                "ultimo_sucesso": _iso(s.get("ultimo_sucesso")),
                "ok": s.get("ok", False),
                "erro": s.get("erro"),
                "alertas_vigentes": vig[f],
                "sem_detalhe": s.get("sem_detalhe", 0),
            }
        corpo["atualizando"] = coletor.atualizando
        corpo["cache_ttl_segundos"] = settings.cache_ttl
        return corpo

    @app.get("/alertas")
    async def alertas(
        request: Request,
        lat: float = Query(ge=-90, le=90),
        lon: float = Query(ge=-180, le=180),
        raio_km: float = Query(0, ge=0),
        fonte: Literal["defesacivil", "inmet"] | None = None,
    ):
        coletor: Coletor = request.app.state.coletor
        if not await coletor.garantir_dados():
            raise HTTPException(503, "nenhuma fonte disponível")
        coletor.disparar_se_vencido()
        st, momento = coletor.status(), agora()
        fontes = {f: st.get(f, {}).get("ultimo_sucesso") for f in FONTES if fonte in (None, f)}
        if not any(fontes.values()):
            raise HTTPException(503, f"fonte {fonte} indisponível")
        return {
            "atualizado_em": _iso(min(d for d in fontes.values() if d)),
            "fontes": {f: _iso(d) for f, d in fontes.items()},
            "alertas": [
                _alerta(a, momento) for a in coletor.consultar(lat, lon, raio_km) if fonte in (None, a.fonte)
            ],
        }

    @app.get("/municipios")
    async def municipios(nome: str, uf: str | None = None):
        return [m.__dict__ for m in buscar(nome, uf)]

    @app.post("/atualizar")
    async def atualizar(request: Request):
        await request.app.state.coletor.atualizar()
        return status(request.app.state.coletor)

    @app.get("/status")
    async def get_status(request: Request):
        return status(request.app.state.coletor)

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
app = create_app(load_settings(os.environ))
