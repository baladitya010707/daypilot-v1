import type { Dashboard, DraftTask, Extraction, Notice, Profile, Reminder, Task, TaskCreate, TaskPatch } from './model';
import { addDays, dateInZone, toInstant } from './model';
type Query=Record<string,string|number|boolean|undefined>;
type Envelope<T>={data:T;meta?:{limit:number;offset:number;total:number}};
export class ApiError extends Error { constructor(message:string,public status:number=0,public code:string='NETWORK_ERROR'){super(message);} }
export const demo=process.env.NODE_ENV==='development' && process.env.NEXT_PUBLIC_DEMO_MODE==='true';
export interface Api {
 request<T>(method:string,path:string,body?:unknown,query?:Query,key?:string):Promise<Envelope<T>>;
}
const base=process.env.NEXT_PUBLIC_API_BASE_URL;
let session='';
const reads = new Map<string, Promise<Envelope<unknown>>>();
export function clearSessionReads(){
 session='';
 reads.clear();
 profileCache=undefined;
}
let profileCache: {until:number; value:Envelope<unknown>} | undefined;

function responseMessage(error?:{message?:string; details?:{field:string;message:string}[]}){
 const detail=error?.details?.[0];
 if(!detail)return error?.message??'Something went wrong. Please try again.';
 const labels:Record<string,string>={title:'Task title',plan_date:'Plan date',text:'Your plan',scheduled_at:'Scheduled start',due_at:'Deadline',remind_at:'Reminder time',estimated_duration_minutes:'Duration',task_id:'Task'};
 const name=detail.field.split('.').pop()??'';
 const index=detail.field.match(/^tasks\.(\d+)\./);
 return (index?'Task '+(Number(index[1])+1)+' · ':'')+(labels[name]??name.replaceAll('_',' '))+' — '+detail.message;
}

