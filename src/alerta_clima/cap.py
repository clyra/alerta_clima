from datetime import datetime
from zoneinfo import ZoneInfo

from lxml import etree

from alerta_clima.modelo import Alerta

NS = "{urn:oasis:names:tc:emergency:cap:1.2}"
BRT = ZoneInfo("America/Sao_Paulo")


def parse_xml(xml: bytes) -> etree._Element:
    try:
        return etree.fromstring(xml)
    except etree.XMLSyntaxError as e:
        raise ValueError(f"XML inválido: {e}") from e


def parse_poligono(texto: str) -> list[tuple[float, float]]:
    pontos = []
    for par in texto.split():
        lat, lon = par.split(",")
        pontos.append((float(lon), float(lat)))
    return pontos


def _data(texto: str | None) -> datetime | None:
    if not texto:
        return None
    d = datetime.fromisoformat(texto)
    return d if d.tzinfo else d.replace(tzinfo=BRT)  # CAP exige fuso; sem ele, assume Brasília


def parse_cap(alert: etree._Element, fonte: str, link: str) -> Alerta:
    if alert.tag != NS + "alert":
        raise ValueError(f"esperado <alert> CAP, veio {alert.tag}")
    info = alert.find(NS + "info")
    if info is None:
        raise ValueError("alerta CAP sem <info>")

    def campo(el, nome):
        return (el.findtext(NS + nome) or "").strip()

    fim = _data(campo(info, "expires"))
    if fim is None:
        raise ValueError("alerta CAP sem <expires>")
    areas = info.findall(NS + "area")
    return Alerta(
        fonte=fonte,
        identifier=campo(alert, "identifier"),
        msg_type=campo(alert, "msgType"),
        references=[trio.split(",")[1] for trio in campo(alert, "references").split() if trio.count(",") >= 2],
        evento=campo(info, "event"),
        severidade=campo(info, "severity"),
        urgencia=campo(info, "urgency"),
        certeza=campo(info, "certainty"),
        inicio=_data(campo(info, "onset")),
        fim=fim,
        emissor=campo(info, "senderName"),
        titulo=campo(info, "headline"),
        descricao=campo(info, "description"),
        instrucao=campo(info, "instruction"),
        area="; ".join(campo(a, "areaDesc") for a in areas),
        link=campo(info, "web") or link,
        poligonos=[parse_poligono(p.text) for a in areas for p in a.findall(NS + "polygon") if p.text],
    )
