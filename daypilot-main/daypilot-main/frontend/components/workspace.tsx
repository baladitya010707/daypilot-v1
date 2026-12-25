'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import Link from 'next/link';
import { LayoutDashboard, Mic, ListTodo, CalendarDays, Bell, Inbox, UserRound, Settings, Plus, Menu, ChevronDown, Check } from 'lucide-react';
import { api, demo, clearSessionReads } from '../lib/api';
import { dateInZone, dayLabel, type Dashboard, type Profile, type Task } from '../lib/model';
import { BrandMark, Wordmark, Busy } from './ui';
import { TodayView } from './today';
import Capture from './capture';
import { TaskEditor } from './task-editor';
import { TasksView, CalendarView, RemindersView, NotificationsView, SettingsView, LandingView } from './views';
import { AuthView } from './auth-view';
import { authClient } from '../lib/auth';

const nav=[{path:'/today',label:'Today',icon:LayoutDashboard},{path:'/tasks',label:'Tasks',icon:ListTodo},{path:'/calendar',label:'Calendar',icon:CalendarDays},{path:'/reminders',label:'Reminders',icon:Bell}];
const more=[{path:'/profile',label:'Profile',icon:UserRound},{path:'/notifications',label:'Notifications',icon:Inbox},{path:'/settings',label:'Settings',icon:Settings}];
// Reuse the latest inbox count across route remounts, scoped to the current user.
let inbox:{user:string;count:number;expires:number}|undefined;

export default function Workspace() {
 const path = usePathname();
 const router = useRouter();
 const [user, setUser] = useState<string | null>(null);
 const [error, setError] = useState('');
 const isAuth = ['/login','/signup','/auth/callback','/auth/reset'].includes(path);
 const protectedPage = !isAuth && path !== '/';

 // Supabase may return to the site root when the project uses its default redirect.
 useEffect(() => {
   if (path !== '/' || demo) return;
   const code = new URLSearchParams(location.search).get('code');
   if (code) router.replace('/auth/callback?code=' + encodeURIComponent(code));
 }, [path, router]);

 useEffect(() => {
   if (!protectedPage || demo) return;
   try {
     const { data } = authClient().onAuthStateChange((event,session) => {
       setUser(session?.user.id ?? null);
       if (!session) {inbox=undefined;clearSessionReads();router.replace('/login');}
     });
     return () => data.subscription.unsubscribe();
   } catch (e) { setError((e as Error).message); }
 }, [protectedPage, router]);

 if (path === '/') return <LandingView/>;
 if (isAuth) return <AuthView key={path} path={path}/>;
 if (!demo && !user) return <main className="boot">{error ? <p role="alert">{error} <Link href="/login">Sign in</Link></p> : <Busy/>}</main>;
 return <Planner key={user}/>;
}

