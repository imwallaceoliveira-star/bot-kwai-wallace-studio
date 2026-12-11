import type {ChangeEvent} from 'react';
import './batch-edit-options.css';

/** Choices applied to every video in the lot before the render starts. */
export type BatchEditOptionsValue = {
  cutSegments: boolean;
  removeBorders: boolean;
  applyHeadline: boolean;
  applyTemplate: boolean;
};

export const DEFAULT_BATCH_EDIT_OPTIONS: BatchEditOptionsValue = {
  cutSegments: true,
  removeBorders: false,
  applyHeadline: true,
  applyTemplate: true,
};

type Props = {
  value: BatchEditOptionsValue;
  onChange: (next: BatchEditOptionsValue) => void;
  disabled?: boolean;
  compact?: boolean;
};

export default function BatchEditOptions({value,onChange,disabled=false,compact=false}:Props){
  const toggle=(key:keyof BatchEditOptionsValue)=>(event:ChangeEvent<HTMLInputElement>)=>
    onChange({...value,[key]:event.target.checked});
  return <fieldset className={'batch-edit-options'+(compact?' compact':'')} disabled={disabled}>
    <legend>Como editar este lote</legend>
    <p className="batch-edit-options-intro">Essas escolhas valem para todos os vídeos enviados agora e ficam registradas no lote.</p>
    <div className="batch-edit-options-grid">
      <label><input type="checkbox" checked={value.cutSegments} onChange={toggle('cutSegments')}/><span><strong>Cortar trechos e limitar duração</strong><small>Usa cortes planejados para vídeos longos. Desative para manter o vídeo inteiro.</small></span></label>
      <label><input type="checkbox" checked={value.removeBorders} onChange={toggle('removeBorders')}/><span><strong>Limpar bordas/legendas externas do original</strong><small>Recorta faixas e áreas externas detectadas antes de encaixar o vídeo no template.</small></span></label>
      <label><input type="checkbox" checked={value.applyHeadline} onChange={toggle('applyHeadline')}/><span><strong>Aplicar headline/legenda do Studio</strong><small>Controla o texto criado pelo perfil ou pelo lote na camada visual.</small></span></label>
      <label className="batch-edit-options-fixed"><input type="checkbox" checked disabled/><span><strong>Aplicar template do perfil</strong><small>O template do Wallace Studio será mantido neste fluxo.</small></span></label>
    </div>
    <small className="batch-edit-options-note">A limpeza recorta faixas externas detectadas no MP4 original. Texto que esteja dentro da imagem não é apagado; a headline/legenda do Studio é controlada separadamente acima.</small>
  </fieldset>;
}
