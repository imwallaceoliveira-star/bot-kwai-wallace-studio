# Clipadores — MP4 por drag-and-drop e envio do Explorar

Data: 14/10/2026

## Implementação
- Nova área de arrastar/soltar MP4 no Clipadores, botão Selecionar MP4 e progresso do envio.
- Upload em partes de até 5 MB, limite por vídeo de 300 MB, sem alterar limite global de requisição (25 MB).
- Armazenamento local privado em studio_editor/clipadores_midias; mídia só é adicionada à biblioteca após verificação de vídeo MP4 real via ffprobe.
- SQLite clippers_assets / clippers_uploads no banco próprio do Editor; nomes de arquivo originais exibidos em Clipadores.
- GET state/preview e POST submit existentes reutilizam biblioteca combinada: Editor, arrastados e enviados do Explorar.
- Novo botão Enviar N ao Clipadores no Explorar, com dropdown de destino para perfil Instagram Sem identidade.
- Transferência do Explorar usa vídeos reais do servidor e fila de downloads existente; callback copia somente MP4s baixados com sucesso para biblioteca local de Clipadores.
- Até 30 Reels selecionados por envio do Explorar. Download pode falhar conforme site/autorização e mídia disponível.
- Clipadores atualiza a lista periodicamente enquanto a aba está ativa, permitindo aparecerem os downloads concluídos.
- Enviar ao Clipadores ou arrastar não publica e não agenda nada na mLabs; publicação exige confirmação específica.

## Arquivos
Novo: wallace_clippers_ingest.py, tests_wallace/test_clippers_ingest.py.
Alterados: wallace_clippers_publish.py, frontend/src/ClippersSection.tsx, frontend/src/ExploreModern.tsx, frontend/src/main.tsx, frontend/src/clippers.css, frontend/src/explore-modern.css.

Backup: backup_clippers_drag_explore_20261014_180408.

## Validações
- Python compile: aprovado.
- Upload em partes -> validação MP4 -> arquivo registrado -> prévia: aprovado.
- Descarte de parte fora de ordem e arquivo com extensão inválida: aprovado.
- Explorar -> enfileiramento de download -> callback importou mídia MP4 sintética; mLabs permaneceu sem lotes novos: aprovado.
- Testes do fluxo de Clipadores (música/collab continuam experimentais) e regressão do Facebook: aprovados.
- 16 testes de regressão aprovados.
- React/TypeScript + Vite compilaram com código 0.
- Não foi feito download da internet nem publicação mLabs real nos testes.

## Ativação e teste manual
Como novas rotas Python foram criadas, reinicie o Wallace Studio pelo botão interno Reiniciar somente quando as tarefas ativas tiverem terminado. Depois atualize a aba Ctrl+F5.
Teste A: Clipadores -> selecionar @vozessurreais -> arrastar um MP4 autorizado -> aguardar progresso -> visualizar vídeo -> preencher legenda -> opcionalmente configurar música/collab -> revisar antes de qualquer publicação.
Teste B: Explorar -> marcar 1-3 vídeos -> selecionar perfil Instagram Sem identidade no seletor de Clipadores -> Enviar N ao Clipadores -> acompanhar downloads -> voltar ao Clipadores e verificar os novos arquivos. Se mídia remota estiver bloqueada, não aparecerá MP4; confira falhas em Downloads.
Se a conta mLabs for usada para publicação real, faça um teste supervisionado com apenas um Reel; música e Collab ainda dependem da interface real da mLabs.
