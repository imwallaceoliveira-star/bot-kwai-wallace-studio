# Wallace Studio

Documentação geral do aplicativo pessoal **Wallace Studio v5.0.0**. O Studio reúne busca e preparação de vídeos, edição local de Reels, organização de perfis, acompanhamento de métricas públicas e publicação pela mLabs.

> O Wallace Studio é uma aplicação local para uso pessoal. A interface roda no navegador, mas o backend e os arquivos ficam no computador do usuário. Ele não é um serviço hospedado nem um SaaS multiusuário.

## Visão geral

O fluxo de trabalho principal é:

1. Encontrar vídeos no **Explorar**, por palavra-chave ou perfil.
2. Separar resultados em abas de busca independentes e escolher os vídeos.
3. Baixar os arquivos para uma pasta, opcionalmente identificada por nicho ou perfil.
4. Ajustar identidade, enquadramento e headline no **Editor de Reels**.
5. Exportar os MP4 localmente e encaminhar o lote para a publicação ou agenda da mLabs.

O Studio também tem áreas para acompanhar desempenho do Instagram, preparar anúncios de páginas, editar clipes de podcasts/vídeos longos e organizar o calendário de publicação.

## Seções do aplicativo

| Seção | Para que serve |
|---|---|
| **Visão geral** | Resumo do estado e das atividades do Studio. |
| **Desempenho** | Consulta, por meio da extensão, dados públicos visíveis de perfis e Reels do Instagram e mantém histórico local para comparação. |
| **Explorar** | Busca e organização de vídeos do Kwai e Dailymotion; também recebe dados/importações do Instagram pela extensão quando disponíveis. |
| **Remodelador** | Ajuda a observar referências do Explorar e organizar ideias para uma identidade própria. |
| **Importar links** | Recebe links públicos compatíveis para resolução e download. |
| **Downloads** | Acompanha downloads, lotes e arquivos concluídos. Permite preparar downloads em pastas/subpastas. |
| **Podcast Lab** | Busca/importa vídeos compatíveis, seleciona trechos e prepara cortes para o Editor de Reels. |
| **Editor de Reels** | Aplica identidade visual, recorte, headline, selo e marca d’água; permite pré-visualizar e exportar lotes. |
| **Publicação mLabs** | Abre o fluxo de publicação/agendamento, organiza lotes por perfil e mostra atividades e resultados. |
| **Calendário** | Exibe informações de agenda e atalhos relacionados aos perfis e à mLabs. |
| **Criar anúncio** | Monta anúncios de páginas em formato de grade ou lista, com métricas, preço e exportação de imagem. |
| **Assistente** | Área experimental opcional; só aparece quando habilitada na configuração do backend. |
| **Preferências** | Configura pastas e opções locais do Studio. |

Os nomes e recursos podem mudar conforme a versão do código e a configuração local. Módulos existentes no backend, mas ausentes da navegação, não devem ser considerados seções prontas para uso.

## Explorar e abas de busca

Cada aba do Explorar representa uma pesquisa própria: termo, modo de busca, rede, filtros, ordenação, paginação e seleção ficam separados. Assim, é possível manter uma pesquisa de um nicho aberta enquanto se inicia outra.

- As buscas públicas integradas são **Kwai** e **Dailymotion**. O acesso e os resultados dependem das próprias plataformas; não há garantia de catálogo completo.
- Os resultados e cursores ficam temporariamente na memória do backend. Fechar uma aba do Explorar encerra a área temporária daquela pesquisa; reiniciar o backend encerra as sessões de busca.
- O navegador guarda metadados das abas para ajudar a restaurar a organização. Isso não transforma os resultados em uma biblioteca permanente.
- A extensão do Instagram pode fornecer informações que estejam visíveis publicamente no navegador. Ela não substitui uma API oficial nem fornece métricas privadas de Insights.
- Filtros, seleção em lote, carregamento de mais resultados e exportação CSV ajudam a reduzir trabalho manual.

## Downloads e preparação de lotes

Os vídeos selecionados podem ser baixados para a pasta padrão ou para uma subpasta por nicho/perfil. Downloads de diferentes perfis podem ser preparados enquanto outro lote está em andamento, sujeitos aos limites e estados mostrados pelo próprio Studio.

O botão de preparação de lote pode conectar a seleção ao fluxo de edição/publicação disponível na versão instalada. Confira o perfil de destino, a pasta e os arquivos antes de iniciar. O histórico de downloads e atividades pode permanecer salvo mesmo quando os resultados temporários de busca desaparecem.

## Editor de Reels

O editor trabalha com arquivos locais e mantém os originais sem sobrescrevê-los. Em geral, o fluxo é:

1. Criar ou escolher uma identidade/perfil com nome, @, foto, fundo e opções de elementos visuais.
2. Selecionar os vídeos baixados ou arquivos locais.
3. Ajustar o enquadramento e, se necessário, aplicar sugestões locais de recorte de bordas ou divisão em trechos.
4. Opcionalmente, ativar **Subtítulo do rodapé** para incluir uma frase curta abaixo do @, com tamanho pequeno/médio, alinhamento e posição ajustáveis dentro da área segura.
5. Conferir a prévia e a headline aplicada ao vídeo.
6. Escolher a pasta de saída e exportar o lote.

A exportação é local e usa FFmpeg/ffprobe. As configurações de recorte e identidade podem ser reutilizadas nos itens selecionados, conforme os controles da tela. O contador de headlines por perfil e o registro de exportações são dados persistentes do editor.

