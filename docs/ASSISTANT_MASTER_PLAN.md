# WALLACE STUDIO — ASSISTANT MASTER PLAN

## 1. Visão
Criar uma nova seção **Assistente LAB (BETA)** no Wallace Studio. O Assistente será o cérebro operacional/orquestrador do Studio, sem substituir Explorar, Kwai, Instagram, Editor, Teste Viral, Downloads, Render, mLabs e Calendário.

Objetivo final: o usuário diz o resultado desejado e o Assistente organiza o fluxo correto usando os módulos que já existem.

Exemplo: **“Deixa o Coronel abastecido até domingo.”**

Fluxo esperado: identificar conta → consultar calendário → calcular necessidade → executar busca profunda → verificar cobertura → ordenar por views → mostrar candidatos → usuário aprova/rejeita → preparar → Teste Viral → editar/renderizar → revisar → agendar → verificar → concluir somente quando o objetivo estiver confirmado.

## 2. Princípios fundamentais
- V1 **sem IA generativa**.
- Cérebro/orquestração local.
- Internet apenas quando os módulos existentes precisarem acessar Kwai, Instagram, mLabs etc.
- Regras + intents + parser simples + Planner determinístico + memória local + SQLite.
- Não reimplementar funções existentes.
- Não quebrar módulos estáveis.
- Ações externas importantes exigem confirmação.
- Erro em um item não derruba o lote inteiro.
- Missões precisam pausar e retomar.

Princípio central: **IA não é necessária para executar a operação.**

Futuramente, se houver IA local, ela apenas interpreta linguagem vaga: **IA interpreta → Planner valida → usuário confirma → Studio executa.**

## 3. Estrutura do Assistente LAB
Nova seção na sidebar: **Assistente LAB** com badge `BETA`.

Estrutura sugerida:

```text
src/
  pages/AssistantLabPage.tsx
  assistant/
    components/
    hooks/
    api/
    types/

backend/
  assistant/
    intents.py
    parser.py
    planner.py
    missions.py
    recipes.py
    queue.py
    search.py
    events.py
    errors.py
```

Feature flag:

```text
ASSISTANT_LAB_ENABLED=true
```

Se houver problema, desligar sem afetar o restante do Studio.

## 4. Documentação canônica
Criar e manter:

```text
/docs/ASSISTANT_MASTER_PLAN.md
/docs/ASSISTANT_STATUS.md
```

Toda sessão de desenvolvimento deve ler os dois arquivos antes de alterar o Assistente.

## 5. Não criar Content ID/histórico de conteúdo usado
Decisão confirmada: **não criar** Content ID permanente, cofre de vídeos usados, histórico anti-reutilização ou biblioteca baseada em “já publicado”.

A edição/remodelagem já resolve a preocupação operacional atual.

Manter apenas IDs técnicos mínimos para progresso e retomada:

```text
mission_id
job_id
search_run_id
render_job_id
```

## 6. Camada de adaptadores
O Assistente não conversa diretamente com detalhes internos dos módulos. Criar uma camada `StudioActions`.

Exemplo:

```text
search_kwai()
search_instagram()
prepare_batch()
run_viral_test()
render_video()
get_calendar()
get_mlabs_slots()
schedule_posts()
```

Os módulos atuais continuam fazendo o trabalho real.

## 7. Missões persistentes
Cada objetivo do usuário vira uma **Missão**.

Exemplo:

```text
MISSÃO #184
Abastecer @jadeclonereels até domingo
```

A missão deve sobreviver a fechamento/reinício e voltar exatamente do ponto correto.

Exemplo:

```text
25 necessários
25 aprovados
25 baixados
23 renderizados
2 pendentes
```

Ao reabrir: “A missão da Jade foi interrompida na renderização. 23/25 concluídos.”

## 8. Máquina de estados
Estados sugeridos:

```text
CREATED
ANALYZING_ACCOUNT
PLANNING
SEARCHING
VERIFYING_SEARCH
READY_FOR_REVIEW
WAITING_REVIEW
DOWNLOADING
VIRAL_TEST
EDITING
RENDERING
WAITING_FINAL_APPROVAL
SCHEDULING
VERIFYING_SCHEDULE
WAITING_FOR_USER
PARTIAL
DONE
FAILED
CANCELLED
```

