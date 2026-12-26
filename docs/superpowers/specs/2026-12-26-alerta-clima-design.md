# alerta_clima — design

Data: 2026-12-26

## Intenção

API HTTP (FastAPI) que junta os alertas da **Defesa Civil** (IDAP) e do **INMET** e responde: *"há algum alerta vigente para este lugar?"*.

Quem consome: **Home Assistant** e **assistentes de voz/IA**. Dois usos:

1. **Avisar sozinho** — automação do HA consulta periodicamente e notifica quando surge um alerta novo.
2. **Responder quando perguntado** — ao pedir a previsão do tempo, o assistente consulta e diz se há alerta.

Por isso a API precisa: responder rápido (voz), ter ID estável por alerta (HA não avisar duas vezes) e trazer um texto curto falável.

## Objetivos

- Consultar alertas vigentes por **coordenada** (lat/lon) com **raio opcional** em km.
- Converter **nome de município (+UF)** em coordenada, num endpoint separado.
- Guardar alertas em **SQLite**, com cache de validade configurável.
- Endpoint para **forçar atualização** e outro para **ver quando foi a última**.
- **Autenticação por token**, com os tokens configurados em variável de ambiente.
- Rodar em **Docker**.

## Não-objetivos

- Histórico consultável pela API (os dados ficam gravados, mas nenhum endpoint expõe alertas vencidos).
- Deduplicar o mesmo evento entre Defesa Civil e INMET — os dois aparecem, cada um com sua fonte.
- Notificações/push: quem decide avisar é o HA.
- Geocodificar endereços; só nomes de município.

## Anti-objetivos (seria falha mesmo funcionando)

- Consulta que trava esperando download quando já há dados no banco.
- O mesmo alerta mudar de ID entre consultas (HA repetiria o aviso).
- Devolver erro ao cliente porque uma fonte caiu, quando há dados guardados.
- Avisar de alerta do outro lado do estado (filtrar só por UF).

## As fontes (verificado em 2026-12-26)

### Defesa Civil — `https://idapfile.mdr.gov.br/idap/api/rss/cap`

- Atom, ~23 MB, ~105 `<entry>`; cada uma contém um `<alert>` CAP 1.2 (`urn:oasis:names:tc:emergency:cap:1.2`) embutido em `<content>`.
- Brasil inteiro. Inclui alertas já expirados.
- Campos úteis: `identifier`, `sent`, `msgType`, `info/event`, `severity`, `urgency`, `certainty`, `onset`, `expires`, `senderName`, `headline`, `description`, `instruction`, `area/areaDesc`, `area/polygon`, às vezes `area/geocode` (IBGE).
- **Todo alerta tem polígono.** 792 polígonos em 105 alertas; 40 alertas têm mais de um polígono. Maior polígono: ~46 mil pontos.
- Textos com abreviações (`p/`, `c/`, `Val. ate`).

### INMET — `https://apiprevmet3.inmet.gov.br/avisos/rss`

- RSS 2.0, ~185 KB, ~105 `<item>`. Descrição em HTML; área só como nomes de mesorregião. **Sem polígono no RSS.**
- O detalhe de cada aviso (`<link>`, ex. `https://apiprevmet3.inmet.gov.br/avisos/rss/56874`) é um CAP 1.2 completo com `polygon` e parâmetro `Municipios` (nomes + IBGE). É dele que vêm os polígonos.
- **Reseta a conexão sem `User-Agent`.** Enviar um UA genérico (ex. `alerta-clima/1.0`).
- Publica avisos com dias de antecedência (`onset` futuro).

### Polígonos (CAP)

`"lat,lon lat,lon ..."`, WGS84 (GPS), fechado (último ponto = primeiro). Atenção: ordem **lat,lon** (o contrário de GeoJSON/shapely, que usam x=lon,y=lat).

### Municípios — `kelvins/municipios-brasileiros` (`csv/municipios.csv`)

5.570 linhas: `codigo_ibge,nome,latitude,longitude,capital,codigo_uf,...`. Coordenada é da sede. `codigo_uf` é numérico (precisa mapear para sigla). Embutir o CSV no repositório (verificar a licença ao copiar).

## Abordagens consideradas

| | Como | Prós | Contras |
|-|-|-|-|
| A | Um processo, tarefa periódica, dados só em memória | menor código, rápido | perde tudo ao reiniciar; sem histórico |
| B | Busca sob demanda, cliente espera | simples | consulta com cache vencido espera segundos — ruim para voz |
| C | Coletor separado + SQLite | persistência, histórico | dois processos para manter |
| **Escolhida** | **Um processo + SQLite + atualização sob demanda em segundo plano** (*stale-while-revalidate*) | persistência e histórico gravado; consulta nunca espera (exceto banco vazio); um container só | dado pode ter até `CACHE_TTL` + tempo de atualização de idade |

