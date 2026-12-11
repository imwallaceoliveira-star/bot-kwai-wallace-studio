import {IconCheck, IconChevronRight, IconFilm, IconImage, IconShield, IconSliders, IconUsers, IconX} from './StudioIcons';
import ReelStylePicker, {type ReelStyle} from './ReelStylePicker';
import {defaultViralHeaderSettings, type ViralHeaderSettings} from './viral-header-settings';

type Profile={
 id:string;name:string;handle:string;bio?:string;search_keyword?:string;platform?:'instagram'|'facebook_page';identity_mode?:'template'|'raw_clippers';
 reel_style?:ReelStyle;viral_header_settings?:ViralHeaderSettings;headline_length_limit?:number|null;theme:string;phrase_enabled:boolean;verified:boolean;watermark:boolean;
 template?:string;avatar?:string;background?:string;background_style?:string;background_start?:string;background_end?:string;
 background_opacity?:number;background_blur?:number;background_shade?:number;identity_logo_scale?:number;identity_name_scale?:number;
 identity_handle_scale?:number;identity_verified_scale?:number;footer_subtitle_enabled?:boolean;footer_subtitle_text?:string;
 footer_subtitle_size?:'small'|'medium';footer_subtitle_offset_y?:number;footer_subtitle_align?:'left'|'center';video_tint_strength?:number;
};

const assetName=(value?:string)=>value?.split(/[\\/]/).filter(Boolean).pop()||'';

