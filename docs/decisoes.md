# Decisões

Registro das decisões de projeto do alerta_clima e do porquê de cada uma. O desenho completo está em [`superpowers/specs/2026-12-26-alerta-clima-design.md`](superpowers/specs/2026-12-26-alerta-clima-design.md).

## 1. Sem atualização periódica própria: quem consulta define o ritmo

**Decisão:** a API não tem agendador. Ela só busca as fontes em dois casos:
- quando chega uma consulta e os dados passaram de `CACHE_TTL`;
- quando alguém chama `POST /atualizar`.

**Por quê:** quem decide a cadência é quem usa. No Home Assistant, uma automação pode chamar `/atualizar` no esquema que fizer sentido, por exemplo a cada 10 minutos durante o dia e a cada hora à noite, ou com mais frequência quando a previsão indicar tempestade. Um agendador interno imporia um ritmo único e exigiria mais configuração para mudar.

**Como usar:** para o ritmo ficar só por conta das chamadas a `/atualizar`, use um `CACHE_TTL` maior que o maior intervalo do seu esquema (por exemplo, `CACHE_TTL=7200`). Assim, a atualização sob demanda vira só uma rede de segurança. Com o `CACHE_TTL` padrão (15 min) e o sensor consultando a cada 5 min, a API atualiza a cada ~15 min, seja dia ou noite.

**Consequência:** se nada consultar a API, os dados envelhecem. O `/status` e o campo `atualizado_em` mostram a idade.

## 2. Responde na hora e atualiza em segundo plano

**Decisão:** quando os dados estão velhos, a consulta responde imediatamente com o que está no banco e dispara a atualização em segundo plano. A única exceção é o banco vazio, na primeira execução: aí a consulta espera.

**Por quê:** num assistente de voz, uma resposta rápida vale mais que dados alguns minutos mais novos. O download da Defesa Civil tem ~23 MB, e a atualização completa leva de 10 a 20 s. Quem precisar do dado fresco na hora chama `POST /atualizar`, que espera terminar.

## 3. Um processo só, com SQLite

**Decisão:** um container com um processo, que guarda os alertas num SQLite. Não há um coletor separado.

**Por quê:** com a decisão 2, o coletor separado não traria nada além de um segundo processo para manter. O SQLite faz os dados sobreviverem a reinícios e guarda o histórico, embora nenhum endpoint exponha o histórico por enquanto.

## 4. Lugar por coordenada + raio, não por município

**Decisão:** `/alertas` recebe `lat`, `lon` e um `raio_km` opcional. O alerta vale se o ponto estiver dentro de um dos polígonos do alerta; com raio, vale se algum polígono estiver a até essa distância.

**Por quê:** todo alerta das duas fontes vem com polígono. Muitos alertas da Defesa Civil não listam municípios, só o estado e o polígono, então filtrar por código IBGE perderia esses alertas. Filtrar por UF avisaria de eventos do outro lado do estado. A coordenada também é mais precisa que o centro de um município grande, e o Home Assistant já sabe a localização da casa (`zone.home`).

**Sem raio:** o padrão é `0`, que testa só se o ponto está dentro do polígono.

## 5. Nome de município → coordenada em endpoint separado

**Decisão:** `GET /municipios?nome=&uf=` devolve as coordenadas, e quem chama usa o resultado em `/alertas`. Fica no mesmo app, com a tabela embutida no projeto.

**Por quê:** a busca por nome serve a assistentes de voz e IA ("e em Curitiba?"). Uma tabela embutida não depende de serviço externo nem tem limite de uso. Um segundo serviço só para isso dobraria o trabalho de manutenção sem ganho.

## 6. Atualização de um alerta substitui a anterior, com ID novo

**Decisão:** quando chega uma mensagem CAP `Update` que referencia um alerta, o alerta antigo deixa de aparecer e o novo aparece com o próprio ID. Um `Cancel` retira o alerta que ele referencia.

**Por quê:** uma atualização costuma ser uma piora ou uma mudança de prazo (de amarelo para laranja, por exemplo). Com o ID novo, o Home Assistant avisa de novo, uma vez, com a informação atual. Manter o ID antigo deixaria a atualização passar em silêncio.

## 7. Autenticação opcional

**Decisão:** `API_TOKENS` recebe um JSON `{"app": "token"}`, e os tokens são enviados como `Authorization: Bearer`.
- **Sem a variável:** a API fica aberta.
- **Com JSON inválido:** o app não sobe.

**Por quê:** na rede de casa, a API aberta é prática. Quando ela for exposta, basta definir os tokens. O nome do app aparece no log, mostrando quem consultou. Um erro de digitação não pode deixar a API aberta sem querer, por isso JSON inválido impede a subida em vez de cair no modo aberto.

## 8. Falhas não viram resposta enganosa

**Decisões:**
- O estado é **por fonte**. Se uma fonte falhar, a outra continua servindo, e o campo `fontes` mostra qual está sem dados.
- Se nenhuma fonte jamais respondeu, a API devolve **503**, e não uma lista vazia. "Sem alertas" quando não se sabe nada seria uma resposta perigosa.
- Um alerta mal formado num feed é ignorado, e o resto do feed é aproveitado.
- Uma nova tentativa acontece a cada `CACHE_TTL` contado desde a **última tentativa**, e não do último sucesso. Uma fonte fora do ar não é martelada a cada consulta.

## 9. `CACHE_TTL` padrão de 15 minutos

**Por quê:** os alertas mudam na escala de dezenas de minutos, e 15 minutos evita baixar 23 MB sem necessidade. Ver também a decisão 1.
