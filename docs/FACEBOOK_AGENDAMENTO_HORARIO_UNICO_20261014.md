# Correção — Facebook Página / horários únicos

Data: 14/10/2026.

## Diagnóstico confirmado

Na rotina `wallace_mlabs.py::_enqueue_auto_pipeline_batches` o Studio dividia automaticamente os horários de Páginas Facebook entre 09:00 e 22:00 conforme `facebook_daily_limit`, apesar da intenção do operador ser programar vários Reels no mesmo horário.

O banco local `studio_mlabs/queue.sqlite3` (inspeção somente leitura) mostrou uma Página "Coronel jesuino reels" com lote de 10 Reels em 14/10/2026 e horários 09:00, 10:27, 11:53, 13:20, 14:47, 16:13, 17:40, 19:07, 20:33, 22:00. Os itens desse lote constam como "Agendado na mLabs". Outros lotes de 15, 16 e 17/10 também continham horários distribuídos.

## Correção no código

- Cestas > Produção mLabs: campo `Horário único de todos os Reels por dia (Facebook)`, inicializado em 09:00 e ajustável pelo usuário.
- Frontend envia `facebook_publish_time` com `facebook_daily_limit`.
- Backend `wallace_onlypult_flow.py` valida o horário HH:MM e o preserva no dicionário `auto_schedule`.
- Backend `wallace_mlabs.py` agora gera todos os slots de cada dia da Página usando o MESMO horário, em vez de interpolar entre 09h e 22h.
- Agendamento manual de Página na mLabs inicia no modo `Todos no mesmo horário` (a opção Distribuir continua disponível apenas se escolhida explicitamente).
- Reagendamentos internos de lotes locais ainda pendentes preservam a hora original de cada item, portanto novos lotes simultâneos preservam a simultaneidade ao mover para outro dia.
- Nenhum lote já enviado à mLabs foi alterado no banco ou remotamente.

## Testes

- Python py_compile: OK
- Testes direcionados: 3/3 (10 Reels no mesmo horário, 14 Reels repartidos por dia porém mesmo horário, HH:MM inválido)
- Suite regressão mLabs / Esteira: 30/30
- npm run build: TypeScript + Vite concluído com código 0

## Ativação

O backend Python que já estava rodando não é recarregado automaticamente. Reinicie o Wallace Studio pela rotina segura de reinício do próprio app SOMENTE quando downloads, edições ou publicações ativas não estiverem em andamento; após isso, atualize a aba para mostrar os controles novos.

Para agendamentos já enviados à mLabs, conferir/remarcar na própria mLabs ou solicitar trabalho específico de ajuste; não basta modificar o banco local.

Backup das quatro fontes antigas: `backup_facebook_same_time_20261014_154032`.
