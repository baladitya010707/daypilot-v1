import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';
const encode=s=>'data:text/javascript;base64,'+Buffer.from(s).toString('base64');
async function compile(path){
 const source=await readFile(new URL(path,import.meta.url),'utf8');
 return ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText;
}
const modelUrl=encode(await compile('../lib/model.ts'));
const model=await import(modelUrl);
const apiUrl=encode((await compile('../lib/api.ts')).replaceAll("'./model'",JSON.stringify(modelUrl))
 .replace("'./auth'",JSON.stringify(encode('export async function sessionToken(){return "test-session";}'))));
process.env.NODE_ENV='development';
process.env.NEXT_PUBLIC_DEMO_MODE='true';
process.env.NEXT_PUBLIC_API_BASE_URL='http://localhost:8000/api/v1';
const storage=new Map();
globalThis.window={};
globalThis.localStorage={getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v)};
const {mock,ApiError,demo}=await import(apiUrl);
test('date helpers preserve date-only values and convert profile wall time',()=>{
 assert.equal(model.addDays('2026-12-31',1),'2027-01-01');
 const instant=model.toInstant('2026-12-22T10:00','Asia/Kolkata');
 assert.equal(instant,'2026-12-22T04:30:00.000Z');
 assert.equal(model.localInput(instant,'Asia/Kolkata'),'2026-12-22T10:00');
 assert.throws(()=>model.toInstant('2026-03-08T02:30','America/New_York'));
});
test('development demo is explicit and capture separates deadline from start',async()=>{
 assert.equal(demo,true);
 const r=await mock.request('POST','/ai/extract-tasks',{text:'Tomorrow submit assignment by 10 AM and attend meeting at 3 PM',selected_date:'2026-12-21'});
 assert.equal(r.data.provider,'rule_based');
 assert.equal(r.data.tasks.length,2);
 assert.equal(r.data.tasks[0].plan_date,'2026-12-22');
 assert.ok(r.data.tasks[0].due_at);
 assert.equal(r.data.tasks[0].scheduled_at,null);
 assert.ok(r.data.tasks[1].scheduled_at);
});
test('bulk confirmation is idempotent and task changes persist',async()=>{
 const tasks=[{title:'Test task',plan_date:'2026-12-22'}];
 const first=await mock.request('POST','/tasks/bulk',{tasks},undefined,'test-key');
 const retry=await mock.request('POST','/tasks/bulk',{tasks},undefined,'test-key');
 assert.equal(first.data[0].id,retry.data[0].id);
 await assert.rejects(()=>mock.request('POST','/tasks/bulk',{tasks:[{...tasks[0],title:'Different'}]},undefined,'test-key'),e=>e instanceof ApiError&&e.status===409);
 const id=first.data[0].id;
 const changed=await mock.request('PATCH','/tasks/'+id,{status:'completed'});
 assert.equal(changed.data.status,'completed');
 await mock.request('DELETE','/tasks/'+id);
 await assert.rejects(()=>mock.request('GET','/tasks/'+id),e=>e.status===404);
 assert.ok(storage.size);
});
test('invalid batch is rejected without partial writes',async()=>{
 const before=await mock.request('GET','/tasks');
 await assert.rejects(()=>mock.request('POST','/tasks/bulk',{tasks:[{title:'Valid',plan_date:'2026-12-22'},{title:'',plan_date:'2026-12-22'}]},undefined,'bad-key'));
 const after=await mock.request('GET','/tasks');
 assert.equal(before.meta.total,after.meta.total);
});
test('remote adapter surfaces API and network errors',async()=>{
 const {remote}=await import(apiUrl);
 const original=globalThis.fetch;
 try {
  globalThis.fetch=async(url, options)=>{
    assert.equal(options.headers.Authorization, 'Bearer test-session');
    return new Response('{"data":[]}', {status:200});
  };
  await remote.request('GET','/tasks');
  globalThis.fetch=async()=>new Response(JSON.stringify({error:{code:'VALIDATION_ERROR',message:'Review this task.'}}),{status:422});
  await assert.rejects(()=>remote.request('POST','/tasks',{}),e=>e.status===422&&e.code==='VALIDATION_ERROR');
  globalThis.fetch=async()=>{throw new TypeError('offline');};
  await assert.rejects(()=>remote.request('GET','/dashboard'),e=>e.code==='NETWORK_ERROR');
 } finally {globalThis.fetch=original;}
});
test('demo is disabled in production even when the flag is set',async()=>{
 process.env.NODE_ENV='production';
 try {const production=await import(apiUrl+'#production');assert.equal(production.demo,false);}
 finally {process.env.NODE_ENV='development';}
});
test('concurrent reads share work, and writes invalidate pending reads',async()=>{
 const {remote}=await import(apiUrl+'#dedup');
 const original=globalThis.fetch;
 const pending=[];
 try {
  globalThis.fetch=async(_url,options)=>{
   if(options.method!=='GET')return Response.json({data:{}});
   return new Promise(resolve=>pending.push(value=>resolve(Response.json({data:value}))));
  };
  const read=()=>remote.request('GET','/tasks',undefined,{q:'test'});
  const first=read(),second=read();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(pending.length,1);
  await remote.request('PATCH','/tasks/1',{title:'new'});
  const next=read();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(pending.length,2);
  pending[1](['new']);pending[0](['old']);
  assert.deepEqual((await next).data,['new']);
  assert.deepEqual(await first,await second);
 }finally{globalThis.fetch=original;}
});