Escolha do usuário: SQLite (do C), atualização disparada por consulta quando o cache venceu, respondendo na hora com o que há no banco enquanto atualiza em segundo plano.

Matching por lugar: considerados (A) só código IBGE — perde alertas só com polígono; (B) IBGE ou centróide do município no polígono; (C) mesma UF — ruidoso. Evoluiu para **geometria pura**: coordenada + raio contra os polígonos do alerta, pois todo alerta das duas fontes tem polígono. Dispensa a tabela de municípios no matching.

## Comportamento

### Atualização

- Disparo: consulta a `/alertas` quando `agora - última tentativa > CACHE_TTL` em alguma fonte (tentativa, não sucesso: fonte fora do ar é tentada de novo a cada `CACHE_TTL`, não a cada consulta) → agenda atualização **em segundo plano** e responde já com o que está no banco.
- Banco vazio (nenhuma fonte jamais teve sucesso): a consulta **espera** a atualização. Se ela falhar para as duas fontes → **503** (nunca `200` com lista vazia: "sem alertas" quando não sabemos nada seria uma resposta enganosa). *(decisão de design)*
- Estado é **por fonte**. Se uma fonte nunca teve sucesso mas a outra sim, a consulta não espera: responde com o que há e indica a fonte ausente em `fontes` (ver resposta de `/alertas`). *(decisão de design)*
- `POST /atualizar`: força a atualização e **espera** terminar; devolve o mesmo conteúdo de `/status`.
- Só uma atualização por vez (lock). Pedidos de atualização durante uma em andamento não disparam outra; `POST /atualizar` aguarda a que está em andamento.
- Fontes independentes: falha de uma não impede a outra; o banco mantém os dados anteriores da fonte que falhou.
- INMET: a chave de cada aviso é o número do link do RSS (ex. `56874`), conhecido antes de baixar o detalhe. Baixar o detalhe quando o número é novo **ou** quando Início/Fim no RSS mudaram em relação ao gravado. *(decisão de design)*
- INMET: a atualização conta como **sucesso se o RSS foi baixado**. Detalhe que falhar: se já havia versão gravada, mantém a anterior; se não, o aviso fica sem polígono (não aparece em `/alertas`) e o detalhe é tentado de novo na próxima atualização. `/status` informa quantos estão `sem_detalhe`. *(decisão de design)*
- Download assíncrono; parse e cálculos geométricos fora do event loop (thread), para o servidor seguir atendendo.
- Gravação de cada fonte em uma única transação: leitores nunca veem estado parcial.

### Alerta vigente

Um alerta aparece em `/alertas` se:
- está presente no **último download bem-sucedido** da sua fonte (sumiu do feed = não vigente), **e**
- `expires` > agora (alertas com `onset` futuro entram), **e**
- `msgType` ≠ `Cancel`, **e**
- nenhum outro alerta gravado (`Update` ou `Cancel`) o referencia em `references`.

**Atualizações (decisão do usuário):** um `Update` substitui os alertas que cita em `references`; os antigos deixam de ser vigentes e o `Update` aparece com o **seu próprio ID** (o HA avisa uma vez de novo, com a informação nova). Um `Cancel` retira os alertas que referencia. O campo CAP `references` tem o formato `sender,identifier,sent` separados por espaço; casar pelo `identifier` dentro da mesma fonte.

Alertas que deixam de ser vigentes continuam gravados (não são apagados).

### Matching geográfico

- Sem `raio_km` (ou 0): o ponto está dentro de algum polígono do alerta.
- Com `raio_km`: a distância do ponto até algum polígono do alerta ≤ `raio_km` (ponto dentro conta como 0).
- Distância em km real (não graus). Precisão de ~1% é suficiente.

### ID estável

`id` = `"<fonte>:<identifier CAP>"` (ex. `defesacivil:205884/2026`, `inmet:urn:oid:2.49.0.0.76.0.2026.28998.1`). Igual entre consultas e reinícios.

### Texto falável

Campo `texto_curto` gerado a partir dos campos estruturados (não do `headline` abreviado). Ex.: *"Defesa Civil: alerta de vendaval, severidade alta, até sexta às 8h."* / *"INMET: aviso de tempestade, perigo potencial, de quarta às 0h até quarta às 23h59."* Em português, horário de Brasília, sem abreviações.

## API

### `GET /alertas?lat=<float>&lon=<float>[&raio_km=<float>]`