Cada estado deve ter ações permitidas, próxima ação e condição de saída.

## 9. Próxima ação
Toda missão deve saber qual é a próxima ação válida.

Exemplo:

```text
Meta: 25
Aprovados: 18
Próxima ação: apresentar/buscar mais 7 candidatos
```

Depois:

```text
Aprovados: 25
Próxima ação: baixar os 25
```

## 10. Contrato da missão
Antes de executar, salvar o objetivo estruturado.

```text
Conta: @jadeclonereels
Objetivo: cobertura até domingo
Fonte: Kwai
Busca: Jade O Clone
Meta: 23 vídeos
Edição: Receita Jade V2
Publicação: 5/dia
Horários: 09/12/15/18/21
Concluída quando: 23 agendamentos confirmados
```

## 11. Critério de aceitação
Não marcar como concluído apenas porque tentou publicar.

```text
Solicitado: 25
Confirmado: 23
Status: PARTIAL
```

Só vira `DONE` quando a meta estiver confirmada.

## 12. Planner separado do chat
O chat interpreta. O Planner calcula.

Exemplo: “Deixa Coronel abastecido até domingo.”

```text
intent = COMPLETE_COVERAGE
account = coronel
until = sunday
```

O Planner consulta calendário e calcula quantos posts faltam. Nenhuma IA necessária.

## 13. Intents
Exemplos:

```text
ABASTECER_CONTA
COMPLETE_COVERAGE
RETOMAR_LOTE
BUSCAR_VIRAIS
BUSCAR_CONTEUDO
DIAGNOSTICAR_CONTA
COMPLETAR_ESTOQUE
CRIAR_CONTA
CRIAR_CAMPANHA
RESOLVER_ERRO
MOSTRAR_STATUS
```

Frases diferentes podem mapear para a mesma intenção.

## 14. Chat visual
Não criar apenas um chat textual. Usar cards, chips, botões, grids, preview, mini calendário, erro e confirmação.

Exemplo:

```text
Qual conta?
[ Jade ] [ Coronel ] [ Carminha ] [ + Outra ]

Por quanto tempo?
[ 3 dias ] [ 7 dias ] [ 15 dias ] [ Escolher ]
```

Texto livre é atalho, não única interface.

## 15. Painel “Plano atual”
Mostrar lateralmente:
- Perfil
- Fonte
- Vídeos necessários
- Resultados coletados
- Aprovados
- Template
- Teste Viral
- Posts/dia
- Data inicial
- Publicação
- Estado

## 16. Plano antes de executar
Antes de ações importantes mostrar exatamente o plano e oferecer:

```text
Editar plano
Simular
Executar
```

## 17. Modo Simular
Não publica, apaga ou envia ao mLabs. Pode consultar, calcular, buscar e montar plano.

## 18. Receitas por conta
Cada conta pode guardar fonte, busca, template, headline, watermark, Teste Viral, duração, posts/dia, horários e publicação.

Pergunta padrão: **“Usar configuração habitual?”**

## 19. Receitas por nicho
Modelos possíveis: Novela, Humor, Podcast, Filmes, Vozes, Shopee.

## 20. Receita de Busca
Cada conta/nicho pode ter:
- palavras fortes;
- palavras secundárias;
- combinações personagem + novela;
- tipos de cena;
- hashtags;
- termos a evitar;
- fontes favoritas;
- fontes ignoradas.

## 21. Mapa de Busca / busca profunda
Não usar uma única palavra-chave.

Exemplo Coronel Jesuíno:

```text
Coronel Jesuíno
Jesuíno
Jesuíno Gabriela
Coronel Jesuíno Gabriela
Gabriela Coronel
Jesuíno briga
Jesuíno discussão
Jesuíno ciúmes
Jesuíno engraçado
Jesuíno cenas
Gabriela 2012 coronel
#coroneljesuino
#jesuino
#gabriela2012
```

## 22. Busca em camadas

```text
CAMADA 1: termos exatos
CAMADA 2: personagem + novela
CAMADA 3: personagem + outros personagens
CAMADA 4: tipos de cena
CAMADA 5: hashtags
CAMADA 6: perfis relevantes
CAMADA 7: termos descobertos
```

