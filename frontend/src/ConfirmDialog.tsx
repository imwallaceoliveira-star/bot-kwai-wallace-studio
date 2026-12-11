import {createContext,useContext,useEffect,useRef,useState} from 'react';
import type {ReactNode} from 'react';
import {TriangleAlert,X} from 'lucide-react';
import './confirm-dialog.css';

type Options={title:string;message:string;confirmLabel?:string;danger?:boolean};
type Ask=(options:Options)=>Promise<boolean>;
const Context=createContext<Ask|null>(null);

export function useConfirm(){const ask=useContext(Context);if(!ask)throw Error('Confirmação indisponível');return ask}

export function ConfirmProvider({children}:{children:ReactNode}){
 const [options,setOptions]=useState<Options|null>(null);
 const dialog=useRef<HTMLDialogElement>(null);
 const resolve=useRef<((answer:boolean)=>void)|null>(null);
 function finish(answer:boolean){resolve.current?.(answer);resolve.current=null;setOptions(null)}
 function ask(next:Options){if(resolve.current)resolve.current(false);return new Promise<boolean>(done=>{resolve.current=done;setOptions(next)})}
 useEffect(()=>{if(options&&!dialog.current?.open)dialog.current?.showModal();if(!options&&dialog.current?.open)dialog.current.close()},[options]);
 useEffect(()=>()=>{resolve.current?.(false);resolve.current=null},[]);
 return <Context.Provider value={ask}>{children}<dialog ref={dialog} className="studio-confirm" onCancel={event=>{event.preventDefault();finish(false)}}><div className="studio-confirm-head"><span className={'studio-confirm-icon '+(options?.danger?'danger':'')}><TriangleAlert size={21}/></span><button type="button" aria-label="Fechar confirmação" onClick={()=>finish(false)}><X size={18}/></button></div><h2>{options?.title}</h2><p>{options?.message}</p><div className="studio-confirm-actions"><button type="button" className="button secondary" onClick={()=>finish(false)}>Cancelar</button><button type="button" className={'button '+(options?.danger?'studio-danger':'primary')} onClick={()=>finish(true)}>{options?.confirmLabel||'Confirmar'}</button></div></dialog></Context.Provider>;
}
