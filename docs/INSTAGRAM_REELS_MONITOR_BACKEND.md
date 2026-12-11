# Monitor Instagram · Reels — integração com o Wallace Studio

## Estado desta implementação

A tela está conectada aos serviços e bancos já usados pelo Wallace Studio. O monitor não tem fila de publicação própria e não agenda nada ao atualizar a página. A integração foi compilada e validada com um app Flask e perfis artificiais em diretório temporário isolado.

O backend em execução na porta 8765 **não foi reiniciado** nesta entrega. Portanto, o processo atual ainda não carregou esta rota; a alteração só fica disponível no Studio depois de uma reinicialização autorizada. Nenhuma fila real foi alterada durante a validação.

## Dados reutilizados

- Perfis: `Editor.profile_catalog()`; não carrega a lista grande de fingerprints concluídos.
- Renderização e revisão: `Editor.queue_state()` e tabela existente `render_queue`.
- Cestas do Explorar: `Baskets.state()`.
- Produção mLabs: tabelas existentes `auto_pipelines`, `batches`, `items` e `access_state`.
- Preparar Lote: tabela existente `flows` do `OnlypultFlow`.
- Arquivamento: propriedade `archived` do cadastro de perfil, com `archived_at`.
- Ignorar no monitor: tabela pequena `instagram_reels_monitor_ignored` no banco mLabs existente. Isso só oculta a execução do monitor; não altera downloads, renderizações, lotes ou publicações.

## Rotas

| Método e rota | Efeito |
|---|---|
| `GET /api/instagram-reels/state` | Lê e agrega o estado persistido. Não chama sincronização que escreva estado, nem inicia downloads/renderização/publicação. |
| `POST /api/instagram-reels/ignore` | Grava o ID da execução para ocultá-la somente nesta tela. |
| `POST /api/instagram-reels/unignore` | Remove a marca de ocultação do monitor. |
| `POST /api/instagram-reels/archive` | Arquiva IDs confirmados e bloqueia perfis com downloads, renders, revisão pendente ou lotes mLabs ativos. Não apaga nem cancela conteúdo. |
| `POST /api/instagram-reels/unarchive` | Usa `Editor.manage_profile(..., 'restore-profile')` para restaurar o perfil. |

As rotas estão sujeitas ao cookie de sessão local e à proteção de POST que o app já exige (`X-Wallace-App: 1`).

## Regras de status

- `Agendado na mLabs...` e `Enviado para publicação na mLabs...` são os estados locais usados para contar itens confirmados.
- Um horário extraído de `publish_at` sem confirmação de item continua rotulado **Previsto pelo Studio**.
- Pipeline finalizado sem status por Reel aparece como **Precisa conferir**, não como agendado.
- Itens de `radar_review` mantêm a origem **Veio do Preparar Lote** e ficam em revisão enquanto `schedule_status` não confirmar o envio.
- A prévia avulsa é intencionalmente local à aba e não persiste nem envia arquivos.

## Segurança e limites da validação

- A validação usou perfis e renderizações artificiais em diretório temporário sob o workspace; o diretório foi removido ao fim do processo.
- `python -m py_compile` passou nos módulos alterados.
- `npx tsc --noEmit` passou.
- `vite build` passou e gerou o artefato de validação fora do `frontend/dist` de produção.
- Smoke isolado verificou leitura do snapshot, identificação da origem e status de revisão, ignorar/restaurar execução, bloqueio de arquivamento com fluxo ativo e persistência de arquivar/desarquivar.
- A integração ao vivo das portas 8765 e 8766 ainda não foi comprovada. Compare o campo `instance.dataRootFingerprint` retornado pelo monitor em cada instância; valores iguais indicam que ambas usam a mesma raiz de dados. O endpoint não expõe o caminho local.
- O monitor usa somente atividades que os bancos atuais registram; não inventa histórico detalhado de cada mudança de estado quando o backend não guarda essas transições.