O subtítulo do rodapé começa desativado. Seu texto inicial é “Assista completo no link da bio”; tamanho, alinhamento e posição são salvos junto à identidade. O texto é composto na mesma camada visual do @, tanto na prévia quanto no MP4 exportado, em coordenadas proporcionais ao canvas final 1080 × 1920. A posição vertical fica limitada à área segura para manter espaço livre na parte inferior do Reel.

Detecção de bordas e sugestão de cenas são ferramentas de apoio: confira o resultado visualmente. Elas não removem automaticamente legendas sobrepostas nem interpretam o contexto do vídeo.

## Extensão do Instagram

A extensão opcional fica em `wallace_instagram_metrics_extension` e pode ser carregada em modo de desenvolvedor no Edge ou Chrome. Ela lê números públicos que aparecem nas páginas abertas, como seguidores, publicações e visualizações de Reels, e envia esses dados ao Studio para Criar anúncio ou Desempenho.

Se o Instagram mostrar login, CAPTCHA ou uma verificação, a leitura pode pausar para que o usuário resolva a etapa no navegador. A extensão não tenta contornar essas verificações. Números privados, como alcance e salvamentos dos Insights, não são obtidos por essa leitura pública.

Consulte também [`wallace_instagram_metrics_extension/LEIA-ME.md`](wallace_instagram_metrics_extension/LEIA-ME.md) para os passos de instalação e uso.

## Publicação e calendário mLabs

O Studio organiza vídeos e perfis para o fluxo de publicação/agendamento pela interface da mLabs. A sessão do navegador é persistente por perfil de destino. Login, CAPTCHA, escolha de conta e conferência do calendário podem exigir ação humana.

Se o resultado de um envio ficar incerto, confira a agenda da mLabs antes de reenviar o vídeo. O comportamento pode depender de mudanças na interface da mLabs e do estado da sessão salva. Para alterações nesta área, preserve o fluxo que já está funcionando e faça mudanças pontuais.

## Arquitetura

```text
Navegador local
  └─ React + TypeScript + Vite + Tailwind CSS
       └─ HTTP local (/api/*)
            └─ Python + Flask (127.0.0.1:8765)
                 ├─ busca, downloads e filas
                 ├─ editor, renderização e ferramentas de vídeo
                 ├─ mLabs, calendário e integrações locais
                 └─ SQLite, configurações e histórico no computador
```

- **Frontend:** `frontend/src` e `frontend/dist`.
- **Backend/entrada:** `wallace_web.py`, `desktop.py` e módulos `wallace_*.py`.
- **Bibliotecas Python:** `requirements-wallace.txt`.
- **Extensão do navegador:** `wallace_instagram_metrics_extension`.
- **Testes:** `tests_wallace`.
- **Guia de operação anterior:** [`LEIA-ME Wallace App.md`](LEIA-ME%20Wallace%20App.md). Esse guia tem instruções detalhadas de fluxos específicos e pode conter observações datadas; confira o código antes de tratar qualquer detalhe como atual.

## Inicialização e desenvolvimento

### Usar o aplicativo

No Windows, abra `Iniciar Wallace App.bat`. O atalho inicia o Python e serve a interface em `127.0.0.1:8765`. O navegador acessa essa instância local; ela não deve ser exposta à rede pública sem uma arquitetura de segurança própria.

Dependências Python:

```powershell
python -m pip install -r requirements-wallace.txt
```

O FFmpeg e o ffprobe devem estar instalados e disponíveis no `PATH` ou na localização reconhecida pelo app para recursos de renderização e mídia.

### Reconstruir a interface

Requer Node.js e npm. A partir da pasta `frontend`:

```powershell
npm ci
npm run build
```

O comando de build executa a checagem TypeScript e produz os arquivos estáticos em `frontend/dist`.

### Testes

Para rodar os testes Python a partir da pasta do projeto:

```powershell
python -m unittest discover -s tests_wallace -p "test_*.py"
```

Para validar alterações no frontend, rode `npm run build` em `frontend`. Faça também uma conferência visual da seção alterada no Studio local.

## Dados locais e privacidade

O backend usa a pasta do projeto como diretório de dados padrão. Entre os arquivos e diretórios que podem existir estão:

- `wallace_library.sqlite3`: metadados/histórico da biblioteca local;
- `wallace_settings.json`: preferências, como a pasta de downloads;
- `wallace_download_history.json`: histórico de downloads;
- `downloads/`: mídia baixada, conforme a configuração;
- `studio_editor/`, `studio_mlabs/` e `studio_podcast/`: dados locais específicos desses módulos;
- `wallace_web.log`: log local do backend.

Os dados efetivamente criados dependem do uso e das opções do Studio. Algumas telas também guardam preferências ou estado temporário no armazenamento local do navegador.

**Não compartilhe** cookies, sessões do navegador, arquivos de runtime, tokens, bancos de dados ou capturas que revelem credenciais e informações pessoais. Para liberar espaço, identifique e confira os arquivos de mídia antes de apagar; não remova bancos de dados ou arquivos de sessão para limpar downloads.

## Cuidados para futuras alterações

1. Antes de editar, confira a estrutura e o fluxo atual em execução; esta documentação é um mapa, não substitui a inspeção do código.
2. Preserve módulos confirmados como estáveis, especialmente a publicação mLabs. Prefira mudanças pequenas, isoladas e verificáveis.
3. Se `wallace_web.py` mudar, reinicie o backend para carregar o código novo. O processo antigo pode continuar atendendo na porta `8765`.
4. Evite encerrar ou reiniciar processos do navegador durante tarefas ativas. A renderização e os downloads locais também podem estar em andamento.
5. Não apague backups, dados ou sessões como parte de uma limpeza sem verificar exatamente o que cada arquivo contém e qual fluxo depende dele.

---

Documento atualizado em 30/09/2026 com base na estrutura local do Wallace Studio.
