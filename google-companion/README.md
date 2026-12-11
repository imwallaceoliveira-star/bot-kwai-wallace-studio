# Wallace Studio · companheiro Google pessoal

Este pacote monta um painel móvel no Google Apps Script e uma planilha privada no seu Google Drive. Ele não hospeda o editor/renderizador Python: o notebook continua executando o Studio e envia um resumo assinado a cada minuto enquanto estiver ligado.

## Painel de operação

- Mostra downloads ativos e na fila, renderizações ativas e na fila, lotes recentes da mLabs, fluxos automáticos e falhas.
- Informa quando o último contato do notebook chegou e o espaço livre/ocupado no disco do computador.
- A entrada no painel usa somente o PIN do Apps Script. Esta tela não exibe perfis nem abre o cofre de credenciais.
- O resumo operacional não envia caminhos locais. E-mail, senha, recuperação, 2FA e notas não aparecem nesta tela.

O painel é de acompanhamento. Atualizar a página consulta o último snapshot recebido; não inicia, pausa ou altera trabalhos no notebook.

A planilha deve continuar privada no seu Drive. O PIN do painel é diferente da frase mestra do cofre e da chave de sincronização. Guarde os três no Bitwarden ou em outro gerenciador de senhas.

## Preparar o Apps Script

1. Acesse [script.google.com](https://script.google.com) com a conta Google que usará no celular e crie um projeto.
2. Substitua o conteúdo de `Code.gs` pelo arquivo deste pacote. Crie um arquivo HTML chamado `Dashboard` e cole `Dashboard.html`.
3. No seletor de funções do editor, execute `setupWallaceSheet_` uma vez e aceite as permissões de criar planilha e gatilho.
4. Na execução concluída, abra os detalhes/registro do resultado e copie `spreadsheetUrl`, `dashboardPin` e `syncSecret`. O PIN e a chave são mostrados apenas para o proprietário do script.
5. Em **Implantar → Nova implantação → Aplicativo da Web**, escolha executar como você e acesso **Qualquer pessoa**. O acesso público ao código é necessário para o notebook enviar atualizações sem OAuth; os dados da planilha só são entregues depois do PIN, e o endpoint de escrita exige assinatura HMAC e bloqueia repetição do pedido. Se sua conta não permitir essa opção, pare aqui: a integração precisará de OAuth em vez do webhook.
6. Copie o endereço terminado em `/exec`.
7. No Wallace Studio, abra **Segurança de perfis → Painel no celular**, cole `/exec` e `syncSecret`, salve e pressione **Sincronizar agora**.
8. Abra o endereço `/exec` no celular e entre com `dashboardPin`.

Ao atualizar `Code.gs` ou `Dashboard.html`, use **Implantar → Gerenciar implantações → Editar → Nova versão → Implantar**. Depois, reinicie o Wallace Studio quando não houver downloads, renderizações ou lotes mLabs ativos para o backend carregar o novo formato de agenda.

Não compartilhe a planilha, o PIN, a chave ou o URL privado. O PIN libera a leitura dos dados sincronizados; a chave autoriza escrita de snapshots no documento.

## Atualização e limites

O Studio envia um snapshot inicial ao salvar a conexão e depois tenta enviar um novo a cada minuto. Um gatilho do Apps Script, também configurado no intervalo mínimo de um minuto, marca o Studio como offline quando não recebe contato por três minutos. O horário exato dos gatilhos pode variar.

O painel não consegue buscar novas métricas diretamente no Instagram. Ele mostra os dados que o Studio já recebeu e sincronizou. Se o notebook desligar, dormir ou perder a internet, o painel passa a indicar que os dados estão desatualizados. O Apps Script gratuito tem limites de execução e chamadas que o Google pode alterar; a documentação atual indica até seis minutos por execução e quotas de gatilhos.

O backend, downloads, renderização, navegador mLabs e publicação permanecem no notebook. O painel do celular é somente para consulta nesta etapa; não exponha a porta local do Studio à internet.

## Observação sobre a frase mestra

Se esquecer a frase mestra, o Studio não consegue recuperar os registros criptografados. Se perder o banco local antes de sincronizar ou perder acesso à conta Google, também pode perder esse cofre. Use também um gerenciador de senhas independente para guardar a própria frase mestra e as credenciais mais importantes.
