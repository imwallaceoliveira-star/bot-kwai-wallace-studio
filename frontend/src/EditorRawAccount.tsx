import {CheckCircle2, Film, Save, ArrowRight, ShieldCheck} from 'lucide-react';
import './editor-raw-account.css';

type RawProfile={
  id:string;
  name:string;
  handle:string;
  search_keyword?:string;
  identity_mode?:'template'|'raw_clippers';
};

export default function EditorRawAccount({
  profile,onChange,onSave,onTemplate,onVideos,onConnect,disabled,dirty
}:{
  profile:RawProfile;
  onChange:(values:Partial<RawProfile>)=>void;
  onSave:()=>void;
  onTemplate:()=>void;
  onVideos:()=>void;
  onConnect:()=>void;
  disabled:boolean;
  dirty:boolean;
}){
 const saved=Boolean(profile.id&&!dirty);
 const filled=Boolean(profile.name.trim()&&profile.handle.replace(/^@/,'').trim());
 return <div className="raw-account-layout">
  <section className="white-panel raw-account-main">
   <span className="raw-account-eyebrow">EDITOR DE REELS</span>
   <h2>Cadastrar conta sem identidade</h2>
   <p className="raw-account-intro">Para publicar vídeos sem template, sem logo e sem headline. Você só precisa informar o nome e o @ da conta Instagram.</p>
   <div className="raw-account-choice" role="group" aria-label="Modo de identidade">
    <button type="button" onClick={onTemplate} disabled={disabled}>Com identidade / template</button>
    <button type="button" className="selected" aria-pressed="true">Sem identidade <CheckCircle2 size={15}/></button>
   </div>
   <div className="raw-account-network">
    <Film size={23}/>
    <div><strong>Instagram Reels</strong><span>O perfil pode estar vinculado ao Facebook, mas a publicação será no Instagram.</span></div>
   </div>
   <div className="raw-account-fields">
    <label>Nome da conta no Studio
     <input type="text" aria-label="Nome da conta sem identidade" maxLength={60}
      placeholder="Ex.: Vozes Surreais" value={profile.name} disabled={disabled}
      onChange={event=>onChange({name:event.target.value})}/>
    </label>
    <label>@ do Instagram
     <input type="text" aria-label="@ do Instagram sem identidade" maxLength={60}
      placeholder="@vozessurreais" value={profile.handle} disabled={disabled}
      onChange={event=>onChange({handle:event.target.value})}/>
    </label>
    <label>Palavra-chave para buscar no Explorar
     <input type="text" aria-label="Palavra-chave para buscar no Explorar" maxLength={200}
      placeholder="Ex.: cenas de novela, personagem ou assunto" value={profile.search_keyword||''} disabled={disabled}
      onChange={event=>onChange({search_keyword:event.target.value})}/>
    </label>
   </div>
   <button type="button" className="button primary raw-account-save" onClick={onSave}
    disabled={disabled||!filled||saved}><Save size={18}/>{disabled?'Aguarde…':saved?'Conta salva':profile.id?'Salvar alterações da conta':'Salvar conta sem identidade'}</button>
   {!filled&&<p className="raw-account-guidance">Preencha os dois campos acima para liberar o salvamento.</p>}
   <p className="raw-account-guidance">Não precisa enviar foto, criar template, preencher headline ou configurar marca-d’água.</p>
   {saved&&<div className="raw-account-success" role="status">
    <div><CheckCircle2 size={20}/><strong>Conta {profile.handle} salva no Studio!</strong></div>
    <p>Agora você já pode escolher os vídeos, exportar o MP4 sem template e enviá-lo para agendamento na mLabs.</p>
    <div className="raw-account-success-actions"><button type="button" className="button secondary" onClick={onConnect}><ShieldCheck size={17}/>Conectar na mLabs</button><button type="button" className="button primary" onClick={onVideos}><Film size={17}/>Continuar para os vídeos <ArrowRight size={17}/></button></div>
   </div>}
  </section>
  <aside className="white-panel raw-account-next">
   <h3>Como funciona</h3>
   <div className="raw-account-step"><span>1</span><div><strong>Salvar a conta</strong><p>Preencha nome e @ e clique em Salvar conta sem identidade.</p></div></div>
   <div className="raw-account-step"><span>2</span><div><strong>Exportar o vídeo cru</strong><p>Selecione os vídeos e exporte sem elementos de identidade, com áudio original.</p></div></div>
   <div className="raw-account-step"><span>3</span><div><strong>Agendar na mLabs</strong><p>Escolha os horários e acompanhe o resultado na fila de Instagram · Reels.</p></div></div>
   <div className="raw-account-note"><ShieldCheck size={16}/><span>Salvar esta conta não publica nada. A conta mLabs deve estar vinculada separadamente.</span></div>
  </aside>
 </div>;
}
