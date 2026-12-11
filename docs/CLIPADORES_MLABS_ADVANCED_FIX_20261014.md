# Clipadores — correção de Configurações Avançadas na mLabs

Data: 14/10/2026.

## Evidência fornecida pelo usuário
Capturas da mLabs mostraram:
1. Compositor inicial: selecionar perfil, **Instagram Reels** em "2. Selecione canais", enviar o MP4 em "4. Mídias" e acessar **6. Configurações avançadas** depois que o vídeo carregou.
2. Dentro de Configurações Avançadas: **Configuração de áudio** → **Músicas comerciais** → campo **Buscar áudio...** → botão **Buscar** → escolher resultado.
3. **Colaborador** → campo de busca com placeholder **Ex.: @socialmlabs** → **Buscar** → escolher conta profissional.
4. Concluídas as duas etapas, clicar em **Salvar e voltar**, retornando ao compositor antes de Agendar/Publicar.

## Diagnóstico
Consulta apenas de leitura ao `studio_mlabs/queue.sqlite3`: lote do Clipadores com música e colaborador preenchidos chegou a "Concluído com falhas", Reel marcado "Falhou: Falha ao confirmar música e colaboração". A solicitação chegou ao worker; os seletores avançados anteriores não refletiam a interface real (por exemplo, buscava "Configurações de áudio" em vez de "Configuração de áudio", não clicava "Buscar", tentou "Adicionar" e salvou cada seção separadamente).

## Correções
- Reescrito `wallace_mlabs_advanced.py` com sequência das capturas.
- Busca de música usa nome/título informado; se o usuário forneceu artista e título separados por `•`, busca o título e usa o artista para restringir o resultado.
- Busca de colaborador mantém `@usuario`.
- Após busca, exige seleção inequívoca da mídia/conta (estado visual acessível ou confirmação), caso contrário bloqueia publicação.
- **Salvar e voltar** é usado uma vez após configurar as duas opções; verifica retorno à tela inicial.
- Em `wallace_mlabs_worker.py`, a seleção do canal Reels é confirmada *antes* da entrada em opções avançadas (após o MP4 estar processado).
- O worker **não reabre o composer se o retorno da tela avançada não estiver confirmado**, pois a navegação poderia descartar configurações.
- Se música ou collab forem solicitadas mas não confirmadas, a falha **pausa o lote** com motivo específico; não ignora o Reel e não clica no botão final.
- Alteração do reconhecimento de subtipo RuntimeError no status para mostrar falhas controladas.

## Limites
- **Música e Collab ainda precisam de teste na mLabs real.** As capturas não mostram como fica o resultado após clicar uma música/um colaborador. O worker usa confirmação conservadora, podendo pausar até identificar o estado real de seleção.
- Não reproduzir automaticamente a publicação ou retomar o lote antigo sem verificar a mLabs, para evitar duplicidade.
- A escolha do trecho da música depende das restrições do Instagram/mLabs.
- Ao abrir as configurações, o canal Instagram Reels e o vídeo devem estar selecionados; caso contrário o worker pausa.
- Nenhum login, sessão real, lote agendado ou Reel publicado foi alterado neste trabalho.

## Testes
- Python py_compile worker + advanced: aprovado.
- `tests_wallace/test_mlabs_advanced_flow.py`: navegador Edge headless com página de teste local simulando screenshots, cobrindo sucesso música+collab, falha de música inexistente, collab isolada e ausência de configuração; o botão Agendar nunca é clicado.
- `tests_wallace/test_clippers_publish.py`: regressão de validação e operações Clipadores.
- Testes antigos da mLabs: conferência em andamento antes da conclusão.
- Backup anterior à alteração: `backup_mlabs_advanced_20261014_184131`.

## Ativar
Quando não houver tarefas ativas no Wallace Studio, usar Reiniciar no topo do app para recarregar `wallace_mlabs_worker.py` e `wallace_mlabs_advanced.py`. Não foi realizado reinício do backend nem postagem de teste real automaticamente.

Teste de validação manual: agendar **um** Reel para um horário futuro, com música e Collab, conferir na própria mLabs se a mídia recebeu as duas opções antes da confirmação final. Se a seleção visual não for confirmada e o lote pausar, solicitar capturas do estado dos resultados para ajustar os seletores e só depois retomar.

## Resultado final da regressão
- Python unit tests: **44 testes aprovados** (mLabs original, worker, configuração avançada, Clipadores).
- Nenhum envio ou publicação real realizado durante os testes.
