# Teste de carga e validação de escalabilidade

## 1. O que foi medido

Objetivo: verificar como a API se comporta sob concorrência crescente e se ela escala horizontalmente (mais processos, mais vazão).

O provedor de LLM foi **simulado** (`scripts/mock_llm.py`, resposta de 400 ms em média). Assim o teste mede a API (autenticação, embeddings, busca vetorial, banco, cache) e não a cota do Gemini. Os embeddings são os **reais** (modelo multilíngue local), e o banco é o PostgreSQL com pgvector.

Carga de cada usuário virtual, em laço fechado e sem pausa: 55% perguntas de chat variadas, 25% perguntas repetidas e 20% avaliações a moderar. O catálogo tem 200 produtos (um chunk por produto).

Ambiente: uma única máquina com 22 núcleos e 14 GB de RAM, rodando ao mesmo tempo o gerador de carga, a API, o banco e o LLM simulado. Os números servem para comparar configurações entre si; não são uma previsão de produção.

Reprodução: `scripts/run_load_matrix.sh <pasta>` (veja a seção 6).

## 2. Resultados

### Sem cache (todo chat chama o LLM): pior caso

| Usuários | 1 worker: req/s | p50 / p95 (ms) | 4 workers: req/s | p50 / p95 (ms) |
|---|---|---|---|---|
| 1 | 2,4 | 444 / 566 | 2,4 | 433 / 620 |
| 10 | 23,8 | 429 / 562 | 24,2 | 418 / 553 |
| 25 | 59,0 | 425 / 568 | 60,0 | 423 / 552 |
| 50 | 92,8 | 540 / 694 | 116,5 | 432 / 567 |
| 100 | 94,6 | 1075 / 1273 | 223,8 | 447 / 601 |

Erros: 0% em todos esses níveis. Com 1 usuário a vazão é limitada pelo próprio LLM (~0,4 s por chamada). Com 1 worker a API satura perto de **95 req/s** (40 requisições simultâneas ÷ 0,42 s). Com 4 workers, o mesmo nível de 100 usuários roda a **224 req/s** sem aumentar a latência.

### Teto de capacidade: 400 usuários simultâneos (4 geradores × 100)

Um único gerador de carga satura um núcleo de CPU por volta de 150 usuários. Para medir o teto da API, 4 geradores rodaram ao mesmo tempo.

| Configuração | Vazão total | p50 (ms) | p95 (ms) | Erros |
|---|---|---|---|---|
| 1 worker | 108 req/s | ~4100 | ~5000 | 0% |
| 4 workers | **349 req/s** | ~1050 | ~2150 | 0% |

Quadruplicar os workers multiplicou a vazão por **3,2** e dividiu a latência por 4, sem nenhum erro. O teto teórico é 4 × 40 ÷ 0,42 s ≈ 380 req/s, então a eficiência foi de cerca de 90%.

### Com cache semântico (4 workers)

| Usuários | req/s | p50 (ms) | p95 (ms) | Erros |
|---|---|---|---|---|
| 1 | 2,8 | 435 | 552 | 0% |
| 10 | 65,1 | 21 | 506 | 0% |
| 25 | 227,6 | 30 | 472 | 0% |
| 50 | 301,1 | 87 | 542 | 0% |

No registro da API: 324 respostas geraram chamada ao LLM (média de 421 ms) e 13.672 vieram do cache (média de **19 ms**). Uma resposta do cache é cerca de 20 vezes mais rápida e não gasta nenhum token.

Atenção ao ler esse número: as perguntas "variadas" deste teste são muito parecidas entre si (mesmo modelo de frase), então o cache acertou quase tudo. Em uso real a taxa de acerto será menor e depende de quanto os clientes repetem as mesmas dúvidas. Acima de 50 usuários, as respostas do cache chegam tão rápido que o gerador de carga provavelmente passa a ser o limite (não medi a CPU dele nesse cenário), e por isso esses níveis não estão na tabela.

## 3. Problemas que o teste encontrou, e as correções

Cada item foi encontrado medindo e corrigido. Os itens 1 a 4 têm teste automatizado de regressão; o item 5 foi conferido nos logs.

