from pathlib import Path

import pytest

from alerta_clima.coleta import URL_DEFESACIVIL, URL_INMET
from helpers import L73, L74

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixture_bytes():
    return lambda nome: (FIXTURES / nome).read_bytes()


@pytest.fixture
def respostas(fixture_bytes):
    return {
        URL_DEFESACIVIL: fixture_bytes("defesacivil.xml"),
        URL_INMET: fixture_bytes("inmet_rss.xml"),
        L74: fixture_bytes("inmet_56874.xml"),
        L73: fixture_bytes("inmet_56873.xml"),
    }
