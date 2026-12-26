import asyncio
from datetime import timedelta

import pytest

from alerta_clima.coleta import URL_DEFESACIVIL, URL_INMET, Coletor
from alerta_clima.store import Store
from helpers import BRT
from datetime import datetime

AGORA = datetime(2026, 12, 26, 7, 0, tzinfo=BRT)  # alerta 205888 (RS) vigente até 08:00
L74 = "https://apiprevmet3.inmet.gov.br/avisos/rss/56874"
L73 = "https://apiprevmet3.inmet.gov.br/avisos/rss/56873"
PONTO_RS = (-29.8, -55.5)


class FakeFetcher:
    def __init__(self, respostas):
        self.respostas = respostas
        self.chamadas = []
        self.liberar = None  # asyncio.Event opcional para segurar respostas

    async def get(self, url):
        self.chamadas.append(url)
        if self.liberar is not None:
            await self.liberar.wait()
        r = self.respostas[url]
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def respostas(fixture_bytes):
    return {
        URL_DEFESACIVIL: fixture_bytes("defesacivil.xml"),
        URL_INMET: fixture_bytes("inmet_rss.xml"),
        L74: fixture_bytes("inmet_56874.xml"),
        L73: fixture_bytes("inmet_56873.xml"),
    }


class Relogio:
    def __init__(self):
        self.t = AGORA

    def __call__(self):
        return self.t


@pytest.fixture
def relogio():
    return Relogio()


def novo(tmp_path, fetcher, relogio, ttl=900):
    return Coletor(Store(str(tmp_path / "a.db")), fetcher, ttl, relogio)


async def test_primeira_atualizacao_e_consulta(tmp_path, respostas, relogio):
    c = novo(tmp_path, FakeFetcher(respostas), relogio)
    await c.atualizar()
    ids = [a.id for a in c.consultar(*PONTO_RS, 0)]
    assert ids == ["defesacivil:205888/2026"]
    assert c.vigentes_por_fonte() == {"defesacivil": 3, "inmet": 2}


async def test_feed_invalido_mantem_dados(tmp_path, respostas, relogio):
    f = FakeFetcher(respostas)
    c = novo(tmp_path, f, relogio)
    await c.atualizar()
    respostas[URL_DEFESACIVIL] = b"<html>manutencao</html>"
    relogio.t += timedelta(minutes=20)
    await c.atualizar()
    assert [a.id for a in c.consultar(*PONTO_RS, 0)] == ["defesacivil:205888/2026"]
    st = c.status()["defesacivil"]
    assert not st["ok"] and st["erro"].startswith("ValueError")
    assert st["ultimo_sucesso"] == AGORA


async def test_uma_atualizacao_por_vez(tmp_path, respostas, relogio):
    f = FakeFetcher(respostas)
    f.liberar = asyncio.Event()
    c = novo(tmp_path, f, relogio)
    tarefas = [asyncio.create_task(c.atualizar()) for _ in range(5)]
    await asyncio.sleep(0.05)
    assert c.atualizando
    f.liberar.set()
    await asyncio.gather(*tarefas)
    assert f.chamadas.count(URL_DEFESACIVIL) == 1
    assert not c.atualizando


async def test_inmet_detalhe_so_quando_muda(tmp_path, respostas, relogio):
    f = FakeFetcher(respostas)
    c = novo(tmp_path, f, relogio)
    await c.atualizar()
    f.chamadas.clear()
    await c.atualizar()
    assert L74 not in f.chamadas and L73 not in f.chamadas
    respostas[URL_INMET] = respostas[URL_INMET].replace(b"2026-12-30 23:59:00.0", b"2026-12-31 23:59:00.0", 1)
    await c.atualizar()
    assert f.chamadas.count(L74) == 1 and L73 not in f.chamadas


async def test_inmet_detalhe_falha_sem_anterior(tmp_path, respostas, relogio):
    respostas[L74] = ConnectionResetError("reset")
    c = novo(tmp_path, FakeFetcher(respostas), relogio)
    await c.atualizar()
    st = c.status()["inmet"]
    assert st["ok"] and st["sem_detalhe"] == 1
    assert c.vigentes_por_fonte()["inmet"] == 1


async def test_inmet_detalhe_falha_com_anterior_mantem(tmp_path, respostas, relogio):
    f = FakeFetcher(respostas)
    c = novo(tmp_path, f, relogio)
    await c.atualizar()
    respostas[URL_INMET] = respostas[URL_INMET].replace(b"2026-12-30 23:59:00.0", b"2026-12-31 23:59:00.0", 1)
    respostas[L74] = ConnectionResetError("reset")
    await c.atualizar()
    assert c.vigentes_por_fonte()["inmet"] == 2
    assert c.status()["inmet"]["sem_detalhe"] == 0
    # a mudança continua pendente: próxima rodada tenta o detalhe de novo
    f.chamadas.clear()
    await c.atualizar()
    assert L74 in f.chamadas


async def test_disparar_se_vencido(tmp_path, respostas, relogio):
    f = FakeFetcher(respostas)
    c = novo(tmp_path, f, relogio, ttl=900)
    await c.atualizar()
    relogio.t += timedelta(seconds=900)
    c.disparar_se_vencido()
    assert not c.atualizando
    relogio.t += timedelta(seconds=1)
    f.liberar = asyncio.Event()
    c.disparar_se_vencido()
    await asyncio.sleep(0.01)
    assert c.atualizando
    f.liberar.set()
    await asyncio.sleep(0.05)
    assert not c.atualizando


async def test_garantir_dados(tmp_path, respostas, relogio):
    vazio = {url: OSError("off") for url in respostas}
    c = novo(tmp_path, FakeFetcher(vazio), relogio)
    assert await c.garantir_dados() is False
    c2 = novo(tmp_path, FakeFetcher(respostas), relogio)
    assert await c2.garantir_dados() is True


async def test_consulta_filtra_expirado_entre_atualizacoes(tmp_path, respostas, relogio):
    c = novo(tmp_path, FakeFetcher(respostas), relogio)
    await c.atualizar()
    relogio.t = datetime(2026, 12, 26, 8, 1, tzinfo=BRT)
    assert c.consultar(*PONTO_RS, 0) == []


async def test_reinicio_carrega_indice(tmp_path, respostas, relogio):
    await novo(tmp_path, FakeFetcher(respostas), relogio).atualizar()
    f = FakeFetcher({})
    c = novo(tmp_path, f, relogio)
    c.carregar_indice()
    assert [a.id for a in c.consultar(*PONTO_RS, 0)] == ["defesacivil:205888/2026"]
    assert f.chamadas == []
