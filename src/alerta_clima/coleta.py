import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

import httpx

from alerta_clima.fontes import ItemInmet, parse_defesacivil, parse_inmet_detalhe, parse_inmet_rss
from alerta_clima.geo import Area
from alerta_clima.modelo import Alerta
from alerta_clima.store import Store
from alerta_clima.vigencia import vigentes

URL_DEFESACIVIL = "https://idapfile.mdr.gov.br/idap/api/rss/cap"
URL_INMET = "https://apiprevmet3.inmet.gov.br/avisos/rss"
USER_AGENT = "alerta-clima/1.0"
FONTES = ("defesacivil", "inmet")
BRT = ZoneInfo("America/Sao_Paulo")
DETALHES_EM_PARALELO = 5

log = logging.getLogger("alerta_clima.coleta")


class Fetcher(Protocol):
    async def get(self, url: str) -> bytes: ...


class HttpxFetcher:
    def __init__(self, timeout: float):
        self._cliente = httpx.AsyncClient(timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True)

    async def get(self, url: str) -> bytes:
        r = await self._cliente.get(url)
        r.raise_for_status()
        return r.content

    async def fechar(self) -> None:
        await self._cliente.aclose()


def _erro(e: Exception) -> str:
    return f"{type(e).__name__}: {e}"


class Coletor:
    def __init__(self, store: Store, fetcher: Fetcher, ttl: int, agora: Callable[[], datetime] = lambda: datetime.now(BRT)):
        self._store = store
        self._fetcher = fetcher
        self._ttl = timedelta(seconds=ttl)
        self._agora = agora
        self._lock = asyncio.Lock()
        self._tarefa: asyncio.Task | None = None
        self._indice: dict[str, list[tuple[Alerta, Area]]] = {f: [] for f in FONTES}

    @property
    def atualizando(self) -> bool:
        return self._lock.locked()

    async def atualizar(self) -> None:
        if self._lock.locked():
            async with self._lock:  # espera a atualização em andamento
                return
        async with self._lock:
            await asyncio.gather(self._atualizar_defesacivil(), self._atualizar_inmet())
            await asyncio.to_thread(self.carregar_indice)

    async def _atualizar_defesacivil(self) -> None:
        quando = self._agora()
        try:
            xml = await self._fetcher.get(URL_DEFESACIVIL)
            alertas = await asyncio.to_thread(parse_defesacivil, xml)
            await asyncio.to_thread(self._store.gravar_fonte, "defesacivil", {a.identifier: a for a in alertas}, None, quando)
        except Exception as e:
            log.warning("falha ao atualizar defesacivil: %s", _erro(e))
            await asyncio.to_thread(self._store.registrar_falha, "defesacivil", quando, _erro(e))

    async def _atualizar_inmet(self) -> None:
        quando = self._agora()
        try:
            itens = parse_inmet_rss(await self._fetcher.get(URL_INMET))
            gravado = await asyncio.to_thread(self._store.rss_gravado, "inmet")
            anteriores = await asyncio.to_thread(self._store.alertas_por_chave, "inmet", [i.numero for i in itens])
            alertas: dict[str, Alerta | None] = {}
            rss: dict[str, tuple[datetime, datetime]] = {}
            limite = asyncio.Semaphore(DETALHES_EM_PARALELO)

            async def processar(item: ItemInmet) -> None:
                n, g = item.numero, gravado.get(item.numero)
                if g and g[2] and (g[0], g[1]) == (item.inicio, item.fim):
                    alertas[n], rss[n] = anteriores[n], (g[0], g[1])
                    return
                try:
                    async with limite:
                        detalhe = await self._fetcher.get(item.link)
                    alerta = parse_inmet_detalhe(detalhe, item.link)
                    if alerta is None:  # aviso de teste/exercício: não grava
                        return
                    alertas[n], rss[n] = alerta, (item.inicio, item.fim)
                except Exception as e:
                    log.warning("falha no detalhe INMET %s: %s", n, _erro(e))
                    if n in anteriores:  # mantém a versão anterior; Início/Fim antigos forçam nova tentativa
                        alertas[n], rss[n] = anteriores[n], (g[0], g[1])
                    else:
                        alertas[n], rss[n] = None, (item.inicio, item.fim)

            await asyncio.gather(*(processar(i) for i in itens))
            sem_detalhe = sum(a is None for a in alertas.values())
            await asyncio.to_thread(self._store.gravar_fonte, "inmet", alertas, rss, quando, sem_detalhe)
        except Exception as e:
            log.warning("falha ao atualizar inmet: %s", _erro(e))
            await asyncio.to_thread(self._store.registrar_falha, "inmet", quando, _erro(e))

    def carregar_indice(self) -> None:
        agora = self._agora()
        indice = {}
        for fonte in FONTES:
            presentes, referenciados = self._store.alertas(fonte)
            indice[fonte] = [(a, Area.de(a.poligonos)) for a in vigentes(presentes, referenciados, agora)]
        self._indice = indice

    def disparar_se_vencido(self) -> None:
        if self.atualizando or (self._tarefa is not None and not self._tarefa.done()):
            return
        st, agora = self._store.status(), self._agora()
        tentativas = [st.get(f, {}).get("ultima_tentativa") for f in FONTES]
        if any(t is None or agora - t > self._ttl for t in tentativas):
            self._tarefa = asyncio.create_task(self.atualizar())

    async def garantir_dados(self) -> bool:
        if not self._tem_dados():
            await self.atualizar()
        return self._tem_dados()

    def _tem_dados(self) -> bool:
        st = self._store.status()
        return any(st.get(f, {}).get("ultimo_sucesso") for f in FONTES)

    def consultar(self, lat: float, lon: float, raio_km: float) -> list[Alerta]:
        casados = [a for itens in self._indice.values() for a, area in itens if area.casa(lat, lon, raio_km)]
        return vigentes(casados, set(), self._agora())

    def vigentes_por_fonte(self) -> dict[str, int]:
        agora = self._agora()
        return {f: sum(a.fim > agora for a, _ in itens) for f, itens in self._indice.items()}

    def status(self) -> dict[str, dict]:
        return self._store.status()
