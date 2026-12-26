# alerta_clima Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** API FastAPI que junta alertas da Defesa Civil e do INMET e responde se há alerta vigente para uma coordenada (com raio opcional), com busca de município por nome.

**Architecture:** Um processo. Parsers puros transformam XML em `Alerta`. Um `Store` grava em SQLite. Um `Coletor` atualiza as fontes com lock, disparado em segundo plano quando o cache venceu (stale-while-revalidate). Um índice em memória com geometrias shapely, reconstruído após cada atualização, atende as consultas.

**Tech Stack:** Python 3.12, uv, FastAPI, uvicorn, httpx, lxml, shapely 2, tzdata, pytest, pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-12-26-alerta-clima-design.md`

## Global Constraints

- URLs fixas: `https://idapfile.mdr.gov.br/idap/api/rss/cap` e `https://apiprevmet3.inmet.gov.br/avisos/rss`; detalhe INMET = `<link>` do item.
- Toda requisição às fontes envia `User-Agent: alerta-clima/1.0`.
- Env: `CACHE_TTL` padrão `900`, `DB_PATH` padrão `/data/alerta_clima.db`, `HTTP_TIMEOUT` padrão `60`, `API_TOKENS` opcional.
- Polígono CAP = `"lat,lon lat,lon ..."`; internamente shapely usa `(lon, lat)`.
- ID público: `"defesacivil:<identifier>"` / `"inmet:<identifier>"`.
- Horários exibidos em `America/Sao_Paulo`.
- Testes nunca acessam rede.

## Review Focus

1. **Ordem lat/lon trocada** — um ponto real dentro do RS precisa casar com o alerta do RS da fixture; um ponto no oceano não. (Task 3, `test_ponto_real_rs`)
2. **Fonte devolve 200 com HTML ou XML truncado** — tratar como falha daquela fonte e manter os dados anteriores. (Task 6, `test_feed_invalido_mantem_dados`)
3. **Datas do RSS do INMET sem fuso** (`2026-12-30 00:00:00.0`) — interpretar como horário de Brasília, não UTC. (Task 2, `test_rss_inicio_fim_brt`)
4. **Várias consultas simultâneas com cache vencido** — só uma atualização roda. (Task 6, `test_uma_atualizacao_por_vez`)
5. **Nome de município com espaços, acento ou caixa diferentes** (`" SÃO paulo "`) — casa com São Paulo/SP. (Task 5, `test_busca_normalizada`)

---

## File Structure

```
pyproject.toml
Dockerfile
docker-compose.yml
src/alerta_clima/
  config.py        Settings + load_settings(env)
  modelo.py        dataclass Alerta
  cap.py           parse de <alert> CAP 1.2 (comum às fontes)
  fontes.py        parse do Atom da Defesa Civil e do RSS/detalhe do INMET
  geo.py           matching ponto/raio × polígonos
  vigencia.py      filtro de vigência + ordenação
  texto.py         texto_curto
  municipios.py    busca no CSV
  data/municipios.csv, data/LICENSE-municipios
  store.py         SQLite
  coleta.py        Fetcher, Coletor (lock, TTL, índice)
  api.py           create_app
tests/
  fixtures/defesacivil.xml, inmet_rss.xml, inmet_56874.xml
  test_*.py (um por módulo)
```

---

### Task 1: Projeto, configuração e modelo

**Files:**
- Create: `pyproject.toml`, `src/alerta_clima/__init__.py`, `src/alerta_clima/config.py`, `src/alerta_clima/modelo.py`, `tests/test_config.py`, `.gitignore`

**Interfaces:**
- Produces:
  - `Settings(cache_ttl: int, db_path: str, http_timeout: float, api_tokens: dict[str, str] | None)` (frozen dataclass)
  - `load_settings(env: Mapping[str, str]) -> Settings` — `API_TOKENS` ausente ou vazio → `None`; JSON inválido, não-objeto, vazio `{}` ou com valores não-string → `ValueError`.
  - `Alerta` (dataclass): `fonte: str`, `identifier: str`, `msg_type: str`, `references: list[str]` (só os identifiers), `evento: str`, `severidade: str`, `urgencia: str`, `certeza: str`, `inicio: datetime | None`, `fim: datetime`, `emissor: str`, `titulo: str`, `descricao: str`, `instrucao: str`, `area: str`, `link: str`, `poligonos: list[list[tuple[float, float]]]` (lon, lat); property `id -> str` = `f"{fonte}:{identifier}"`.

