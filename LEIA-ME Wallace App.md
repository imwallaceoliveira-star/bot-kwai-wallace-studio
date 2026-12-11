# Wallace Studio 4.2

## Publicação mLabs — 5 Reels por perfil

Depois de baixar e editar os vídeos, o Editor mostra **Enviar 5 Reels para Publicação mLabs** quando as cinco exportações do lote terminam. O publicador recebe o perfil e os arquivos. Também é possível abrir **Publicação mLabs** diretamente e escolher uma pasta que contenha exatamente cinco MP4.

Escolha **Publicar os 5 agora** para enviar imediatamente, sem preencher data ou horário. Para agendar, escolha um horário único ou distribua os cinco horários. O Studio abre um Chrome normal com uma pasta de navegação persistente e exclusiva para cada perfil do Editor. Na primeira execução dessa conta, entre na mLabs nesse Chrome, selecione o perfil Instagram correspondente, marque apenas Reels e aplique a **Assinatura** salva na mLabs. Confirme no Studio para iniciar. Se surgir CAPTCHA, resolva-o manualmente; o Studio não tenta resolvê-lo.

O navegador preserva a sessão entre lotes. Se o login vencer ou a seleção do perfil não puder ser conferida, o Studio pede nova conferência. No primeiro lote de cada conta, ele pausa depois do primeiro agendamento para você conferir o calendário antes de seguir com os outros quatro. O resultado de cada vídeo fica registrado; resultados incertos precisam ser conferidos no calendário antes de reenviar. O agendamento depende do Chrome instalado e da interface atual da mLabs.

Abra **Iniciar Wallace App.bat**. A interface React roda no navegador e o Python trabalha neste computador. Não precisa instalar Node para usar nem publicar em hospedagem. A versão clássica continua em seu atalho separado.

## Editor de Reels

1. Entre em **Editor de Reels → Identidade**. Preencha nome e @, escolha fundo branco ou preto e escreva uma headline por linha. Salve e escolha uma foto local.
2. Opcionalmente, use um PNG do Canva com foto/nome prontos e espaço vazio para a headline. O PNG é ajustado para 1080 × 1920. O quadro do vídeo é quadrado, 1080 × 1080, começando na coordenada vertical 550. O editor abre essa área no PNG e adiciona headline e @. Para usar outras proporções de quadro, será necessário ampliar esta versão.
3. Em **Vídeos e recorte**, escolha arquivos locais ou traga os downloads concluídos do lote atual. Marque os vídeos desejados. Clique em um nome para ajustar aquele item.
4. Corte as quatro bordas por porcentagem. Escolha mostrar tudo ou preencher o quadro; no preenchimento, ajuste a posição horizontal/vertical. Pode aplicar o recorte aos selecionados.
5. **Gerar prévia** renderiza o primeiro quadro com o template real. O player ao lado reproduz o original. Uma headline opcional por vídeo substitui a frase automática naquele item.
6. Em **Exportar lote**, escolha pasta e subpasta. A ordem de seleção define a ordem de renderização. O resultado é MP4 H.264, 1080 × 1920, 30 fps, com áudio quando o original o contém. Nenhum original é sobrescrito.

Cada perfil tem contador independente. Vídeos 1–10 usam a primeira frase, 11–20 a segunda, e assim por diante; ao acabar a lista, ela recomeça. O contador persiste entre lotes e reinícios. Apenas exportações únicas concluídas contam; falhas, cancelamentos e reexportações do mesmo arquivo não avançam. A identificação usa o SHA-256 do arquivo inteiro; outra edição/recodificação do mesmo conteúdo é um arquivo diferente. A primeira frase atribuída a uma exportação permanece na reexportação automática.

Perfis, imagens de identidade e o registro das exportações ficam em `studio_editor`. Os vídeos de trabalho ficam apenas referenciados na sessão; não são copiados para uma biblioteca. Ao reiniciar o Python, adicione novamente os arquivos locais. Durante a mesma aba, navegar entre seções mantém a seleção e os recortes. Recarregar a página perde os ajustes ainda não exportados.

### Bordas e cenas automáticas

Em **Vídeos e recorte**, escolha um vídeo e use **Ferramentas automáticas**.

