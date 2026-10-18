# Diagramas do Módulo Headless de SAC Inteligente e Moderação

Os diagramas estão em Mermaid (renderizam direto no GitHub). Eles descrevem o que está implementado em `api/app`.

## 1. Arquitetura geral

A API é o produto. O painel administrativo e a página de produto são clientes de demonstração: usam apenas as rotas públicas da API, cada um com o tipo de chave adequado.

```mermaid
flowchart LR
    subgraph Clientes["Clientes da API (demonstrações)"]
        LOJA["Página de produto<br/>chat + avaliações"]
        ADM["Painel administrativo<br/>catálogo, moderação, logs"]
        OPER["Operador da plataforma"]
    end

    subgraph API["API REST headless (FastAPI)"]
        AUTH["Autenticação por chave<br/>admin | public | platform"]
        RL["Rate limit por chave"]
        UC["Casos de uso<br/>(atendimento, moderação, ingestão)"]
    end

    subgraph Dados["Dados"]
        PG[("PostgreSQL + pgvector<br/>tenants, chaves, catálogo,<br/>avaliações, logs")]
    end

    EMB["Embeddings locais<br/>multilíngue (fastembed)"]
    LLM["LLM do tenant<br/>endpoint compatível com OpenAI<br/>(Gemini, Groq, Ollama...)"]

    LOJA -- "chave public" --> AUTH
    ADM -- "chave admin" --> AUTH
    OPER -- "chave platform" --> AUTH
    AUTH --> RL --> UC
    UC <--> PG
    UC --> EMB
    UC -- "base_url + token + modelo<br/>configurados por tenant" --> LLM
```

## 2. Arquitetura limpa (dependências entre camadas)

As setas indicam "depende de". O domínio não importa nenhum framework, e a infraestrutura implementa as portas (interfaces) declaradas na camada de aplicação.

```mermaid
flowchart TB
    subgraph api["api — FastAPI"]
        R["routers, schemas, deps"]
    end
    subgraph application["application"]
        UCS["use_cases<br/>(uma classe por caso de uso)"]
        PORTS["ports<br/>(Protocols: repositórios,<br/>Embedder, LlmClient, Parser)"]
        PROMPTS["prompts, security"]
    end
    subgraph domain["domain — regras puras"]
        ENT["entidades"]
        CH["chunking"]
        PII["pii (anonimização)"]
        ERR["erros de domínio"]
    end
    subgraph infra["infra — detalhes técnicos"]
        REPO["repositórios SQLAlchemy + pgvector"]
        EMBI["fastembed / embedder de teste"]
        LLMI["cliente HTTP do LLM (retry)"]
        MISC["parsers, cifra, rate limit, url guard"]
    end

    R --> UCS
    UCS --> PORTS
    UCS --> ENT
    UCS --> CH
    UCS --> PII
    PORTS --> ENT
    REPO -. implementa .-> PORTS
    EMBI -. implementa .-> PORTS
    LLMI -. implementa .-> PORTS
    MISC -. implementa .-> PORTS
    R --> REPO
```

## 3. Modelo de dados

Toda tabela de negócio carrega `tenant_id`, e todo repositório filtra por ele: é o que garante o isolamento entre clientes.

```mermaid
erDiagram
    TENANTS ||--o{ API_KEYS : possui
    TENANTS ||--o{ DOCUMENTS : possui
    TENANTS ||--o| LLM_CONFIGS : configura
    TENANTS ||--o{ REVIEWS : recebe
    TENANTS ||--o{ INTERACTIONS : registra
    TENANTS ||--o{ ANSWER_CACHE : "reaproveita respostas"
    DOCUMENTS ||--o{ CHUNKS : "é dividido em"

    TENANTS {
        uuid id PK
        string name
        datetime created_at
    }
    API_KEYS {
        uuid id PK
        uuid tenant_id FK
        string name
        string scope "admin ou public"
        string prefix
        string key_hash "SHA-256, a chave nunca é guardada"
        datetime revoked_at
    }
    DOCUMENTS {
        uuid id PK
        uuid tenant_id FK
        string filename "único por tenant"
        string content_type
        int chunk_count
    }
    CHUNKS {
        uuid id PK
        uuid tenant_id FK
        uuid document_id FK
        int position
        text content
        string title "nome do produto, quando o arquivo tem"
        string url "link do produto, só http ou https"
        vector embedding "384 dimensões, índice HNSW"
    }
    ANSWER_CACHE {
        uuid id PK
        uuid tenant_id FK
        text question "já anonimizada"
        text answer
        bool handoff
        jsonb sources
        vector embedding "índice HNSW; limpo quando catálogo ou LLM mudam"
    }
    LLM_CONFIGS {
        uuid tenant_id PK
        string base_url
        text api_key_encrypted "cifrada com Fernet"
        string model
    }
    REVIEWS {
        uuid id PK
        uuid tenant_id FK
        string product_id
        text text
        int rating
        string status "approved, pending_review, rejected"
        string category
        float confidence
        text reason
    }
    INTERACTIONS {
        uuid id PK
        uuid tenant_id FK
        uuid key_id
        string kind "chat ou review"
        text input_text "já anonimizado"
        text output_text
        string outcome
        int latency_ms
    }
```