test('batch validation identifies the draft and field',async()=>{
 const {remote}=await import(apiUrl);
 const original=globalThis.fetch;
 try{
  globalThis.fetch=async()=>Response.json({error:{details:[{field:'tasks.1.title',message:'Enter a title.'}]}},{status:422});
  await assert.rejects(remote.request('POST','/tasks/bulk',{}),/Task 2 · Task title.*Enter a title/);
 }finally{globalThis.fetch=original;}
});

const {recordSession}=await import(encode(await compile('../lib/record-session.ts')));
function recording(t, prefix=''){
 t.mock.timers.enable({apis:['Date','setTimeout'],now:100000});
 const finished=[];
 const recognizer={
  start(){this.onstart();},stop(){this.onend();},abort(){},
  say(transcript){this.onresult({results:[[{transcript}]]});}
 };
 const session=recordSession(recognizer,'en-IN',prefix,{
  ready(){},transcript(){},finish(...args){finished.push(args);}
 });
 session.start();
 return {recognizer,session,finished,tick:ms=>t.mock.timers.tick(ms)};
}
test('automatic review waits for a pause, including speech after an interim result',t=>{
 const {recognizer,session,finished,tick}=recording(t);
 recognizer.say('Lunch at');
 tick(2200);
 session.sound();
 tick(1600);
 assert.equal(finished.length,0);
 recognizer.say('Lunch at 130');
 tick(3200);
 assert.deepEqual(finished,[['Lunch at 130',true,'']]);
});
test('empty recording ends without sending existing text to the model',t=>{
 const {finished,tick}=recording(t,'Typed plan');
 tick(10000);
 assert.equal(finished[0][0],'Typed plan');
 assert.equal(finished[0][1],false);
 assert.match(finished[0][2],/No speech/);
});
test('manual finish uses the final recognition result exactly once',t=>{
 const {recognizer,session,finished,tick}=recording(t);
 recognizer.say('Lunch');
 recognizer.stop=()=>{recognizer.say('Lunch at one thirty');recognizer.onend();};
 session.stop('review');
 tick(20000);
 assert.deepEqual(finished,[['Lunch at one thirty',true,'']]);
});
test('switching to typing keeps speech and never triggers review',t=>{
 const {recognizer,session,finished,tick}=recording(t,'Walk.');
 recognizer.say('Dinner at seven');
 session.stop('edit');
 tick(20000);
 assert.deepEqual(finished,[['Walk. Dinner at seven',false,'']]);
});
test('closing aborts recognition and cancels the automatic review',t=>{
 const {recognizer,session,finished,tick}=recording(t);
 recognizer.say('Lunch');
 session.cancel();
 tick(20000);
 assert.deepEqual(finished,[]);
 assert.equal(recognizer.onend,null);
});

