from alerta_clima.fontes import parse_defesacivil
from alerta_clima.geo import Area

Q = [(-50, -25), (-49, -25), (-49, -24), (-50, -24), (-50, -25)]
Q2 = [(x + 5, y) for x, y in Q]


def test_dentro():
    assert Area.de([Q]).casa(-24.5, -49.5)


def test_fora_sem_raio():
    assert not Area.de([Q]).casa(-24.5, -48.9)


def test_fora_dentro_do_raio():
    # 0,1° de longitude a 24,5°S ≈ 10,13 km da borda
    area = Area.de([Q])
    assert area.casa(-24.5, -48.9, raio_km=11)
    assert not area.casa(-24.5, -48.9, raio_km=9)


def test_multipoligono():
    assert Area.de([Q, Q2]).casa(-24.5, -44.5)


def test_ponto_real_rs(fixture_bytes):
    rs = next(a for a in parse_defesacivil(fixture_bytes("defesacivil.xml")) if a.identifier == "205888/2026")
    area = Area.de(rs.poligonos)
    assert area.casa(-29.8, -55.5)  # lat, lon dentro do polígono (oeste do RS)
    assert not area.casa(-30.0, -40.0)  # oceano
    assert not area.casa(-55.5, -29.8)  # lat/lon trocados não casa
