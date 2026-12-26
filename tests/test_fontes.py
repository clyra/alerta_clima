from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from lxml import etree

from alerta_clima.cap import parse_cap, parse_poligono
from alerta_clima.fontes import parse_defesacivil, parse_inmet_detalhe, parse_inmet_rss

BRT = ZoneInfo("America/Sao_Paulo")


def test_parse_poligono():
    assert parse_poligono("-29.9,-57.3 -30.0,-57.4 -29.9,-57.3") == [(-57.3, -29.9), (-57.4, -30.0), (-57.3, -29.9)]


def test_defesacivil_campos(fixture_bytes):
    alertas = parse_defesacivil(fixture_bytes("defesacivil.xml"))
    assert len(alertas) == 3
    rs = next(a for a in alertas if a.identifier == "205888/2026")
    assert rs.fonte == "defesacivil"
    assert rs.id == "defesacivil:205888/2026"
    assert rs.evento == "VENDAVAL"
    assert rs.severidade == "Severe"
    assert rs.msg_type == "Alert"
    assert rs.area == "RIO GRANDE DO SUL/RS"
    assert rs.fim == datetime(2026, 12, 26, 8, 0, tzinfo=BRT)
    assert rs.fim.utcoffset() == timedelta(hours=-3)
    assert len(rs.poligonos) == 1


def test_defesacivil_multipoligono(fixture_bytes):
    pr = next(a for a in parse_defesacivil(fixture_bytes("defesacivil.xml")) if a.identifier == "205952/2026")
    assert len(pr.poligonos) == 4


CAP_UPDATE = b"""<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
<identifier>3/2026</identifier><sender>CENAD-SEDEC</sender><sent>2026-12-26T07:00:00-03:00</sent>
<status>Actual</status><msgType>Update</msgType><scope>Public</scope>
<references>CENAD-SEDEC,1/2026,2026-12-26T05:00:00-03:00 CENAD-SEDEC,2/2026,2026-12-26T06:00:00-03:00</references>
<info><event>VENDAVAL</event><urgency>Expected</urgency><severity>Severe</severity><certainty>Observed</certainty>
<expires>2026-12-26T08:00:00-03:00</expires>
<area><areaDesc>X/RS</areaDesc><polygon>-29,-57 -30,-57 -30,-56 -29,-57</polygon></area></info></alert>"""


def test_references():
    a = parse_cap(etree.fromstring(CAP_UPDATE), "defesacivil", "")
    assert a.msg_type == "Update"
    assert a.references == ["1/2026", "2/2026"]
    assert a.inicio is None


def test_rss_inicio_fim_brt(fixture_bytes):
    itens = parse_inmet_rss(fixture_bytes("inmet_rss.xml"))
    assert [i.numero for i in itens] == ["56874", "56873"]
    i = itens[0]
    assert i.link == "https://apiprevmet3.inmet.gov.br/avisos/rss/56874"
    assert i.inicio == datetime(2026, 12, 30, 0, 0, tzinfo=BRT)
    assert i.fim == datetime(2026, 12, 30, 23, 59, tzinfo=BRT)


def test_inmet_detalhe(fixture_bytes):
    a = parse_inmet_detalhe(fixture_bytes("inmet_56874.xml"), "https://apiprevmet3.inmet.gov.br/avisos/rss/56874")
    assert a.fonte == "inmet"
    assert a.identifier == "urn:oid:2.49.0.0.76.0.2026.28998.1"
    assert a.evento == "Tempestade"
    assert a.severidade == "Moderate"
    assert a.link == "https://avisos.inmet.gov.br/56874"
    assert len(a.poligonos) >= 1


@pytest.mark.parametrize(
    "parser,xml",
    [
        (parse_defesacivil, b"<html>erro</html>"),
        (parse_defesacivil, b"<feed"),
        (parse_inmet_rss, b"<html/>"),
        (parse_inmet_detalhe, b"<html/>"),
    ],
)
def test_xml_invalido(parser, xml):
    with pytest.raises(ValueError):
        parser(xml) if parser is not parse_inmet_detalhe else parser(xml, "x")


def test_entrada_corrompida_nao_derruba_feed(fixture_bytes):
    xml = fixture_bytes("defesacivil.xml").replace(b"<polygon>-29.395,-56.774", b"<polygon>-29.0 -29.395,-56.774", 1)
    assert sorted(a.identifier for a in parse_defesacivil(xml)) == ["205911/2026", "205952/2026"]


def test_item_rss_corrompido_ignorado(fixture_bytes):
    xml = fixture_bytes("inmet_rss.xml").replace("Início".encode(), b"Comeco", 1)
    assert [i.numero for i in parse_inmet_rss(xml)] == ["56873"]


def test_data_sem_fuso_vira_brt():
    a = parse_cap(etree.fromstring(CAP_UPDATE.replace(b"2026-12-26T08:00:00-03:00", b"2026-12-26T08:00:00")), "defesacivil", "")
    assert a.fim == datetime(2026, 12, 26, 8, 0, tzinfo=BRT)


def test_inmet_detalhe_teste_ignorado(fixture_bytes):
    xml = fixture_bytes("inmet_56874.xml").replace(b"<status>Actual</status>", b"<status>Test</status>")
    assert parse_inmet_detalhe(xml, "x") is None
