'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ArrowRight, CircleAlert, Eye, EyeOff, LockKeyhole, Mail } from 'lucide-react';
import { demo } from '../lib/api';
import { authClient } from '../lib/auth';
import { Wordmark } from './ui';
import { AccountLink } from './account-transition';
import Image from 'next/image';

function fieldHint(field:HTMLInputElement | null){
  if (!field) return '';
  if (field.name==='email') {
    if (!field.value.trim()) return 'Enter your email address.';
    if (field.validity.typeMismatch) return 'Use an email address like you@example.com.';
  } else {
    if (!field.value) return 'Enter your password.';
    if (field.value.length<field.minLength) return 'Use at least six characters.';
  }
  return '';
}

export function AuthView({path}: {path:string}) {
  const router = useRouter();
  const [issues,setIssues]=useState({email:'',password:''});
  function recheck(field:HTMLInputElement){
    const name=field.name as 'email'|'password';
    if(issues[name])setIssues({...issues,[name]:fieldHint(field)});
  }
  const [forgot, setForgot] = useState(false);
  const [shown, setShown] = useState(false);
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const signup = path === '/signup';
  const callback = path === '/auth/callback';
  const reset = path === '/auth/reset';
  const [ready, setReady] = useState(!callback && !reset);

  useEffect(() => {
    if (demo) return;
    let active = true;
    async function restore() {
      try {
        const {data,error} = await authClient().getSession();
        if (!active) return;
        if (error) throw error;
        if (data.session && !reset) router.replace('/app/today');
        else if (data.session) setReady(true);
        else if (callback) setError('Sign-in was interrupted or the link expired. Please sign in again.');
        else if (reset) setError('This reset link is invalid or expired. Request a new link to continue.');
      } catch (e) { if (active) setError((e as Error).message); }
    }
    restore();
    return () => { active = false; };
  }, [callback, reset, router]);

  async function continueWithGoogle() {
    if (busy) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const { error } = await authClient().signInWithOAuth({
        provider: 'google',
        options: { redirectTo: location.origin + '/auth/callback' },
      });
      if (error) throw error;
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const mailField=event.currentTarget.querySelector<HTMLInputElement>('input[name=email]');
    const passField=event.currentTarget.querySelector<HTMLInputElement>('input[name=password]');
    const next={email:fieldHint(mailField),password:fieldHint(passField)};
    setIssues(next);
    if(next.email||next.password){
      setError('');
      setNotice('');
      (next.email?mailField:passField)?.focus();
      return;
    }
    const password=passField?.value??'';
    setBusy(true);
    setNotice('');
    setError('');
    try {
      const auth = authClient();
      if (forgot) {
        const result = await auth.resetPasswordForEmail(email.trim(), {redirectTo: location.origin + '/auth/reset'});
        if (result.error) throw result.error;
        setNotice('Check your email for a reset link if this account exists.');
      } else if (reset) {
        const result = await auth.updateUser({ password });
        if (result.error) throw result.error;
        router.replace('/app/today');
      } else {
        const credentials = { email: email.trim(), password };
        const result = signup
          ? await auth.signUp({ ...credentials, options: {emailRedirectTo: location.origin + '/auth/callback'} })
          : await auth.signInWithPassword(credentials);
        if (result.error) throw result.error;
        if (result.data.session) router.replace('/app/today');
        else setNotice('Check your email to confirm your account, then sign in.');
      }
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const title = callback ? error ? 'Sign-in incomplete' : 'Signing you in…' : reset ? 'New password' : forgot ? 'Reset password' : signup ? <>Create your <em>account</em></> : 'Sign in';
  const action = reset ? 'Save password' : forgot ? 'Send reset link' : signup ? 'Sign up' : 'Sign in';
  return <main className="account-screen">
    <header className="landing-nav">
      <Link href="/"><Wordmark/></Link>
      <Link className="nav-login" href="/">Back to home</Link>
    </header>
    <div className="account-layout">
    <div className="account-panel">
      <section className="account-form">
        <h1>{title}</h1>
        {demo ? <><p>Local demo mode is on. Try the planner with example tasks.</p>
          <Link className="account-submit" href="/app/today">Open demo workspace <ArrowRight size={18}/></Link></>
        : ready && <form noValidate onSubmit={submit}>
          {!reset && <label>Email address<div className="account-field"><Mail size={18}/>
            <input type="email" name="email" placeholder="you@example.com" autoComplete="email" required value={email} aria-invalid={!!issues.email} aria-describedby={issues.email?'email-hint':undefined}
             onChange={e => {setEmail(e.target.value);recheck(e.target);}}/></div></label>}
          {!reset&&issues.email&&<span role="alert" className="field-hint" id="email-hint"><CircleAlert size={15}/>{issues.email}</span>}
          {!forgot && <label>{reset ? 'New password' : 'Password'}<div className="account-field"><LockKeyhole size={18}/>
            <input type={shown ? 'text' : 'password'} name="password" onChange={e=>recheck(e.target)} aria-invalid={!!issues.password} aria-describedby={issues.password?'password-hint':undefined} required minLength={signup || reset ? 6 : 1} autoComplete={signup || reset ? 'new-password' : 'current-password'}/>
            <button type="button" aria-label={shown ? 'Hide password' : 'Show password'} onClick={()=>setShown(!shown)}>{shown ? <EyeOff size={18}/> : <Eye size={18}/>}</button>
          </div></label>}
          {!forgot&&issues.password&&<span role="alert" className="field-hint" id="password-hint"><CircleAlert size={15}/>{issues.password}</span>}
          {!signup && !reset && <button type="button" className="recover" onClick={()=>{setIssues({email:'',password:''});setForgot(!forgot);setError('');setNotice('');}}>{forgot ? 'Back to sign in' : 'Forgot password?'}</button>}
          <button className="account-submit" disabled={busy}>{busy ? 'Please wait…' : action}<ArrowRight size={18}/></button>
          {!forgot && !reset && <>
            <div className="account-divider">or</div>
            <button type="button" className="google-login" disabled={busy} onClick={continueWithGoogle}>
              <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
                <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.76h3.57c2.09-1.92 3.27-4.76 3.27-8.09Z"/>
                <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.76c-.99.66-2.25 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.16v2.84A11 11 0 0 0 12 23Z"/>
                <path fill="#FBBC05" d="M5.84 14.1a6.62 6.62 0 0 1 0-4.2V7.05H2.16a11 11 0 0 0 0 9.9Z"/>
                <path fill="#EA4335" d="M12 5.36c1.62 0 3.06.56 4.2 1.64l3.15-3.15A10.58 10.58 0 0 0 12 1a11 11 0 0 0-9.84 6.05L5.84 9.9C6.71 7.29 9.14 5.36 12 5.36Z"/>
              </svg>
              Continue with Google
            </button>
          </>}
        </form>}
        {error && <p className="error" role="alert">{error}</p>}
        {notice && <p role="status">{notice}</p>}
        <p className="switch-account">{signup ? 'Already have an account? ' : !callback && !reset ? 'New to DayPilot? ' : ''}
          <AccountLink href={signup || callback || reset ? '/login' : '/signup'}>{signup || callback || reset ? 'Sign in' : 'Create an account'}</AccountLink>
        </p>
      </section>
    </div>
    <aside className="account-art" aria-hidden="true">
      <div className="studio-orbit">
        <div className="studio-disc"/>
        <svg viewBox="0 0 500 500" className="sound-trail">
          {Array.from({length:11},(_,i)=><path key={i} d={`M0 260 Q76 ${130+i*18} 153 260 T310 260 T500 240`}/>)}
        </svg>
        <Image priority unoptimized alt="" className="studio-mic" src="/studio.webp" width={864} height={864}/>
        <Image unoptimized alt="" className="studio-check" src="/done.webp" width={360} height={360}/>
        <Image unoptimized alt="" className="studio-bell" src="/chime.webp" width={360} height={360}/>
        <i/><i/><i/>
      </div>
    </aside>
    </div>
  </main>;
}
