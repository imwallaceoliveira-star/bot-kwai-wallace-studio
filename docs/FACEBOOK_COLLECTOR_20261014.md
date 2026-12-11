# Facebook Reels Collector — Wallace Studio

Implementado em 14/10/2026, protótipo funcional isolado, aguardando validação do usuário no Facebook real.

## Objetivo
Selecionar manualmente Reels nas páginas públicas do Facebook, capturar links e dados visíveis e enviar para a aba Explorar do Wallace Studio. De lá, o usuário pode seguir com Cestas, downloads e Editor. Nenhuma publicação é iniciada pela extensão.

## Arquivos novos
- `wallace_facebook_reels_extension/`: extensão MV3 (Edge/Chrome).
- `wallace_facebook_collector.py`: importador de 1–100 links permitidos, com validação/deduplicação; endpoint POST `/api/facebook-collector/import`, protegido pela sessão padrão do Studio.
- `wallace_facebook_download.py`: download público best-effort via yt-dlp, sem cookies, com validação MP4 e limite 1 GB.
- `tests_wallace/test_facebook_collector.py`: seis testes offline.
- `tests_wallace/facebook_collector_ui_e2e.js`: teste visual Playwright em página sintética.
- `Wallace_Facebook_Reels_Collector_v1.0.zip`: pacote da extensão.

## Arquivos alterados
- `wallace_web.py`: registro da rota de importação e dispatcher de download para source Facebook.
- `frontend/src/main.tsx`: receptor seguro via mensagem da extensão e repasse para importação autenticada, atualização de estado e navegação.
- `frontend/src/ExploreModern.tsx`: aba Facebook de origem externa; itens recebidos selecionados; Cestas reutilizadas.

Backup original dos três arquivos alterados:
`backup_facebook_collector_20261014_135809/`.

## Comunicação
Facebook DOM → collector.js → background.js → aba local / studio-bridge.js → window.postMessage → frontend autenticado → POST /api/facebook-collector/import → studio.records + studio.current + SQLite → Explorar (Facebook).

## Segurança e limites
- A extensão não usa cookies extraídos, login automatizado ou APIs privadas.
- Nenhuma ação externa é disparada na coleta: publicar exige o fluxo/confirmacoes existentes do Studio.
- Só aceita links HTTPS em domínios oficiais do Facebook com IDs específicos; rejeita página de índice de Reels.
- A barra detecta anchors conhecidos `/reel/<id>`, `/videos/<id>` e `/watch/?v=<id>`. Se o Facebook não expõe permalink no card, usuário usa `+ Adicionar link`.
- Métricas públicas abreviadas podem ser aproximadas, e a capa pode falhar/expirar.
- Download depende do conteúdo estar abertamente disponível para yt-dlp; falhas são registradas sem afetar itens já baixados.
- Sem bypass de conteúdo restrito, sem publicação automática. Direitos de uso e regras da plataforma continuam aplicáveis.

## Validações
- Python `py_compile`: aprovado.
- Python testes do Facebook Collector: 6/6.
- Node syntax check dos 4 scripts JS: aprovado.
- React TypeScript + Vite build: aprovado após o ajuste final de seleção automática dos itens recebidos.
- Flask API com autenticação e estado em diretório temporário: importação anônima = 403, autenticada = 200, state Facebook com 1 Reel.
- Playwright DOM sintético: cartões, seleção, envio, resposta e novos cartões dinâmicos funcionando.
- Teste manual no Facebook real e download real: pendentes de validação pelo usuário.

## Instalação / ativação
A extensão está na pasta `wallace_facebook_reels_extension`. Use Edge `edge://extensions`, modo de desenvolvedor, Carregar sem compactação, e selecione a pasta diretamente.
Reinicie o backend do Wallace Studio de forma segura pelo próprio app somente quando não houver tarefas ativas, para carregar `wallace_facebook_collector.py` e a nova rota. Atualize as abas do Studio e do Facebook após instalar a extensão.

## Nota para continuidade
Não altere a extensão de métricas do Instagram, sessões da mLabs ou estados de contas para depurar o novo coletor; prefira mudanças isoladas e testes com Reels públicos de exemplo.

## Atualização v1.1.0 — ranking dos mais visualizados (14/10/2026)
- Extensão em `wallace_facebook_reels_extension/` atualizada in-place; backend do Studio não foi alterado nesta versão.
- Adicionado `views-parser.js` (parser local independente, sem consulta de dados a APIs).
- Painel mostra contagem de Reels encontrados, ranking descrescente por views, filtros de views e título, links para revisão, botão para rolar uma tela, selecionar Top 5/10/20/50, minimizar/expandir.
- Catálogo acompanha até 1500 permalinks carregados na página durante a sessão; seleção permanece limitada a 100 Reels por lote.
- Ao navegar a outra página de Reels na mesma aba, o catálogo é reiniciado para não misturar fontes.
- Nenhuma promessa de ranking global; metrificações abreviadas e dados visíveis podem ser aproximados e incompletos.
- Backup completo da v1.0 em `backup_facebook_collector_v1_0_20261014_151740`.
- ZIP preservado da v1.0; novo `Wallace_Facebook_Reels_Collector_v1.1.zip`.
- Teste Playwright novo: `tests_wallace/facebook_collector_rank_e2e.js` PASS (ordenacao, filtros, Top, importação, resultados dinâmicos, minimização).
- Teste Playwright legado PASS; 6/6 testes Python existentes PASS; checagem de sintaxe de JS PASS.
- Para ativar: Edge `edge://extensions` -> botão Recarregar da extensão -> atualizar a aba do Facebook (F5). Sem reinício do Wallace Studio nesta atualização.