```json
{
  "atualizado_em": "2026-12-26T16:40:00-03:00",
  "alertas": [
    {
      "id": "defesacivil:205884/2026",
      "fonte": "defesacivil",
      "evento": "VENDAVAL",
      "severidade": "Severe",
      "urgencia": "Expected",
      "certeza": "Observed",
      "inicio": "2026-12-26T05:13:18-03:00",
      "fim": "2026-12-26T08:00:00-03:00",
      "emissor": "Defesa Civil Estadual do Rio Grande do Sul",
      "titulo": "...headline original...",
      "descricao": "...",
      "instrucao": "...",
      "area": "RIO GRANDE DO SUL/RS",
      "link": "...",
      "texto_curto": "..."
    }
  ]
}
```

- `atualizado_em`: a mais antiga das últimas atualizações bem-sucedidas entre as fontes que já tiveram sucesso (o cliente sabe o pior caso de idade).
- `fontes`: `{"defesacivil": "<ultimo_sucesso ou null>", "inmet": "<ultimo_sucesso ou null>"}` — `null` = fonte nunca obteve dados; o assistente pode dizer que não conseguiu consultar aquela fonte.
- Lista vazia = nenhum alerta. Ordenar por severidade (maior primeiro), depois `inicio`.
- Sem polígonos na resposta.
- Validação: lat ∈ [-90,90], lon ∈ [-180,180], raio ≥ 0 → senão 422 (padrão FastAPI).

### `GET /municipios?nome=<str>[&uf=<UF>]`

```json
[{"ibge": 4106902, "nome": "Curitiba", "uf": "PR", "lat": -25.4195, "lon": -49.2646}]
```

- Busca exata no nome normalizado (sem acento, minúsculo). Com `uf`, filtra.
- Sem resultado → `[]`.

### `POST /atualizar`

Força atualização das duas fontes, espera terminar, devolve o mesmo que `/status`.

### `GET /status`

```json
{
  "defesacivil": {"ultima_tentativa": "...", "ultimo_sucesso": "...", "ok": true, "erro": null, "alertas_vigentes": 42},
  "inmet":       {"ultima_tentativa": "...", "ultimo_sucesso": "...", "ok": false, "erro": "timeout", "alertas_vigentes": 30, "sem_detalhe": 2},
  "atualizando": false,
  "cache_ttl_segundos": 900
}
```

## Autenticação

- Com `API_TOKENS` definido, todos os endpoints exigem `Authorization: Bearer <token>`.
- O token é procurado entre os valores de `API_TOKENS`; o nome do app correspondente aparece no log de cada requisição.
- Token ausente ou inválido → **401**.
- `API_TOKENS` ausente ou vazio → **sem autenticação**, qualquer um consulta (decisão do usuário). Aviso no log ao iniciar.
- `API_TOKENS` com JSON inválido ou formato errado → o app **não inicia**, para um erro de digitação não deixar a API aberta sem querer. *(decisão de design)*
- Comparação de token em tempo constante. *(decisão de design)*
- Docs automáticos do FastAPI (`/docs`, `/openapi.json`) ficam abertos. *(decisão de design)*

## Configuração (variáveis de ambiente)

| Variável | Padrão | |
|-|-|-|
| `CACHE_TTL` | `900` (segundos, 15 min) | idade máxima antes de disparar atualização |
| `DB_PATH` | `/data/alerta_clima.db` | SQLite, em volume Docker |
| `HTTP_TIMEOUT` | `60` (segundos) | por requisição às fontes |
| `API_TOKENS` | — (ausente = sem autenticação) | JSON `{"<app>": "<token>", ...}`, ex. `{"homeassistant": "abc123", "assistente": "xyz789"}` |

URLs das fontes fixas no código.

## Empacotamento

- Python + FastAPI + uvicorn, um container.
- `Dockerfile` + `docker-compose.yml` com volume para `/data` e porta exposta.

## Testes

- Parsers testados com XML real salvo como fixture (um trecho do feed da Defesa Civil, o RSS do INMET e um detalhe do INMET).
- Sem rede nos testes.
- Casos de matching: ponto dentro, fora, fora mas dentro do raio, alerta com vários polígonos.
- Vigência: expirado, futuro, cancelado, sumido do feed, substituído por `Update`, retirado por `Cancel` com `references`.
- Banco vazio com as duas fontes falhando → 503.
- Autenticação: sem token, token errado, token válido; sem `API_TOKENS` = aberto; JSON inválido = não inicia.

## Deixado para quem constrói

- Bibliotecas (sugestão: `httpx`, `lxml`, `shapely`; `pyproj` ou projeção local para distância em km).
- Esquema das tabelas SQLite, desde que guarde polígonos para o matching e preserve histórico.
- Indexação espacial (ex. bounding box pré-filtro) — opcional, poucas centenas de alertas.
- Formato exato do `texto_curto`, seguindo os exemplos.
- Layout do código.
