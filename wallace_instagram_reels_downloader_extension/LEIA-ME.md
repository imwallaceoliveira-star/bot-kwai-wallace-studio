# Wallace Reels · ordenar e baixar

Extensão local para Edge e Chrome. Lê os Reels carregados na página atual do Instagram, permite ordenar pelos números visíveis (visualizações, curtidas e comentários) e salva os MP4s diretos que o player expõe no computador.

## Instalar no Edge

1. Abra `edge://extensions`.
2. Ative **Modo de desenvolvedor**.
3. Clique **Carregar sem compactação**.
4. Selecione a pasta `wallace_instagram_reels_downloader_extension`.
5. Recarregue a aba do Instagram e fixe o ícone **Wallace Reels** na barra do Edge.

No Chrome, use `chrome://extensions` e os mesmos passos.

## Usar

1. Abra um perfil do Instagram e a aba **Reels**. Role a página normalmente para carregar mais publicações; o botão também percorre a página atual algumas vezes.
2. Abra a extensão e clique **Ler Reels desta página**.
3. Ordene por **Mais vistos**, **Mais curtidos**, **Mais comentados**, **Mais recentes** ou **Mais antigos**.
4. Marque os Reels desejados. **Selecionar MP4s diretos** marca somente os que o player disponibilizou como arquivo MP4.
5. Clique **Baixar selecionados no PC**. Os arquivos vão para `Downloads/Wallace Studio Reels/@perfil/`.
6. Se quiser mandar só os metadados para o Explorar, clique **Enviar ao Explorar do Studio 65**. Isso não inicia downloads, renderização ou publicação; o envio ao mLabs continua sendo uma ação separada no Studio.

## Limites reais

- A extensão lê somente elementos e contagens que a página carregada expõe. Reels sem número visível ficam sem métrica e aparecem depois dos que têm contagem.
- Para baixar, Instagram precisa expor ao player um link HTTPS direto terminado em `.mp4` em um domínio de mídia Instagram/Facebook. `blob:`, HLS/DASH e playlists não são arquivos MP4 diretos; a extensão os identifica como indisponíveis e não tenta contornar proteção ou recompor streaming.
- A extensão não pede nem guarda senhas, não usa API privada e não publica nem agenda.
- A integração opcional aponta para o Wallace Studio da porta `8765` (instância 65). Ela envia apenas links e metadados de Reels selecionados ao Explorar.