- [ ] **Step 1:** `uv init --package --name alerta-clima`, ajustar para layout `src/`; `uv add fastapi uvicorn httpx lxml shapely tzdata`; `uv add --dev pytest pytest-asyncio`; `asyncio_mode = "auto"` em `[tool.pytest.ini_options]`. `.gitignore` com `.venv/`, `__pycache__/`, `*.db`.
- [ ] **Step 2: Testes falhando** em `tests/test_config.py`:

```python
def test_padroes():
    s = load_settings({})
    assert (s.cache_ttl, s.db_path, s.http_timeout, s.api_tokens) == (900, "/data/alerta_clima.db", 60, None)

def test_tokens():
    s = load_settings({"API_TOKENS": '{"homeassistant": "abc"}', "CACHE_TTL": "60"})
    assert s.api_tokens == {"homeassistant": "abc"} and s.cache_ttl == 60

def test_tokens_vazio_e_aberto():
    assert load_settings({"API_TOKENS": ""}).api_tokens is None

@pytest.mark.parametrize("v", ["{nao json", "[]", "{}", '{"a": 1}'])
def test_tokens_invalidos(v):
    with pytest.raises(ValueError):
        load_settings({"API_TOKENS": v})
```

- [ ] **Step 3:** `uv run pytest tests/test_config.py -v` → FAIL (import).
- [ ] **Step 4:** Implementar `config.py` e `modelo.py`.
- [ ] **Step 5:** `uv run pytest -v` → PASS.
- [ ] **Step 6:** Commit `feat: projeto, configuração e modelo`.

---

### Task 2: Parsers (CAP, Defesa Civil, INMET)

**Files:**
- Create: `src/alerta_clima/cap.py`, `src/alerta_clima/fontes.py`, `tests/fixtures/*.xml`, `tests/test_fontes.py`

**Interfaces:**
- Consumes: `Alerta`.
- Produces:
  - `parse_poligono(texto: str) -> list[tuple[float, float]]` — de `"lat,lon ..."` para `[(lon, lat), ...]`.
  - `parse_cap(alert: lxml.etree._Element, fonte: str, link: str) -> Alerta` — usa o primeiro `<info>`; `area` = `areaDesc` das `<area>` unidos por `"; "`; `poligonos` = todos os `<polygon>` de todas as `<area>`; `references` = segundo campo de cada trio `sender,identifier,sent`; `link` = `<web>` se houver, senão o argumento.
  - `parse_defesacivil(xml: bytes) -> list[Alerta]` — um por `<entry>`; ignora `<status>` ≠ `Actual`.
  - `ItemInmet(numero: str, link: str, inicio: datetime, fim: datetime)` (dataclass).
  - `parse_inmet_rss(xml: bytes) -> list[ItemInmet]` — `numero` = último segmento do `<link>`; `inicio`/`fim` das linhas "Início"/"Fim" da tabela HTML em `<description>`, interpretadas em `America/Sao_Paulo`.
  - `parse_inmet_detalhe(xml: bytes, link: str) -> Alerta`.
  - Todos levantam `ValueError` para XML inválido ou sem a estrutura esperada (raiz errada).

- [ ] **Step 1: Fixtures.** Baixar os feeds reais com UA (`curl -A alerta-clima/1.0`) e reduzir com um script descartável (fora do repositório): `defesacivil.xml` com 3 `<entry>`: uma com `areaDesc` `RIO GRANDE DO SUL/RS` (só polígono), uma com `<geocode>` IBGE, uma com mais de um `<polygon>`. Se possível, polígonos com menos de 2 mil pontos. `inmet_rss.xml` com 2 itens, incluindo o `56874`, e `inmet_56874.xml` com o detalhe dele. Anotar nos testes os valores reais (identifier, evento, fim) das entradas escolhidas.
- [ ] **Step 2: Testes falhando** em `tests/test_fontes.py`:
  - `test_parse_poligono`: `parse_poligono("-29.9,-57.3 -30.0,-57.4 -29.9,-57.3") == [(-57.3, -29.9), (-57.4, -30.0), (-57.3, -29.9)]`
  - `test_defesacivil_campos`: 3 alertas; o do RS tem `fonte == "defesacivil"`, `evento == "VENDAVAL"` (ou o da entrada escolhida), `fim` timezone-aware com offset `-03:00`, `len(poligonos) >= 1`.
  - `test_defesacivil_multipoligono`: a entrada escolhida tem `len(poligonos) > 1`.
  - `test_references`: um `<alert>` CAP mínimo em string, com `<msgType>Update</msgType><references>CENAD-SEDEC,1/2026,2026-12-26T05:00:00-03:00 CENAD-SEDEC,2/2026,2026-12-26T06:00:00-03:00</references>` → `references == ["1/2026", "2/2026"]`.
  - `test_rss_inicio_fim_brt`: item `56874` → `inicio == datetime(2026,12,30,0,0,tzinfo=ZoneInfo("America/Sao_Paulo"))`, `fim` = 23:59 do mesmo dia.
  - `test_inmet_detalhe`: `identifier == "urn:oid:2.49.0.0.76.0.2026.28998.1"`, `evento == "Tempestade"`, `severidade == "Moderate"`, `len(poligonos) >= 1`.
  - `test_xml_invalido`: `parse_defesacivil(b"<html>erro</html>")`, `parse_defesacivil(b"<feed")` e `parse_inmet_rss(b"<html/>")` levantam `ValueError`.
