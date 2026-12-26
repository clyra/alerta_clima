import logging
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import lxml.html

from alerta_clima.cap import NS, parse_cap, parse_xml
from alerta_clima.modelo import Alerta

ATOM = "{http://www.w3.org/2005/Atom}"
BRT = ZoneInfo("America/Sao_Paulo")
log = logging.getLogger("alerta_clima.fontes")


def parse_defesacivil(xml: bytes) -> list[Alerta]:
    raiz = parse_xml(xml)
    if raiz.tag != ATOM + "feed":
        raise ValueError(f"esperado feed Atom, veio {raiz.tag}")
    alertas = []
    for entry in raiz.iter(ATOM + "entry"):
        alert = entry.find(f"{ATOM}content/{NS}alert")
        if alert is None or alert.findtext(NS + "status") != "Actual":
            continue
        try:
            alertas.append(parse_cap(alert, "defesacivil", ""))
        except Exception as e:  # uma entrada ruim não derruba o feed
            log.warning("entrada da Defesa Civil ignorada (%s): %s: %s", alert.findtext(NS + "identifier"), type(e).__name__, e)
    return alertas


@dataclass
class ItemInmet:
    numero: str
    link: str
    inicio: datetime
    fim: datetime


def _data_rss(texto: str) -> datetime:
    # "2026-12-30 00:00:00.0", horário de Brasília
    return datetime.strptime(texto.strip().split(".")[0], "%Y-%m-%d %H:%M:%S").replace(tzinfo=BRT)


def parse_inmet_rss(xml: bytes) -> list[ItemInmet]:
    raiz = parse_xml(xml)
    canal = raiz.find("channel")
    if raiz.tag != "rss" or canal is None:
        raise ValueError(f"esperado RSS, veio {raiz.tag}")
    itens = []
    for item in canal.findall("item"):
        link = (item.findtext("link") or "").strip()
        try:
            tabela = lxml.html.fromstring(item.findtext("description") or "<table/>")
            linhas = {th.text_content().strip(): th.getnext().text_content() for th in tabela.iter("th") if th.getnext() is not None}
            itens.append(ItemInmet(link.rstrip("/").rsplit("/", 1)[-1], link, _data_rss(linhas["Início"]), _data_rss(linhas["Fim"])))
        except Exception as e:  # um item ruim não derruba o feed
            log.warning("item do RSS do INMET ignorado (%s): %s: %s", link, type(e).__name__, e)
    return itens


def parse_inmet_detalhe(xml: bytes, link: str) -> Alerta | None:
    """None para alertas que não são reais (status Test, Exercise etc.)."""
    raiz = parse_xml(xml)
    if raiz.tag != NS + "alert":
        raise ValueError(f"esperado <alert> CAP, veio {raiz.tag}")
    if raiz.findtext(NS + "status") != "Actual":
        return None
    return parse_cap(raiz, "inmet", link)
