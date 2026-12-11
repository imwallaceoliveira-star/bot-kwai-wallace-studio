# Wallace Studio · MP4 direto

Extensão Manifest V3 para Chromium (Chrome/Edge). Ela detecta somente URLs de arquivos `.mp4` diretos expostas pelo elemento `<video>` ou por links da página. A checagem de tipo e tamanho usa uma requisição `HEAD` anônima, sem cookies. O download concluído vai para `Downloads/Wallace Studio Imports` e o caminho é enviado à instância local escolhida do Wallace Studio, que cria e abre um projeto no Cortador Inteligente.

## Instalar no Chrome ou Edge

1. Extraia a pasta `wallace_scene_cutter_extension` para um local permanente.
2. Abra `chrome://extensions` ou `edge://extensions`.
3. Ative **Modo do desenvolvedor** e clique em **Carregar sem compactação**.
4. Selecione esta pasta. Fixe a extensão na barra do navegador.
5. Deixe aberta no mesmo navegador a instância do Studio escolhida (8765 ou 8766). Depois de instalar ou atualizar a extensão, atualize a aba do Studio uma vez para ativar a ponte.
6. Na página que oferece o MP4 direto, clique na extensão, procure o arquivo, escolha a instância e clique em **Baixar e abrir no Cortador**. O navegador solicitará uma permissão temporária para verificar aquele domínio.

## O que é aceito

- Um endereço `http`/`https` cujo caminho termine em `.mp4`.
- A checagem anônima confirma `video/mp4` ou `application/octet-stream`.
- Arquivos de até 20 GB. O Cortador também verifica duração e formato com FFprobe.

Não lê requisições de rede, não extrai playlists/segmentos HLS ou DASH, não aceita `blob:` e não contorna login, DRM ou outras proteções. Se o player não expuser um MP4 direto, a extensão informará que não encontrou uma fonte compatível. Use apenas material que você tem autorização para baixar.

## Arquivos e integração

- `popup.*`: seleção do MP4 e da instância 8765/8766.
- `background.js`: checagem anônima, download do navegador e handoff após conclusão.
- `studio-bridge.js`: entrega local à aba do Wallace Studio selecionada.
- O Studio valida que o arquivo veio da pasta `Downloads/Wallace Studio Imports` antes de criar o projeto.

O código Python atualizado precisa ser carregado pelo processo do Studio antes de a rota de importação ficar disponível. Esta entrega não reinicia nenhum processo, não toca filas e não altera a sessão do outro Studio.