export default function EditorTemplateSettings({profile,headlines,dirty,disabled,preview,previewBusy,previewError,onChange,onHeadlinesChange,onSave,onPickAsset,onClearAsset,onVideos}:{
 profile:Profile;headlines:string;dirty:boolean;disabled:boolean;preview:string;previewBusy:boolean;previewError:string;
 onChange:(values:Partial<Profile>)=>void;onHeadlinesChange:(value:string)=>void;onSave:()=>void;
 onPickAsset:(kind:'avatar'|'template'|'background')=>void;onClearAsset:(kind:'template'|'background')=>void;onVideos:()=>void;
}){
 const style=profile.reel_style||'standard';
 const viralSettings=profile.viral_header_settings||defaultViralHeaderSettings();
 const setViralNumber=(key:Exclude<keyof ViralHeaderSettings,'background_mode'|'font_family'>,value:number)=>onChange({viral_header_settings:{...viralSettings,[key]:value}});
 const numberControl=(key:Exclude<keyof ViralHeaderSettings,'background_mode'|'font_family'>,label:string,min:number,max:number,step=1,suffix='')=><label className="field-label viral-header-number" key={key}>{label}<span>{viralSettings[key]}{suffix}</span><input type="range" min={min} max={max} step={step} value={viralSettings[key]} disabled={disabled} onChange={event=>setViralNumber(key,Number(event.target.value))}/></label>;
 const setNumber=(key:'identity_logo_scale'|'identity_name_scale'|'identity_handle_scale'|'identity_verified_scale'|'background_opacity'|'background_blur'|'background_shade'|'footer_subtitle_offset_y'|'video_tint_strength',value:number)=>onChange({[key]:value});
 return <div className="template-config-layout">
  <div className="template-config-main">
   <section className="white-panel template-account-card">
    <div className="template-section-heading"><span className="template-section-icon"><IconUsers size={17}/></span><div><h2>Identidade da conta</h2><p>Esses dados identificam o perfil e aparecem no template escolhido.</p></div></div>
    <div className="template-account-fields">
     <label className="field-label">Nome no Studio<input value={profile.name} maxLength={60} disabled={disabled} onChange={event=>onChange({name:event.target.value})} placeholder="Ex.: Maria do Bairro"/></label>
     <label className="field-label">{profile.platform==='facebook_page'?'Nome da Página':'@ do Instagram'}<input value={profile.handle} maxLength={60} disabled={disabled} onChange={event=>onChange({handle:event.target.value})} placeholder={profile.platform==='facebook_page'?'Minha Página':'@meuperfil'}/></label>
     <label className="field-label template-bio-field">Palavra-chave para buscar no Explorar<input value={profile.search_keyword||''} maxLength={200} disabled={disabled} onChange={event=>onChange({search_keyword:event.target.value})} placeholder="Ex.: cenas de novela, personagem ou assunto"/><small>Usada como sugestão em buscas e lotes iniciados de qualquer tela. Você ainda pode editar a busca antes de iniciar.</small></label>
     <label className="field-label">Rede social<select value={profile.platform||'instagram'} disabled={disabled} onChange={event=>onChange({platform:event.target.value as 'instagram'|'facebook_page',identity_mode:event.target.value==='facebook_page'&&profile.identity_mode==='raw_clippers'?'template':profile.identity_mode})}><option value="instagram">Instagram</option><option value="facebook_page">Página do Facebook</option></select></label>
     {profile.platform!=='facebook_page'&&<label className="field-label template-bio-field">Bio do Instagram<textarea value={profile.bio||''} maxLength={150} disabled={disabled} onChange={event=>onChange({bio:event.target.value})} placeholder="Bio que será aplicada ao Instagram ao montar este perfil"/><small>{(profile.bio||'').length}/150 caracteres</small></label>}
    </div>
    <div className="template-mode-row"><div><strong>Como este perfil será editado?</strong><small>Você pode usar identidade visual ou manter o vídeo original.</small></div><div className="template-mode-options" role="group" aria-label="Modo de edição"><button type="button" className="selected" aria-pressed="true"><IconShield size={15}/>Com template</button><button type="button" disabled={disabled||profile.platform==='facebook_page'} onClick={()=>onChange({identity_mode:'raw_clippers'})} title={profile.platform==='facebook_page'?'Vídeo sem identidade disponível apenas para Instagram':''}>Vídeo sem identidade</button></div></div>
   </section>

   <section className="white-panel template-style-card-panel">
    <div className="template-section-heading"><span className="template-section-icon"><IconFilm size={17}/></span><div><h2>Modelo do Reel</h2><p>Escolha o formato que será reaproveitado nos vídeos deste perfil.</p></div></div>
    <ReelStylePicker value={style} onChange={reel_style=>onChange({reel_style,phrase_enabled:reel_style==='original'?false:profile.phrase_enabled})}/>
    {style==='viral_header'&&<section className="viral-header-controls" aria-label="Ajustes do Cabeçalho Viral">
     <div className="viral-header-controls-heading"><div><strong>Ajustes do Cabeçalho Viral</strong><small>Salvos apenas neste perfil; a prévia e a exportação usam o mesmo enquadramento.</small></div><button type="button" className="button secondary" disabled={disabled} onClick={()=>onChange({viral_header_settings:defaultViralHeaderSettings()})}>Restaurar padrão</button></div>
     <div className="template-background-controls">
      <label className="field-label">Fundo do cabeçalho<select value={viralSettings.background_mode} disabled={disabled} onChange={event=>onChange({viral_header_settings:{...viralSettings,background_mode:event.target.value as ViralHeaderSettings['background_mode']}})}><option value="solid">Preto sólido</option><option value="video_dark">Vídeo escurecido</option></select></label>
      <label className="field-label">Fonte<select value={viralSettings.font_family} disabled={disabled} onChange={event=>onChange({viral_header_settings:{...viralSettings,font_family:event.target.value as ViralHeaderSettings['font_family']}})}><option value="arial">Arial</option><option value="inter">Inter</option><option value="montserrat">Montserrat</option></select></label>
      <label className="field-label">Cor da headline<input type="color" value={viralSettings.headline_color} disabled={disabled} onChange={event=>onChange({viral_header_settings:{...viralSettings,headline_color:event.target.value}})}/></label>
     </div>
     <div className="template-range-grid viral-header-range-grid">
      {numberControl('header_height','Altura do cabeçalho',300,1200,10,' px')}
      {numberControl('background_opacity','Escurecimento do vídeo',0,100,1,'%')}
      {numberControl('logo_diameter','Diâmetro da logo',40,400,2,' px')}
      {numberControl('logo_border','Contorno da logo',0,20,1,' px')}
      {numberControl('identity_gap','Espaço entre logo e nome',0,120,1,' px')}
      {numberControl('identity_group_x','Mover grupo para os lados',-400,400,1,' px')}
      {numberControl('identity_group_y','Mover grupo para cima/baixo',-300,300,1,' px')}
      {numberControl('logo_x','Ajuste horizontal da logo',-300,300,1,' px')}
      {numberControl('logo_y','Altura da logo',0,600,1,' px')}
      {numberControl('name_size','Tamanho do nome',16,120,1,' px')}
      {numberControl('name_x','Ajuste horizontal do nome',-400,400,1,' px')}
      {numberControl('name_y','Ajuste vertical do nome',-300,300,1,' px')}
      {numberControl('headline_size','Tamanho da headline',20,110,1,' px')}
      {numberControl('headline_weight','Peso da headline',400,700,100)}
      {numberControl('headline_x','Mover headline para os lados',-500,500,1,' px')}
      {numberControl('headline_y','Altura da headline',0,580,1,' px')}
      {numberControl('headline_max_width','Largura máxima do texto',200,1060,5,' px')}
      {numberControl('headline_letter_spacing','Espaço entre letras',-4,8,.5,' px')}
      {numberControl('headline_line_height','Espaço entre linhas',.8,2,.05,'×')}
     </div>
    </section>}
    {style!=='original'&&<div className="template-copy-fields">
     <label className="field-label">Comprimento máximo da headline<select value={profile.headline_length_limit?([60,80,100,120].includes(profile.headline_length_limit)?String(profile.headline_length_limit):'custom'):'none'} disabled={disabled} onChange={event=>{const value=event.target.value;onChange({headline_length_limit:value==='none'?null:value==='custom'?(profile.headline_length_limit||150):Number(value)});}}><option value="none">Até 280 caracteres</option><option value="60">60 caracteres</option><option value="80">80 caracteres</option><option value="100">100 caracteres</option><option value="120">120 caracteres</option><option value="custom">Personalizado</option></select></label>
     {profile.headline_length_limit&&!([60,80,100,120].includes(profile.headline_length_limit))&&<label className="field-label">Limite personalizado<input type="number" min="1" max="280" value={profile.headline_length_limit} disabled={disabled} onChange={event=>onChange({headline_length_limit:Number(event.target.value)})}/></label>}
     <label className="field-label">Headline padrão<textarea rows={3} maxLength={profile.headline_length_limit||280} value={headlines} disabled={disabled||!profile.phrase_enabled} onChange={event=>onHeadlinesChange(event.target.value)} placeholder="Escreva a frase que acompanha os vídeos deste perfil"/></label>
     <small>{headlines.length}/{profile.headline_length_limit||280} caracteres.</small>
     <label className="template-check"><input type="checkbox" checked={profile.phrase_enabled} disabled={disabled} onChange={event=>onChange({phrase_enabled:event.target.checked})}/><span><strong>Usar headline padrão</strong><small>Você pode substituir a frase em vídeos específicos na etapa de edição.</small></span></label>
    </div>}
   </section>

   {style!=='original'&&<section className={'white-panel template-appearance-card'+(style==='viral_header'?' viral-header-appearance':'')}>
    <div className="template-section-heading"><span className="template-section-icon"><IconSliders size={17}/></span><div><h2>{style==='viral_header'?'Logo do perfil':'Aparência e marca'}</h2><p>{style==='viral_header'?'Escolha a foto circular que será usada no Cabeçalho Viral.':'Organize logo, fundo, cores e elementos que ficam sobre o vídeo.'}</p></div></div>
    <div className="template-theme-picker" role="group" aria-label="Tema do template"><button type="button" className={profile.theme==='white'?'selected':''} aria-pressed={profile.theme==='white'} onClick={()=>onChange({theme:'white'})}><span className="theme-swatch light"/>Tema claro</button><button type="button" className={profile.theme==='black'?'selected':''} aria-pressed={profile.theme==='black'} onClick={()=>onChange({theme:'black'})}><span className="theme-swatch dark"/>Tema escuro</button></div>
    <div className="template-assets">
     <div className="template-asset"><div className="template-asset-icon"><IconShield size={17}/></div><div className="template-asset-copy"><strong>Foto da conta</strong><small>{assetName(profile.avatar)||'Adicione uma foto para compor a identidade.'}</small></div><button type="button" className="button secondary" disabled={disabled||!profile.id} onClick={()=>onPickAsset('avatar')}><IconImage size={15}/>{profile.avatar?'Trocar':'Adicionar'}</button></div>
     <div className="template-asset"><div className="template-asset-icon file"><IconImage size={17}/></div><div className="template-asset-copy"><strong>Arte PNG</strong><small>{assetName(profile.template)||'Opcional · sobreposição transparente criada no Canva.'}</small></div><button type="button" className="button secondary" disabled={disabled||!profile.id} onClick={()=>onPickAsset('template')}><IconImage size={15}/>{profile.template?'Trocar':'Adicionar'}</button>{profile.template&&<button type="button" className="template-remove-asset" aria-label="Remover arte PNG" disabled={disabled} onClick={()=>onClearAsset('template')}><IconX size={15}/></button>}</div>
    </div>
    <details className="template-advanced" open><summary>Fundo e detalhes do template</summary>
     <div className="template-background-controls"><label className="field-label">Estilo do fundo<select value={profile.background_style||'solid'} disabled={disabled} onChange={event=>onChange({background_style:event.target.value})}><option value="solid">Cor sólida</option><option value="gradient">Degradê</option><option value="photo">Foto com desfoque</option><option value="photo_gradient">Foto com degradê</option></select></label>
      {(profile.background_style==='photo'||profile.background_style==='photo_gradient')&&<div className="template-background-asset"><span>{assetName(profile.background)||'Nenhuma imagem de fundo'}</span><div><button type="button" className="button secondary" disabled={disabled||!profile.id} onClick={()=>onPickAsset('background')}><IconImage size={15}/>{profile.background?'Trocar imagem':'Escolher imagem'}</button>{profile.background&&<button type="button" className="text-button" disabled={disabled} onClick={()=>onClearAsset('background')}>Remover</button>}</div></div>}
      <div className="template-color-row"><label>Cor principal<input type="color" value={profile.background_start||'#d8b2bd'} disabled={disabled} onChange={event=>onChange({background_start:event.target.value})}/></label><label>Cor secundária<input type="color" value={profile.background_end||'#f5e8e9'} disabled={disabled} onChange={event=>onChange({background_end:event.target.value})}/></label></div>
      <div className="template-range-grid">{([['background_opacity','Intensidade do fundo',0,70],['background_blur','Desfoque da foto',0,40],['background_shade','Sombra sobre o fundo',0,80]] as const).map(([key,label,min,max])=><label key={key}>{label}<span>{profile[key]??0}%</span><input type="range" min={min} max={max} value={profile[key]??0} disabled={disabled} onChange={event=>setNumber(key,Number(event.target.value))}/></label>)}</div>
     </div>
    </details>
    <details className="template-advanced"><summary>Posição e tamanho da identidade</summary><div className="template-range-grid">{([['identity_logo_scale','Logo',70,130],['identity_name_scale','Nome',60,160],['identity_handle_scale','@perfil',60,160],['identity_verified_scale','Selo verificado',60,160]] as const).map(([key,label,min,max])=><label key={key}>{label}<span>{profile[key]??100}%</span><input type="range" min={min} max={max} value={profile[key]??100} disabled={disabled} onChange={event=>setNumber(key,Number(event.target.value))}/></label>)}</div></details>
    <div className="template-checks-row"><label className="template-check"><input type="checkbox" checked={profile.verified} disabled={disabled} onChange={event=>onChange({verified:event.target.checked})}/><span><strong>Mostrar selo verificado</strong><small>Exibe o selo ao lado do nome.</small></span></label><label className="template-check"><input type="checkbox" checked={profile.watermark} disabled={disabled} onChange={event=>onChange({watermark:event.target.checked})}/><span><strong>Mostrar marca-d’água</strong><small>Reforça a identificação do perfil.</small></span></label></div>
    <div className="template-footer-card"><label className="template-check"><input type="checkbox" checked={!!profile.footer_subtitle_enabled} disabled={disabled} onChange={event=>onChange({footer_subtitle_enabled:event.target.checked})}/><span><strong>Texto discreto no rodapé</strong><small>Opcional · convite para assistir ou seguir.</small></span></label>{!!profile.footer_subtitle_enabled&&<><input className="template-footer-input" maxLength={120} value={profile.footer_subtitle_text||''} disabled={disabled} onChange={event=>onChange({footer_subtitle_text:event.target.value})} placeholder="Ex.: Assista completo no link da bio"/><div className="template-footer-options"><label>Tamanho<select value={profile.footer_subtitle_size||'small'} disabled={disabled} onChange={event=>onChange({footer_subtitle_size:event.target.value as 'small'|'medium'})}><option value="small">Pequeno</option><option value="medium">Médio</option></select></label><label>Alinhamento<select value={profile.footer_subtitle_align||'left'} disabled={disabled} onChange={event=>onChange({footer_subtitle_align:event.target.value as 'left'|'center'})}><option value="left">À esquerda</option><option value="center">Centralizado</option></select></label><label>Altura <span>{profile.footer_subtitle_offset_y??0}%</span><input type="range" min="-20" max="20" value={profile.footer_subtitle_offset_y??0} disabled={disabled} onChange={event=>setNumber('footer_subtitle_offset_y',Number(event.target.value))}/></label></div></>}</div>
    <div className="template-range-single"><label>Tom aplicado ao vídeo <span>{profile.video_tint_strength??6}%</span><input type="range" min="0" max="15" value={profile.video_tint_strength??6} disabled={disabled} onChange={event=>setNumber('video_tint_strength',Number(event.target.value))}/></label><small>Use 0% para não alterar as cores do vídeo.</small></div>
   </section>}
   <div className="template-save-row"><button type="button" className="button secondary" onClick={onVideos}><IconFilm size={16}/>Ir para edição de vídeo <IconChevronRight size={15}/></button><button type="button" className="button primary" disabled={disabled||!profile.name.trim()||!profile.handle.trim()||dirty===false} onClick={onSave}><IconCheck size={16}/>{disabled?'Salvando…':profile.id?'Salvar alterações':'Salvar conta e template'}</button></div>
  </div>
  <aside className="white-panel template-preview-card"><div className="template-preview-heading"><div><span>PRÉVIA AO VIVO</span><h2>{profile.name||'Sua identidade'}</h2><p>{profile.handle||'@seuperfil'} · {profile.platform==='facebook_page'?'Facebook Página':'Instagram'}</p></div><IconShield size={17}/></div><div className="template-preview-frame">{preview?<img src={preview} alt="Prévia do template desta conta"/>:<div className="template-preview-empty"><IconFilm size={24}/><strong>A prévia aparece aqui</strong><span>Preencha a conta e aguarde a atualização.</span></div>}{previewBusy&&<span className="template-preview-busy" role="status">Atualizando…</span>}</div><small className="template-preview-status">{previewError||'A prévia mostra como a identidade será aplicada ao Reel.'}</small><div className="template-preview-summary"><span>Formato<strong>9:16 · 1080 × 1920</strong></span><span>Estilo<strong>{style==='viral_header'?'Cabeçalho Viral':style==='viral'?'Perfil Viral':style==='original'?'Original':'Headline padrão'}</strong></span><span>Estado<strong className={dirty?'unsaved':''}>{dirty?'Alterações não salvas':'Configuração salva'}</strong></span></div><button type="button" className="button primary template-preview-save" disabled={disabled||!profile.name.trim()||!profile.handle.trim()||!dirty} onClick={onSave}><IconCheck size={15}/>{profile.id?'Salvar template':'Salvar conta e template'}</button></aside>
 </div>;
}