export const remote:Api={async request<T>(method:string,path:string,body?:unknown,query?:Query,key?:string){
 if(!base)throw new ApiError('Set the API base URL to connect DayPilot.');
 const token = await (await import('./auth')).sessionToken();
 const url=new URL(base.replace(/\/$/,'')+path);
 Object.entries(query??{}).forEach(([k,v])=>{if(v!==undefined&&v!=='')url.searchParams.set(k,String(v));});
 const readKey=url.href;
 // A session change or write must never reuse an earlier read.
 if(token!==session){clearSessionReads();session=token;}
 if(method==='GET'){
  if(path==='/profile'&&profileCache&&profileCache.until>Date.now())return profileCache.value as Envelope<T>;
  const pending=reads.get(readKey);
  if(pending)return pending as Promise<Envelope<T>>;
 }
 const request=async()=>{
 let res:Response;
 try {res=await fetch(url,{method,headers:{Authorization:'Bearer '+token,'Content-Type':'application/json',...(key?{'Idempotency-Key':key}:{})},...(body!==undefined?{body:JSON.stringify(body)}:{})});}
 catch {throw new ApiError('DayPilot could not reach the server. Your changes are still here.');}
 if(res.ok&&method!=='GET'){
  reads.clear();
  if(path==='/profile')profileCache=undefined;
 }
 if(res.status===204)return {data:undefined as T};
 const json=await res.json().catch(()=>null);
 if(!res.ok)throw new ApiError(responseMessage(json?.error),res.status,json?.error?.code??'API_ERROR');
 if(!json || !('data' in json))throw new ApiError('The server returned an unexpected response.');
 return json as Envelope<T>;
 };
 const result=request();
 if(method!=='GET')return result;
 reads.set(readKey,result);
 try{
  const value=await result;
  if(path==='/profile'&&reads.get(readKey)===result)profileCache={until:Date.now()+60000,value};
  return value;
 }finally{if(reads.get(readKey)===result)reads.delete(readKey);}
}};
type Store={tasks:Task[];reminders:Reminder[];notifications:Notice[];profile:Profile;keys:Record<string,{body:string;tasks:Task[]}>};
const storage='daypilot-development-v1';
const now=()=>new Date().toISOString();
const id=()=>crypto.randomUUID();
function seed():Store {
 const zone=Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC';
 const d=dateInZone(new Date(),zone);
 const stamp=(hour:number)=>{const v=new Date(d+'T12:00:00');v.setHours(hour,0,0,0);return v.toISOString();};
 const make=(title:string,category:string,day:string,hour:number|null,status:Task['status']='pending'):Task=>({id:id(),title,category,plan_date:day,scheduled_at:hour===null?null:stamp(hour),due_at:null,priority:null,description:null,estimated_duration_minutes:null,status,completed_at:status==='completed'?now():null,created_at:now(),updated_at:now()});
 const tasks=[make('Review project proposal','Development',d,10),make('Focus session: research notes','Academics',d,14),make('Plan next week’s priorities','Personal',d,null),make('Clear morning inbox','Personal',d,9,'completed'),make('Prepare club meeting notes','Club',addDays(d,1),null)];
 const reminder:Reminder={id:id(),task_id:tasks[1].id,task_title:tasks[1].title,remind_at:new Date(Date.now()+3600000).toISOString(),channel:'in_app',status:'pending',attempt_count:0,sent_at:null,created_at:now(),updated_at:now()};
 return {tasks,reminders:[reminder],notifications:[],profile:{id:id(),display_name:'Alex Morgan',timezone:zone,voice_language:'en-IN',default_reminder_minutes:15,in_app_enabled:true,browser_notifications_enabled:false,created_at:now(),updated_at:now()},keys:{}};
}
let memory:Store|undefined;
function load():Store{
 if(typeof window==='undefined')return seed();
 if(!memory){try{const raw=localStorage.getItem(storage);memory=raw?JSON.parse(raw) as Store:seed();}catch{memory=seed();}}
 return memory!;
}
function persist(s:Store){memory=s;if(typeof window!=='undefined')localStorage.setItem(storage,JSON.stringify(s));}
function validate(t:TaskCreate){
 if(!t.title?.trim()||t.title.length>160||!/^\d{4}-\d{2}-\d{2}$/.test(t.plan_date))throw new ApiError('Enter a title and a valid plan date.',422,'VALIDATION_ERROR');
 if(t.estimated_duration_minutes!=null&&(t.estimated_duration_minutes<1||t.estimated_duration_minutes>1440))throw new ApiError('Duration must be between 1 and 1440 minutes.',422);
 if(t.reminders?.some(r=>!Number.isFinite(Date.parse(r.remind_at))||Date.parse(r.remind_at)<=Date.now()))throw new ApiError('Choose a future reminder time.',422);
}
function createTask(s:Store,t:TaskCreate):Task{
 validate(t);
 const task:Task={id:id(),title:t.title.trim(),plan_date:t.plan_date,description:t.description??null,category:t.category??null,priority:t.priority??null,scheduled_at:t.scheduled_at??null,due_at:t.due_at??null,estimated_duration_minutes:t.estimated_duration_minutes??null,status:'pending',completed_at:null,created_at:now(),updated_at:now()};
 s.tasks.push(task);
 for(const r of t.reminders??[])s.reminders.push({id:id(),task_id:task.id,task_title:task.title,...r,status:'pending',attempt_count:0,sent_at:null,created_at:now(),updated_at:now()});
 return task;
}
function extract(text:string,day:string,zone:string):Extraction{
 const chunks=text.split(/\n|;|\s+and\s+/i).map(x=>x.trim()).filter(Boolean).slice(0,30);
 let currentDay=day;
 const tasks:DraftTask[]=chunks.map(chunk=>{
  let title=chunk;
  if(/\btomorrow\b/i.test(title)){currentDay=addDays(day,1);title=title.replace(/\btomorrow\b[:,]?\s*/ig,'');}
  if(/\btoday\b/i.test(title)){currentDay=day;title=title.replace(/\btoday\b[:,]?\s*/ig,'');}
  const plan=currentDay;title=title.trim();
  const m=title.match(/\b(at|by)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b/i);
  let instant:string|null=null;
  if(m){const h=Number(m[2]);const min=Number(m[3]??0);if(h>=1&&h<=12&&min<60){const hh=String(h%12+(m[4].toLowerCase()==='pm'?12:0)).padStart(2,'0');instant=toInstant(plan+'T'+hh+':'+String(min).padStart(2,'0'),zone);title=title.replace(m[0],'').trim();}}
  const request=/^(?:you should\s+)?(?:remind me|notify me|(?:set|add|create) (?:a )?reminder)(?:\s+to)?\s*/i;
  const reminderRequested=request.test(title);
  title=title.replace(request,'');
  const result:DraftTask={title:title||chunk,plan_date:plan,description:null,category:null,priority:null,scheduled_at:m?.[1].toLowerCase()==='at'?instant:null,due_at:m?.[1].toLowerCase()==='by'?instant:null,estimated_duration_minutes:null,reminder_requested:reminderRequested,suggested_remind_at:reminderRequested?instant:null,needs_confirmation:true,warnings:[]};
  return result;
 });
 return {tasks,provider:'rule_based',warnings:['Demo uses a limited parser. Review every date and time before saving.']};
}
export const mock:Api={async request<T>(method:string,path:string,body?:unknown,query:Query={},key?:string):Promise<Envelope<T>>{
 const s=load(); const b=(body??{}) as Record<string,unknown>;
 let delivered=false;
 for(const r of s.reminders){
  const task=s.tasks.find(t=>t.id===r.task_id);
  if(r.status==='pending'&&Date.parse(r.remind_at)<=Date.now()&&task?.status==='pending'){
   r.status='sent';r.sent_at=now();r.updated_at=now();r.attempt_count++;
   s.notifications.unshift({id:id(),task_id:task.id,reminder_id:r.id,title:'Task reminder',message:task.title,read_at:null,created_at:now()});delivered=true;
  }
 }
 if(delivered)persist(s);
 const reply=(data:unknown,meta?:Envelope<T>['meta'])=>({data:data as T,...(meta?{meta}:{})});
 const list=(rows:unknown[])=>{const limit=Number(query.limit??50),offset=Number(query.offset??0);return reply(rows.slice(offset,offset+limit),{limit,offset,total:rows.length});};
 if(path==='/profile'){if(method==='PATCH'){Object.assign(s.profile,b,{updated_at:now()});persist(s);}return reply(s.profile);}
 if(path==='/ai/extract-tasks'&&method==='POST')return reply(extract(String(b.text??''),String(b.selected_date??dateInZone(new Date(),s.profile.timezone)),s.profile.timezone));
 if(path==='/dashboard'){
  const date=String(query.date??dateInZone(new Date(),s.profile.timezone));
  const tasks=s.tasks.filter(t=>t.plan_date===date);
  const overdue=s.tasks.filter(t=>t.status==='pending'&&t.due_at&&Date.parse(t.due_at)<Date.now());
  const pending=s.reminders.filter(r=>r.status==='pending'&&dateInZone(new Date(r.remind_at),s.profile.timezone)===date).sort((a,b)=>a.remind_at.localeCompare(b.remind_at));
  const data:Dashboard={date,pending_reminders:pending.slice(0,5),total_tasks:tasks.length,completed_tasks:tasks.filter(t=>t.status==='completed').length,pending_tasks:tasks.filter(t=>t.status==='pending').length,overdue_count:overdue.length,unread_notifications:s.notifications.filter(n=>!n.read_at).length,tasks,overdue_tasks:overdue.slice(0,10),upcoming_reminders:s.reminders.filter(r=>r.status==='pending'&&Date.parse(r.remind_at)>Date.now()).sort((a,b)=>a.remind_at.localeCompare(b.remind_at)).slice(0,10)};
  return reply(data);
 }
 if(path==='/tasks/bulk'&&method==='POST'){
  const tasks=b.tasks as TaskCreate[];
  if(!key||!Array.isArray(tasks)||tasks.length<1||tasks.length>30)throw new ApiError('Review the task list.',422);
  if(s.keys[key]){if(s.keys[key].body!==JSON.stringify(tasks))throw new ApiError('This request key was used for different tasks.',409);return reply(s.keys[key].tasks);}
  tasks.forEach(validate);const result=tasks.map(t=>createTask(s,t));s.keys[key]={body:JSON.stringify(tasks),tasks:result};persist(s);return reply(result);
 }
 if(path==='/tasks'){
  if(method==='POST'){const t=createTask(s,b as TaskCreate);persist(s);return reply(t);}
  const q=String(query.q??'').toLowerCase();
  return list(s.tasks.filter(t=>(!query.date||t.plan_date===query.date)&&(!query.start_date||t.plan_date>=String(query.start_date))&&(!query.end_date||t.plan_date<=String(query.end_date))&&(!query.status||t.status===query.status)&&(!query.category||t.category===query.category)&&(!q||(t.title+' '+(t.description??'')).toLowerCase().includes(q))&&(!query.overdue||(t.status==='pending'&&!!t.due_at&&Date.parse(t.due_at)<Date.now()))));
 }
 if(path.startsWith('/tasks/')){
  const task=s.tasks.find(t=>t.id===path.split('/')[2]);if(!task)throw new ApiError('Task not found.',404);
  if(method==='DELETE'){s.tasks=s.tasks.filter(t=>t!==task);s.reminders=s.reminders.filter(r=>r.task_id!==task.id);persist(s);return reply(undefined);}
  if(method==='PATCH'){
   const patch=b as TaskPatch;validate({...task,...patch});
   const changed=['plan_date','scheduled_at','due_at'].some(k=>k in patch&&patch[k as keyof TaskPatch]!==task[k as keyof Task]);
   if(changed||patch.status==='completed'||patch.reminders) s.reminders.forEach(r=>{if(r.task_id===task.id&&r.status==='pending')r.status='cancelled';});
   const {reminders,...fields}=patch;Object.assign(task,fields,{updated_at:now()});
   if(patch.status)task.completed_at=patch.status==='completed'?now():null;
   for(const r of reminders??[])s.reminders.push({id:id(),task_id:task.id,task_title:task.title,...r,status:'pending',attempt_count:0,sent_at:null,created_at:now(),updated_at:now()});
   persist(s);
  }return reply(task);
 }
 if(path==='/reminders'){
  if(method==='POST'){const task=s.tasks.find(t=>t.id===b.task_id&&t.status==='pending');if(!task||Date.parse(String(b.remind_at))<=Date.now())throw new ApiError('Choose a pending task and a future time.',422);const r:Reminder={id:id(),task_id:task.id,task_title:task.title,remind_at:String(b.remind_at),channel:'in_app',status:'pending',attempt_count:0,sent_at:null,created_at:now(),updated_at:now()};s.reminders.push(r);persist(s);return reply(r);}
  return list(s.reminders.filter(r=>(!query.status||r.status===query.status)&&(!query.task_id||r.task_id===query.task_id)));
 }
 if(path.startsWith('/reminders/')){
  const r=s.reminders.find(x=>x.id===path.split('/')[2]);if(!r)throw new ApiError('Reminder not found.',404);
  if(path.endsWith('/snooze')){if(Date.parse(String(b.remind_at))<=Date.now())throw new ApiError('Choose a future time.',422);if(r.status==='pending')r.status='cancelled';const next={...r,id:id(),status:'pending' as const,remind_at:String(b.remind_at),sent_at:null,attempt_count:0,created_at:now(),updated_at:now()};s.reminders.push(next);persist(s);return reply(next);}
  if(method==='DELETE'||b.status==='cancelled')r.status='cancelled';
  if(b.remind_at)r.remind_at=String(b.remind_at);persist(s);return reply(r);
 }
 if(path==='/notifications')return list(s.notifications.filter(n=>!query.unread_only||!n.read_at));
 if(path.startsWith('/notifications/')){const n=s.notifications.find(x=>x.id===path.split('/')[2]);if(!n)throw new ApiError('Notification not found.',404);n.read_at=n.read_at??now();persist(s);return reply(n);}
 throw new ApiError('This operation is unavailable.',404);
}};
export const api:Api=demo?mock:remote;
export async function allTasks(query:Query={}):Promise<Task[]>{
 const result:Task[]=[];let offset=0;
 while(true){const r=await api.request<Task[]>('GET','/tasks',undefined,{...query,limit:100,offset});result.push(...r.data);if(r.data.length<100||r.meta&&result.length>=r.meta.total)break;offset+=100;}
 return result;
}