| # | Sintoma | Causa | Correção |
|---|---|---|---|
| 1 | Erro 500 esporádico logo após subir a API (`'tqdm' has no attribute '_lock'`) | Várias requisições concorrentes na primeira chamada carregavam o modelo de embeddings ao mesmo tempo | Trava no carregamento e pré-carga do modelo no boot (`FastEmbedEmbedder.warm_up`) |
| 2 | Com 1 worker e 50 usuários, só 33 req/s e p50 de 1,6 s; com 100 usuários, 100% de erros | Cada requisição segurava uma conexão do banco durante toda a chamada ao LLM | A conexão é devolvida antes de chamar o LLM (`Transaction.release`) |
| 3 | Mesmo assim, com 100 usuários, 42% a 67% de erros 503 e latência de 30 s | Impasse: 40 threads de requisição disputavam 20 conexões, e quem já tinha conexão esperava um thread que nunca vinha | Threads limitados ao tamanho do pool (`WORKER_CONCURRENCY`) e commit no mesmo thread do caso de uso (`Committing`) |
| 4 | 4 workers davam só 1,3× a vazão e consumiam ~2000% de CPU (~157 ms de CPU por pergunta) | O ONNX Runtime cria um pool de threads por núcleo, e dezenas de requisições disputavam os núcleos | Um thread de ONNX por inferência (`EMBEDDING_THREADS=1`): CPU caiu para ~370% e a vazão subiu para 224 req/s |
| 5 | `RemoteProtocolError` ocasional, escondido pelo retry | O cliente reutilizava uma conexão que o servidor já havia fechado por inatividade | Keep-alive do cliente menor que o do servidor |

Efeito somado, no mesmo cenário (cache desligado, 100 usuários): antes, 100% de erros com 1 worker e 127 req/s com p95 de 1,5 s e p99 de 5,8 s com 4 workers. Depois: 0% de erros e 95 req/s com 1 worker, e 224 req/s com p95 de 0,6 s com 4 workers.

Se o servidor ficar saturado, a API responde **503 com `Retry-After`** em vez de 500 (teste `test_exhausted_connection_pool_returns_503_not_500`).

## 4. Capacidade esperada em produção

A latência do LLM real é bem maior que a do simulado, e uma chamada de chat sem cache ocupa um thread durante a espera. A capacidade por worker é aproximadamente:

```
vazão ≈ WORKER_CONCURRENCY ÷ latência do LLM        (40 ÷ 3 s ≈ 13 req/s por worker)
```

Com 4 workers e um LLM de 3 s, isso dá cerca de 53 chats por segundo sem cache, ou seja, mais de 3000 por minuto. As perguntas que o cache responde (~20 ms) não consomem esse orçamento. As avaliações a moderar consomem, pois cada uma chama o LLM. Para um varejista pequeno ou médio, isso é folgado. Se for preciso mais, as alavancas são: mais workers e réplicas (a API não guarda estado), um provedor de LLM mais rápido, e mais acerto de cache.

Regra de dimensionamento: `workers × WORKER_CONCURRENCY` deve ficar abaixo do `max_connections` do PostgreSQL (o compose usa 300).

## 5. Limitações deste teste

- **O gerador de carga é o limite acima de ~150 usuários por processo.** Nesses níveis ele usa 100% de um núcleo, enquanto a API fica em ~30% e o banco em ~4%. A queda de vazão nas linhas de 150 usuários dos testes de uma única fonte de carga mede o gerador, não a API. Por isso o teto foi medido com 4 geradores.
- Tudo roda na mesma máquina e disputa a mesma CPU. Em produção, API, banco e provedor ficam separados.
- O LLM é simulado, com latência fixa e sem limites de cota ou erros 429/503 reais. O comportamento com falhas do provedor foi validado separadamente, com o Gemini (que devolve 503 de vez em quando) e com testes do retry.
- Cada nível dura 20 s. É suficiente para comparar configurações, mas não é um teste de resistência de horas.
- A taxa de acerto do cache neste teste é artificialmente alta (seção 2).

## 6. Como reproduzir

```bash
# a porta 8000 do host pode estar ocupada; o script usa 8010 por padrão
scripts/run_load_matrix.sh /tmp/carga          # ~12 min; gera um .md por cenário

# ou um cenário específico (4 workers, cache desligado):
API_PORT=8010 RATE_LIMIT_PER_MINUTE=0 WORKERS=4 SEMANTIC_CACHE_ENABLED=false \
  docker compose --profile loadtest up -d --force-recreate api mock-llm
docker compose --profile loadtest run --rm --no-deps -v "$PWD/scripts:/scripts:ro" api \
  python -I /scripts/load_test.py --base-url http://api:8000 --llm-url http://mock-llm:9000/v1 \
  --levels 1,10,25,50,100 --seconds 20 --label "4 workers"
```
