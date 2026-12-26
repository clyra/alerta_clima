# alerta_clima

API HTTP que junta os alertas da **Defesa Civil** (IDAP) e do **INMET** e responde: *há algum alerta vigente para este lugar?*

Feita para ser consumida pelo **Home Assistant** e por assistentes de voz/IA: responde rápido, cada alerta tem um ID estável e traz um `texto_curto` pronto para ser falado.

```
GET /alertas?lat=-29.8&lon=-55.5
```
```json
{
  "atualizado_em": "2026-12-26T07:00:00-03:00",
  "fontes": {"defesacivil": "2026-12-26T07:00:00-03:00", "inmet": "2026-12-26T07:00:00-03:00"},
  "alertas": [
    {
      "id": "defesacivil:205888/2026",
      "fonte": "defesacivil",
      "evento": "VENDAVAL",
      "severidade": "Severe",
      "inicio": "2026-12-26T06:01:06-03:00",
      "fim": "2026-12-26T08:00:00-03:00",
      "emissor": "Defesa Civil Estadual do Rio Grande do Sul",
      "area": "RIO GRANDE DO SUL/RS",
      "texto_curto": "Defesa Civil: alerta de vendaval, severidade alta, até hoje às 8h.",
      "...": "..."
    }
  ]
}
```

## Como funciona

- **Fontes:**
  - Defesa Civil: `https://idapfile.mdr.gov.br/idap/api/rss/cap`, um feed de ~23 MB com o Brasil inteiro.
  - INMET: `https://apiprevmet3.inmet.gov.br/avisos/rss`, mais o detalhe de cada aviso.
- **Gravação:** os alertas ficam num **SQLite**. As consultas respondem a partir do banco.
- **Atualização:** quando os dados de alguma fonte passam de `CACHE_TTL`, a consulta responde **na hora** com o que já tem e dispara a atualização em segundo plano. Só a primeira consulta, com o banco vazio, espera o download, que leva de 10 a 20 s.
- **Casamento com o lugar:** o alerta vale se o ponto estiver dentro de um dos polígonos do alerta. Com `raio_km`, vale também se algum polígono estiver a até essa distância do ponto.
- **Vigência:** são mostrados os alertas que estão no último download da fonte, ainda não expiraram e não foram cancelados. Alertas futuros também entram, com a data de início. Quando sai uma atualização de um alerta (`Update`), ela substitui o original e aparece com ID novo.
- **Falhas:** se uma fonte falhar, a API continua respondendo com os últimos dados que tem e informa a falha no `/status`.

As decisões de projeto e o porquê de cada uma estão em [`docs/decisoes.md`](docs/decisoes.md).

## Rodando

### Docker (recomendado)

```bash
docker compose up -d --build
```

- A API sobe em `http://localhost:8000`.
- O banco fica em `./data/alerta_clima.db`.
- Para configurar, crie um arquivo `.env` ao lado do `docker-compose.yml` (veja abaixo).

### Local (desenvolvimento)

