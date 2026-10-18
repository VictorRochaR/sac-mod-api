# LGPD e revisão de segurança

Este documento descreve como o módulo trata dados pessoais e o que foi verificado em segurança. Cada controle indica o teste que o comprova (em `api/tests`). Os limites do que foi feito estão na seção 5.

## 1. Papéis

| Papel (Lei 13.709/2018) | Quem |
|---|---|
| Controlador | O lojista (tenant): decide por que e como os dados dos consumidores são tratados |
| Operador | O módulo SAC Headless, operado pela Galvitech em nome do lojista |
| Suboperador | O provedor de LLM escolhido por cada tenant (por exemplo Gemini, Groq) |

Os embeddings rodam localmente, e nada é enviado a terceiros nessa etapa.

## 2. Inventário de dados

| Dado | Onde fica | Finalidade | Proteção | Retenção |
|---|---|---|---|---|
| Pergunta do consumidor | Log de interações e cache de respostas | Auditoria e economia de tokens | CPF, CNPJ, e-mail, telefone e cartão trocados por marcadores antes de gravar | Log: 90 dias. Cache: 24 horas |
| Histórico da conversa | Não é gravado. Vai ao LLM só na chamada, já anonimizado | Contexto da resposta | Mesma anonimização | Nenhuma |
| Texto da avaliação | Tabela `reviews` | Exibir a avaliação na loja | Anonimizado antes de gravar, de enviar ao LLM e de registrar no log | Até o lojista apagar |
| Nome do autor da avaliação | Tabela `reviews` | Exibir na loja | Campo opcional, informado pelo lojista; não é detectado nem alterado | Até o lojista apagar |
| Catálogo de produtos | `documents` e `chunks` | Base do RAG | Isolado por tenant | Até o lojista apagar |
| Chave de API do tenant | `api_keys` | Autenticação | Só o hash SHA-256 é guardado; o valor aparece uma única vez, na criação | Até ser revogada |
| Chave do LLM do tenant | `llm_configs` | Chamar o LLM do lojista | Cifrada em repouso (Fernet); nunca retorna nas respostas | Até o tenant ser removido |

Testes: `test_chat_redacts_personal_data_before_reaching_llm_and_logs`, `test_personal_data_in_reviews_is_redacted_before_storage`, `test_secrets_are_never_stored_or_returned_in_clear`.

## 3. Direitos do titular e rotas correspondentes

O titular faz o pedido ao lojista (controlador), que usa a API:

| Direito | Como atender |
|---|---|
| Eliminação de uma avaliação (art. 18, VI) | `DELETE /v1/reviews/{id}`: apaga a avaliação e o nome do autor |
| Eliminação do log de interações | `DELETE /v1/interactions` (tudo) ou `?older_than_days=N` |
| Encerramento do contrato | `DELETE /platform/tenants/{id}` (chave de plataforma): apaga o tenant e, em cascata, chaves, catálogo, avaliações, logs, cache e configuração do LLM |
| Retenção limitada (art. 15) | `POST /platform/maintenance/purge`: remove log com mais de `INTERACTION_RETENTION_DAYS` (padrão 90) e cache vencido |

Este endpoint precisa ser agendado, por exemplo uma vez por dia:

```
0 3 * * * curl -fsS -X POST https://api.exemplo.com/platform/maintenance/purge -H "Authorization: Bearer $PLATFORM_ADMIN_KEY"
```

Testes: `test_admin_can_erase_a_review_and_only_their_own`, `test_erase_audit_log_all_or_by_age_and_only_own_tenant`, `test_deleting_a_tenant_removes_every_trace_of_it`, `test_purge_applies_the_retention_policy`.

## 4. Revisão de segurança

Organizada pelas categorias do OWASP API Security Top 10 (2023).

