'use client';
import { useCallback, useEffect, useState } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import Link from 'next/link';
import { LayoutDashboard, ListTodo, CalendarDays, Bell, Inbox, UserRound, Settings, Plus, Menu, ChevronDown, Check } from 'lucide-react';
import { api, demo } from '../lib/api';
import { dateInZone, dayLabel, type Dashboard, type Profile, type Task } from '../lib/model';
import { BrandMark, Busy } from './ui';
import { TodayView } from './today';
import Capture from './capture';
import { TaskEditor } from './task-editor';
import { TasksView, CalendarView, RemindersView, NotificationsView, SettingsView, AuthView, LandingView } from './views';
const nav=[{path:'/today',label:'Today',icon:LayoutDashboard},{path:'/tasks',label:'Tasks',icon:ListTodo},{path:'/calendar',label:'Calendar',icon:CalendarDays},{path:'/reminders',label:'Reminders',icon:Bell}];
const more=[{path:'/profile',label:'Profile',icon:UserRound},{path:'/notifications',label:'Notifications',icon:Inbox},{path:'/settings',label:'Settings',icon:Settings}];
export default function Workspace(){
 const pathname=usePathname();const path=pathname.replace(/^\/app(?=\/)/,'');const router=useRouter();
 const [profile,setProfile]=useState<Profile|null>(null);const [dash,setDash]=useState<Dashboard|null>(null);
 const [today,setToday]=useState('');const [selected,setSelected]=useState('');const [error,setError]=useState('');
 const [revision,setRevision]=useState(0);const [capture,setCapture]=useState<'voice'|'type'|null>(null);
 const [editor,setEditor]=useState<Task|true|null>(null);const [menu,setMenu]=useState(false);const [toast,setToast]=useState('');
 const refresh=useCallback(()=>setRevision(n=>n+1),[]);
 const notify=useCallback((m:string)=>{setToast(m);refresh();},[refresh]);
 const auth=path==='/login'||path==='/signup'||path==='/auth/callback';
 useEffect(()=>{
  if(path==='/')return;
  if(!demo&&!auth&&path!=='/')router.replace('/login');
 },[path,router,auth]);
 useEffect(()=>{
  if(auth||path==='/')return;
  let live=true;setError('');
  api.request<Profile>('GET','/profile').then(r=>{if(!live)return;setProfile(r.data);
   const d=dateInZone(new Date(),r.data.timezone);setToday(d);setSelected(s=>s||d);
  }).catch(e=>{if(live)setError(e instanceof Error?e.message:'Could not load profile.');});
  return()=>{live=false;};
 },[revision,auth,path]);
 useEffect(()=>{
  if(!selected||auth)return;
  let live=true;
  api.request<Dashboard>('GET','/dashboard',undefined,{date:selected}).then(r=>{if(live)setDash(r.data);}).catch(e=>{if(live)setError(e.message);});
  return()=>{live=false;};
 },[selected,revision,auth]);
 useEffect(()=>{if(!toast)return;const id=setTimeout(()=>setToast(''),3500);return()=>clearTimeout(id);},[toast]);
 useEffect(()=>{setMenu(false);},[path]);
 useEffect(()=>{if(path!=='/today'&&path!=='/notifications')return;
  const id=setInterval(refresh,30000);window.addEventListener('focus',refresh);
  return()=>{clearInterval(id);window.removeEventListener('focus',refresh);};
 },[path,refresh]);
 async function toggle(t:Task){try{await api.request('PATCH','/tasks/'+t.id,{status:t.status==='pending'?'completed':'pending'});notify(t.status==='pending'?'Task completed':'Task reopened');}catch(e){setError((e as Error).message);}}
 if(path==='/')return <LandingView/>;
 if(auth)return <AuthView mode={path==='/signup'?'signup':path==='/auth/callback'?'callback':'login'}/>;
 const current=[...nav,...more].find(n=>n.path===path);
 if(!current)return <div className="boot"><BrandMark/><h1>Page not found</h1><Link href="/app/today">Return to Today</Link></div>;
 const zone=profile?.timezone??'UTC';
 const onEdit=(t:Task)=>setEditor(t);
 const saved=()=>{setEditor(null);setCapture(null);notify('Changes saved');};
 return <div className="app-shell">
  {menu&&<button className="nav-scrim" aria-label="Close navigation" onClick={()=>setMenu(false)}/>}
  <aside className={'sidebar '+(menu?'sidebar-open':'')}>
   <Link className="brand" href="/app/today"><BrandMark/><span>DayPilot<span className="brand-period">.</span></span></Link>
   <div className="side-label">WORKSPACE</div>
   <nav aria-label="Workspace">{nav.map(n=><Link key={n.path} href={'/app'+n.path} className={'side-link '+(path===n.path?'active':'')} aria-current={path===n.path?'page':undefined}><n.icon size={19}/>{n.label}{path===n.path&&<span className="active-mark"/>}</Link>)}</nav>
   <div className="side-label second-label">PREFERENCES</div>
   <nav aria-label="Preferences">{more.map(n=><Link key={n.path} href={'/app'+n.path} className={'side-link '+(path===n.path?'active':'')} aria-current={path===n.path?'page':undefined}><n.icon size={19}/>{n.label}{n.path==='/notifications'&&!!dash?.unread_notifications&&<span className="count">{dash.unread_notifications}</span>}</Link>)}</nav>
   <div className="side-bottom"><div className="side-rule"/><Link className="profile-link" href="/app/profile"><span className="avatar">{(profile?.display_name??'D').slice(0,1).toUpperCase()}</span><span><strong>{profile?.display_name||'Your account'}</strong><small>{demo?'Development demo':'Personal workspace'}</small></span><ChevronDown size={16}/></Link></div>
  </aside>
  <div className="main-area"><header className="topbar"><button className="mobile-menu icon-button" aria-label="Open navigation" onClick={()=>setMenu(true)}><Menu size={21}/></button>
   <div className="breadcrumb"><span>Workspace</span><span className="crumb-slash">/</span><strong>{current.label}</strong></div>
   <div className="top-actions">{demo&&<span className="demo-tag">Demo</span>}<Link href="/app/notifications" className="icon-button notification-button" aria-label="Notifications"><Bell size={19}/>{!!dash?.unread_notifications&&<i/>}</Link></div>
  </header>
  <main className="content">
   <div className="page-heading"><div><div className="eyebrow">{path==='/today'&&today?dayLabel(today,{weekday:'long',month:'long',day:'numeric'}).toUpperCase():'PERSONAL WORKSPACE'}</div>
    <h1>{path==='/today'?'Today’s workspace':current.label}</h1>
    <p>{path==='/today'?'A clear view of your day, from first thought to finish.':path==='/tasks'?'Manage the tasks in your workspace.':path==='/calendar'?'Explore your plan by date.':path==='/reminders'?'Manage your upcoming reminders and history.':path==='/notifications'?'Your reminder updates, all in one place.':'Manage your profile and preferences.'}</p>
   </div>{path==='/tasks'&&<button className="primary" onClick={()=>setEditor(true)}><Plus size={17}/> New task</button>}</div>
   {error&&<div role="alert" className="error error-banner">{error}<button onClick={refresh}>Retry</button></div>}
   {!profile||!selected?<Busy/>:<>
    {path==='/today'&&(dash&&dash.date===selected?<TodayView selected={selected} today={today} onDate={setSelected} dash={dash} zone={zone} onVoice={()=>setCapture('voice')} onType={()=>setCapture('type')} onEdit={onEdit} onToggle={toggle} onNavigate={p=>router.push('/app'+p)}/>:<Busy/>)}
    {path==='/tasks'&&<TasksView zone={zone} revision={revision} onEdit={onEdit} onToggle={toggle} onCreate={()=>setEditor(true)}/>}
    {path==='/calendar'&&<CalendarView today={today} zone={zone} revision={revision} onEdit={onEdit} onToggle={toggle}/>}
    {path==='/reminders'&&<RemindersView zone={zone} revision={revision} onChanged={notify} onEdit={onEdit}/>}
    {path==='/notifications'&&<NotificationsView zone={zone} revision={revision} onChanged={notify} onEdit={onEdit}/>}
    {path==='/profile'&&<section className="surface-panel settings-panel"><div className="profile-link"><span className="avatar">{(profile.display_name||'D')[0]}</span><div><h2>{profile.display_name||'Your account'}</h2><p>{profile.timezone}</p></div></div><p className="muted">Voice language {profile.voice_language} · Reminder lead {profile.default_reminder_minutes} minutes</p><Link className="text-link" href="/app/settings">Edit preferences</Link></section>}
    {path==='/settings'&&<SettingsView profile={profile} onChanged={notify}/>}
   </>}
  </main></div>
  <nav className="bottom-nav" aria-label="Mobile navigation">
   {nav.slice(0,2).map(n=><Link key={n.path} href={'/app'+n.path} className={path===n.path?'active':''}><n.icon size={20}/><span>{n.label}</span></Link>)}
   <button className="bottom-capture" aria-label="Capture a plan" onClick={()=>setCapture('type')}><Plus size={23}/></button>
   {nav.slice(2).map(n=><Link key={n.path} href={'/app'+n.path} className={path===n.path?'active':''}><n.icon size={20}/><span>{n.label}</span></Link>)}
  </nav>
  {capture&&<Capture date={selected||today} zone={zone} language={profile?.voice_language??'en-IN'} startVoice={capture==='voice'} onClose={()=>setCapture(null)} onSaved={saved}/>}
  {editor&&<TaskEditor task={editor===true?undefined:editor} date={selected||today} zone={zone} onClose={()=>setEditor(null)} onSaved={saved}/>}
  {toast&&<div role="status" className="toast"><Check size={16}/> {toast}</div>}
 </div>;
}