- [ ] **Step 3:** `uv run pytest tests/test_fontes.py -v` → FAIL.
- [ ] **Step 4:** Implementar com `lxml.etree` usando namespaces Atom (`http://www.w3.org/2005/Atom`) e CAP (`urn:oasis:names:tc:emergency:cap:1.2`). A tabela HTML do RSS sai de `<description>` com `lxml.html.fromstring`.
- [ ] **Step 5:** → PASS. Commit `feat: parsers das fontes`.

---

### Task 3: Matching geográfico

**Files:**
- Create: `src/alerta_clima/geo.py`, `tests/test_geo.py`

**Interfaces:**
- Produces:
  - `Area` — wrapper construído uma vez por alerta: `Area.de(poligonos: list[list[tuple[float,float]]]) -> Area`.
  - `Area.casa(lat: float, lon: float, raio_km: float = 0) -> bool`.

- [ ] **Step 1: Testes falhando** (quadrado `Q = [(-50,-25), (-49,-25), (-49,-24), (-50,-24), (-50,-25)]`, em lon/lat):
  - `test_dentro`: `Area.de([Q]).casa(-24.5, -49.5)` é `True`.
  - `test_fora_sem_raio`: `casa(-24.5, -48.9)` é `False`.
  - `test_fora_dentro_do_raio`: o ponto `(-24.5, -48.9)` está a ~10,1 km da borda; `casa(..., raio_km=11)` é `True` e `raio_km=9` é `False`.
  - `test_multipoligono`: `Area.de([Q, Q2])` com `Q2` deslocado 5° casa com um ponto dentro de `Q2`.
  - `test_ponto_real_rs`: com a entrada do RS da fixture (via `parse_defesacivil`), `(-30.0, -57.0)` ou um ponto conferido dentro do polígono casa, e `(-30.0, -40.0)` (oceano) não.
- [ ] **Step 2:** → FAIL.
- [ ] **Step 3:** Implementar com `shapely.MultiPolygon`/`unary_union` e `prepared`. Com raio 0: `covers(Point)`. Com raio: projeção equirretangular local centrada no ponto (`x = (lon-lon0)·cos(lat0)·111.32`, `y = (lat-lat0)·110.57`, em km), via `shapely.transform`, e depois `distance(Point(0,0)) <= raio_km`. Antes de projetar, descartar pela bounding box expandida pelo raio.
- [ ] **Step 4:** → PASS. Commit `feat: matching geográfico`.

---

### Task 4: Vigência, ordenação e texto falável

**Files:**
- Create: `src/alerta_clima/vigencia.py`, `src/alerta_clima/texto.py`, `tests/test_vigencia.py`, `tests/test_texto.py`

**Interfaces:**
- Consumes: `Alerta`.
- Produces:
  - `vigentes(presentes: list[Alerta], todos: list[Alerta], agora: datetime) -> list[Alerta]` — mantém de `presentes` os que têm `fim > agora`, `msg_type != "Cancel"` e cujo `identifier` não aparece em `references` de nenhum alerta de `todos` da mesma fonte. Ordena por severidade (`Extreme` > `Severe` > `Moderate` > `Minor` > `Unknown`/outros) e depois por `inicio` (sendo `None` o primeiro).
  - `texto_curto(a: Alerta, agora: datetime) -> str`.

