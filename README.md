# Wallace Studio — Bot Kwai

Aplicativo local para organizar coleta e downloads públicos do Kwai e apoiar a produção de vídeos curtos. O projeto também reúne módulos do Wallace Studio para edição, preparação de lotes, extensões de navegador e publicação assistida.

## Estrutura

- `wallace_web.py` e módulos `wallace_*.py`: backend e recursos do Studio.
- `frontend/`: interface React, TypeScript e Vite.
- `templates/` e `static/`: interface web clássica e arquivos estáticos.
- `wallace_*_extension/`: extensões opcionais para Chrome/Edge.
- `docs/` e arquivos `LEIA-ME`: notas de arquitetura e operação.

## Desenvolvimento local

Requisitos: Python, Node.js/npm e FFmpeg/ffprobe para os fluxos de edição e exportação.

1. Crie e ative um ambiente virtual Python.
2. Instale as dependências com `pip install -r requirements-wallace.txt`.
3. Instale as dependências da interface em `frontend/` com `npm ci`.
4. Inicie a interface com `npm run dev` dentro de `frontend/`.
5. Em outro terminal, inicie o backend com `python wallace_web.py`.

Para uso local sem desenvolvimento do frontend, consulte `LEIA-ME Wallace App.md` e `WALLACE_STUDIO.md`. O atalho `Iniciar Wallace App.bat` inicia a versão configurada nesta máquina.

## Dados locais e credenciais

O aplicativo trabalha com downloads, sessões de navegador, configurações e bancos de dados locais. Esses arquivos são ignorados pelo Git. Cada desenvolvedor deve configurar suas próprias contas e caminhos locais; não compartilhe tokens, cookies ou perfis do navegador.
