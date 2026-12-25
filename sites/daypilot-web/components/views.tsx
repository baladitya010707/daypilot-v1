'use client';
import { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, Plus, Search, Bell, Pencil, X, Check, CalendarDays, Inbox, UserRound, ArrowUpRight, Mic2, Play, Sparkles, CheckCircle2, Clock3 } from 'lucide-react';
import { allTasks, api, demo } from '../lib/api';
import { addDays, categories, dateInZone, dayLabel, localInput, toInstant, instantLabel, type Task, type Reminder, type Notice, type Profile } from '../lib/model';
import { Busy, Dialog, Empty, BrandMark } from './ui';
import { TaskRow } from './today';
import Link from 'next/link';
type TaskProps={zone:string;revision:number;onEdit:(t:Task)=>void;onToggle:(t:Task)=>void};
function useLoad<T>(load:()=>Promise<T>,deps:React.DependencyList){
 const [data,setData]=useState<T|null>(null);const [error,setError]=useState('');
 useEffect(()=>{let live=true;setError('');load().then(d=>{if(live)setData(d);}).catch(e=>{if(live)setError(e.message);});return()=>{live=false;}; // eslint-disable-next-line react-hooks/exhaustive-deps
 },deps);return {data,error};
}
function LoadState({error}:{error:string}){return error?<p role="alert" className="error">{error}</p>:<Busy/>}
export function TasksView({zone,revision,onEdit,onToggle,onCreate}:TaskProps&{onCreate:()=>void}){
 const [q,setQ]=useState('');const [status,setStatus]=useState('');const [category,setCategory]=useState('');const [date,setDate]=useState('');
 const {data,error}=useLoad(()=>allTasks({q,status,category,date}),[q,status,category,date,revision]);
 return <section className="surface-panel"><div className="filters">
  <label className="search-field"><Search size={17}/><input aria-label="Search tasks" placeholder="Search tasks" value={q} onChange={e=>setQ(e.target.value)}/></label>
  <select aria-label="Task status" value={status} onChange={e=>setStatus(e.target.value)}><option value="">All statuses</option><option value="pending">Pending</option><option value="completed">Completed</option></select>
  <select aria-label="Category" value={category} onChange={e=>setCategory(e.target.value)}><option value="">All categories</option>{categories.map(c=><option key={c}>{c}</option>)}</select>
  <input type="date" aria-label="Plan date filter" value={date} onChange={e=>setDate(e.target.value)}/>
  {(q||status||category||date)&&<button className="text-link" onClick={()=>{setQ('');setStatus('');setCategory('');setDate('');}}>Clear</button>}
 </div>{!data?<LoadState error={error}/>:data.length?<><div className="list-heading"><span>Task list</span><small>{data.length} tasks</small></div>{data.map(t=><TaskRow key={t.id} task={t} zone={zone} onEdit={()=>onEdit(t)} onToggle={()=>onToggle(t)}/>)}</>:<Empty title="No matching tasks">Try changing your filters or <button className="text-link" onClick={onCreate}>create a task</button>.</Empty>}</section>;
}
export function CalendarView({today,zone,revision,onEdit,onToggle}:TaskProps&{today:string}){
 const [selected,setSelected]=useState(today);const [month,setMonth]=useState(today.slice(0,7)+'-01');
 const dt=new Date(month+'T12:00:00Z');
 const next=new Date(Date.UTC(dt.getUTCFullYear(),dt.getUTCMonth()+1,1,12)).toISOString().slice(0,10);
 const end=addDays(next,-1);
 const {data,error}=useLoad(()=>allTasks({start_date:month,end_date:end}),[month,revision]);
 const dayTasks=(data??[]).filter(t=>t.plan_date===selected);
 const shift=(n:number)=>{const d=new Date(Date.UTC(dt.getUTCFullYear(),dt.getUTCMonth()+n,1,12)).toISOString().slice(0,10);setMonth(d);setSelected(d);};
 const start=addDays(month,-((dt.getUTCDay()+6)%7));const cells=Array.from({length:Math.ceil(((((dt.getUTCDay()+6)%7)+Number(end.slice(-2)))/7))*7},(_,i)=>addDays(start,i));
 return <div className="calendar-layout"><section className="surface-panel calendar-panel">
  <div className="panel-heading"><h2>{dayLabel(month,{month:'long',year:'numeric'})}</h2><div className="inline-actions"><button className="secondary" onClick={()=>{setMonth(today.slice(0,7)+'-01');setSelected(today);}}>Today</button><button className="icon-button" aria-label="Previous month" onClick={()=>shift(-1)}><ChevronLeft size={18}/></button><button className="icon-button" aria-label="Next month" onClick={()=>shift(1)}><ChevronRight size={18}/></button></div></div>
  <div className="calendar-grid">{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map(d=><span className="weekday" key={d}>{d}</span>)}
   {cells.map(d=>{const count=(data??[]).filter(t=>t.plan_date===d).length;return <button key={d} className={'calendar-day '+(d===selected?'selected ':'')+(d.slice(0,7)!==month.slice(0,7)?'outside':'')} onClick={()=>{setSelected(d);setMonth(d.slice(0,7)+'-01');}}><strong>{Number(d.slice(-2))}</strong>{count>0&&<small>{count} {count===1?'task':'tasks'}</small>}</button>;})}
  </div>{error&&<p className="error">{error}</p>}
 </section><section className="surface-panel"><div className="list-heading"><span><CalendarDays size={17}/> {dayLabel(selected,{weekday:'short',month:'short',day:'numeric'})}</span></div>
 {!data?<LoadState error={error}/>:dayTasks.length?dayTasks.map(t=><TaskRow key={t.id} task={t} zone={zone} onEdit={()=>onEdit(t)} onToggle={()=>onToggle(t)}/>):<Empty title="Nothing planned">Choose another date to explore your agenda.</Empty>}</section></div>;
}
export function RemindersView({zone,revision,onChanged,onEdit}:{zone:string;revision:number;onChanged:(s:string)=>void;onEdit:(t:Task)=>void}){
 const [tab,setTab]=useState<'upcoming'|'history'>('upcoming');const [dialog,setDialog]=useState<{mode:'add'|'edit'|'snooze'|'cancel';r?:Reminder}|null>(null);
 const [time,setTime]=useState('');const [taskId,setTaskId]=useState('');const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 const {data,error:loadError}=useLoad(async()=>{let offset=0;const rows:Reminder[]=[];while(true){const r=await api.request<Reminder[]>('GET','/reminders',undefined,{limit:100,offset});rows.push(...r.data);if(r.data.length<100||r.meta&&rows.length>=r.meta.total)break;offset+=100;}return rows;},[revision]);
 const tasks=useLoad(()=>dialog?.mode==='add'?allTasks({status:'pending'}):Promise.resolve([] as Task[]),[dialog?.mode,revision]);
 function open(mode:'add'|'edit'|'snooze'|'cancel',r?:Reminder){setTime(r?localInput(r.remind_at,zone):'');setTaskId('');setError('');setDialog({mode,r});}
 async function save(e:React.FormEvent){e.preventDefault();if(!dialog)return;setBusy(true);setError('');
  try{const at=time?toInstant(time,zone):null;
   if(dialog.mode!=='cancel'&&(!at||Date.parse(at)<=Date.now()))throw Error('Choose a future time.');
   if(dialog.mode==='add')await api.request('POST','/reminders',{task_id:taskId,remind_at:at,channel:'in_app'});
   if(dialog.mode==='edit')await api.request('PATCH','/reminders/'+dialog.r!.id,{remind_at:at});
   if(dialog.mode==='snooze')await api.request('POST','/reminders/'+dialog.r!.id+'/snooze',{remind_at:at});
   if(dialog.mode==='cancel')await api.request('DELETE','/reminders/'+dialog.r!.id);
   setDialog(null);onChanged('Reminder updated');
  }catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 async function visit(id:string){try{const r=await api.request<Task>('GET','/tasks/'+id);onEdit(r.data);}catch(e){setError((e as Error).message);}}
 const rows=(data??[]).filter(r=>tab==='upcoming'?r.status==='pending'&&Date.parse(r.remind_at)>Date.now():r.status!=='pending'||Date.parse(r.remind_at)<=Date.now()).sort((a,b)=>a.remind_at.localeCompare(b.remind_at));
 return <section className="surface-panel"><div className="panel-heading"><div className="segmented"><button className={tab==='upcoming'?'active':''} onClick={()=>setTab('upcoming')}>Upcoming</button><button className={tab==='history'?'active':''} onClick={()=>setTab('history')}>History</button></div><button className="primary" onClick={()=>open('add')}><Plus size={16}/> Add reminder</button></div>
 {!data?<LoadState error={loadError}/>:rows.length?rows.map(r=><div className="detail-row" key={r.id}><span className="detail-icon"><Bell size={19}/></span><div className="detail-copy"><button className="plain-title" onClick={()=>visit(r.task_id)}>{r.task_title}</button><p>{dayLabel(dateInZone(new Date(r.remind_at),zone),{month:'short',day:'numeric'})} · {instantLabel(r.remind_at,zone)} · {r.status}</p></div>
 <div className="inline-actions">{r.status==='pending'&&<><button className="icon-button" aria-label="Edit reminder" onClick={()=>open('edit',r)}><Pencil size={16}/></button><button className="icon-button" aria-label="Cancel reminder" onClick={()=>open('cancel',r)}><X size={16}/></button></>}{['pending','sent','failed'].includes(r.status)&&<button className="secondary" onClick={()=>open('snooze',r)}>Snooze</button>}</div></div>):<Empty title={tab==='upcoming'?'No upcoming reminders':'No reminder history'}>Reminders for your tasks will appear here.</Empty>}
 {error&&!dialog&&<p className="error">{error}</p>}
 {dialog&&<Dialog title={dialog.mode==='add'?'Add reminder':dialog.mode==='cancel'?'Cancel reminder?':dialog.mode==='snooze'?'Snooze reminder':'Edit reminder'} subtitle={dialog.r?.task_title??'Choose a pending task and a future time.'} onClose={()=>setDialog(null)}>
  <form onSubmit={save}>{dialog.mode==='add'&&<label className="field-label">Task<select required value={taskId} onChange={e=>setTaskId(e.target.value)}><option value="">Select a task</option>{tasks.data?.map(t=><option value={t.id} key={t.id}>{t.title}</option>)}</select></label>}
   {dialog.mode==='cancel'?<p>This reminder will be cancelled. Its history will be kept.</p>:<label className="field-label">Reminder time ({zone})<input required type="datetime-local" value={time} onChange={e=>setTime(e.target.value)}/></label>}
   {error&&<p className="error" role="alert">{error}</p>}<div className="dialog-actions"><button type="button" className="secondary" onClick={()=>setDialog(null)}>Close</button><button className={dialog.mode==='cancel'?'danger':'primary'} disabled={busy}>{busy?'Saving…':dialog.mode==='cancel'?'Cancel reminder':'Save reminder'}</button></div>
  </form></Dialog>}
 </section>;
}
export function NotificationsView({zone,revision,onChanged,onEdit}:{zone:string;revision:number;onChanged:(s:string)=>void;onEdit:(t:Task)=>void}){
 const [unread,setUnread]=useState(false);const [limit,setLimit]=useState(50);const [error,setError]=useState('');
 const {data,error:loadError}=useLoad(()=>api.request<Notice[]>('GET','/notifications',undefined,{unread_only:unread,limit}),[unread,limit,revision]);
 async function read(n:Notice){try{await api.request('PATCH','/notifications/'+n.id,{read:true});onChanged('Notification marked as read');}catch(e){setError((e as Error).message);}}
 async function visit(id:string){try{const r=await api.request<Task>('GET','/tasks/'+id);onEdit(r.data);}catch(e){setError((e as Error).message);}}
 return <section className="surface-panel"><div className="panel-heading"><div className="segmented"><button className={!unread?'active':''} onClick={()=>setUnread(false)}>All</button><button className={unread?'active':''} onClick={()=>setUnread(true)}>Unread</button></div></div>
 {!data?<LoadState error={loadError}/>:data.data.length?data.data.map(n=><div className="detail-row" key={n.id}><span className="detail-icon"><Inbox size={19}/></span><div className="detail-copy"><strong>{n.title}</strong><p>{n.message}</p><small>{dayLabel(dateInZone(new Date(n.created_at),zone),{month:'short',day:'numeric'})}</small></div><div className="inline-actions">{n.task_id&&<button className="secondary" onClick={()=>visit(n.task_id!)}>View task</button>}{!n.read_at&&<button className="icon-button" aria-label="Mark as read" onClick={()=>read(n)}><Check size={17}/></button>}</div></div>):<Empty title="Your inbox is clear">New reminder notifications will appear here.</Empty>}
 {data?.meta&&data.data.length<data.meta.total&&<button className="secondary" onClick={()=>setLimit(n=>n+50)}>Load more</button>}{error&&<p className="error">{error}</p>}</section>;
}
export function SettingsView({profile,onChanged}:{profile:Profile;onChanged:(s:string)=>void}){
 const [value,setValue]=useState(profile);const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 async function save(e:React.FormEvent){e.preventDefault();setBusy(true);setError('');try{new Intl.DateTimeFormat('en',{timeZone:value.timezone});await api.request('PATCH','/profile',{display_name:value.display_name,timezone:value.timezone,voice_language:value.voice_language,default_reminder_minutes:value.default_reminder_minutes,in_app_enabled:value.in_app_enabled});onChanged('Preferences saved');}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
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
export function AuthView({mode}:{mode:'login'|'signup'|'callback'}){
 const [message,setMessage]=useState('');
 return <main className="auth-page"><div className="auth-frame"><div className="auth-story"><Link className="brand auth-brand" href="/"><BrandMark/><span>DayPilot<span className="brand-period">.</span></span></Link><div className="auth-story-copy"><span className="eyebrow">A CLEARER WAY TO START</span><h1>Make room for the work that matters.</h1><p>Turn the thought in your head into a plan you can actually follow.</p><div className="auth-story-line"><span/><small>Voice-first planning for real life</small></div></div><div className="auth-orbit" aria-hidden="true"><span className="auth-orbit-ring ring-one"/><span className="auth-orbit-ring ring-two"/><span className="auth-orbit-dot dot-one"/><span className="auth-orbit-dot dot-two"/></div></div><div className="auth-card"><Link className="auth-mobile-brand" href="/"><BrandMark/><span>DayPilot<span className="brand-period">.</span></span></Link>
 <div className="eyebrow">PERSONAL WORKSPACE</div><h1>{mode==='signup'?'Create your account':mode==='callback'?'Confirm your account':'Welcome back'}</h1>
 <p>{mode==='signup'?'Set up your DayPilot workspace.':mode==='callback'?'Return to sign in after completing your email confirmation.':'Sign in to open your daily workspace.'}</p>
 {mode!=='callback'&&<form onSubmit={e=>{e.preventDefault();setMessage('Account connection is not configured in this frontend preview.');}}>
 <label className="field-label">Email<input required type="email" autoComplete="email"/></label><label className="field-label">Password<input required type="password" autoComplete={mode==='signup'?'new-password':'current-password'}/></label>
 <button className="primary auth-submit">{mode==='signup'?'Create workspace':'Continue to DayPilot'} <ArrowUpRight size={17}/></button></form>}
 {message&&<p className="warning" role="alert">{message}</p>}
 <p className="auth-switch">{mode==='login'?'New to DayPilot?':'Already have an account?'} <Link href={mode==='login'?'/signup':'/login'}>{mode==='login'?'Create an account':'Back to sign in'}</Link></p>
 {demo&&<Link className="secondary" href="/app/today">Open demo workspace</Link>}
 </div></div></main>;
}

export function LandingView(){
 return <main className="landing-page">
  <header className="landing-nav"><Link className="brand" href="/"><BrandMark/><span>DayPilot<span className="brand-period">.</span></span></Link><nav className="landing-links"><a href="#how-it-works">How it works</a><a href="#calm">Why DayPilot</a></nav><div className="landing-nav-actions"><Link className="nav-login" href="/login">Sign in</Link><Link className="nav-cta" href="/signup">Start planning <ArrowUpRight size={16}/></Link></div></header>
  <section className="landing-hero"><div className="hero-copy"><div className="hero-kicker"><span className="kicker-dot"/> VOICE-FIRST PLANNING</div><h1>Say it.<br/><em>We’ll plan it.</em></h1><p className="hero-lede">Turn everything on your mind into an organized day — tasks, times and reminders included.</p><div className="hero-actions"><Link className="hero-cta" href="/signup">Start planning <ArrowUpRight size={17}/></Link><a className="hero-watch" href="#how-it-works"><span className="play-circle"><Play size={12} fill="currentColor"/></span> See how it works</a></div><div className="hero-proof"><div className="proof-avatars"><span>AM</span><span>RK</span><span>JL</span></div><span>Less remembering.<br/><strong>More doing.</strong></span></div></div>
   <div className="hero-visual" aria-label="A visual preview of DayPilot organizing a spoken plan"><div className="scene-glow"/><div className="scene-grid"/><div className="orbit orbit-a"/><div className="orbit orbit-b"/><div className="scene-label label-in">YOUR THOUGHT <span>01</span></div><div className="scene-label label-out">YOUR DAY <span>02</span></div><div className="floating-note note-back"><span className="note-icon"><Clock3 size={14}/></span><div><small>THURSDAY · 6:00 PM</small><strong>Gym session</strong></div></div><div className="floating-note note-front"><span className="note-icon gold"><CheckCircle2 size={14}/></span><div><small>THURSDAY · 10:00 AM</small><strong>Finish Python assignment</strong></div></div><div className="voice-pill"><span className="voice-bars"><i/><i/><i/><i/><i/><i/><i/></span><span>“Tomorrow, finish my Python…”</span><Mic2 size={16}/></div><div className="scene-core"><div className="core-ring ring-small"/><div className="core-ring ring-large"/><Sparkles size={22}/><span>DAY<br/><b>PILOT</b></span></div></div>
  </section>
  <section className="landing-marquee"><span>CAPTURE IN ONE THOUGHT</span><i>✳</i><span>REVIEW BEFORE YOU SAVE</span><i>✳</i><span>REMEMBER LESS</span><i>✳</i><span>DO MORE</span></section>
  <section id="how-it-works" className="story-section story-voice"><div className="story-intro"><span className="eyebrow">01 / VOICE → STRUCTURE</span><h2>Your brain is for <em>thinking.</em><br/>Let DayPilot remember.</h2><p>Say what’s on your mind naturally. DayPilot separates the dates, times and follow-ups into a plan you can trust.</p></div><div className="transform-stage"><div className="raw-thought"><span className="thought-mark">“</span><p>Tomorrow, finish my Python assignment by 10, gym at 6, and club meeting at 3.</p><small>RAW THOUGHT</small></div><div className="transform-lines"><span/><span/><span/></div><div className="structured-stack"><div className="structure-card"><span className="structure-label yellow">TASK</span><strong>Finish Python assignment</strong><small><CalendarDays size={13}/> Tomorrow <i/> <Clock3 size={13}/> 10:00 AM</small></div><div className="structure-card compact"><span className="structure-label forest">TASK</span><strong>Club meeting</strong><small><Clock3 size={13}/> 3:00 PM <i/> <Bell size={13}/> Reminder set</small></div></div></div></section>
  <section id="calm" className="story-section story-calm"><div className="calm-card"><div className="calm-header"><span className="eyebrow">A CALMER DAY, BY DESIGN</span><span className="calm-date">THU, 24 OCT</span></div><div className="calm-main"><div><h2>Know what’s next.<br/><em>Keep moving.</em></h2><p>Your day, without the mental juggling. A simple agenda that adapts as life changes.</p><Link className="text-link light-link" href="/signup">Build your first day <ArrowUpRight size={15}/></Link></div><div className="mini-agenda"><div className="mini-time"><span>09:30</span><i/><strong>Python assignment</strong><small>Academics · 30 min</small></div><div className="mini-time active"><span>15:00</span><i/><strong>Club meeting</strong><small>Personal · Reminder in 20 min</small></div><div className="mini-time"><span>18:00</span><i/><strong>Gym session</strong><small>Fitness · 60 min</small></div></div></div></div></section>
  <section className="landing-final"><div className="final-mark"><BrandMark/></div><span className="eyebrow">READY WHEN YOU ARE</span><h2>Your mind is for making.<br/><em>Not remembering everything.</em></h2><Link className="hero-cta" href="/signup">Start planning your day <ArrowUpRight size={17}/></Link><p>Free to start · Built for the days that fill up fast</p></section>
  <footer className="landing-footer"><Link className="brand" href="/"><BrandMark/><span>DayPilot<span className="brand-period">.</span></span></Link><span>Make space for what matters.</span><span>© 2025 DayPilot</span></footer>
 </main>;
}

