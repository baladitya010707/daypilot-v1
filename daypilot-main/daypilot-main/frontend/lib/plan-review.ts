import { localInput, toInstant, type DraftTask, type EditIntent, type Task, type TaskCreate } from './model';

export type Review = {
  id:string; task:TaskCreate; reminder:string; enabled:boolean; warnings:string[];
  editing?:boolean; source?:Task; choice?:Choice;
};
type Choice = { candidates:Task[]; draft:DraftTask; edit?:EditIntent; required:boolean };
const fields=['title','description','plan_date','scheduled_at','due_at','category','priority','estimated_duration_minutes'] as const;
const norm=(text:string)=>text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim();
function copy(task:Task|DraftTask): TaskCreate {
  const {title,description,plan_date,scheduled_at,due_at,category,priority,estimated_duration_minutes}=task;
  return {title,description,plan_date,scheduled_at,due_at,category,priority,estimated_duration_minutes};
}
function sameMinute(a:string,b:string,zone:string){
  return localInput(a,zone)===localInput(b,zone);
}
export function changes(before:Task,after:TaskCreate):Partial<TaskCreate>{
  const delta=Object.fromEntries(fields.filter(k=>after[k]!==undefined && after[k]!==before[k] &&
    !((k==='scheduled_at'||k==='due_at') && after[k] && before[k] && Date.parse(after[k])===Date.parse(before[k]))).map(k=>[k,after[k]]));
  return after.reminders?{...delta,reminders:after.reminders}:delta;
}

function applyEdit(source:Task, draft:DraftTask, edit:EditIntent, zone:string){
  const next=copy(source);
  for(const field of edit.changes){
    if(field==='append_notes'){
      const note=draft.description?.trim();
      if(note&&!source.description?.includes(note))next.description=[source.description,note].filter(Boolean).join('\n');
    }else if(fields.includes(field)&&draft[field]!==undefined){
      if((field==='scheduled_at'||field==='due_at')&&draft.needs_confirmation&&!draft[field])continue;
      Object.assign(next,{[field]:draft[field]});
    }
  }
  if(next.plan_date!==source.plan_date){
    for(const key of ['scheduled_at','due_at'] as const){
      if(source[key]&&!edit.changes.includes(key)){
        const original=localInput(source[key],zone);
        if(original.startsWith(source.plan_date))next[key]=toInstant(next.plan_date+original.slice(10),zone);
      }
    }
  }
  return next;
}

export function selectTarget(row:Review, id:string, zone:string):Review {
  const choice=row.choice;
  if(!choice)return row;
  const {draft,edit,candidates}=choice;
  const source=candidates.find(t=>t.id===id);
  const required=!source && (!!edit || id!=='new');
  const task=source?applyEdit(source,draft,edit??{
    source_date:source.plan_date,source_title:null,source_time:null,
    changes:[...(draft.title!==source.title?['title' as const]:[]),...(draft.description?['append_notes' as const]:[])],
  },zone):copy(draft);
  return {...row,choice:{...choice,required},source,task,editing:row.enabled||!!source&&!Object.keys(changes(source,task)).length};
}

function findTarget(tasks:Task[], edit:EditIntent, zone:string){
  const title=norm(edit.source_title??'');
  const byTime=edit.source_time?tasks.filter(t=>[t.scheduled_at,t.due_at].some(instant=>
    instant&&localInput(instant,zone)===edit.source_date+'T'+edit.source_time)):tasks;
  if(!title)return edit.source_time?byTime:[];
  const exact=byTime.filter(t=>norm(t.title)===title);
  if(exact.length)return exact;
  return byTime.filter(t=>(' '+norm(t.title)+' ').includes(' '+title+' '));
}

// A recognizer or offline parser may lose the edit metadata. Never silently create
// a task from an explicit change request, even when its original time is missing.
function looksLikeEdit(text:string){
  return /\b(?:reschedule|rename|postpone|push back|move (?:my|the)|(?:change|update|edit|modify|shift|move|replace)\b.{0,55}\b(?:task|appointment|plan|meeting|schedule|from|to|\d{1,2}\s*(?:am|pm))|(?:add|give)\b.{0,24}\b(?:context|details|notes?)\b.{0,28}\b(?:to|for)|(?:for|about) (?:my|the)\b.{0,28}\btask)\b/i.test(text);
}
function recoverEdit(text:string, day:string, draft:DraftTask):EditIntent{
  const m=text.match(/\b(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])\.?m\b/i);
  const time=m?String(Number(m[1])%12+(m[3].toLowerCase()==='p'?12:0)).padStart(2,'0')+':'+(m[2]??'00'):null;
  const notes=text.match(/\b(?:context|notes?|details)\s*(?:that|is|with)?\s*[:,–-]?\s*(.+)$/i);
  const rename=text.match(/\b(?:rename|change|update|modify|replace)\b.+?\b(?:to|with)\s+(.+)$/i);
  const edit:EditIntent={source_date:day,source_time:time,source_title:null,changes:[]};
  if(notes&&!/^(?:to|for)\b/i.test(notes[1])){
    draft.description=notes[1].trim();
    edit.changes=['append_notes'];
  }else if(rename&&!/\d\s*(?:am|pm)\b|\b(?:tomorrow|today|priority)\b/i.test(rename[1])){
    draft.title=rename[1].trim();
    edit.changes=['title'];
  }
  return edit;
}

export async function prepareReview(drafts:DraftTask[], text:string, date:string, zone:string,
  list:(day:string)=>Promise<Task[]>):Promise<Review[]>{
  const guard=looksLikeEdit(text)&&!drafts.some(d=>d.edit);
  if(guard&&drafts.length>1)throw Error('I couldn’t separate this update from the other tasks. Try the update on its own.');
  const days=new Map<string,Promise<Task[]>>();
  const rows:Review[]=[];
  for(const input of drafts){
    const d={...input};
    const edit=d.edit??(guard?recoverEdit(text,date,d):undefined);
    const day=edit?.source_date??d.plan_date;
    if(!days.has(day))days.set(day,list(day));
    const tasks=(await days.get(day)!).filter(t=>t.plan_date===day&&t.status==='pending');
    const row:Review={id:crypto.randomUUID(),task:copy(d),reminder:localInput(d.suggested_remind_at,zone),enabled:!!d.reminder_requested,editing:!!d.reminder_requested,warnings:d.warnings??[]};
    if(edit){
      if(!tasks.length)throw Error('No pending tasks found for '+day+'. Check the date or name of the task to update.');
      const matches=findTarget(tasks,edit,zone);
      row.choice={draft:d,edit,candidates:matches.length?matches:tasks,required:true};
      if(!matches.length)row.warnings=[...row.warnings,'Choose the original task. I couldn’t match it with confidence.'];
      if(!edit.changes.length&&!row.enabled)row.warnings=[...row.warnings,'Review the original task and enter the change you want.'];
      rows.push(selectTarget(row,matches.length===1?matches[0].id:'',zone));
    }else{
      const collisions=tasks.filter(t=>norm(t.title)===norm(d.title)||[t.scheduled_at,t.due_at].some(at=>
        at&&[d.scheduled_at,d.due_at].some(next=>next&&sameMinute(at,next,zone))));
      if(collisions.length)row.choice={draft:d,candidates:collisions,required:true};
      rows.push(row);
    }
  }
  return rows;
}