- **Detectar bordas**: compara cinco amostras do vídeo para sugerir faixas pretas/brancas uniformes. Clique em Aplicar sugestão e gere a prévia do template. Cenas escuras, layouts variáveis e faixas com textos podem exigir ajuste manual. A análise não remove legendas sobre o conteúdo.
- **Sugerir trechos**: escolha duração máxima, mínimo desejado e sensibilidade. A análise prefere a última mudança visual adequada antes do limite; se não encontrar, corta pela duração e identifica isso na lista. O mínimo é uma preferência: uma sobra curta pode permanecer quando os limites não permitem redistribuir.
- Confira os intervalos, ajuste início/fim em segundos e use **Ouvir/ver**. A detecção visual não interpreta o sentido de uma fala e não mede potencial viral.
- **Adicionar trechos ao lote**: cria referências locais aos intervalos e seleciona esses trechos para exportação. Não duplica os arquivos originais. Os trechos herdam o recorte atual; cada intervalo tem identificação estável, conta como uma exportação única por perfil e mantém a headline ao repetir o mesmo intervalo.

A análise pode ser cancelada no rodapé. Limites: até duas horas por vídeo para detecção de cenas, até 200 trechos por operação e máximo configurável de 1 a 600 segundos. As sugestões e referências aos trechos duram a sessão; exporte antes de encerrar o Python.

FFmpeg e ffprobe precisam estar instalados e disponíveis no PATH ou na pasta `C:/ffmpeg/.../bin`. A exportação usa CPU local; o tamanho e o tempo dependem dos vídeos.

## Busca nas redes — Kwai e Dailymotion

O Kwai continua com o mesmo coletor e downloader. O adaptador Dailymotion é independente.

Em Explorar, escolha Kwai ou Dailymotion, digite uma palavra-chave ou identificador do canal e busque. Ambos usam acesso público gratuito, sem chave de API ou login. No Dailymotion, use o identificador presente na URL do canal; a lista do canal vem da mais recente para a mais antiga. A busca por tema usa relevância. Os filtros e a ordenação da galeria atuam sobre os vídeos carregados.

Carregar mais consulta a página seguinte e remove IDs já exibidos. As capas, datas, durações e visualizações vêm da fonte. Métricas não disponibilizadas, como curtidas no adaptador Dailymotion, aparecem como “—”. A plataforma ainda pode limitar consultas ou restringir determinados vídeos.

Importar links reconhece Kwai e Dailymotion (incluindo dai.ly). Downloads Dailymotion usam yt-dlp e FFmpeg para juntar vídeo e áudio em MP4. O limite é 1 GB; arquivos incompletos não entram no histórico. Os temporários são limpos e arquivos íntegros na mesma pasta são reconhecidos como já baixados.

Instagram, TikTok e a configuração Apify foram retirados da interface. Essas redes são rejeitadas pelo endpoint de busca. Nenhuma consulta paga é iniciada.

Validação ao vivo em 14/09/2026: busca por “novelas”, página seguinte com novos IDs, canal “edinfornet” e download completo do vídeo xb6o9iy (13 segundos, 3.593.192 bytes), seguido da conferência de duplicata. O vídeo de teste foi removido automaticamente; seus arquivos pessoais não foram usados no teste.

Fontes: [Dailymotion: consultas de catálogos públicos](https://developers.dailymotion.com/docs/browse-large-video-catalog), [yt-dlp](https://github.com/yt-dlp/yt-dlp).

## Downloads e armazenamento

Selecione capas e clique em **Baixar selecionados**. Escolha a pasta principal e opcionalmente uma subpasta por nicho/@. O app valida o MP4, usa arquivo temporário, evita repetir arquivos íntegros na mesma pasta e permite até três transferências simultâneas. O limite por arquivo é 1 GB.

Uma nova busca substitui os resultados anteriores. Carregar mais acrescenta à consulta atual. Fechar o Python elimina o catálogo da sessão. Downloads escolhidos e seu histórico permanecem em disco; a instalação preserva `wallace_library.sqlite3`, `wallace_settings.json` e seus vídeos.

O marcador da busca salva somente o termo, não todos os filtros. **Exportar CSV** exporta os metadados filtrados. Não existe garantia de catálogo completo ou de que um vídeo terá bom desempenho no Instagram.

Fechar só a aba não encerra tarefas. Use **Preferências → Encerrar Wallace Studio** quando estiver ocioso; durante uma tarefa, cancele e aguarde antes de sair.

## Desenvolvimento e validação

Python 3.11+, dependências em `requirements-wallace.txt`, FFmpeg/ffprobe para o editor. Instale com `python -m pip install -r requirements-wallace.txt`.

O frontend compilado está em `frontend/dist`. Para reconstruir: Node 22.13+, `npm ci` e `npm run build` em `frontend`.

`python -m unittest discover -s tests_wallace -v` cobre coletor, downloads, API local, autenticação, paginação, temporariedade das buscas, contador de headlines, renderização real com áudio e adaptador Dailymotion. O log de inicialização fica em `wallace_web.log`.