Registrar quantos candidatos novos cada camada adicionou.

## 23. Perfis relevantes
Quando uma busca encontra um perfil que publica muitos conteúdos úteis, permitir explorar esse perfil para encontrar vídeos que não mencionam a palavra-chave na legenda.

Manter histórico estatístico de aprovação da fonte, sem IA.

## 24. Termos descobertos
Dos candidatos aprovados, coletar hashtags/termos recorrentes e sugerir adicionar ao Mapa de Busca.

Nunca alterar automaticamente sem confirmação.

## 25. Rendimento da busca
Registrar quantos candidatos novos cada consulta adicionou.

Exemplo:

```text
Busca 1: +82
Busca 2: +41
Busca 3: +26
Busca 4: +18
Busca 5: +7
Busca 6: +2
Busca 7: +0
```

Se novas consultas deixam de trazer novidade, indicar que a busca parece próxima da saturação, sem afirmar cobertura absoluta.

## 26. Busca Verificada
REGRA IMPORTANTE: não mostrar imediatamente os primeiros resultados.

Fluxo:

```text
SEARCHING
↓
VERIFYING_SEARCH
↓
READY_FOR_REVIEW
```

Antes de mostrar:
- percorrer o máximo configurado;
- executar mapa de busca;
- explorar perfis relevantes;
- verificar se há páginas/scrolls pendentes;
- ordenar por views;
- informar se a busca é completa ou parcial.

## 27. Honestidade da busca
Nunca afirmar “estes são os mais visualizados do Kwai” sem garantia.

Usar: **“mais visualizados entre os resultados verificados.”**

Se parcial:

```text
Busca parcial
126 resultados varridos
Ainda existem resultados não verificados
```

Botões: `Continuar verificando` / `Ver resultados atuais`.

## 28. Auditoria final dos mais visualizados
Após o usuário completar a seleção, executar uma última auditoria para checar se apareceu algum candidato com views acima do corte atual.

Se aparecer, mostrar antes de avançar para edição.

## 29. Triagem humana
O Studio busca, verifica e ordena. O usuário decide se o vídeo realmente serve para o perfil.

Grade:

```text
3,8M [preview] ✓ ✕
2,9M [preview] ✓ ✕
1,7M [preview] ✓ ✕
```

V1 sem reconhecimento visual por IA.

## 30. Preview rápido
O usuário costuma decidir pela capa ou primeiros segundos.

Sugestão:
- thumbnail;
- hover = preview 2–4 s;
- clique = player;
- atalhos A/R/Espaço/Seta.

## 31. Meta de aprovação
Exemplo:

```text
Meta: 25
Aprovados: 17
Rejeitados: 8
```

Se Top 30 render somente 21 aprovados, mostrar 31º–40º e continuar até atingir a meta.

## 32. Rejeição com motivo
Opcional:
- não é o personagem;
- tema errado;
- entrevista/bastidores;
- vídeo ruim;
- fonte ruim;
- outro.

Usar somente para melhorar regras futuras.

## 33. Score de relevância sem IA
Pode usar fórmula simples baseada em:
- termo exato;
- palavra forte;
- fonte com boa taxa de aprovação;
- duração adequada;
- views.

Nunca substituir a decisão visual humana.

## 34. Deduplicação temporária apenas na Search Run
Não criar histórico de “conteúdo usado”.

Mas dentro da mesma coleta, se o mesmo resultado aparecer em várias consultas, mostrar apenas uma vez para evitar repetição da tela.

## 35. Search Run
Toda busca deve ser registrada.

```text
SEARCH RUN #142
Conta: Coronel
Meta: 25 aprovados
Consultas: 11
Resultados varridos: 327
Candidatos: 146
Apresentados: 40
Aprovados: 25
Cobertura: ALTA/PARCIAL
```

## 36. Fila / Workers
Respeitar limite atual de **3 operações simultâneas**.

```text
Worker 1: Jade
Worker 2: Juvenal
Worker 3: Carminha
Fila: Coronel, Bibi, José Alfredo...
```

Quando um termina, inicia o próximo.

## 37. Prioridade
Missões podem ser `NORMAL` ou `URGENTE`. Urgente entra no próximo Worker disponível, sem matar tarefas atuais.