function Planner(){
 const pathname=usePathname();const path=pathname.replace(/^\/app(?=\/)/,'');const router=useRouter();
 const [profile,setProfile]=useState<Profile|null>(null);const [dash,setDash]=useState<Dashboard|null>(null);
 const [unread,setUnread]=useState(0);
 const profileId=profile?.id;
 const rememberUnread=useCallback((count:number)=>{
  if(!profileId)return;
  inbox={user:profileId,count,expires:Date.now()+60000};
  setUnread(count);
 },[profileId]);
 useEffect(()=>{
  if(!profileId)return;
  if(path==='/today'){
   if(dash)rememberUnread(dash.unread_notifications);
   return;
  }
  if(path==='/notifications')return;
  if(inbox?.user===profileId&&inbox.expires>Date.now()){
   setUnread(inbox.count);
   return;
  }
  let live=true;
  api.request<unknown[]>('GET','/notifications',undefined,{unread_only:true,limit:1})
   .then(r=>{if(live)rememberUnread(r.meta?.total??r.data.length);})
   .catch(()=>{/* A badge failure must not block the page. */});
  return()=>{live=false;};
 },[path,profileId,dash,rememberUnread]);
 const [today,setToday]=useState('');const [selected,setSelected]=useState('');const [error,setError]=useState('');
 const [revision,setRevision]=useState(0);const [capture,setCapture]=useState<'voice'|'type'|null>(null);
 const [editor,setEditor]=useState<Task|true|null>(null);const [menu,setMenu]=useState(false);const [toast,setToast]=useState('');
 const refresh=useCallback(()=>setRevision(n=>n+1),[]);
 const pendingToast=useRef('');
 const afterRefresh=useCallback(()=>{
  if(pendingToast.current){setToast(pendingToast.current);pendingToast.current='';}
 },[]);
 const notify=useCallback((message:string)=>{
  pendingToast.current=message;
  setDash(null);
  refresh();
 },[refresh]);
 useEffect(()=>{
  let live=true;setError('');
  api.request<Profile>('GET','/profile').then(r=>{if(!live)return;setProfile(r.data);
   const d=dateInZone(new Date(),r.data.timezone);setToday(d);setSelected(s=>s||d);
   if(path==='/settings'||path==='/profile')afterRefresh();
  }).catch(e=>{if(live)setError(e instanceof Error?e.message:'Could not load profile.');});
  return()=>{live=false;};
 },[revision,afterRefresh,path]);
 useEffect(()=>{
  if(!selected||path!=='/today')return;
  let live=true;
  api.request<Dashboard>('GET','/dashboard',undefined,{date:selected}).then(r=>{if(live){setDash(r.data);afterRefresh();}}).catch(e=>{if(live)setError(e.message);});
  return()=>{live=false;};
 },[path,selected,revision,afterRefresh]);
 useEffect(()=>{if(!toast)return;const id=setTimeout(()=>setToast(''),3500);return()=>clearTimeout(id);},[toast]);
 useEffect(()=>{setMenu(false);pendingToast.current='';},[path]);
 useEffect(()=>{if(path!=='/today'&&path!=='/notifications')return;
  let last=Date.now();
  const poll=()=>{if(!document.hidden&&Date.now()-last>10000){last=Date.now();refresh();}};
  const id=setInterval(poll,30000);window.addEventListener('focus',poll);
  return()=>{clearInterval(id);window.removeEventListener('focus',poll);};
 },[path,refresh]);
 const saving=useRef(new Set<string>());
 async function toggle(t:Task){
  if(saving.current.has(t.id))return;
  saving.current.add(t.id);
  const completing=t.status==='pending';
  try{
   await api.request('PATCH','/tasks/'+t.id,{status:completing?'completed':'pending'});
   setToast('');
   pendingToast.current='';
   // Keep the agenda mounted while updating progress and fetching reminder changes.
   setDash(old=>{
    if(!old||!old.tasks.some(item=>item.id===t.id))return old;
    const tasks=old.tasks.map(item=>item.id===t.id?{...item,status:completing?'completed' as const:'pending' as const}:item);
    const completed=tasks.filter(item=>item.status==='completed').length;
    return {...old,tasks,completed_tasks:completed,pending_tasks:old.total_tasks-completed};
   });
   refresh();
  }catch(e){setError((e as Error).message);}
  finally{saving.current.delete(t.id);}
 }
 const current=[...nav,...more].find(n=>n.path===path);
 if(!current)return <div className="boot"><BrandMark/><h1>Page not found</h1><Link href="/app/today">Return to Today</Link></div>;
 const zone=profile?.timezone??'';
 const onEdit=(t:Task)=>setEditor(t);
 const saved=()=>{setEditor(null);setCapture(null);notify('Changes saved');};
 return <div className="app-shell">
  {menu&&<button className="nav-scrim" aria-label="Close navigation" onClick={()=>setMenu(false)}/>}
  <aside className={'sidebar '+(menu?'sidebar-open':'')}>
   <Link href="/app/today"><Wordmark/></Link>
   <div className="side-label">WORKSPACE</div>
   <nav aria-label="Workspace">{nav.map(n=><Link key={n.path} href={'/app'+n.path} className={'side-link '+(path===n.path?'active':'')} aria-current={path===n.path?'page':undefined}><n.icon size={19}/>{n.label}{path===n.path&&<span className="active-mark"/>}</Link>)}</nav>
   <div className="side-label second-label">PREFERENCES</div>
   <nav aria-label="Preferences">{more.map(n=><Link key={n.path} href={'/app'+n.path} className={'side-link '+(path===n.path?'active':'')} aria-current={path===n.path?'page':undefined}><n.icon size={19}/>{n.label}{n.path==='/notifications'&&!!unread&&<span className="count">{unread}</span>}</Link>)}</nav>
   <div className="side-bottom"><div className="side-rule"/><Link className="profile-link" href="/app/profile"><span className="avatar">{(profile?.display_name??'D').slice(0,1).toUpperCase()}</span><span><strong>{profile?.display_name||'Your account'}</strong><small>{demo?'Development demo':'Personal workspace'}</small></span><ChevronDown size={16}/></Link></div>
  </aside>
  <div className="main-area"><header className="topbar"><button className="mobile-menu icon-button" aria-label="Open navigation" onClick={()=>setMenu(true)}><Menu size={21}/></button>
   <div className="breadcrumb"><span>Workspace</span><span className="crumb-slash">/</span><strong>{current.label}</strong></div>
   <div className="top-actions">{!demo && <button className="text-link" onClick={async () => {
     const {error} = await authClient().signOut({scope:'local'});
     if(error) setError(error.message);
   }}>Sign out</button>}{demo&&<span className="demo-tag">Demo</span>}<Link href="/app/notifications" className="icon-button notification-button" aria-label="Notifications"><Bell size={19}/>{!!unread&&<i/>}</Link></div>
  </header>
  <main key={path} className="content workspace-page">
   <div className="page-heading"><div><div className="eyebrow">{path==='/today'&&today?dayLabel(today,{weekday:'long',month:'long',day:'numeric'}).toUpperCase():'PERSONAL WORKSPACE'}</div>
    <h1>{path==='/today'?'Today’s workspace':current.label}</h1>
    <p>{path==='/today'?'A clear view of your day, from first thought to finish.':path==='/tasks'?'Manage the tasks in your workspace.':path==='/calendar'?'Explore your plan by date.':path==='/reminders'?'Manage your upcoming reminders and history.':path==='/notifications'?'Your reminder updates, all in one place.':'Manage your profile and preferences.'}</p>
   </div>{path==='/tasks'&&<div className="inline-actions">
     <button className="secondary" disabled={!selected} onClick={()=>setEditor(true)}><Plus size={17}/> New task</button>
     <button className="primary" disabled={!selected} onClick={()=>setCapture('voice')}><Mic size={17}/> Dictate</button>
   </div>}</div>
   {error&&<div role="alert" className="error error-banner">{error}<button onClick={refresh}>Retry</button></div>}
    {path==='/tasks'&&<TasksView zone={zone} revision={revision} afterRefresh={afterRefresh} onEdit={onEdit} onToggle={toggle} onCreate={()=>setEditor(true)}/>}
    {path==='/reminders'&&<RemindersView zone={zone} revision={revision} afterRefresh={afterRefresh} onChanged={notify} onEdit={onEdit}/>}
    {path==='/notifications'&&<NotificationsView onCount={rememberUnread} zone={zone} revision={revision} afterRefresh={afterRefresh} onChanged={notify} onEdit={onEdit}/>}
   {!profile||!selected?(!error&&!['/tasks','/reminders','/notifications'].includes(path)&&<Busy/>):<>
    {path==='/today'&&(dash&&dash.date===selected?<TodayView selected={selected} today={today} onDate={setSelected} dash={dash} zone={zone} onVoice={()=>setCapture('voice')} onType={()=>setCapture('type')} onEdit={onEdit} onToggle={toggle} onNavigate={p=>router.push('/app'+p)}/>:<Busy/>)}
    {path==='/calendar'&&<CalendarView today={today} zone={zone} revision={revision} afterRefresh={afterRefresh} onEdit={onEdit} onToggle={toggle}/>}
    {path==='/profile'&&<section className="surface-panel settings-panel"><div className="profile-link"><span className="avatar">{(profile.display_name||'D')[0]}</span><div><h2>{profile.display_name||'Your account'}</h2><p>{profile.timezone}</p></div></div><p className="muted">Voice language {profile.voice_language} · Reminder lead {profile.default_reminder_minutes} minutes</p><Link className="text-link" href="/app/settings">Edit preferences</Link></section>}
    {path==='/settings'&&<SettingsView profile={profile} onChanged={notify}/>}
   </>}
  </main></div>
  <nav className="bottom-nav" aria-label="Mobile navigation">
   {nav.slice(0,2).map(n=><Link key={n.path} href={'/app'+n.path} className={path===n.path?'active':''}><n.icon size={20}/><span>{n.label}</span></Link>)}
   <button className="bottom-capture" disabled={!selected} aria-label="Capture a plan" onClick={()=>setCapture('type')}><Plus size={23}/></button>
   {nav.slice(2).map(n=><Link key={n.path} href={'/app'+n.path} className={path===n.path?'active':''}><n.icon size={20}/><span>{n.label}</span></Link>)}
  </nav>
  {capture&&<Capture date={selected||today} zone={zone} language={profile?.voice_language??'en-IN'} startVoice={capture==='voice'} onClose={()=>setCapture(null)} onSaved={saved}/>}
  {editor&&<TaskEditor task={editor===true?undefined:editor} date={selected||today} zone={zone} onClose={()=>setEditor(null)} onSaved={saved}/>}
  {toast&&<div role="status" className="toast"><Check size={16}/> {toast}</div>}
 </div>;
}

