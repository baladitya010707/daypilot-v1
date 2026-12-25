'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Mic, Square, Keyboard, ArrowRight, Plus, Trash2, ListChecks, CalendarDays, ChevronDown, Check } from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
import { getRecognizer, recordSession } from '../lib/record-session';
import { VoiceMeter } from './voice-meter';
import { Dialog } from './ui';
import { TaskFields, blankTask } from './task-editor';
import { changes, prepareReview, selectTarget, type Review } from '../lib/plan-review';
import { api, allTasks } from '../lib/api';
import { dayLabel, instantLabel, toInstant, type Task, type Extraction, type TaskCreate } from '../lib/model';
// Keep provider diagnostics out of the planner, including fallback responses.
function feedback(message:string){
 return /\bgemini\b/i.test(message)?'Automatic planning is limited right now. Check the tasks and times carefully.':message;
}
function originalLabel(t:Task,zone:string){
 const time=t.scheduled_at||t.due_at;
 return [t.title,dayLabel(t.plan_date,{month:'short',day:'numeric'}),time&&instantLabel(time,zone)].filter(Boolean).join(' · ');
}
function scheduleChanged(source:Task,task:TaskCreate){
 const delta=changes(source,task);
 return 'scheduled_at' in delta||'due_at' in delta||'plan_date' in delta;
}
function RecordingTime(){
 const [seconds,setSeconds]=useState(0);
 useEffect(()=>{
  const start=performance.now();
  const timer=setInterval(()=>setSeconds(Math.floor((performance.now()-start)/1000)),500);
  return ()=>clearInterval(timer);
 },[]);
 return <time>{String(Math.floor(seconds/60)).padStart(2,'0')}:{String(seconds%60).padStart(2,'0')}</time>;
}