Requer Python 3.12 e [uv](https://docs.astral.sh/uv/).

```bash
uv sync
DB_PATH=./dev.db uv run uvicorn alerta_clima.api:app --reload
uv run pytest           # testes (não acessam a rede)
```

## Configuração

Por variáveis de ambiente (no Docker, pelo `.env`):

| Variável | Padrão | Descrição |
|-|-|-|
| `CACHE_TTL` | `900` | Segundos até os dados serem considerados velhos e uma nova atualização ser disparada. |
| `DB_PATH` | `/data/alerta_clima.db` | Caminho do SQLite. |
| `HTTP_TIMEOUT` | `60` | Timeout, em segundos, de cada requisição às fontes. |
| `PORT` | `8000` | Porta em que a API escuta. |
| `API_TOKENS` | *(vazio)* | Tokens de acesso. **Vazio = API aberta**, sem autenticação. |

### Autenticação

Defina `API_TOKENS` com um JSON `{"nome-do-app": "token"}`:

```bash
# .env
API_TOKENS={"homeassistant": "troque-por-um-token-longo", "assistente": "outro-token"}
```

Para gerar um token: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.

- **Envio do token:** em todas as requisições, no cabeçalho `Authorization: Bearer <token>`. Sem token ou com token errado, a resposta é `401`.
- **Log:** o nome do app aparece no log de cada requisição.
- **Rotas livres:** `/docs` e `/openapi.json` não exigem token.
- **JSON inválido:** se `API_TOKENS` estiver com um JSON inválido, o app **não sobe**, para um erro de digitação não deixar a API aberta sem querer.

## Endpoints

A documentação interativa fica em `http://localhost:8000/docs`.

### `GET /alertas`

| Parâmetro | | |
|-|-|-|
| `lat`, `lon` | obrigatórios | Coordenada em graus decimais (WGS84, a mesma do GPS). |
| `raio_km` | opcional, padrão `0` | Margem em km. Com `0`, testa só se o ponto está dentro do polígono. |
| `fonte` | opcional | `defesacivil` ou `inmet` para trazer só uma fonte. Sem ele, traz as duas. `fontes` e `atualizado_em` passam a considerar só a fonte escolhida, e a resposta é `503` se ela nunca respondeu. |

- **`alertas`:** ordenados por severidade (maior primeiro) e depois por início. Lista vazia significa nenhum alerta.
- **`fontes`:** horário do último sucesso de cada fonte. `null` indica que a fonte nunca conseguiu ser consultada.
- **`atualizado_em`:** o mais antigo desses horários, ou seja, a pior idade possível dos dados.
- **`503`:** nenhuma fonte jamais respondeu (por exemplo, sem internet na primeira execução).

Campos de cada alerta: `id`, `fonte`, `evento`, `severidade`, `urgencia`, `certeza`, `inicio`, `fim`, `emissor`, `titulo`, `descricao`, `instrucao`, `area`, `link`, `texto_curto`.

### `GET /municipios?nome=<nome>&uf=<UF>`

Converte o nome de um município em coordenada. A busca ignora acentos e maiúsculas, mas exige o nome completo. A `uf` é opcional; sem ela, a resposta traz todos os municípios com aquele nome.

```bash
curl 'localhost:8000/municipios?nome=sao%20jose&uf=sc'
# [{"ibge": 4216602, "nome": "São José", "uf": "SC", "lat": -27.6136, "lon": -48.6366}]
```

### `POST /atualizar`

Força a atualização das duas fontes, espera terminar e devolve o mesmo conteúdo de `/status`.

### `GET /status`

Mostra, por fonte: última tentativa, último sucesso, se a última tentativa deu certo, o erro (se houve), quantos alertas estão vigentes e `sem_detalhe`, que é o número de avisos do INMET cujo detalhe não pôde ser baixado. Mostra também se há uma atualização em andamento e o `CACHE_TTL`.

## Home Assistant

### Sensor

Este sensor usa a localização da sua casa (`zone.home`). Em `configuration.yaml`:

```yaml
rest:
  - resource_template: >-
      http://IP_DO_SERVIDOR:8000/alertas?lat={{ state_attr('zone.home', 'latitude') }}&lon={{ state_attr('zone.home', 'longitude') }}&raio_km=5
    headers:
      Authorization: !secret alerta_clima_auth
    scan_interval: 300
    timeout: 30
    sensor:
      - name: Alertas Clima
        unique_id: alerta_clima_alertas
        icon: mdi:alert
        value_template: "{{ value_json.alertas | count }}"
        unit_of_measurement: alertas
        json_attributes:
          - alertas
          - atualizado_em
          - fontes
```

Em `secrets.yaml`:

```yaml
alerta_clima_auth: "Bearer troque-por-um-token-longo"
```

Sem `API_TOKENS` configurado, remova o bloco `headers`.

O estado do sensor é o número de alertas vigentes, e a lista completa fica no atributo `alertas`. Como os atributos podem ser grandes, por causa das descrições e instruções, convém tirar o sensor do histórico do recorder:

```yaml
recorder:
  exclude:
    entities:
      - sensor.alertas_clima
```

**Sobre o `scan_interval`:** 300 s é suficiente. A API responde com os dados guardados e busca as fontes no máximo a cada `CACHE_TTL`, ou seja, consultar mais vezes não sobrecarrega a Defesa Civil nem o INMET.

### Automação: controlar o ritmo de atualização

A API não se atualiza sozinha num horário fixo: o ritmo é você quem define (veja [decisões](docs/decisoes.md#1-sem-atualização-periódica-própria-quem-consulta-define-o-ritmo)). No exemplo abaixo, a atualização acontece a cada 10 minutos das 7h às 22h e a cada hora durante a noite. Para isso, use um `CACHE_TTL` maior que o maior intervalo, por exemplo `CACHE_TTL=7200`. Senão, a API também atualiza sozinha a cada 15 minutos quando o sensor consulta.

```yaml
rest_command:
  alerta_clima_atualizar:
    url: http://IP_DO_SERVIDOR:8000/atualizar
    method: post
    headers:
      Authorization: !secret alerta_clima_auth
    timeout: 60

automation:
  - alias: Atualizar alertas clima
    triggers:
      - trigger: time_pattern
        minutes: "/10"
    conditions:
      - condition: template
        value_template: "{{ 7 <= now().hour < 22 or now().minute < 10 }}"
    actions:
      - action: rest_command.alerta_clima_atualizar
      - action: homeassistant.update_entity
        target:
          entity_id: sensor.alertas_clima
```

### Automação: avisar quando surgir um alerta novo

A automação compara os IDs dos alertas antes e depois de cada atualização do sensor e notifica apenas os novos:

```yaml
automation:
  - alias: Alerta clima novo
    mode: queued
    triggers:
      - trigger: state
        entity_id: sensor.alertas_clima
        attribute: alertas
    actions:
      - variables:
          antigos: >-
            {{ (trigger.from_state.attributes.alertas | default([]) if trigger.from_state else [])
               | map(attribute='id') | list }}
          novos: >-
            {{ (trigger.to_state.attributes.alertas | default([]))
               | rejectattr('id', 'in', antigos) | list }}
      - condition: template
        value_template: "{{ novos | count > 0 }}"
      - repeat:
          for_each: "{{ novos }}"
          sequence:
            - action: notify.notify
              data:
                title: "⚠️ {{ repeat.item.evento | title }}"
                message: "{{ repeat.item.texto_curto }}"
```

Para anunciar numa caixa de som, troque o `notify.notify` por um `tts.speak`:

```yaml
            - action: tts.speak
              target:
                entity_id: tts.google_translate_pt_br   # sua entidade TTS
              data:
                media_player_entity_id: media_player.sala
                message: "{{ repeat.item.texto_curto }}"
```

Dois cuidados:
- **Sensor indisponível:** se o sensor ficar `unavailable` (por exemplo, com a API fora do ar) e depois voltar, os alertas vigentes são anunciados de novo, porque o estado anterior não tinha alertas.
- **Atualização de um alerta:** quando a Defesa Civil ou o INMET atualizam um alerta (por exemplo, de amarelo para laranja), sai um ID novo, e a automação avisa de novo. Isso é intencional.

### Assistente de voz (Assist)

Para o Assist, ou um agente de conversa com LLM, responder "tem algum alerta?" ao pedir a previsão do tempo:

- **Expor o sensor:** em *Configurações → Assistentes de voz → Expor*, exponha `sensor.alertas_clima`. Um agente com LLM lê o estado e os atributos e consegue usar o `texto_curto` de cada alerta.
- **Sem LLM:** crie uma frase personalizada com `intent_script`:

```yaml
conversation:
  intents:
    AlertaClima:
      - "(tem|há) [algum] alerta [de tempo|do clima|meteorológico]"

intent_script:
  AlertaClima:
    speech:
      text: >-
        {% set a = state_attr('sensor.alertas_clima', 'alertas') or [] %}
        {% if a | count == 0 %}Não há alertas para a sua região.
        {% else %}{{ a | map(attribute='texto_curto') | join(' ') }}{% endif %}
```

### Outros lugares

Para consultar outra cidade, use primeiro `/municipios` para obter a coordenada e depois `/alertas`. Um agente com LLM faz os dois passos sozinho se tiver acesso à API; a descrição completa dela está em `/openapi.json`.

## Fontes e licenças

- **Alertas:** são da Defesa Civil Nacional (MDR / IDAP) e do Instituto Nacional de Meteorologia (INMET). O conteúdo do INMET pode ser reproduzido desde que a fonte seja citada.
- **Municípios:** a tabela com coordenadas vem de [kelvins/municipios-brasileiros](https://github.com/kelvins/municipios-brasileiros), sob licença MIT (veja `src/alerta_clima/data/LICENSE-municipios`).

Esta API não substitui os canais oficiais. Em emergência, ligue **199** (Defesa Civil) ou **193** (Bombeiros).
