# Wallace Studio · Métricas do Instagram

Esta extensão conecta o Wallace Studio ao Edge ou Chrome. Ela pode ler números públicos visíveis do Instagram para os anúncios e, na seção **Desempenho**, percorrer todos os perfis ativos do Editor em sequência. A seção grava histórico local de seguidores, publicações e visualizações visíveis de até 30 Reels recentes por perfil. Não usa API paga, endpoints privados, automação de login nem tenta resolver CAPTCHA.

## Instalar no Edge

1. Extraia esta pasta para um local permanente no computador.
2. Abra `edge://extensions` em uma nova aba.
3. Ative **Modo de desenvolvedor**.
4. Clique em **Carregar sem compactação** e selecione a pasta `wallace_instagram_metrics_extension`.
5. Volte ao Wallace Studio e atualize a página.

No Chrome, use `chrome://extensions` e siga os mesmos passos.

## Usar

Em **Criar anúncio**, escolha o formato:

- **Grade visual**: adicione as contas do Editor e clique em **Buscar métricas pelo Instagram** para ler seguidores, publicações e seguindo.
- **Lista**: adicione contas do Editor ou cole vários @/links e clique em **Capturar seguidores pela extensão**. Esse modo lê somente seguidores. Você pode editar os números, revisar os preços sugeridos, ordenar e copiar a lista.

Em **Desempenho**, clique em **Sincronizar todos**. A extensão usa os perfis ativos já cadastrados no Editor, sem importação manual, e lê uma conta por vez. A lista não é limitada aos 30 perfis do criador de anúncios. O Studio guarda cada leitura para comparar a evolução de seguidores e visualizações.

Os dados da Lista e da Grade podem ser salvos no Studio para reutilização.

Se o Instagram pedir login, CAPTCHA ou verificação, o processo pausa. Resolva a solicitação na aba aberta e clique em **Continuar** no Studio. Se um perfil não mostrar números públicos, a extensão marca a leitura como indisponível e continua para o próximo.

Os valores só são lidos da página exibida no navegador. Alcance, salvamentos, compartilhamentos e outras métricas privadas exigem acesso autorizado aos Insights da Meta e não são fornecidos por esta leitura pública.

Seguidores só são gravados quando a página mostra um número completo. A extensão tenta ler o rótulo acessível e o tooltip associado ao contador ao passar o mouse sobre ele. Se o Instagram mostrar apenas uma abreviação (por exemplo, “1,2 mi”) sem revelar o valor completo nesses elementos visíveis, ela deixa o campo sem número e informa o motivo; não converte um valor arredondado em uma contagem exata.