export default function Capture({date,zone,language,onClose,onSaved,startVoice=false}:{date:string;zone:string;language:string;onClose:()=>void;onSaved:()=>void;startVoice?:boolean}){
 const [stage,setStage]=useState<'capture'|'review'>('capture');
 const [voice,setVoice]=useState<'idle'|'requesting'|'listening'|'ending'>(startVoice?'requesting':'idle');
 const [text,setText]=useState('');const [message,setMessage]=useState('');const [busy,setBusy]=useState(false);
 const [drafts,setDrafts]=useState<Review[]>([]);const [warnings,setWarnings]=useState<string[]>([]);
 const saving=useRef(false);
 const key=useRef('');const lastPayload=useRef('');
 const reduced=useReducedMotion();
 const rec=useRef<ReturnType<typeof recordSession>|null>(null);
 const output=useRef<HTMLParagraphElement>(null);
 const active=voice!=='idle';
 const listening=voice==='listening';
 const sound=useCallback(()=>rec.current?.sound(),[]);
 useEffect(()=>{
  if(output.current)output.current.scrollTop=output.current.scrollHeight;
 },[text]);
 function stop(action:'edit'|'review'){
  if(!rec.current)return;
  setVoice('ending');
  rec.current.stop(action);
 }
 function listen(){
  const C=getRecognizer();
  if(!C){setVoice('idle');setMessage('Voice capture is unavailable in this browser. You can type your plan here.');return;}
  if(rec.current||busy)return;
  setMessage('');
  setVoice('requesting');
  rec.current=recordSession(new C(),language,text,{
   ready:()=>setVoice('listening'),
   transcript:setText,
   finish(words,review,hint){
    rec.current=null;
    setVoice('idle');
    setText(words);
    setMessage(hint);
    if(review)void extract(words);
   }
  });
  rec.current.start();
 }
 useEffect(()=>{
  const timer=startVoice?setTimeout(listen,0):undefined;
  return()=>{
   clearTimeout(timer);
   rec.current?.cancel();
   rec.current=null;
  };
 // Only start automatically when the user chose Record outside the dialog.
 // eslint-disable-next-line react-hooks/exhaustive-deps
 },[]);
 async function extract(value:string){
  if(value.length>4000){setMessage('Shorten your plan to 4,000 characters or split it into two reviews.');return;}
  if(rec.current||busy||!value.trim())return;
  setBusy(true);setMessage('');
  try{const r=await api.request<Extraction>('POST','/ai/extract-tasks',{text:value.trim(),selected_date:date});
   if(!r.data.tasks.length)throw Error('Include an action with the time, such as “Call Maya at 10 AM”.');
   setDrafts(await prepareReview(r.data.tasks,value,date,zone,day=>allTasks({date:day,status:'pending'})));
   setWarnings(r.data.warnings??[]);setStage('review');
  }catch(e){setMessage(feedback((e as Error).message));}finally{setBusy(false);}
 }
 function update(i:number,v:Partial<Review>){setDrafts(old=>old.map((d,j)=>j===i?{...d,...v}:d));}
 async function save(e:React.FormEvent){
  e.preventDefault();
  if(busy||!drafts.length||saving.current)return;
  saving.current=true;
  setBusy(true);
  setMessage('');
  const saved=new Set<string>();
  try{
   const targets=new Set<string>();
   const creates:TaskCreate[]=[];
   const edits:{row:Review;before:Task;patch:Partial<TaskCreate>}[]=[];
   for(const [i,d] of drafts.entries()){
    if(d.choice?.required)throw Error('Choose a task for item '+(i+1)+'.');
    if(!d.task.title.trim())throw Error('Enter a title for task '+(i+1)+'.');
    const at=d.enabled?toInstant(d.reminder,zone):null;
    if(d.enabled&&(!at||Date.parse(at)<=Date.now()))throw Error('Choose a future reminder for task '+(i+1)+' or turn it off.');
    const task={...d.task,title:d.task.title.trim(),...(at?{reminders:[{remind_at:at,channel:'in_app' as const}]}:{})};
    if(!d.source){creates.push(task);continue;}
    if(targets.has(d.source.id))throw Error('Two changes refer to the same task. Combine them into one edit.');
    targets.add(d.source.id);
    const patch=changes(d.source,task);
    if(!Object.keys(patch).length)throw Error('No changes to “'+d.source.title+'”. Edit the task or remove it from this review.');
    edits.push({row:d,before:d.source,patch});
   }
   // Recheck the source before writing. Never convert a missing or stale update into an insert.
   for(const {before} of edits){
    const current=(await api.request<Task>('GET','/tasks/'+before.id)).data;
    if(current.updated_at!==before.updated_at||current.status!=='pending'){
     throw Error('“'+before.title+'” has changed. Go back to the text and review it again.');
    }
   }
   for(const {row,before,patch} of edits){
    await api.request('PATCH','/tasks/'+before.id,patch);
    saved.add(row.id);
   }
   if(creates.length){
    const payload=JSON.stringify(creates);
    if(payload!==lastPayload.current){key.current=crypto.randomUUID();lastPayload.current=payload;}
    await api.request('POST','/tasks/bulk',{tasks:creates},undefined,key.current);
   }
   onSaved();
  }catch(e){
   if(saved.size)setDrafts(old=>old.filter(d=>!saved.has(d.id)));
   setMessage((saved.size?'Saved '+saved.size+' updates. Only unsaved items remain. ':'')+feedback((e as Error).message));
  }finally{saving.current=false;setBusy(false);}
 }
 const processing=busy&&stage==='capture';
 const label=dayLabel(date,{weekday:'short',month:'short',day:'numeric'});
 const title=stage==='review'?'Review your plan':processing?'Shaping your plan':active?'Voice note':'Plan your day';
 const mode=processing?'thinking':active?'voice':'type';
 return <Dialog title={title} onClose={onClose} wide={stage==='review'}>
 {stage==='capture'?<motion.div key={mode} className={'capture-flow mode-'+mode}
   initial={reduced?false:{opacity:0,y:9}} animate={{opacity:1,y:0}} transition={{duration:.32}}>
  {processing?<div role="status" className="thinking">
    <div aria-hidden="true"><i/><i/><i/></div>
    <p>Finding tasks, times and reminders…</p>
  </div>:active?<div className="listening">
   <div className="listen-meta"><span><CalendarDays size={15}/>{label}</span>
    {listening&&<span><i/><RecordingTime/></span>}
   </div>
   <VoiceMeter active={listening} reduced={!!reduced} onSound={sound}/>
   <div className="listen-status" role="status">{listening?'Listening':voice==='requesting'?'Allow microphone access':'Finishing up…'}</div>
   <p className="spoken" ref={output} data-empty={!text}>{text||'What’s on your mind?'}</p>
   <p className="flow-hint">Pause when you’re done. Your plan will open for review.</p>
   <div className="capture-actions">
    <button type="button" className="secondary" disabled={voice==='ending'} onClick={()=>stop('edit')}>
     <Keyboard size={18}/>{text?'Edit text':'Type instead'}
    </button>
    <button type="button" className="primary" disabled={voice==='ending'} onClick={()=>stop(listening?'review':'edit')}>
     <Square size={15} fill="currentColor"/>{listening?'Finish recording':'Cancel'}
    </button>
   </div>
  </div>:<form onSubmit={e=>{e.preventDefault();void extract(text);}}>
   <div className="listen-meta"><span><CalendarDays size={15}/>{label}</span><span>{text.length} / 4,000</span></div>
   <textarea autoFocus aria-label="Your plan" value={text} maxLength={4000}
    onChange={e=>{setText(e.target.value);setMessage('');}} rows={5}
    placeholder="Lunch at one thirty, a club meeting at three, then the gym at six…"/>
   {message&&<p role="alert" className="warning">{message}</p>}
   <p className="flow-hint">You’ll review each task before saving.</p>
   <div className="capture-actions">
    <button className="secondary" type="button" onClick={listen}><Mic size={17}/>{text?'Add voice':'Record'}</button>
    <button className="primary" disabled={!text.trim()} type="submit">Review tasks <ArrowRight size={16}/></button>
   </div>
  </form>}
 </motion.div>:<form className="plan-review" onSubmit={save} onKeyDown={e=>{
   if(e.key==='Enter'&&e.target instanceof HTMLInputElement)e.preventDefault();
  }}>
  <div className="review-summary"><ListChecks size={19}/>{drafts.length} {drafts.length===1?'task':'tasks'} to review</div>
  <p className="flow-hint">Select a task to edit it. Nothing is saved until you confirm.</p>
  {warnings.map((w,i)=><p className="warning" key={i}>{feedback(w)}</p>)}
  <div className="review-list">{drafts.map((d,i)=>{
   const task=d.task;
   const timing=[task.scheduled_at&&instantLabel(task.scheduled_at,zone),task.due_at&&'Due '+instantLabel(task.due_at,zone)].filter(Boolean).join(' · ');
   return <motion.section key={d.id} className="draft" initial={reduced?false:{opacity:0,y:10}} animate={{opacity:1,y:0}} transition={{duration:.28,delay:Math.min(i*.05,.25)}}>
    {d.choice&&<div className="edit-context">
     {d.choice.edit&&d.choice.candidates.length===1&&d.source&&!d.warnings.length?
      <span className="update-badge">Update existing task</span>:
      <label>{d.choice.edit?'Which task should change?':'A similar task or time already exists'}
       <select disabled={busy} value={d.source?.id??(d.choice.required?'':'new')} onChange={e=>update(i,selectTarget(d,e.target.value,zone))}>
        <option value="" disabled>Choose a task</option>
        {d.choice.candidates.map(t=><option value={t.id} key={t.id}>Update · {originalLabel(t,zone)}</option>)}
        {!d.choice.edit&&<option value="new">Create a separate task</option>}
       </select>
      </label>}
     {d.source&&<>
      <small>Original · {originalLabel(d.source,zone)}</small>
      {d.source.description!==task.description&&<p>{task.description||'Remove notes'}</p>}
      {d.source.priority!==task.priority&&<small>Priority · {task.priority||'None'}</small>}
      {d.source.category!==task.category&&<small>Category · {task.category||'None'}</small>}
      {d.source.estimated_duration_minutes!==task.estimated_duration_minutes&&<small>Duration · {task.estimated_duration_minutes?task.estimated_duration_minutes+' minutes':'None'}</small>}
      {(d.enabled||scheduleChanged(d.source,task))&&<small>{d.enabled?'This replaces any pending reminders.':'Changing the schedule cancels pending reminders.'}</small>}
     </>}
    </div>}
    <div className="draft-row">
     <button type="button" disabled={busy||d.choice?.required} aria-expanded={!!d.editing} onClick={()=>update(i,{editing:!d.editing})}>
      <span className="draft-number">{i+1}</span>
      <span><strong>{task.title||'New task'}</strong>
       <small>{dayLabel(task.plan_date||date,{weekday:'short',month:'short',day:'numeric'})} · {timing||'Any time'}{d.enabled?' · Reminder on':''}</small>
      </span>
      <ChevronDown size={17}/>
     </button>
     <button type="button" className="icon-button" disabled={busy} aria-label={'Remove task '+(i+1)} onClick={()=>setDrafts(old=>old.filter((_,j)=>j!==i))}><Trash2 size={16}/></button>
    </div>
    {d.warnings.map((w,j)=><p key={j} className="warning">{feedback(w)}</p>)}
    <div hidden={!d.editing} className="draft-fields" onInvalidCapture={e=>{
     update(i,{editing:true});
     const field=e.target as HTMLInputElement;
     field.closest('details')?.setAttribute('open','');
     requestAnimationFrame(()=>field.focus());
    }}>
     <TaskFields value={task} zone={zone} onChange={task=>update(i,{task})} expanded>
      <label className="check-label"><input type="checkbox" checked={d.enabled} onChange={e=>update(i,{enabled:e.target.checked})}/> Add an in-app reminder</label>
      {d.enabled&&<label className="field-label">Reminder time<input required type="datetime-local" value={d.reminder} onChange={e=>update(i,{reminder:e.target.value})}/></label>}
     </TaskFields>
    </div>
   </motion.section>;
  })}</div>
  <button className="text-link add-draft" type="button" disabled={busy||drafts.length>=30} onClick={()=>setDrafts(old=>[...old,{id:crypto.randomUUID(),task:blankTask(date),reminder:'',enabled:false,warnings:[],editing:true}])}><Plus size={16}/> Add task</button>
  {message&&<p role="alert" className="error">{message}</p>}
  <div className="capture-actions">
   <button type="button" className="secondary" disabled={busy} onClick={()=>{setMessage('');setStage('capture');}}>Back to text</button>
   <button className="primary" type="submit" disabled={busy||!drafts.length||drafts.some(d=>d.choice?.required)}><Check size={17}/>{busy?'Saving…':drafts.some(d=>d.source)?'Confirm changes':'Confirm and save'}</button>
  </div>
 </form>}
 </Dialog>;
}