- [ ] **Step 1: Testes falhando** de `vigentes`, com um helper `mk(**kw) -> Alerta`:
  - `test_expirado_sai`, `test_futuro_entra`, `test_cancel_sai`.
  - `test_update_substitui`: A (`identifier="1"`) e B (`Update`, `references=["1"]`) → só B.
  - `test_cancel_com_references_retira`: C (`Cancel`, `references=["1"]`) em `todos` → A sai e C também.
  - `test_referencia_de_outra_fonte_ignorada`.
  - `test_ordem`: `Moderate` em hoje e `Extreme` em amanhã → `Extreme` primeiro.
- [ ] **Step 2: Testes falhando** de `texto_curto`, com `agora = 2026-12-26 10:00 BRT`. Textos esperados:
  - Defesa Civil, `VENDAVAL`, `Severe`, `inicio` no passado, `fim` = 2026-12-26 18:00 → `"Defesa Civil: alerta de vendaval, severidade alta, até hoje às 18h."`
  - INMET, `Tempestade`, `Moderate`, `inicio` = 2026-12-30 00:00, `fim` = 2026-12-30 23:59 → `"INMET: aviso de tempestade, perigo potencial, de quarta às 0h até quarta às 23h59."`
  - Fim amanhã às 08:00 → contém `"até amanhã às 8h"`.
- [ ] **Step 3:** → FAIL.
- [ ] **Step 4:** Implementar.
  - **Severidade, Defesa Civil:** Extreme→"extrema", Severe→"alta", Moderate→"moderada", Minor→"baixa", outro→"desconhecida", sempre no formato "severidade X".
  - **Severidade, INMET:** Extreme→"grande perigo", Severe→"perigo", Moderate→"perigo potencial", outro→"severidade desconhecida".
  - **Dia:** "hoje" ou "amanhã", conforme `agora` em BRT; senão o nome do dia da semana.
  - **Hora:** "8h", ou "23h59" quando os minutos não são zero.
  - **Trecho "de ... até ...":** só quando `inicio > agora`.
  - **Evento:** em minúsculas.
- [ ] **Step 5:** → PASS. Commit `feat: vigência e texto falável`.

---

### Task 5: Municípios

**Files:**
- Create: `src/alerta_clima/municipios.py`, `src/alerta_clima/data/municipios.csv`, `src/alerta_clima/data/LICENSE-municipios`, `tests/test_municipios.py`

**Interfaces:**
- Produces:
  - `Municipio(ibge: int, nome: str, uf: str, lat: float, lon: float)`.
  - `buscar(nome: str, uf: str | None = None) -> list[Municipio]` — compara o nome normalizado (NFKD sem acentos, minúsculas, `strip`, espaços internos colapsados) com igualdade exata. A `uf` também é comparada sem diferenciar maiúsculas. O CSV é carregado uma vez (`functools.cache`).

- [ ] **Step 1:** Copiar `csv/municipios.csv` e `LICENSE` de `github.com/kelvins/municipios-brasileiros`. Conferir que a licença permite redistribuição. Se não permitir, **parar e avisar**. O mapa `codigo_uf → sigla` tem as 27 UFs do IBGE (11 RO … 53 DF).
- [ ] **Step 2: Testes falhando:**
  - `test_curitiba`: `buscar("Curitiba", "PR") == [Municipio(4106902, "Curitiba", "PR", ...)]`.
  - `test_busca_normalizada`: `buscar(" SÃO paulo ", "sp")[0].ibge == 3550308`.
  - `test_homonimos`: `len(buscar("Bom Jesus")) == 5`.
  - `test_nada`: `buscar("Xyzzy") == []`.
  - `test_total`: o CSV carrega 5570 municípios.
- [ ] **Step 3:** → FAIL. **Step 4:** Implementar. **Step 5:** → PASS. Commit `feat: busca de municípios`.

---

### Task 6: Store SQLite e Coletor

**Files:**
- Create: `src/alerta_clima/store.py`, `src/alerta_clima/coleta.py`, `tests/test_store.py`, `tests/test_coleta.py`

