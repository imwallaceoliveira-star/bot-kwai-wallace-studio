# Clipadores — Troca de áudio entre dois MP4s
Data: 15/10/2026

## Ideia confirmada com o usuário
Um Reel da conta @vozessurreais apareceu no Instagram com indicação de áudio de Zé Neto & Cristiano depois de publicar um MP4 já contendo esse áudio. Isto **não prova** que todos os MP4s com a mesma gravação terão o vínculo oficial ao catálogo, nem comprova licença para reutilização. O Instagram pode reconhecer, classificar como áudio original, silenciar ou restringir.

## Implementado
- Nova etapa opcional "Trocar áudio do vídeo" na seção Clipadores.
- Na mesma conta Instagram, usuário escolhe um **MP4 principal** e um **segundo MP4** como referência de áudio.
- Botão "Gerar vídeo com áudio substituído": opera apenas localmente com FFmpeg, não publica nem agenda nada.
- Processamento preserva stream de vídeo do principal `-map 0:v:0 -c:v copy`, descarta seu áudio, incorpora trilha completa do segundo vídeo `-map 1:a:0 -c:a aac`.
- Se referência tiver menor duração, FFmpeg repete a referência; se tiver maior, corta na duração do principal.
- Sem modificação dos dois MP4s originais. Produz arquivo `*_audio_substituido.mp4` como novo item Clipadores.
- Nova prévia do áudio de referência via player local e seleção automática do MP4 novo.
- Campo de música comercial da mLabs é limpo após gerar para evitar solicitar uma segunda música acidentalmente.
- Fonte sem áudio, fonte e principal idênticos, conta errada ou duração inválida são rejeitados.
- Mídia referenciada sempre vem de arquivos já importados no mesmo perfil; não aceita caminhos/URLs arbitrários.
- A API local usada é POST `/api/clippers/publish/audio/remix`, com perfil e dois IDs locais. Não altera o fluxo da mLabs para contas com template.

## Limitações importantes
- Não separa voz, fala ou efeitos da música: substitui pela **faixa inteira** do segundo vídeo.
- Não cria vínculo à faixa de música licenciada do Instagram. Apenas troca o som da cópia. A atribuição mostrada pelo Instagram só pode ser verificada após teste real.
- Usar áudio musical protegido requer direitos/autorização pertinentes, particularmente em conta monetizada. Instagram pode mudar a classificação.
- Se a música de referência for curta, a repetição será perceptível; use preferencialmente áudio com duração suficiente.
- O processamento exige FFmpeg funcional e cópias MP4 de até 300 MB.

## Validação
- 14 testes locais de Clipadores aprovados (áudio, importação, publicação isolada).
- Teste técnico comparou frequência de áudio na cópia e confirmou que é da referência e não do principal.
- Hashes dos dois vídeos originais inalterados.
- Nenhum lote na mLabs criado nos testes.
- TypeScript + Vite produção compilado: AUDIO_CLIPPERS_BUILD_EXIT=0.
- Testes somente com mídia sintética; **não foi feita publicação no Instagram real**.

## Arquivos
- Novo `wallace_clippers_audio.py`
- Novo `tests_wallace/test_clippers_audio.py`
- Alterados `wallace_clippers_publish.py`, `frontend/src/ClippersSection.tsx`, `frontend/src/clippers.css`
- Backup anterior `backup_clippers_audio_swap_20261015_095947`

## Como validar
1. Com tarefas em andamento já concluídas, botão Reiniciar do Wallace Studio para carregar backend Python.
2. Ctrl+F5 na aba do Studio.
3. Clipadores -> @vozessurreais -> adicione os dois MP4s (principal + referência) via arrastar, ou use importados do Explorar.
4. Selecione o MP4 principal no primeiro seletor.
5. Ative "Usar áudio de outro vídeo", escolha o segundo arquivo, ouça o áudio e clique em "Gerar vídeo com áudio substituído".
6. Confira a nova prévia e selecione apenas essa cópia para eventual teste.
7. Para primeiro teste, use somente um Reel e confira no Instagram se a música foi reconhecida como faixa do catálogo ou áudio original, sem presumir resultado.

## Atualização: regra de duração e preservação de áudio (15/10/2026)
- Nova configuração no Clipadores: **Cortar no mais curto** (padrão) ou **Manter o vídeo inteiro/repetir áudio curto** (opcional).
- Regra padrão: vídeo de 15 segundos + áudio de 10 segundos => arquivo gerado de aproximadamente 10 segundos. Não repete, estica ou acelera o áudio.
- Se áudio tiver 20 segundos e vídeo tiver 15 segundos => saída com aproximadamente 15 segundos e áudio cortado.
- O cálculo é feito pela duração da trilha de áudio do MP4 de referência (ffprobe stream), não pelo tempo total do vídeo de referência.
- A trilha original do vídeo principal é sempre removida no modo Trocar áudio (FFmpeg mapeia somente 0:v:0 e 1:a:0). O MP4 principal original permanece íntegro.
- No modo recomendado e com trilha AAC, FFmpeg copia o fluxo de áudio diretamente (sem recodificar); outros formatos podem exigir conversão. A atribuição de música no Instagram continua não garantida.
- UI deixa explícito o áudio original removido, radio buttons de duração e uma explicação com exemplos 15s/10s.
- `wallace_clippers_audio.py` aceita `duration_mode=shortest|loop`; omissão usa shortest.
- Backend informa final_duration, video_trimmed, audio_trimmed, audio_looped e audio_copied no asset retornado.
- Casos testados: áudio menor, áudio maior, áudio de stream menor que vídeo de referência, repetição opcional, referência muda, modo inválido, original não alterado, nenhuma publicação mLabs.
- Backup: `backup_clippers_duration_mode_20261015_102241`.
- Não reiniciar servidor durante tarefas ativas; Ctrl+F5 após reinício seguro.

## Fechamento de testes da regra de duração
- Python: 18 testes completos de regressão passaram (FINAL_DURATION_REGRESSION_EXIT=0), incluindo áudio menor, áudio maior, trilha menor que o contêiner, repetição opcional, referência muda e isolamento mLabs.
- Frontend: TypeScript + Vite compilado (DURATION_BUILD_EXIT=0).
- Aplicação em execução NÃO foi reiniciada: Editor com exportações na fila, mLabs executando trabalho. Rota do áudio retorna HTTP 404 até reinício seguro.
