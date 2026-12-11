# WALLACE STUDIO — ASSISTANT STATUS

Atualizado em 30/09/2026.

## Estado atual
- **Fase:** implementação operacional LAB/BETA concluída para avaliação do usuário.
- **Versão:** Assistant LAB v1.0-beta.
- **Modo:** local e isolado; banco próprio e confirmação obrigatória antes de enviar à mLabs.
- **IA generativa:** não incluída. Planejamento determinístico, usando as integrações existentes.
- **Plano mestre:** `ASSISTANT_MASTER_PLAN.md` continua sendo a referência de escopo.

## Fluxo disponível
1. Selecionar perfil, escrever objetivo e termos; configurar meta, início, limite de 5 ou 10 por dia e Teste viral.
2. Conferir a agenda real quando houver vínculo mLabs e revisar o plano antes de criar a missão.
3. Pesquisar em páginas suportadas pelo Studio, continuar páginas de resultados, acrescentar termos e evitar duplicatas; aprovar/rejeitar os vídeos encontrados.
4. Baixar os aprovados pela fila existente do Studio. Falhas ficam separadas e podem ser repetidas sem perder os downloads concluídos.
5. Gerar prévia, usar o template do perfil, renderizar, revisar resultados e repetir somente renders falhos.
6. Escolher agendamento, até 5 agora com o restante agendado, ou até 5 agora. A opção de 10/dia distribui 5 horários de dia e 5 à noite. A legenda e a capa fixas do perfil mLabs podem ser usadas.
7. A publicação/agendamento só começa após confirmação explícita; a missão acompanha o resultado confirmado pela mLabs.

Busca, download e render passam por filas independentes do Studio. A interface acompanha downloads simultâneos e expõe a etapa/estado das missões. Não há busca automática do Instagram nesta versão; o recurso informa essa limitação quando a fonte não é suportada.

## Como testar a Beta operacional
- Abra `http://127.0.0.1:8767/` usando a sessão local autenticada e selecione **Assistente · BETA**.
- Esta instância temporária usa `wallace-assistant-beta-operational-test` em `%TEMP%`, sem copiar nem modificar os perfis e credenciais da instância principal.
- Por isso a lista começa vazia. Para testar as etapas iniciais, cadastre um perfil de teste na área **Editor de Reels** desta mesma instância; não é necessário alterar o Studio principal.
- Busca/download/render usam os serviços locais do Studio. A etapa mLabs requer um perfil de teste vinculado e a confirmação no próprio Assistente. Não confirme um envio real se seu objetivo for apenas testar a interface.
- A instância principal em `127.0.0.1:8765` foi preservada. A Beta é um processo separado e permanece disponível em `127.0.0.1:8767`.

## Segurança e isolamento
- Feature flag `ASSISTANT_LAB_ENABLED`; pode ser desligada com `false` ao iniciar uma instância.
- Banco `assistant_lab.db` separado no diretório de dados configurado.
- Publicar/agendar nunca é automático: requer confirmação do usuário e revalidação do vínculo/acesso mLabs.
- Busca, curadoria, download e render não publicam conteúdo.
- O processo Beta local fica em execução para avaliação, usando pasta temporária separada. Para encerrar, feche somente o processo/terminal da Beta; não encerre a instância principal.

## Validação
- [x] `npm run build` — TypeScript e Vite concluídos. Vite emitiu apenas aviso de bundle principal acima de 500 kB.
- [x] `python -m compileall -q wallace_web.py backend/assistant tests_wallace/test_assistant_lab.py` — sintaxe Python válida.
- [x] Testes específicos do Assistente: **6/6 passaram**, incluindo flag/isolamento/autenticação, plano/receita/missão persistente e busca paginada com deduplicação e candidatos revisáveis.
- [x] Interface Beta aberta e conferida visualmente em `127.0.0.1:8767`.
- [ ] Regressão completa aprovada.

Execução de `python -m unittest discover -s tests_wallace -v`: **66 testes; 53 passaram, 8 deram erro e 5 falharam**. As 13 ocorrências estão em módulos fora do Assistente e não foram alteradas nesta implementação:

- 1 erro em `test_cleanup`: importa `RETENTION_SECONDS`, ausente em `wallace_cleanup.py`.
- 7 erros em `test_editor`: fixtures usam o formato legado plural de `headlines`; o Editor valida uma headline.
- 1 falha em `test_mlabs`: perfil do Editor ausente no cenário de `test_resume_route_updates_expired_schedule_before_dispatch`.
- 1 falha em `test_video_tools`: divergência numa expectativa de cor de pixel de `test_real_detection_and_clip_render`.
- 3 falhas em `test_web`: paginação, preservação de resultados parciais e repetição de páginas.

Essas falhas já estavam registradas na validação anterior da Fase 0; os seis testes novos do Assistente passam separadamente. Não declarar a suíte inteira aprovada até corrigir os testes/áreas legadas.

## Limites conhecidos da Beta
- A base operacional temporária começa sem perfis, para não importar nem alterar dados de produção.
- As buscas só usam fontes que já têm integração local; Instagram não tem varredura automática nesta Beta.
- A conferência final de mLabs depende de credenciais/perfil vinculado e de o provedor confirmar o envio.
- A feature flag desliga a área sem apagar banco, dados ou arquivos.