**Interfaces:**
- Consumes: parsers (Task 2), `Area` (Task 3), `vigentes` (Task 4).
- Produces:
  - **`Store(db_path: str)`:** cria as tabelas na inicialização.
    - `alertas(fonte TEXT, chave TEXT, dados TEXT /*JSON do Alerta*/, presente INTEGER, rss_inicio TEXT, rss_fim TEXT, PRIMARY KEY(fonte, chave))`.
    - `fontes(fonte TEXT PRIMARY KEY, ultima_tentativa TEXT, ultimo_sucesso TEXT, ok INTEGER, erro TEXT, sem_detalhe INTEGER)`.
    - Chave: Defesa Civil = `identifier`; INMET = `numero` do RSS.
  - `Store.gravar_fonte(fonte: str, alertas: dict[str, Alerta | None], rss: dict[str, tuple[datetime, datetime]] | None, quando: datetime, sem_detalhe: int = 0) -> None`.
    - Roda numa transação só.
    - Marca todos os alertas da fonte como `presente=0`.
    - Faz upsert dos recebidos com `presente=1`. Valor `None` significa "presente, mas sem detalhe e sem versão anterior". Essa linha fica sem `dados` e não entra no índice.
    - Atualiza `fontes` com sucesso.
  - `Store.registrar_falha(fonte: str, quando: datetime, erro: str) -> None` — mexe só em `fontes`.
  - `Store.alertas(fonte: str) -> tuple[list[Alerta], list[Alerta]]` — devolve `(presentes, todos)`.
  - `Store.rss_gravado(fonte: str) -> dict[str, tuple[datetime, datetime, bool]]` — por chave, devolve `(inicio, fim, tem_dados)`.
  - `Store.status() -> dict[str, dict]` — por fonte: `ultima_tentativa`, `ultimo_sucesso`, `ok`, `erro`, `sem_detalhe`.
  - `class Fetcher(Protocol): async def get(self, url: str) -> bytes` e `HttpxFetcher(timeout: float)`, que envia o UA e chama `raise_for_status`.
  - **`Coletor(store: Store, fetcher: Fetcher, ttl: int, agora: Callable[[], datetime])`:**
    - `async atualizar() -> None` — se já houver uma atualização rodando, espera por ela em vez de iniciar outra. Atualiza as duas fontes de forma independente. Parse e gravação rodam em `asyncio.to_thread`. No fim, reconstrói o índice.
    - `disparar_se_vencido() -> None` — se alguma fonte tiver `ultima_tentativa` ausente ou mais velha que `ttl` e nada estiver rodando, agenda `atualizar()` com `asyncio.create_task`, guardando a referência.
    - `async garantir_dados() -> bool` — se nenhuma fonte tiver `ultimo_sucesso`, espera `atualizar()`. Devolve se alguma fonte tem dados.
    - `consultar(lat: float, lon: float, raio_km: float) -> list[Alerta]` — lê o índice em memória. O índice guarda, por fonte, a lista de `(Alerta, Area)` vigentes, montada com `vigentes(...)` a partir do `Store`.
    - `carregar_indice() -> None` — chamado ao iniciar, para usar o que já está no banco.
    - `atualizando: bool`.
    - `vigentes_por_fonte() -> dict[str, int]`.
  - Fluxo do INMET:
    - Baixa o RSS. Se falhar → `registrar_falha`.
    - Para cada item cujo `numero` é novo, ou cujos `(inicio, fim)` diferem do gravado, ou que está sem dados, baixa o detalhe.
    - Se o detalhe falhar: usa a versão anterior, se existir; senão grava `None` e conta em `sem_detalhe`.

- [ ] **Step 1: Testes falhando de `Store`** (`tmp_path`):
  - `test_gravar_e_ler`.
  - `test_sumiu_do_feed_nao_presente_mas_em_todos`.
  - `test_falha_preserva_dados_e_marca_erro`.
- [ ] **Step 2: Testes falhando de `Coletor`.** Usam um `FakeFetcher(respostas: dict[str, bytes | Exception])` com as fixtures, um `asyncio.Event` para segurar respostas e um `agora` controlável.
  - `test_primeira_atualizacao_e_consulta`: após `atualizar()`, `consultar` num ponto do alerta do RS devolve esse alerta.
  - `test_feed_invalido_mantem_dados`: segunda rodada com `b"<html>"` na URL da Defesa Civil → o alerta continua em `consultar`; `status()["defesacivil"]["ok"]` é falso e o erro fica registrado.
  - `test_uma_atualizacao_por_vez`: com o fetcher bloqueado, `asyncio.gather` de 5 `atualizar()` → a URL da Defesa Civil é buscada 1 vez.
  - `test_inmet_detalhe_so_quando_muda`: segunda rodada com o mesmo RSS → o detalhe não é buscado de novo; com o RSS mudando o "Fim" do `56874` → é buscado.
  - `test_inmet_detalhe_falha_sem_anterior`: detalhe com `Exception` → `sem_detalhe == 1`, o INMET fica `ok`, e o aviso não aparece em `consultar`.
  - `test_disparar_se_vencido`: dentro do TTL não agenda; passados `ttl+1` segundos, agenda, e `atualizando` fica verdadeiro até o fetcher liberar.
  - `test_reinicio_carrega_indice`: um `Coletor` novo sobre o mesmo `db_path`, depois de `carregar_indice()`, consulta sem baixar nada.