| Risco | Controle implementado | Evidência |
|---|---|---|
| Autorização no nível do objeto (BOLA) | Todo repositório filtra por `tenant_id`; um tenant não lê, altera nem apaga dados de outro | `test_tenants_are_isolated`, `test_cache_never_crosses_tenants`, `test_reviews_are_isolated_between_tenants` |
| Autenticação quebrada | Chaves aleatórias com 256 bits, só o hash fica no banco; revogação imediata; chave de plataforma comparada em tempo constante | `test_invalid_and_revoked_keys_are_rejected`, `test_malformed_credentials_are_rejected` |
| Autorização no nível da função | Dois escopos. A chave `public` só usa chat e lista avaliações aprovadas; o resto exige `admin` | `test_public_key_cannot_reach_anything_beyond_chat_and_approved_reviews` |
| Exposição excessiva de dados | Respostas usam schemas explícitos; a listagem pública não traz categoria nem confiança do classificador; segredos nunca retornam | `test_public_key_only_sees_approved_reviews_admin_sees_all` |
| Consumo irrestrito de recursos | Limite de requisições por chave nas rotas que gastam tokens (429 com `Retry-After`), tamanho máximo de upload lido sem carregar o arquivo inteiro, tamanhos máximos nos campos, histórico limitado, cache semântico | `test_rate_limit_applies_per_key_on_llm_endpoints`, `test_rejects_unsupported_empty_and_oversized_files`, `test_chat_keeps_conversation_history_within_limit` |
| Falsificação de requisição no servidor (SSRF) | A URL do LLM exige http/https; com `BLOCK_PRIVATE_LLM_HOSTS=true` recusa endereços privados, de loopback e de link local; redirecionamentos não são seguidos | `test_url_guard_scheme_and_private_hosts`, `test_llm_config_validation_and_permissions` |
| Configuração incorreta | CORS só para origens listadas; documentação desligável com `ENABLE_DOCS=false`; segredos por variável de ambiente | `test_cors_allows_only_configured_origins`, `test_docs_can_be_disabled_for_production` |
| Consumo inseguro de APIs de terceiros | Timeout, retry só em falhas transitórias, resposta do LLM validada: JSON inválido vira "pendente de revisão humana" | `test_retries_transient_failures_with_backoff_then_succeeds`, `test_violating_or_uncertain_reviews_wait_for_a_human` |
| Injeção de prompt | O texto do consumidor e do catálogo é delimitado e tratado como dado; o prompt manda ignorar ordens dentro dele; a decisão de publicar vem do código, não do texto da avaliação | `test_prompt_injection_in_a_review_cannot_force_approval` e o teste com o Gemini real (`scripts/smoke_gemini.sh`) |
| Alucinação com risco jurídico | Resposta só com base no contexto recuperado; sem contexto relevante a API nem chama o LLM e devolve `handoff` para um humano | `test_chat_hands_off_without_calling_llm_when_catalog_is_empty`, `test_chat_hands_off_when_model_says_it_does_not_know` |

## 5. Limitações conhecidas

1. **A anonimização é heurística.** Ela reconhece CPF, CNPJ, e-mail, telefone e cartão por padrão de texto. Não reconhece nomes, endereços, RG ou datas de nascimento escritos livremente. O lojista deve informar isso aos consumidores. Qualquer número de 11 dígitos é tratado como CPF, mesmo sem validar o dígito verificador. Isso prefere esconder demais a vazar.
2. **O nome do autor da avaliação não é anonimizado.** É opcional e serve para exibir a avaliação.
3. **O texto anonimizado ainda sai para o provedor de LLM.** Cada lojista precisa de contrato de tratamento de dados com o provedor que escolher. Provedores gratuitos podem usar os dados para treinar modelos. Para uso comercial, prefira um plano com cláusula de não retenção.
4. **A verificação de SSRF acontece quando a URL é salva.** Um nome de domínio poderia passar a apontar para um endereço privado depois (DNS rebinding). Em produção, bloqueie o tráfego de saída para redes internas também na rede.
5. **O limitador de requisições é local ao processo.** Com mais de uma réplica da API, cada uma conta separado. Use um limitador compartilhado (Redis).
6. **Não há limite de tentativas para chaves inválidas.** Coloque a API atrás de um proxy reverso (WAF ou limite por IP).
7. **A chave de cifragem `SECRETS_KEY` não tem rotação automática.** Trocar a chave exige recifrar as chaves de LLM salvas.

## 6. Lista para produção

- HTTPS terminado em proxy reverso; `PLATFORM_ADMIN_KEY` forte e guardada em um cofre de segredos.
- `ENABLE_DOCS=false`, `BLOCK_PRIVATE_LLM_HOSTS=true` e `CORS_ORIGINS` com as origens reais das lojas.
- Rotina diária de `POST /platform/maintenance/purge`.
- Banco com criptografia em repouso e backups com retenção definida.
- Contêiner sem privilégio de root e sem as dependências de teste.
- Migrações com Alembic no lugar da criação automática de tabelas.