## 38. WAITING_FOR_USER
Usar quando depende de login, seleção, revisão ou confirmação. Quando possível, liberar Worker e devolver a missão à fila depois da ação humana.

## 39. Centro de Exceções
Transformar erros em ações concretas:
- sessão expirada → abrir login;
- slot ocupado → mover;
- download falhou → tentar novamente;
- render falhou → reprocessar somente item.

## 40. Erro isolado não derruba o lote
Se 2 de 25 falham, reprocessar somente 2.

## 41. Watchdog
Detectar tarefa travada e tentar recuperação limitada antes de pedir intervenção.

## 42. Aprovação final
Antes da publicação, mostrar todos os renders com opções de aprovar, excluir, editar, trocar headline e re-renderizar.

## 43. Original x Resultado
Comparar crop, headline, legenda, watermark e qualidade.

## 44. Calendário como fonte de verdade operacional
Estados:

```text
PLANEJADO
RESERVADO
CONFIRMADO
PUBLICADO
```

Evitar divergência entre data supostamente livre e mLabs.

## 45. Consciência da conta
Antes de publicar, confirmar que a conta da missão é a mesma conta aberta no mLabs.

## 46. Histórico de eventos
Registrar eventos desde a V1 para debug e retomada.

## 47. Undo
Permitir desfazer ações internas/reversíveis. Não tratar ações externas como sempre reversíveis.

## 48. “O que falta?”
Botão contextual que mostra exatamente o que falta para concluir a missão.

## 49. “Por quê?”
Explicar por que resultados foram removidos/priorizados. Evitar caixa-preta.

## 50. Modo silencioso
Chat só fala em término de etapa, erro, necessidade do usuário ou evento importante. Microprogresso fica em painel técnico.

## 51. Inbox do Assistente
Separar `Precisa de você` e `Sistema resolveu`.

## 52. Níveis de autonomia
- Supervisionado
- Assistido (padrão esperado)
- Confiável

Sem autonomia total na V1.

## 53. Shadow Mode futuro
Observar somente ações dentro do Studio, detectar fluxo repetido e sugerir salvar como Receita.

## 54. Modo Ensinar futuro
Permitir salvar expressões como regras locais, por exemplo “coloca pra rodar” = 5 agora + 5/dia.

## 55. Tipos de regra
- Global
- Nicho
- Conta

## 56. Regras sugeridas
Histórico pode sugerir bloquear fonte ou salvar filtro, mas nunca aplicar sozinho.

## 57. Capability Registry
Registrar o que cada módulo realmente sabe fazer para impedir que o Assistente prometa ações inexistentes.

## 58. Ambiguidade
Comando claro → plano. Comando ambíguo → opções. Comando muito vago → perguntar. Nunca executar por adivinhação.

## 59. Contexto com prazo
Referências como “esse” só valem quando existe contexto atual claro.

## 60. Campanhas
Futuro: campanha contém várias missões. Hierarquia: Campanha → Missões → Jobs.

## 61. Lote grande
Só após 1 conta estar estável. Escalar 1 conta/5 → 1 conta/25 → 2 → 3 → 4 com fila → campanhas.

## 62. Daily Brief
Ao abrir o Studio, mostrar contas ativas, posts do dia, missões, falhas, logins e contas precisando de conteúdo.

## 63. Dashboard operacional
Responder: o que está rodando? o que precisa de atenção? quais contas precisam de conteúdo? qual é a próxima ação?

## 64. Saúde operacional da conta
Checar Receita, sessão, mLabs, calendário, cobertura e erros. Não é análise de algoritmo/engajamento.

## 65. Relatório da missão
Mostrar resultados varridos, candidatos apresentados, aprovados, renderizados, falhas recuperadas, agendados, cobertura adicionada, tempo total e tempo humano.

## 66. Métrica futura
Medir quanto da operação o Studio resolveu sem chamar o usuário.

## 67. Banco local
Inicialmente usar `assistant_lab.db`.

Tabelas sugeridas:

```text
missions
mission_steps
recipes
jobs
events
errors
search_runs
search_queries
campaigns
publication_slots
assistant_rules
```

Não criar tabela de “conteúdo usado”.

## 68. Eventos
Exemplos:

