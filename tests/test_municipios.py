from alerta_clima.municipios import Municipio, buscar


def test_curitiba():
    r = buscar("Curitiba", "PR")
    assert len(r) == 1
    m = r[0]
    assert isinstance(m, Municipio)
    assert (m.ibge, m.nome, m.uf) == (4106902, "Curitiba", "PR")
    assert round(m.lat, 2) == -25.42 and round(m.lon, 2) == -49.26


def test_busca_normalizada():
    assert buscar(" SÃO  paulo ", "sp")[0].ibge == 3550308
    assert buscar("sao paulo", "SP")[0].ibge == 3550308


def test_homonimos():
    r = buscar("Bom Jesus")
    assert len(r) == 5
    assert len({m.uf for m in r}) == 5


def test_nada():
    assert buscar("Xyzzy") == []


def test_total():
    from alerta_clima.municipios import _todos

    assert len(_todos()) == 5571  # inclui Boa Esperança do Norte/MT (2025)
