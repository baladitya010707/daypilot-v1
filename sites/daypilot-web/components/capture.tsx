'use client';
import { useEffect, useRef, useState } from 'react';
import { Mic, Square, Type, ArrowRight, Plus, Trash2, LoaderCircle } from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import { Dialog } from './ui';
import { TaskFields, blankTask } from './task-editor';
import { api } from '../lib/api';
import { toInstant, localInput, type DraftTask, type Extraction, type TaskCreate } from '../lib/model';
type SpeechResult={isFinal:boolean;0:{transcript:string}};
type SpeechEvent={resultIndex:number;results:{length:number;[n:number]:SpeechResult}};
type Recognition={lang:string;continuous:boolean;interimResults:boolean;onstart:(()=>void)|null;onresult:((e:SpeechEvent)=>void)|null;onerror:((e:{error:string})=>void)|null;onend:(()=>void)|null;start:()=>void;stop:()=>void;abort:()=>void};
type SpeechWindow=Window & {SpeechRecognition?:new()=>Recognition;webkitSpeechRecognition?:new()=>Recognition};
type Review={task:TaskCreate;reminder:string;enabled:boolean;warnings:string[]};
export default function Capture({date,zone,language,onClose,onSaved,startVoice=false}:{date:string;zone:string;language:string;onClose:()=>void;onSaved:()=>void;startVoice?:boolean}){
 const [stage,setStage]=useState<'capture'|'review'>('capture');
 const [voice,setVoice]=useState<'idle'|'requesting'|'listening'>('idle');
 const [text,setText]=useState('');const [message,setMessage]=useState('');const [busy,setBusy]=useState(false);
 const [drafts,setDrafts]=useState<Review[]>([]);const [warnings,setWarnings]=useState<string[]>([]);
 const rec=useRef<Recognition|null>(null);const transcript=useRef('');const key=useRef('');const lastPayload=useRef('');
 const reduced=useReducedMotion();const started=useRef(false);
 function stop(){rec.current?.stop();}
 function listen(){
  const C=(window as SpeechWindow).SpeechRecognition??(window as SpeechWindow).webkitSpeechRecognition;
  if(!C||!window.isSecureContext){setMessage('Voice capture is unavailable in this browser. You can type your plan below.');return;}
  if(rec.current)return;
  const r=new C();rec.current=r;r.lang=language;r.continuous=true;r.interimResults=true;transcript.current=text;setMessage('');setVoice('requesting');
  r.onstart=()=>setVoice('listening');
  r.onresult=e=>{let final='';let interim='';for(let i=e.resultIndex;i<e.results.length;i++){const part=e.results[i];if(part.isFinal)final+=part[0].transcript+' ';else interim+=part[0].transcript;}
   if(final)transcript.current=(transcript.current+' '+final).trimStart();setText((transcript.current+' '+interim).trimStart());};
  r.onerror=e=>{setMessage(e.error==='not-allowed'?'Microphone permission was denied. Type your plan or update browser permissions.':'Voice capture stopped. Your text is still available.');};
  r.onend=()=>{rec.current=null;setVoice('idle');};
  try{r.start();}catch{rec.current=null;setVoice('idle');setMessage('Could not start voice capture. Type your plan below.');}
 }
 useEffect(()=>{if(startVoice&&!started.current){started.current=true;listen();}return()=>{rec.current?.abort();rec.current=null;}; // eslint-disable-next-line react-hooks/exhaustive-deps
 },[]);
 async function extract(e:React.FormEvent){e.preventDefault();stop();setBusy(true);setMessage('');
  try{const r=await api.request<Extraction>('POST','/ai/extract-tasks',{text:text.trim(),selected_date:date});
   if(!r.data.tasks.length)throw Error('No tasks were returned. Edit your text or create a task manually.');
   setDrafts(r.data.tasks.map((d:DraftTask)=>({task:{title:d.title,plan_date:d.plan_date,description:d.description,category:d.category,priority:d.priority,scheduled_at:d.scheduled_at,due_at:d.due_at,estimated_duration_minutes:d.estimated_duration_minutes},reminder:localInput(d.suggested_remind_at,zone),enabled:false,warnings:d.warnings??[]})));
   setWarnings(r.data.warnings??[]);setStage('review');
  }catch(e){setMessage((e as Error).message);}finally{setBusy(false);}
 }
 function update(i:number,v:Partial<Review>){setDrafts(old=>old.map((d,j)=>j===i?{...d,...v}:d));}
 async function save(e:React.FormEvent){e.preventDefault();setBusy(true);setMessage('');
  try{const tasks=drafts.map(d=>{if(!d.task.title.trim())throw Error('Every task needs a title.');const at=d.enabled?toInstant(d.reminder,zone):null;if(d.enabled&&(!at||Date.parse(at)<=Date.now()))throw Error('Choose a future reminder time.');return {...d.task,...(at?{reminders:[{remind_at:at,channel:'in_app' as const}]}:{})};});
   const payload=JSON.stringify(tasks);if(payload!==lastPayload.current){key.current=crypto.randomUUID();lastPayload.current=payload;}
   await api.request('POST','/tasks/bulk',{tasks},undefined,key.current);onSaved();
  }catch(e){setMessage((e as Error).message);}finally{setBusy(false);}
 }
 return <Dialog title={stage==='capture'?'Capture your plan':'Review your tasks'} subtitle={stage==='capture'?'Speak freely or type everything you need to do.':'Nothing is saved until you confirm.'} onClose={onClose} wide>
 {stage==='capture'?<form onSubmit={extract}>
  <div className="capture-controls"><motion.button type="button" className={'mic-small '+(voice==='listening'?'recording':'')} onClick={()=>voice==='idle'?listen():stop()} whileTap={reduced?undefined:{scale:.95}} aria-label={voice==='idle'?'Start microphone':'Stop microphone'}>{voice==='idle'?<Mic size={23}/>:<Square size={20}/>}</motion.button>
   <div><strong>{voice==='listening'?'Listening now':voice==='requesting'?'Requesting microphone…':'Voice capture'}</strong><p>{voice==='listening'?'Speak naturally. Stop when you are finished.':'Tap to start. Your browser may use a speech service.'}</p></div></div>
  <label className="field-label">Your plan<textarea autoFocus value={text} maxLength={4000} onChange={e=>{setText(e.target.value);transcript.current=e.target.value;}} rows={6} placeholder="Tomorrow, submit my assignment by 10 AM and attend the club meeting at 3 PM…"/></label>
  {message&&<p role="alert" className="warning">{message}</p>}
  <div className="dialog-actions"><button className="secondary" type="button" onClick={()=>{stop();document.querySelector<HTMLTextAreaElement>('.dialog textarea')?.focus();}}><Type size={16}/> Type instead</button><span className="spacer"/><button className="primary" disabled={!text.trim()||busy||voice!=='idle'}>{busy?<LoaderCircle className="spin" size={17}/>:<>Review tasks <ArrowRight size={17}/></>}</button></div>
 </form>:<form onSubmit={save}>
  {warnings.map((w,i)=><p className="warning" key={i}>{w}</p>)}
  <div className="review-list">{drafts.map((d,i)=><motion.section key={i} className="review-card" initial={reduced?false:{opacity:0,y:6}} animate={{opacity:1,y:0}} transition={{duration:.18,delay:Math.min(i*.025,.15)}}>
   <div className="review-title"><strong>Task {i+1}</strong><button type="button" className="icon-button" aria-label={'Remove task '+(i+1)} onClick={()=>setDrafts(old=>old.filter((_,j)=>j!==i))}><Trash2 size={17}/></button></div>
   <TaskFields value={d.task} zone={zone} onChange={task=>update(i,{task})}/>
   {d.warnings.map((w,j)=><p key={j} className="warning">{w}</p>)}
   <label className="check-label"><input type="checkbox" checked={d.enabled} onChange={e=>update(i,{enabled:e.target.checked})}/> Add an in-app reminder</label>
   {d.enabled&&<label className="field-label">Reminder time<input required type="datetime-local" value={d.reminder} onChange={e=>update(i,{reminder:e.target.value})}/></label>}
  </motion.section>)}</div>
  <button className="secondary" type="button" disabled={drafts.length>=30} onClick={()=>setDrafts(old=>[...old,{task:blankTask(date),reminder:'',enabled:false,warnings:[]}])}><Plus size={16}/> Add task</button>
  {message&&<p role="alert" className="error">{message}</p>}
  <div className="dialog-actions"><button type="button" className="secondary" onClick={()=>setStage('capture')}>Back to text</button><span className="spacer"/><button className="primary" disabled={busy||!drafts.length}>{busy?'Saving…':'Confirm and save'}</button></div>
 </form>}
 </Dialog>;
}