```text
MISSION_CREATED
SEARCH_STARTED
QUERY_FINISHED
SEARCH_VERIFIED
REVIEW_STARTED
DOWNLOAD_STARTED
DOWNLOAD_FINISHED
DOWNLOAD_FAILED
VIRAL_TEST_FINISHED
RENDER_STARTED
RENDER_FINISHED
RENDER_FAILED
LOGIN_REQUIRED
SLOT_OCCUPIED
POST_SCHEDULED
POST_FAILED
MISSION_DONE
```

## 69. Debug do LAB
Durante desenvolvimento mostrar Mission ID, State, Current Step, Recipe, Search Run, Active Jobs, Last Event e Last Error.

## 70. Resetar missão
Apagar somente a missão de teste e seus jobs/eventos, sem tocar em contas, calendário e módulos principais.

## 71. Cenários de teste
1. Conta sem posts → abastecer 5.
2. Slots ocupados → completar calendário.
3. Muitos candidatos errados → triagem.
4. Busca incompleta → aviso.
5. Download falha → retomada.
6. Render falha → reprocessar item.
7. mLabs pede login → WAITING_FOR_USER.
8. Fechar/reabrir → retomar missão.
9. Duas contas.
10. Quatro contas → 3 ativas + 1 fila.

## 72. Definition of Done — Busca V1

```text
[ ] múltiplas palavras-chave
[ ] consultas em camadas
[ ] Search Run
[ ] registro de queries
[ ] percorrer resultados
[ ] ordenar por views
[ ] informar parcial
[ ] mostrar cobertura
[ ] perfis relevantes
[ ] termos descobertos
[ ] evitar repetição na mesma coleta
[ ] preview
[ ] ✓ / ✕
[ ] meta de aprovação
[ ] próximos mais vistos
[ ] auditoria final
```

## 73. Definition of Done — Missões

```text
[ ] persistência
[ ] estado
[ ] próxima ação
[ ] pausa
[ ] retomada
[ ] preserva itens concluídos
[ ] erro isolado não destrói lote
[ ] histórico de eventos
[ ] cancelamento
[ ] reset no LAB
```

## 74. Versionamento

```text
v0.1 Interface + Motor de Missões
v0.2 Planner + Receitas
v0.3 Busca Kwai
v0.4 Busca Verificada
v0.5 Triagem Visual
v0.6 Editor + Teste Viral + Render
v0.7 mLabs
v0.8 Fila / 3 operações
v0.9 Retomada + Erros + Watchdog
v1.0 Assistente Operacional
```

## 75. Ordem de implementação
1. Documentação.
2. Feature flag.
3. Estrutura Assistente LAB.
4. Banco local.
5. Motor de Missões.
6. Receitas.
7. Planner.
8. Busca Kwai.
9. Busca Verificada.
10. Triagem.
11. Fila/Workers.
12. Download.
13. Teste Viral.
14. Editor.
15. Render.
16. Aprovação final.
17. mLabs.
18. Verificação.
19. Chat visual completo.
20. Shadow Mode / Modo Ensinar.
21. Campanhas.

## 76. Fase 0
Primeiro commit deve criar apenas:

```text
Assistente LAB
ASSISTANT_MASTER_PLAN.md
ASSISTANT_STATUS.md
assistant/
feature flag
estrutura para assistant_lab.db
```

Critério: tudo que já funciona continua funcionando exatamente igual.

## 77. Regra máxima
**Nunca execute uma ação porque ela parece provável.**

Executar somente quando intenção, estado, parâmetros e regras forem suficientes e quando confirmações necessárias tiverem sido dadas.

## 78. Visão final
Usuário: “Deixa o Coronel abastecido até domingo.”

O Assistente identifica conta, calcula necessidade, executa Mapa de Busca, verifica cobertura, ordena por views, mostra candidatos, recebe ✓/✕, completa meta, audita, baixa, testa, edita, renderiza, revisa, agenda e verifica.

Mensagem final esperada:

> “Coronel está abastecido até domingo. 23/23 publicações confirmadas.”

## 79. Objetivo de design
O Wallace Studio deixa de ser apenas um conjunto de ferramentas para baixar, editar e publicar e passa a ser um **sistema operacional local para administrar a operação das páginas**, com o Assistente como interface operacional.
