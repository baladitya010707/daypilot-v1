'use client';
import { motion, useReducedMotion } from 'motion/react';
import { ArrowDownRight, ArrowRight, CalendarDays, Check, ChevronLeft, ChevronRight, Clock3, Mic, PenLine, Bell, CircleCheck, AlertCircle, Layers3 } from 'lucide-react';
import { addDays, dateInZone, dayLabel, instantLabel, type Dashboard, type Task } from '../lib/model';
import { Empty, Tick } from './ui';
export function CaptureBanner({onVoice,onType}:{onVoice:()=>void;onType:()=>void}){
 const reduced=useReducedMotion();
 return <section className="capture-banner">
  <div className="banner-pattern" aria-hidden="true"><svg viewBox="0 0 360 220" preserveAspectRatio="xMidYMid slice"><defs><pattern id="dots" width="11" height="11" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1.1" fill="#b8d1b8" opacity=".45"/></pattern></defs><rect width="360" height="220" fill="url(#dots)"/><g fill="none" stroke="#a3bd9c" opacity=".35">{[64,82,102,123,145].map(r=><circle key={r} cx="188" cy="110" r={r}/>)}</g></svg></div>
  <div className="banner-copy"><div className="banner-kicker"><span/> VOICE CAPTURE</div><h2>Capture your plan</h2><p>Speak your to-do list in one go. Review the details before saving.</p>
   <div className="banner-actions"><button className="banner-primary" onClick={onVoice}><Mic size={17}/> Start recording</button><button className="banner-secondary" onClick={onType}><PenLine size={16}/> Type instead</button></div>
  </div>
  <motion.button className="banner-mic" onClick={onVoice} aria-label="Start voice capture" whileHover={reduced?undefined:{scale:1.04}} whileTap={reduced?undefined:{scale:.95}} transition={{type:'spring',stiffness:320,damping:22}}><Mic size={39} strokeWidth={1.8}/></motion.button>
 </section>;
}
export function DateStrip({selected,today,onSelect}:{selected:string;today:string;onSelect:(s:string)=>void}){
 const start=addDays(selected,-((new Date(selected+'T12:00:00Z').getUTCDay()+6)%7));
 return <div className="date-strip" aria-label="Choose a day">
  <button className="strip-arrow" aria-label="Previous week" onClick={()=>onSelect(addDays(selected,-7))}><ChevronLeft size={18}/></button>
  <div className="date-days">{Array.from({length:7},(_,i)=>addDays(start,i)).map(d=><button key={d} className={'date-day '+(d===selected?'selected':'')} onClick={()=>onSelect(d)} aria-pressed={d===selected}>
   <span>{dayLabel(d,{weekday:'short'})}</span><strong>{dayLabel(d,{day:'numeric'})}</strong><i className={d===today?'today-dot':''}/>
  </button>)}</div>
  <button className="strip-arrow" aria-label="Next week" onClick={()=>onSelect(addDays(selected,7))}><ChevronRight size={18}/></button>
 </div>;
}
export function TaskRow({task,zone,onEdit,onToggle}:{task:Task;zone:string;onEdit:()=>void;onToggle:()=>void}){
 const reduced=useReducedMotion();
 const time=task.scheduled_at?instantLabel(task.scheduled_at,zone):task.due_at?'Due '+instantLabel(task.due_at,zone):'Unscheduled';
 return <motion.div layout={!reduced} className={'task-row '+(task.status==='completed'?'task-done':'')} transition={{duration:.2}}>
  <Tick checked={task.status==='completed'} onClick={onToggle} label={(task.status==='completed'?'Reopen ':'Complete ')+task.title}/>
  <button className="task-main" onClick={onEdit}><strong>{task.title}</strong><span><Clock3 size={13}/> {time}{task.category&&<><b className="meta-dot"/> {task.category}</>}</span></button>
  {task.priority==='high'&&<span className="priority-chip">High</span>}
  <button className="row-open" aria-label={'Edit '+task.title} onClick={onEdit}><ArrowDownRight size={17}/></button>
 </motion.div>;
}
export function TodayView({selected,today,onDate,dash,zone,onVoice,onType,onEdit,onToggle,onNavigate}:{selected:string;today:string;onDate:(s:string)=>void;dash:Dashboard;zone:string;onVoice:()=>void;onType:()=>void;onEdit:(t:Task)=>void;onToggle:(t:Task)=>void;onNavigate:(s:string)=>void}){
 const timed=dash.tasks.filter(t=>t.scheduled_at||t.due_at).sort((a,b)=>(a.scheduled_at??a.due_at??'').localeCompare(b.scheduled_at??b.due_at??''));
 const untimed=dash.tasks.filter(t=>!t.scheduled_at&&!t.due_at);
 const pct=dash.total_tasks?Math.round(dash.completed_tasks/dash.total_tasks*100):0;
 const next=dash.upcoming_reminders[0];
 const rows=(tasks:Task[])=>tasks.map(t=><TaskRow key={t.id} task={t} zone={zone} onEdit={()=>onEdit(t)} onToggle={()=>onToggle(t)}/>);
 return <>
  <CaptureBanner onVoice={onVoice} onType={onType}/>
  <div className="today-columns"><div className="agenda-column">
   <div className="section-heading"><div><div className="eyebrow">YOUR SCHEDULE</div><h2>Daily agenda</h2></div>{selected!==today&&<button className="text-link" onClick={()=>onDate(today)}>Back to today</button>}</div>
   <DateStrip selected={selected} today={today} onSelect={onDate}/>
   <div className="agenda-list"><div className="list-heading"><span><CalendarDays size={17}/> Scheduled</span><small>{timed.length} {timed.length===1?'task':'tasks'}</small></div>
    {timed.length?rows(timed):<Empty title="No timed tasks">Add a scheduled start or deadline to see tasks here.</Empty>}
   </div>
   <div className="agenda-list"><div className="list-heading"><span><Layers3 size={17}/> Unscheduled</span><small>{untimed.length} {untimed.length===1?'task':'tasks'}</small></div>
    {untimed.length?rows(untimed):<p className="inline-empty">No unscheduled tasks for this day.</p>}
   </div>
  </div><aside className="insights">
   <section className="insight-card progress-card"><div className="card-label"><CircleCheck size={17}/> Daily progress</div>
    <div className="progress-body"><div className="progress-ring" style={{background:'conic-gradient(var(--forest) '+pct+'%, #e4e6db 0)'}}><div>{pct}<small>%</small></div></div>
     <div><strong>{dash.completed_tasks} of {dash.total_tasks}</strong><p>tasks completed</p></div></div>
    <div className="progress-caption"><span className="status-dot"/> {dash.pending_tasks} remaining</div>
   </section>
   <section className="insight-card reminder-card"><div className="card-label"><Bell size={17}/> Next reminder</div>
    {next?<><div className="reminder-time">{dayLabel(dateInZone(new Date(next.remind_at),zone),{month:'short',day:'numeric'})}</div><strong>{next.task_title}</strong><p><Clock3 size={14}/> {instantLabel(next.remind_at,zone)}</p></>:<p>No upcoming reminders yet.</p>}
    <button className="text-link" onClick={()=>onNavigate('/reminders')}>View reminders <ArrowRight size={15}/></button>
   </section>
   {dash.overdue_count>0&&<section className="insight-card overdue-card"><div className="card-label"><AlertCircle size={17}/> Overdue</div><strong>{dash.overdue_count} {dash.overdue_count===1?'task needs':'tasks need'} attention</strong>{dash.overdue_tasks.map(t=><button className="overdue-item" key={t.id} onClick={()=>onEdit(t)}>{t.title}</button>)}</section>}
   <div className="quiet-note"><Check size={15}/> Your plan updates as you go</div>
  </aside></div>
 </>;
}