- [ ] **Step 3:** → FAIL. **Step 4:** Implementar. **Step 5:** → PASS. Commit `feat: armazenamento e coleta`.

---

### Task 7: API, autenticação e Docker

**Files:**
- Create: `src/alerta_clima/api.py`, `tests/test_api.py`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`

**Interfaces:**
- Consumes: `Settings`, `load_settings`, `Coletor`, `Store`, `HttpxFetcher`, `buscar`, `texto_curto`.
- Produces:
  - `create_app(settings: Settings, fetcher: Fetcher | None = None, agora: Callable[[], datetime] | None = None) -> FastAPI`. O `lifespan` cria o `Store` e o `Coletor` e chama `carregar_indice()`. Sem `api_tokens`, registra `WARNING` "API sem autenticação".
  - `app` em nível de módulo para o uvicorn: `create_app(load_settings(os.environ))`. Se a config for inválida, o processo termina com o erro.
- Endpoints (contratos JSON exatamente como no spec, seção API):
  - `GET /alertas`: `lat: float = Query(ge=-90, le=90)`, `lon: float = Query(ge=-180, le=180)`, `raio_km: float = Query(0, ge=0)`. Fluxo:
    1. `garantir_dados()`; se não houver dados de nenhuma fonte → 503 `{"detail": "nenhuma fonte disponível"}`.
    2. `disparar_se_vencido()`.
    3. Monta `alertas`, `atualizado_em` (o menor `ultimo_sucesso` não nulo) e `fontes`. Datas em ISO 8601, BRT.
  - `GET /municipios?nome=&uf=`, `POST /atualizar` (espera e devolve o status), `GET /status`.
  - Autenticação: dependência global que lê `Authorization: Bearer`. Compara com `hmac.compare_digest` contra cada token. Sem token ou com token inválido → 401. No log, `INFO` com o nome do app. `/docs`, `/openapi.json` e `/redoc` ficam livres.

- [ ] **Step 1: Testes falhando** com `TestClient` e `FakeFetcher` das fixtures:
  - `test_alertas_ponto_rs`: 200, `alertas[0]["id"].startswith("defesacivil:")`, `texto_curto` não vazio, nenhuma chave `poligonos`.
  - `test_alertas_sem_alerta`: ponto no oceano → `alertas == []`.
  - `test_503_sem_fontes`: fetcher só com exceções → 503.
  - `test_validacao`: `lat=100` → 422; `raio_km=-1` → 422.
  - `test_fontes_null`: só o INMET falha → `fontes["inmet"] is None` e 200.
  - `test_municipios`: `/municipios?nome=curitiba&uf=pr` → `ibge` 4106902.
  - `test_status_e_atualizar`: `POST /atualizar` → o corpo tem `defesacivil.ok == True`, e `cache_ttl_segundos` é igual ao da `Settings`.
  - `test_auth`: com `api_tokens={"ha": "abc"}` → sem header 401; `Bearer x` 401; `Bearer abc` 200; `/docs` 200 sem token.
  - `test_sem_auth`: `api_tokens=None` → 200 sem header.
- [ ] **Step 2:** → FAIL. **Step 3:** Implementar `api.py`. **Step 4:** → PASS (`uv run pytest -v` completo).
- [ ] **Step 5: Docker.**
  - `Dockerfile`: `python:3.12-slim`, copia o `uv` de `ghcr.io/astral-sh/uv`, roda `uv sync --frozen --no-dev` e expõe 8000. O `CMD` é `uv run --no-dev uvicorn alerta_clima.api:app --host 0.0.0.0 --port 8000`.
  - `docker-compose.yml`: serviço `alerta-clima`, porta `8000:8000`, volume `./data:/data` e `API_TOKENS` vindo de `.env` (opcional).
- [ ] **Step 6: Verificação manual (rede real):**
  1. `DB_PATH=./dev.db uv run uvicorn alerta_clima.api:app`
  2. `curl 'localhost:8000/alertas?lat=-30.03&lon=-51.23&raio_km=20'` → 200 com JSON.
  3. `curl localhost:8000/status` → as duas fontes `ok`.
  - Se houver Docker disponível: `docker compose up --build` e repetir os curls. **Docker não está instalado nesta máquina**; registrar no relatório que a imagem não foi construída.
- [ ] **Step 7:** Commit `feat: API, autenticação e Docker`.
