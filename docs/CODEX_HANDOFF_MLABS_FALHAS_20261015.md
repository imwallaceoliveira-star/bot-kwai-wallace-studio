# PARA O CODEX — URGENTE: restaurar fluxo normal mLabs (15/10/2026)

**Projeto:** `C:\Users\Wallace\Downloads\bot kwai`.
**Este é um handoff do diagnóstico read-only feito por outro agente.** O usuário pediu para que o Codex resolva o problema rapidamente. **Já existe outro agente trabalhando no projeto**: antes de qualquer alteração, confira as modificações locais/em andamento, preserve o que ele já fez e coordene para evitar edições concorrentes. Não interprete este arquivo como autorização para apagar filas, sobrescrever correções, publicar novamente, resetar sessões ou reiniciar sem checagem de estado. O usuário autorizou eventual reinício do Studio, mas quer recuperação segura.

## Sintoma real
- No fluxo mLabs dos lotes, o MP4 entra no formulário e a automação falha em `aguardar o processamento do vídeo`. Depois marca Reels como falhos, tenta o próximo, eventualmente fecha o Chrome após percorrer o lote.
- Falhas também em `aplicar capa`, `confirmar horário` e `abrir o formulário de publicação`.
- O usuário relata que tanto Clipadores quanto lotes mLabs têm falhas, suspeitando de conflito. Tarefas foram pausadas.
- Uma captura relatada mostra vídeo em `processando 0%`: o diagnóstico deve separar mLabs travada, problema de rede/processamento, seletor visual incapaz de detectar conclusão, e necessidade de recuperação do composer.
- Não assumir envio concluído quando houve upload sem clique final; não reenviar automaticamente itens incertos.

## Provas atuais (somente leitura do banco, momentos antes deste handoff)
Banco `studio_mlabs/queue.sqlite3`, tabelas `batches`, `items`, `runtime`:
- `@coroneljesuinos`: 10 itens com `Falhou: Falha ao aguardar o processamento do vídeo; este Reel foi ignorado.`.
- `@coronelmachao`: 8 falhas `aguardar o processamento` e 2 de `Horário de publicação não confirmado.`.
- `@vozessurreais`: 3 lotes recentes do Clipadores com 1 falha no processamento cada. Um lote anterior do Clipadores apareceu `Concluído` com `Enviado para publicação na mLabs` (logo, não é falha universal por usar Clipadores).
- `@coronelmelkvela`: lote pausado ao abrir formulário; 4 itens com falha ao aplicar capa, 6 na fila.
- `@coronelmelkreels2026`: lote pausado ao abrir formulário; 7 itens com falha ao aplicar capa, 3 na fila.
- No instante desta consulta, `runtime` retornou lista vazia, mas **isso é fotografia de momento** — conferir processos/estado antes de qualquer ação.

## Código a inspecionar PRIMEIRO
1. `wallace_mlabs_worker.py`
  - linhas ~1134–1140: `bot.open_schedule_page(page,reuse=False)` envolto em `except Exception: pass`; engole erro e pode mascarar falha de navegação antes do próximo Reel.
  - linhas ~1144–1149: `publisher_ready`, possível reconexão e `wait_for_reels_auto`.
  - linhas ~1175–1180: `bot.upload_video(page,video)`, `bot.wait_video_ready(page,video_name=video.name)`, então `Processamento não concluído`. Analisar implementação/timeout, spinner, 0%, identificação de arquivo, progresso, presença de erros reais no DOM, e capturas sanitizadas.
  - linhas ~1181–1186: `bot.apply_reel_cover` após processamento. Garantir confirmação e distinguir DOM mLabs de seletor quebrado.
  - linhas ~1194–1209: avançado Clipadores, deve ser aplicado SÓ quando canal Reels e MP4 estiverem de fato prontos; não atrapalhar lotes comuns.
  - linhas ~1258–1298: `batch_failure_must_pause`, falha por item, `status('Concluído com falhas')`, `context.close()`. Hoje pode consumir 10 Reels como falha e fechar a janela; isso é consequência, não prova upload concluído.
  - `wallace_mlabs_advanced.py` só deve atuar quando music/collab forem pedidos; evitar atribuir falha normal de processamento ao recurso avançado sem prova.
2. `wallace_mlabs.py`
  - linhas ~262–288: `dispatch_waiting` deduplica contas em execução e considera `runtime` e `colab_remote_tasks`.
  - linhas ~1712–1767: `start` bloqueia simultaneidade no mesmo `account`, controla `max_parallel` e registra PID no banco.
  - linhas ~1340–1386: `enqueue`, usado pelos fluxos.
3. `wallace_clippers_publish.py` linhas ~113–141: Clipadores chama `mlabs.enqueue` e `dispatch_waiting`, ou seja **compartilha a mesma fila/worker**, mas não necessariamente o mesmo perfil do Chrome ao mesmo tempo.
4. `wallace_mlabs_worker.py` linha ~1076–1085: `chrome_<account>`, Chrome persistente **por conta**, não um único Chrome global; checar se IDs de conta são realmente distintos e se processos de sincronização/calendário usam o mesmo diretório.
5. Localizar script/helper mLabs carregado dinamicamente via `SCRIPT` e onde estão `upload_video`, `wait_video_ready`, `apply_reel_cover`, `open_schedule_page`. Revisar o comportamento real deles; o worker somente invoca essas funções.

## Correções prioritárias solicitadas
1. **Distinguir processamento genuinamente travado vs sinal visual não detectado.** Criar estados/logs diagnósticos não sensíveis por Reel (etapa, estado DOM de processamento, sinal de sucesso/erro, URL, screenshot LOCAL opcional saneada). Não expor cookies/tokens/credenciais.
2. **Recuperação confiável do formulário:** remover engolimento silencioso de erro ao abrir o próximo Reel; confirmar `publisher_ready`, conta/canal Reels e estado limpo do composer antes de avançar. Se impossível recuperar, PAUSAR lote com motivo, sem fechar sem diagnóstico e sem consumir todos os pendentes como falha.
3. **Falha em cascata:** quando processing/capa falharem consecutivamente, pausar o lote para investigação, não marcar 10 vídeos como falhos em sequência; não tratar cliques finais incertos como seguros para retentar.
4. **Isolamento entre Clipadores e fluxo de lotes:** confirmar lock por conta, processos Chrome e sincronizações, vazamento de `advanced_json`, e evitar duas operações na mesma sessão. Nada indica ainda que exista conflito de Chrome; verificar, não supor.
5. **Validar com testes determinísticos** de upload travado, upload concluído mas indicador não detectado, formulário perdido, capa falha, reabertura correta, mesma conta em dois fluxos e lotes pausados. Manter regressão dos lotes que antes funcionavam.
6. **Operacional:** preservar fila original e status incertos. Validar primeiro um ÚNICO Reel de teste autorizado; só depois liberar lotes de 10. Verificar mLabs diretamente antes de qualquer repetição/publicação.

## Instruções de coordenação
- Outro agente já está trabalhando: verifique `git status`, horários de modificação e processo atual antes de editar.
- Não mexa nos dados reais de `studio_mlabs/queue.sqlite3`, perfis Chrome, cookies, logins, diretórios de mídia nem nos lotes existentes sem backup/consentimento explícito.
- Não force nenhum envio em lote durante diagnóstico.
- Não use captura/API privada para burlar limitações da mLabs.
- Faça uma correção pequena, revisável, e informe o que foi alterado e o que ainda depende do teste real.
- Este arquivo é **apenas um handoff**. Não muda código em execução e não solicita execução simultânea de um novo agente.
