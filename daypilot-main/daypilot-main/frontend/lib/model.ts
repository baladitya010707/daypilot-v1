export type Priority = 'low'|'medium'|'high';
export type TaskStatus = 'pending'|'completed';
export type Channel = 'in_app'|'telegram';
export type Task = {
 id:string; title:string; description:string|null; plan_date:string; category:string|null;
 priority:Priority|null; scheduled_at:string|null; due_at:string|null;
 estimated_duration_minutes:number|null; status:TaskStatus; completed_at:string|null;
 created_at:string; updated_at:string;
};
export type ReminderInput = {remind_at:string; channel:Channel};
export type TaskCreate = Pick<Task,'title'|'plan_date'> & Partial<Pick<Task,'description'|'category'|'priority'|'scheduled_at'|'due_at'|'estimated_duration_minutes'>> & {reminders?:ReminderInput[]};
export type TaskPatch = Partial<TaskCreate> & {status?:TaskStatus};
export type EditIntent = {
 source_date:string; source_time:string|null; source_title:string|null;
 changes:(Exclude<keyof TaskCreate,'reminders'>|'append_notes')[];
};
export type DraftTask = Omit<TaskCreate,'reminders'> & {edit?:EditIntent|null;description:string|null;category:string|null;priority:Priority|null;scheduled_at:string|null;due_at:string|null;estimated_duration_minutes:number|null;reminder_requested?:boolean;suggested_remind_at:string|null;needs_confirmation:boolean;warnings:string[]};
export type Extraction = {tasks:DraftTask[];provider:'gemini'|'rule_based';warnings:string[]};
export type Reminder = {id:string;task_id:string;task_title:string;remind_at:string;channel:Channel;status:'pending'|'processing'|'sent'|'failed'|'cancelled';attempt_count:number;sent_at:string|null;created_at:string;updated_at:string};
export type Notice = {id:string;task_id:string|null;reminder_id:string|null;title:string;message:string;read_at:string|null;created_at:string};
export type Profile = {id:string;display_name:string|null;timezone:string;voice_language:string;default_reminder_minutes:number;in_app_enabled:boolean;browser_notifications_enabled:boolean;created_at:string;updated_at:string};
export type Dashboard = {date:string;total_tasks:number;completed_tasks:number;pending_tasks:number;overdue_count:number;unread_notifications:number;tasks:Task[];overdue_tasks:Task[];pending_reminders:Reminder[];upcoming_reminders:Reminder[]};
export const categories=['Academics','Development','Club','Fitness','Personal','Other'];
export function dateInZone(d:Date,zone:string):string {
 const parts=new Intl.DateTimeFormat('en-CA',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(d);
 const get=(key:string)=>parts.find(p=>p.type===key)?.value ?? '';
 return get('year')+'-'+get('month')+'-'+get('day');
}
export function addDays(day:string,n:number):string {
 const d=new Date(day+'T12:00:00Z'); d.setUTCDate(d.getUTCDate()+n); return d.toISOString().slice(0,10);
}
export function dayLabel(day:string,options:Intl.DateTimeFormatOptions):string {
 return new Intl.DateTimeFormat('en-US',{...options,timeZone:'UTC'}).format(new Date(day+'T12:00:00Z'));
}
export function instantLabel(value:string,zone:string):string {
 return new Intl.DateTimeFormat('en-US',{timeZone:zone,hour:'numeric',minute:'2-digit'}).format(new Date(value));
}
export function localInput(value:string|null,zone:string):string {
 if(!value)return '';
 const p=new Intl.DateTimeFormat('en-CA',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(new Date(value));
 const g=(k:string)=>p.find(x=>x.type===k)?.value ?? '';
 return g('year')+'-'+g('month')+'-'+g('day')+'T'+g('hour')+':'+g('minute');
}
export function toInstant(value:string,zone:string):string|null {
 if(!value)return null;
 const target=Date.parse(value+'Z'); if(!Number.isFinite(target))throw Error('Enter a valid date and time.');
 let guess=target;
 for(let i=0;i<4;i++){
  const local=localInput(new Date(guess).toISOString(),zone);
  const diff=target-Date.parse(local+'Z'); if(!diff)break; guess+=diff;
 }
 if(localInput(new Date(guess).toISOString(),zone)!==value)throw Error('This local time does not exist in the selected timezone.');
 return new Date(guess).toISOString();
}

