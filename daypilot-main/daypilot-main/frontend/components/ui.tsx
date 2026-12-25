'use client';
import { useEffect, useRef } from 'react';
import { X, CalendarDays, LoaderCircle } from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';
export function BrandMark(){return <svg viewBox="0 0 40 40" aria-hidden="true" className="brand-mark"><rect width="40" height="40" rx="13" fill="var(--accent)"/><path d="M7 26h26M11 22a9 9 0 0 1 18 0M20 8v4M9 13l3 3M31 13l-3 3" fill="none" stroke="var(--ink)" strokeWidth="2.5" strokeLinecap="round"/><path d="M15 30h10" stroke="var(--ink)" strokeWidth="2.5" strokeLinecap="round"/></svg>}
export function Wordmark() {
  return <span className="brand"><BrandMark/><span>DayPilot<span className="brand-period">.</span></span></span>;
}
export function Dialog({title,subtitle,onClose,children,wide=false}:{title:string;subtitle?:string;onClose:()=>void;children:React.ReactNode;wide?:boolean}){
 const ref=useRef<HTMLDialogElement>(null);const reduced=useReducedMotion();
 useEffect(()=>{const d=ref.current;d?.showModal();return()=>{d?.close();};},[]);
 return <dialog ref={ref} className={'dialog '+(wide?'dialog-wide':'')} onCancel={e=>{e.preventDefault();onClose();}} onClick={e=>{if(e.target===e.currentTarget)onClose();}}>
  <motion.div className="dialog-content" initial={reduced?false:{opacity:0,y:8}} animate={{opacity:1,y:0}} transition={{duration:.18}}>
   <div className="dialog-heading"><div><h2>{title}</h2>{subtitle&&<p>{subtitle}</p>}</div><button className="icon-button" aria-label="Close dialog" onClick={onClose}><X size={19}/></button></div>{children}
  </motion.div>
 </dialog>;
}
export function Empty({title,children}:{title:string;children?:React.ReactNode}){return <div className="empty"><span className="empty-icon"><CalendarDays size={23}/></span><strong>{title}</strong>{children&&<p>{children}</p>}</div>}
export function Busy(){return <span className="busy"><LoaderCircle size={17} className="spin"/> Loading your workspace…</span>}
export function Tick({checked,onClick,label}:{checked:boolean;onClick:()=>void;label:string}){return <button className={'tick '+(checked?'checked':'')} onClick={onClick} aria-label={label} aria-pressed={checked}><svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none"><path pathLength="1" d="M4 12.5 9.5 18 20 6" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"/></svg></button>}

