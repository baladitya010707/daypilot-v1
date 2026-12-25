'use client';
import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Plus, Search, Bell, Pencil, X, Check, CalendarDays, Inbox, UserRound, ArrowUpRight, Play } from 'lucide-react';
import { PlanSequence, useStoryEntrances } from './plan-sequence';
import { TimelineChapter, CalendarChapter, ClosingChapter } from './scroll-story';
import { DraftDeck } from './voice-diagram';
import { AccountLink } from './account-transition';
import { allTasks, api, demo } from '../lib/api';
import { addDays, categories, dateInZone, dayLabel, localInput, toInstant, instantLabel, type Task, type Reminder, type Notice, type Profile } from '../lib/model';
import { Busy, Dialog, Empty, Wordmark } from './ui';
import { TaskRow } from './today';
import Link from 'next/link';
type ListProps={zone:string;revision:number;afterRefresh:()=>void};
type TaskProps=ListProps&{onEdit:(t:Task)=>void;onToggle:(t:Task)=>void};
function useLoad<T>(load:()=>Promise<T>,deps:React.DependencyList,afterRefresh?:()=>void,retainKey?:string){
 const previous=useRef<string | undefined>(undefined);
 const [data,setData]=useState<T|null>(null);const [error,setError]=useState('');
 useEffect(()=>{
  let live=true;
  setError('');
  // Keep matching rows mounted so the check and title can transition on refresh.
  if(!retainKey||previous.current!==retainKey)setData(null);
  previous.current=retainKey;
  load().then(d=>{if(live){setData(d);afterRefresh?.();}}).catch(e=>{
   if(live){setData(null);setError(e.message);}
  });
  return()=>{live=false;};
  // eslint-disable-next-line react-hooks/exhaustive-deps
 },deps);return {data,error};
}
function LoadState({error}:{error:string}){return error?<p role="alert" className="error">{error}</p>:<Busy/>}
export function TasksView({zone,revision,afterRefresh,onEdit,onToggle,onCreate}:TaskProps&{onCreate:()=>void}){
 const [q,setQ]=useState('');const [status,setStatus]=useState('');const [category,setCategory]=useState('');const [date,setDate]=useState('');
 const [query,setQuery]=useState('');
 useEffect(()=>{
  const timer=setTimeout(()=>setQuery(q.trim()),q?300:0);
  return ()=>clearTimeout(timer);
 },[q]);
 const {data,error}=useLoad(()=>allTasks({q:query,status,category,date}),[query,status,category,date,revision],afterRefresh,JSON.stringify([query,status,category,date]));
 const searching=query!==q.trim()||(!data&&!error);
 return <section className="surface-panel"><div className="filters">
  <label className="search-field"><Search size={17}/><input aria-label="Search tasks" placeholder="Search tasks" value={q} onChange={e=>setQ(e.target.value)}/></label>
  <select aria-label="Task status" value={status} onChange={e=>setStatus(e.target.value)}><option value="">All statuses</option><option value="pending">Pending</option><option value="completed">Completed</option></select>
  <select aria-label="Category" value={category} onChange={e=>setCategory(e.target.value)}><option value="">All categories</option>{categories.map(c=><option key={c}>{c}</option>)}</select>
  <input type="date" aria-label="Plan date filter" value={date} onChange={e=>setDate(e.target.value)}/>
  {(q||status||category||date)&&<button className="text-link" onClick={()=>{setQ('');setStatus('');setCategory('');setDate('');}}>Clear</button>}
 </div>{searching?<p className="list-loading" role="status">{q?'Searching tasks…':'Loading tasks…'}</p>:!data||!zone?<LoadState error={error}/>:data.length?<><div className="list-heading"><span>Task list</span><small>{data.length} tasks</small></div>{data.map(t=><TaskRow key={t.id} task={t} zone={zone} onEdit={()=>onEdit(t)} onToggle={()=>onToggle(t)}/>)}</>:<Empty title="No matching tasks">Try changing your filters or <button className="text-link" onClick={onCreate}>create a task</button>.</Empty>}</section>;
}
export function CalendarView({today,zone,revision,afterRefresh,onEdit,onToggle}:TaskProps&{today:string}){
 const [selected,setSelected]=useState(today);const [month,setMonth]=useState(today.slice(0,7)+'-01');
 const dt=new Date(month+'T12:00:00Z');
 const next=new Date(Date.UTC(dt.getUTCFullYear(),dt.getUTCMonth()+1,1,12)).toISOString().slice(0,10);
 const end=addDays(next,-1);
 const {data,error}=useLoad(()=>allTasks({start_date:month,end_date:end}),[month,revision],afterRefresh,month);
 const dayTasks=(data??[]).filter(t=>t.plan_date===selected);
 const shift=(n:number)=>{const d=new Date(Date.UTC(dt.getUTCFullYear(),dt.getUTCMonth()+n,1,12)).toISOString().slice(0,10);setMonth(d);setSelected(d);};
 const start=addDays(month,-((dt.getUTCDay()+6)%7));const cells=Array.from({length:Math.ceil(((((dt.getUTCDay()+6)%7)+Number(end.slice(-2)))/7))*7},(_,i)=>addDays(start,i));
 return <div className="calendar-layout"><section className="surface-panel calendar-panel">
  <div className="panel-heading"><h2>{dayLabel(month,{month:'long',year:'numeric'})}</h2><div className="inline-actions"><button className="secondary" onClick={()=>{setMonth(today.slice(0,7)+'-01');setSelected(today);}}>Today</button><button className="icon-button" aria-label="Previous month" onClick={()=>shift(-1)}><ChevronLeft size={18}/></button><button className="icon-button" aria-label="Next month" onClick={()=>shift(1)}><ChevronRight size={18}/></button></div></div>
  <div className="calendar-grid">{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map(d=><span className="weekday" key={d}>{d}</span>)}
   {cells.map(d=>{const count=(data??[]).filter(t=>t.plan_date===d).length;return <button key={d} aria-label={dayLabel(d,{weekday:'long',month:'long',day:'numeric'})} aria-pressed={d===selected} className={'calendar-day '+(d===selected?'selected ':'')+(d.slice(0,7)!==month.slice(0,7)?'outside':'')} onClick={()=>{setSelected(d);setMonth(d.slice(0,7)+'-01');}}><strong>{Number(d.slice(-2))}</strong>{count>0&&<small>{count} {count===1?'task':'tasks'}</small>}</button>;})}
  </div>{error&&<p className="error">{error}</p>}
 </section><section key={selected} className="surface-panel selected-agenda"><div className="list-heading"><span><CalendarDays size={17}/> {dayLabel(selected,{weekday:'short',month:'short',day:'numeric'})}</span></div>
 {!data?<LoadState error={error}/>:dayTasks.length?dayTasks.map(t=><TaskRow key={t.id} task={t} zone={zone} onEdit={()=>onEdit(t)} onToggle={()=>onToggle(t)}/>):<Empty title="Nothing planned">Choose another date to explore your agenda.</Empty>}</section></div>;
}
export function RemindersView({zone,revision,afterRefresh,onChanged,onEdit}:ListProps&{onChanged:(s:string)=>void;onEdit:(t:Task)=>void}){
 const [tab,setTab]=useState<'upcoming'|'history'>('upcoming');const [dialog,setDialog]=useState<{mode:'add'|'edit'|'snooze'|'cancel';r?:Reminder}|null>(null);
 const [time,setTime]=useState('');const [taskId,setTaskId]=useState('');const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 const {data,error:loadError}=useLoad(async()=>{let offset=0;const rows:Reminder[]=[];while(true){const r=await api.request<Reminder[]>('GET','/reminders',undefined,{limit:100,offset});rows.push(...r.data);if(r.data.length<100||r.meta&&rows.length>=r.meta.total)break;offset+=100;}return rows;},[revision],afterRefresh);
 const tasks=useLoad(()=>dialog?.mode==='add'?allTasks({status:'pending'}):Promise.resolve([] as Task[]),[dialog?.mode,revision]);
 function open(mode:'add'|'edit'|'snooze'|'cancel',r?:Reminder){setTime(r?localInput(r.remind_at,zone):'');setTaskId('');setError('');setDialog({mode,r});}
 async function save(e:React.FormEvent){e.preventDefault();if(!dialog)return;setBusy(true);setError('');
  try{
   if(dialog.mode==='add'&&!taskId)throw Error('Select the task you want to be reminded about.');
   const at=time?toInstant(time,zone):null;
   if(dialog.mode!=='cancel'&&(!at||Date.parse(at)<=Date.now()))throw Error('Choose a reminder date and time later than now.');
   if(dialog.mode==='add')await api.request('POST','/reminders',{task_id:taskId,remind_at:at,channel:'in_app'});
   if(dialog.mode==='edit')await api.request('PATCH','/reminders/'+dialog.r!.id,{remind_at:at});
   if(dialog.mode==='snooze')await api.request('POST','/reminders/'+dialog.r!.id+'/snooze',{remind_at:at});
   if(dialog.mode==='cancel')await api.request('DELETE','/reminders/'+dialog.r!.id);
   setDialog(null);onChanged(dialog.mode==='cancel'?'Reminder cancelled':'Reminder saved');
  }catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 async function visit(id:string){try{const r=await api.request<Task>('GET','/tasks/'+id);onEdit(r.data);}catch(e){setError((e as Error).message);}}
 const rows=(data??[]).filter(r=>tab==='upcoming'?r.status==='pending'&&Date.parse(r.remind_at)>Date.now():r.status!=='pending'||Date.parse(r.remind_at)<=Date.now()).sort((a,b)=>a.remind_at.localeCompare(b.remind_at));
 return <section className="surface-panel"><div className="panel-heading"><div className="segmented"><button className={tab==='upcoming'?'active':''} onClick={()=>setTab('upcoming')}>Upcoming</button><button className={tab==='history'?'active':''} onClick={()=>setTab('history')}>History</button></div><button className="primary" disabled={!zone} onClick={()=>open('add')}><Plus size={16}/> Add reminder</button></div>
 {!data||!zone?<LoadState error={loadError}/>:rows.length?rows.map(r=><div className="detail-row" key={r.id}><span className="detail-icon"><Bell size={19}/></span><div className="detail-copy"><button className="plain-title" onClick={()=>visit(r.task_id)}>{r.task_title}</button><p>{dayLabel(dateInZone(new Date(r.remind_at),zone),{month:'short',day:'numeric'})} · {instantLabel(r.remind_at,zone)} · {r.status==='pending'&&Date.parse(r.remind_at)<=Date.now()?'Awaiting delivery':r.status}</p></div>
 <div className="inline-actions">{r.status==='pending'&&<><button className="icon-button" aria-label="Edit reminder" onClick={()=>open('edit',r)}><Pencil size={16}/></button><button className="icon-button" aria-label="Cancel reminder" onClick={()=>open('cancel',r)}><X size={16}/></button></>}{['pending','sent','failed'].includes(r.status)&&<button className="secondary" onClick={()=>open('snooze',r)}>Snooze</button>}</div></div>):<Empty title={tab==='upcoming'?'No upcoming reminders':'No reminder history'}>Reminders for your tasks will appear here.</Empty>}
 {error&&!dialog&&<p className="error">{error}</p>}
 {dialog&&<Dialog title={dialog.mode==='add'?'Add reminder':dialog.mode==='cancel'?'Cancel reminder?':dialog.mode==='snooze'?'Snooze reminder':'Edit reminder'} subtitle={dialog.r?.task_title??'Choose a pending task and a future time.'} onClose={()=>setDialog(null)}>
  <form onSubmit={save}>{dialog.mode==='add'&&<label className="field-label">Task<select disabled={!tasks.data?.length} value={taskId} onChange={e=>setTaskId(e.target.value)}><option value="">Select a task</option>{tasks.data?.map(t=><option value={t.id} key={t.id}>{t.title}</option>)}</select>
   {tasks.error?<span role="alert" className="error">{tasks.error}</span>:!tasks.data?<span role="status">Loading tasks…</span>:!tasks.data.length?<span>Create a pending task in <Link className="text-link" href="/app/tasks">Tasks</Link> before adding a reminder.</span>:null}</label>}
   {dialog.mode==='cancel'?<p>This reminder will be cancelled. Its history will be kept.</p>:<label className="field-label">Reminder time ({zone})<input required type="datetime-local" value={time} onChange={e=>setTime(e.target.value)}/></label>}
   {error&&<p className="error" role="alert">{error}</p>}<div className="dialog-actions"><button type="button" className="secondary" onClick={()=>setDialog(null)}>Close</button><button className={dialog.mode==='cancel'?'danger':'primary'} disabled={busy||(dialog.mode==='add'&&!tasks.data?.length)}>{busy?'Saving…':dialog.mode==='cancel'?'Cancel reminder':'Save reminder'}</button></div>
  </form></Dialog>}
 </section>;
}
export function NotificationsView({zone,revision,afterRefresh,onChanged,onEdit,onCount}:ListProps&{onCount:(count:number)=>void;onChanged:(s:string)=>void;onEdit:(t:Task)=>void}){
 const [unread,setUnread]=useState(false);const [limit,setLimit]=useState(50);const [error,setError]=useState('');
 const {data,error:loadError}=useLoad(()=>api.request<Notice[]>('GET','/notifications',undefined,{unread_only:unread,limit}),[unread,limit,revision],afterRefresh);
 useEffect(()=>{
  if(!data||!zone)return;
  if(unread)onCount(data.meta?.total??data.data.length);
  else if(!data.meta||data.meta.total<=data.data.length)onCount(data.data.filter(n=>!n.read_at).length);
 },[data,zone,onCount,unread]);
 async function read(n:Notice){try{await api.request('PATCH','/notifications/'+n.id,{read:true});onChanged('Notification marked as read');}catch(e){setError((e as Error).message);}}
 async function visit(id:string){try{const r=await api.request<Task>('GET','/tasks/'+id);onEdit(r.data);}catch(e){setError((e as Error).message);}}
 return <section className="surface-panel"><div className="panel-heading"><div className="segmented"><button className={!unread?'active':''} onClick={()=>setUnread(false)}>All</button><button className={unread?'active':''} onClick={()=>setUnread(true)}>Unread</button></div></div>
 {!data||!zone?<LoadState error={loadError}/>:data.data.length?data.data.map(n=><div className="detail-row" key={n.id}><span className="detail-icon"><Inbox size={19}/></span><div className="detail-copy"><strong>{n.title}</strong><p>{n.message}</p><small>{dayLabel(dateInZone(new Date(n.created_at),zone),{month:'short',day:'numeric'})}</small></div><div className="inline-actions">{n.task_id&&<button className="secondary" onClick={()=>visit(n.task_id!)}>View task</button>}{!n.read_at&&<button className="icon-button" aria-label="Mark as read" onClick={()=>read(n)}><Check size={17}/></button>}</div></div>):<Empty title="Your inbox is clear">New reminder notifications will appear here.</Empty>}
 {data?.meta&&data.data.length<data.meta.total&&<button className="secondary" onClick={()=>setLimit(n=>n+50)}>Load more</button>}{error&&<p className="error">{error}</p>}</section>;
}
export function SettingsView({profile,onChanged}:{profile:Profile;onChanged:(s:string)=>void}){
 const [value,setValue]=useState(profile);const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 async function save(e:React.FormEvent){e.preventDefault();setBusy(true);setError('');try{try{new Intl.DateTimeFormat('en',{timeZone:value.timezone});}catch{throw Error('Enter a valid timezone, such as Asia/Kolkata or Europe/London.');}await api.request('PATCH','/profile',{display_name:value.display_name,timezone:value.timezone,voice_language:value.voice_language,default_reminder_minutes:value.default_reminder_minutes,in_app_enabled:value.in_app_enabled});onChanged('Preferences saved');}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <section className="surface-panel settings-panel"><div className="list-heading"><span><UserRound size={17}/> Profile & preferences</span></div><form onSubmit={save}>
 <div className="fields"><label>Display name<input maxLength={80} value={value.display_name??''} onChange={e=>setValue({...value,display_name:e.target.value||null})}/></label>
 <label>Timezone<input required value={value.timezone} onChange={e=>setValue({...value,timezone:e.target.value})} placeholder="Asia/Kolkata"/></label>
 <label>Voice language<input required value={value.voice_language} onChange={e=>setValue({...value,voice_language:e.target.value})}/></label>
 <label>Suggested reminder lead (minutes)<input required type="number" min={0} max={1440} value={value.default_reminder_minutes} onChange={e=>setValue({...value,default_reminder_minutes:Number(e.target.value)})}/></label></div>
 <label className="check-label"><input type="checkbox" checked={value.in_app_enabled} onChange={e=>setValue({...value,in_app_enabled:e.target.checked})}/> Show in-app reminder prompts</label>
 <p className="muted">Saved reminders still appear in your inbox.</p>
 {error&&<p className="error" role="alert">{error}</p>}<div className="dialog-actions"><button className="primary" disabled={busy}>{busy?'Saving…':'Save preferences'}</button></div></form>
 {demo&&<p className="muted">This workspace uses local development demo data.</p>}</section>;
}
export function LandingView(){
 const story = useStoryEntrances();
 return <main ref={story} className="landing-page">
  <header className="landing-nav"><Link href="/"><Wordmark/></Link><nav className="landing-links"><a href="#how-it-works">How it works</a><a href="#calm">Why DayPilot</a></nav><div className="landing-nav-actions"><AccountLink className="nav-login" href="/login">Log in</AccountLink><AccountLink className="nav-cta" href="/signup">Get started <ArrowUpRight size={16}/></AccountLink></div></header>
  <section className="landing-hero"><div className="hero-copy"><div className="hero-kicker"><span className="kicker-dot"/> VOICE-FIRST PLANNING</div><h1>Say it.<br/><em>We’ll plan it.</em></h1><p className="hero-lede">Turn everything on your mind into an organized day — tasks, times and reminders included.</p><div className="hero-actions"><AccountLink className="hero-cta" href="/login">Start planning <ArrowUpRight size={17}/></AccountLink><a className="hero-watch" href="#how-it-works"><span className="play-circle"><Play size={12} fill="currentColor"/></span> See how it works</a></div></div>
   <PlanSequence/>
  </section>
  <section className="landing-marquee"><span>CAPTURE IN ONE THOUGHT</span><i>✳</i><span>REVIEW BEFORE YOU SAVE</span><i>✳</i><span>REMEMBER LESS</span><i>✳</i><span>DO MORE</span></section>
  <DraftDeck/>
  <TimelineChapter/>
  <CalendarChapter/>
  <ClosingChapter/>
  <footer className="landing-footer"><Link href="/"><Wordmark/></Link><span>Make space for what matters.</span><span>© DayPilot</span></footer>
 </main>;
}

