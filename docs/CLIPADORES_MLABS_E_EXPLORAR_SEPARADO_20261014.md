# Wallace Studio — Clipadores mLabs + Explorar Facebook manual
Data: 14/10/2026

## Correção Explorar (último pedido)
- Rede Facebook agora recebe apenas Reels enviados pela extensão; sem busca interna ou seleção em massa com quantidade prometida superior à disponível.
- Em vez de "Primeiros 5/10", no Facebook mostra "Marcar todos os Reels disponíveis (N)" e seleção individual.
- Outras redes exibem "Primeiros min(5,N) de 5" e "Primeiros min(10,N) de 10".
- Mudar de rede cria nova aba independente; não reutiliza a lista anterior de Instagram/Facebook.
- Importação de Facebook congela os vídeos na aba criada, em vez de usar o contexto global/legado ao navegar entre abas.
- Facebook esconde modos de busca, filtro por data/duração e botão "Buscar mais", que não funcionam pela API pública disponível.
- Cartões de Facebook mostram fonte FB Reels em vez de Kwai.
- Backup Explore anterior: backup_explore_facebook_manual_20261014_161856.

## Editor > Identidade — Sem identidade para Clipadores
- Perfis Instagram podem escolher Com identidade/template (padrão) ou Sem identidade/Clipadores.
- Persistência por perfil em editor SQLite: identity_mode = template | raw_clippers.
- Renderizador raw_clippers: 1080x1920, sem logo, headline, watermark, template ou tom visual; preserva áudio original.
- Arquivos cru: subpasta Clipadores_RAW, prefixo clippers_raw_.mp4; cadastrados em exports SQLite.
- MP4 do modo raw só é exposto à seção Clipadores; envio direto pela publicação geral do Studio é bloqueado.
- Teste de mídia real sintética: 2 segundos -> MP4 1080x1920 H264/AAC aprovado.

## Clipadores (interface remodelada)
- Página limpa com vídeo real do Editor, prévia local, seleção de perfil Instagram, legenda por Reel,
  música comercial, colaborador @, publicar agora ou agendar.
- Campo de legenda enviado no lote, sem substituir pela legenda fixa geral.
- GET /api/clippers/publish/state lista perfis ativos Instagram raw_clippers e MP4 renderizados
  confirmados em editor.exports; GET /api/clippers/publish/video/<asset_id> apenas dos exportados.
- POST /api/clippers/publish/submit exige confirmação explícita, valida perfil, MP4, até 2200 caracteres,
  modo e campos avançados. Encaminha para a fila local existente da mLabs.
- Migrada coluna batches.advanced_json para opções específicas do lote.
- Worker mLabs lê music/collaborator, tenta encontrar campos no painel avançado, valida a opção
  e falha antes do clique de publicar se os controles não estiverem inequívocos.
- Implementação marcada "experimental": a UI mLabs real não foi validada neste trabalho;
  **não afirmar que música/collab estão funcionando em produção sem o teste supervisionado**.
- Não há publicação iniciada por testes offline nem reinício forçado da aplicação.
- mLabs oficial: configuração de áudio comercial e colaborador no passo 6 avançado.
- Collab exige conta profissional, convite e aceitação pelo convidado; não confundir com menção.

## Arquivos novos
- wallace_clippers_publish.py
- wallace_mlabs_advanced.py
- tests_wallace/test_clippers_publish.py

## Arquivos alterados
- frontend/src/ClippersSection.tsx
- frontend/src/clippers.css
- frontend/src/Editor.tsx
- frontend/src/ExploreModern.tsx
- frontend/src/main.tsx
- wallace_editor.py
- wallace_mlabs.py
- wallace_mlabs_worker.py
- wallace_web.py

Backup antes de alterações:
backup_clipadores_mlabs_20261014_161023
backup_explore_facebook_manual_20261014_161856

## Testes
- Frontend TypeScript + Vite build (npm run build) aprovado.
- Python compile aprovado.
- 15 testes direcionados passaram (Clipadores + Facebook Collector + Facebook agendamento).
- Flask app isolado: perfil raw_clippers criado e listado; postagem sem perfil válido recusada.
- FFmpeg render cru real sintético (áudio de teste) aprovado 1080x1920.
- Teste final em navegador Facebook real e teste mLabs avançado com música/collab:
  aguardam validação do usuário, sem postagem automática de teste.

## Ativação
- Quando nenhuma tarefa estiver ativa, clicar no botão interno Reiniciar do Wallace Studio para
  recarregar servidor Python atualizado. ATENÇÃO: este botão pode cancelar filas, portanto não executar
  sem revisar tarefas.
- Após reinício, F5 no Studio. A extensão Facebook não precisa de atualização nesta correção.
- Para selecionar 10 Reels Facebook, abra a página da origem, selecione 10 cartões na extensão e
  envie ao Studio. Se enviou 3, o Studio mostrará 3 disponíveis e não prometerá 10.
- Para testar Clipadores: Editor > Identidade > Sem identidade; salvar perfil Instagram;
  escolher MP4 e exportar; Clipadores > Atualizar mídia; preencher legenda e, se desejar,
  música e collab; revisar com cuidado e confirmar apenas quando quiser iniciar teste real.

## Validação complementar (continuação)
- Corrigida a persistência do snapshot de importações Facebook em sessionStorage para que F5 não descarte a seleção importada e a aba ativa seja preservada na sessão.
- Frontend TypeScript + Vite build final: código 0 (aprovado).
- 15 testes Python finais: aprovados, sem publicação real na mLabs.
- Reboot do backend não executado, para preservar tarefas do usuário; aplicar pelo botão Reiniciar do Studio somente sem tarefas ativas.
- Música e colaboração seguem **experimentais e não validadas em sessão real da mLabs**; exigir teste supervisionado, um Reel por vez, com confirmação explícita.

## Correção de UX: cadastro Sem identidade (solicitação do usuário)
- Substituí o formulário de identidade completo por uma página isolada de cadastro simplificado quando `identity_mode='raw_clippers'`.
- Apenas dois campos: nome da conta e @ do Instagram, com botão `Salvar conta sem identidade` destacado.
- Sem logo, template Canva, headline, marca d'água ou prévia de identidade nesse modo; o perfil continua Instagram mesmo se vinculado via Facebook.
- Após salvar, exibe confirmação de conta salva e CTA `Continuar para os vídeos`.
- A etapa 1 do editor aparece como `Conta` nesse modo.
- Novos arquivos frontend/src/EditorRawAccount.tsx e frontend/src/editor-raw-account.css; frontend/src/Editor.tsx atualizado.
- Backup Editor anterior: backup_editor_raw_simple_20261014_171323.
- Frontend TypeScript + Vite compilado com sucesso (BUILD_EXIT 0).
- Teste isolado do Python: cadastro raw_clippers persistiu com nome e @, sem headlines/watermark; modo raw rejeitado para Facebook Página.
- Não foi criado cadastro real de @vozessurreais, nenhuma publicação ou reinício foi executado. Usuário deve reiniciar o backend quando não houver tarefas, por conta da introdução anterior de raw_clippers no Python; em seguida Ctrl+F5 no navegador.
