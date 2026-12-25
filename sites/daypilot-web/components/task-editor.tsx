'use client';
import { useState } from 'react';
import { Dialog } from './ui';
import { categories, localInput, toInstant, type Task, type TaskCreate } from '../lib/model';
import { api } from '../lib/api';
export function blankTask(date:string):TaskCreate{return {title:'',plan_date:date,description:null,category:null,priority:null,scheduled_at:null,due_at:null,estimated_duration_minutes:null};}
export function TaskFields({value,onChange,zone}:{value:TaskCreate;onChange:(v:TaskCreate)=>void;zone:string}){
 const [error,setError]=useState('');
 const set=(v:Partial<TaskCreate>)=>onChange({...value,...v});
 const time=(field:'scheduled_at'|'due_at',v:string)=>{try{set({[field]:toInstant(v,zone)});setError('');}catch(e){setError((e as Error).message);}};
 return <div className="fields">
  <label className="full">Task title<input required maxLength={160} value={value.title} onChange={e=>set({title:e.target.value})} placeholder="What needs to get done?"/></label>
  <label>Plan date<input required type="date" value={value.plan_date} onChange={e=>set({plan_date:e.target.value})}/></label>
  <label>Category<select value={value.category??''} onChange={e=>set({category:e.target.value||null})}><option value="">No category</option>{categories.map(c=><option key={c}>{c}</option>)}</select></label>
  <label>Scheduled start<input type="datetime-local" defaultValue={localInput(value.scheduled_at??null,zone)} onChange={e=>time('scheduled_at',e.target.value)}/></label>
  <label>Deadline<input type="datetime-local" defaultValue={localInput(value.due_at??null,zone)} onChange={e=>time('due_at',e.target.value)}/></label>
  <label>Priority<select value={value.priority??''} onChange={e=>set({priority:(e.target.value||null) as TaskCreate['priority']})}><option value="">No priority</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option></select></label>
  <label>Duration (minutes)<input type="number" min={1} max={1440} value={value.estimated_duration_minutes??''} onChange={e=>set({estimated_duration_minutes:e.target.value?Number(e.target.value):null})}/></label>
  <label className="full">Notes<textarea maxLength={2000} value={value.description??''} onChange={e=>set({description:e.target.value||null})} rows={2} placeholder="Optional details"/></label>
  {error&&<p className="error full">{error}</p>}
 </div>;
}
export function TaskEditor({task,date,zone,onClose,onSaved}:{task?:Task;date:string;zone:string;onClose:()=>void;onSaved:()=>void}){
 const [value,setValue]=useState<TaskCreate>(task?{title:task.title,plan_date:task.plan_date,description:task.description,category:task.category,priority:task.priority,scheduled_at:task.scheduled_at,due_at:task.due_at,estimated_duration_minutes:task.estimated_duration_minutes}:blankTask(date));
 const [remind,setRemind]=useState('');const [error,setError]=useState('');const [busy,setBusy]=useState(false);const [confirm,setConfirm]=useState(false);
 const changed=!!task&&(value.plan_date!==task.plan_date||value.scheduled_at!==task.scheduled_at||value.due_at!==task.due_at);
 async function save(e:React.FormEvent){e.preventDefault();setError('');setBusy(true);
  try {const reminder=remind?toInstant(remind,zone):null;if(reminder&&Date.parse(reminder)<=Date.now())throw Error('Choose a future reminder time.');
   const payload={...value,...(reminder?{reminders:[{remind_at:reminder,channel:'in_app' as const}]}:{})};
   await api.request(task?'PATCH':'POST',task?'/tasks/'+task.id:'/tasks',payload);onSaved();
  }catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 async function remove(){setBusy(true);try{await api.request('DELETE','/tasks/'+task!.id);onSaved();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <Dialog title={task?'Edit task':'Create a task'} subtitle={'Times use '+zone+'.'} onClose={onClose} wide>
  <form onSubmit={save}><TaskFields value={value} onChange={setValue} zone={zone}/>
   <label className="field-label">Add an in-app reminder<input type="datetime-local" value={remind} onChange={e=>setRemind(e.target.value)}/></label>
   {task&&(changed||remind)&&<p className="warning">Saving these changes cancels outstanding reminders. The time above will replace them if provided.</p>}
   {error&&<p role="alert" className="error">{error}</p>}
   {confirm?<div className="confirm-box">Delete this task and its reminders? <button type="button" className="danger" disabled={busy} onClick={remove}>Delete task</button> <button type="button" className="secondary" onClick={()=>setConfirm(false)}>Cancel</button></div>:<div className="dialog-actions">{task&&<button className="text-danger" type="button" onClick={()=>setConfirm(true)}>Delete task</button>}<span className="spacer"/><button type="button" className="secondary" onClick={onClose}>Cancel</button><button className="primary" disabled={busy}>{busy?'Saving…':'Save task'}</button></div>}
  </form>
 </Dialog>;
}