## 4. Ingestão de catálogo (fase 1 do RAG)

```mermaid
sequenceDiagram
    actor Adm as Lojista (chave admin)
    participant API as POST /v1/documents
    participant P as Parser
    participant C as Chunking
    participant E as Embedder local
    participant DB as PostgreSQL + pgvector

    Adm->>API: envia catalogo.csv
    API->>API: valida chave admin e tamanho máximo
    API->>P: extrai texto (txt, md, csv, xlsx, pdf)
    P-->>API: texto, uma linha de tabela por parágrafo
    API->>C: divide em blocos com sobreposição
    C-->>API: lista de chunks
    API->>E: gera um vetor por chunk
    E-->>API: vetores
    API->>DB: remove documento anterior de mesmo nome
    API->>DB: grava documento e chunks com tenant_id
    API-->>Adm: 201 com id e número de chunks
```

## 5. Atendimento (fase 2 do RAG)

```mermaid
sequenceDiagram
    actor Cli as Consumidor
    participant Site as Página de produto
    participant API as POST /v1/chat
    participant DB as PostgreSQL + pgvector
    participant LLM as LLM do tenant

    Cli->>Site: faz uma pergunta
    Site->>API: pergunta e histórico (chave public)
    API->>API: autentica e aplica rate limit
    API->>DB: busca a configuração de LLM do tenant
    Note over API: sem LLM configurado: 409
    API->>API: anonimiza CPF, e-mail, telefone, cartão
    API->>DB: busca no cache semântico (só do tenant, só sem histórico)
    alt pergunta equivalente já respondida (similaridade >= 0,95)
        API->>DB: registra interação (cached)
        API-->>Site: resposta anterior e fontes, cached = true, sem LLM
    end
    API->>DB: busca híbrida do tenant: similaridade de cosseno + palavras com raiz em português, fundidas por RRF
    DB-->>API: trechos mais relevantes com score de cosseno
    alt nenhum trecho relevante
        API->>DB: registra interação (handoff)
        API-->>Site: handoff = true, sem chamar o LLM
    else há contexto
        API->>LLM: prompt com contexto e regras anti-alucinação
        Note over API,LLM: erro transitório: até 3 tentativas com espera crescente
        LLM-->>API: resposta
        alt resposta SEM_RESPOSTA
            API->>DB: registra interação (handoff)
            API-->>Site: handoff = true
        else resposta fundamentada
            API->>DB: guarda no cache e registra interação (answered)
            API-->>Site: resposta, fontes e links dos produtos citados
        end
    end
    Site-->>Cli: mostra a resposta ou oferece atendente humano
```

## 6. Moderação de avaliações

```mermaid
sequenceDiagram
    actor Cli as Consumidor
    participant API as POST /v1/reviews
    participant LLM as LLM do tenant
    participant DB as PostgreSQL
    actor Adm as Moderador (chave admin)

    Cli->>API: envia avaliação (chave public)
    API->>API: autentica e aplica rate limit
    alt rigor strict e a lista local de palavrões encontra um termo
        API->>DB: grava com status pending_review, sem chamar o LLM
    else
        API->>LLM: classifica (ok, profanity, toxic, harassment, prejudice, spam, other)
        LLM-->>API: JSON com categoria, confiança e motivo
        alt categoria publicável no rigor do tenant e confiança >= limiar
            API->>DB: grava com status approved
        else violação, incerteza ou resposta ilegível
            API->>DB: grava com status pending_review
        end
    end
    API-->>Cli: 201 com o status
    Note over Cli,DB: a chave public só lista avaliações approved
    Adm->>API: GET /v1/reviews?status=pending_review
    Adm->>API: POST /v1/reviews/{id}/decision
    API->>DB: approved ou rejected
```

### Ciclo de vida de uma avaliação

```mermaid
stateDiagram-v2
    [*] --> approved: LLM diz ok com confiança >= limiar
    [*] --> pending_review: violação, baixa confiança ou resposta inválida
    pending_review --> approved: moderador aprova
    pending_review --> rejected: moderador rejeita
    approved --> [*]
    rejected --> [*]
```

## 7. Escopos de chave

| Rota | platform | admin | public |
|---|---|---|---|
| `POST /platform/tenants` | sim | não | não |
| `GET /v1/me` | não | sim | sim |
| `/v1/keys`, `/v1/llm`, `/v1/documents`, `/v1/search`, `/v1/interactions` | não | sim | não |
| `POST /v1/chat`, `POST /v1/reviews` | não | sim | sim |
| `GET /v1/reviews` | não | todas | só aprovadas |
| `POST /v1/reviews/{id}/decision` | não | sim | não |

## 8. Implantação (Docker Compose)

```mermaid
flowchart LR
    U["Cliente HTTP"] -->|":8000"| A["container api<br/>uvicorn, N workers + FastAPI<br/>(sem estado, escala horizontal)"]
    A -->|"SQL + pgvector"| D[("container db<br/>postgres 16 + pgvector")]
    A -->|"HTTPS"| L["Provedor de LLM<br/>(externo ou Ollama local)"]
    A --- M["volume: modelo de embeddings"]
    D --- V["volume: dados"]
```
