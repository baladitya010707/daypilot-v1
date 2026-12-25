'use client';

import { useEffect, useRef } from 'react';

export type Chapter = 'voice'|'timeline'|'calendar'|'morning';

// Keep the browser's native scroll. Smooth only the artwork, independently of refresh rate.
export function useChapter<T extends HTMLElement>(kind:Chapter, paint:(el:T,progress:number)=>void) {
  const ref=useRef<T>(null);
  useEffect(()=>{
    const el=ref.current;
    if (!el) return;
    const motion=matchMedia('(prefers-reduced-motion: reduce)');
    if(kind==='voice' && location.hash==='#'+el.id &&
      (performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined)?.type==='reload'){
      el.scrollIntoView({behavior:'instant',block:'start'});
    }
    let start=0,end=0,frame=0,lastTime=0,progress=-1,travel=-1;
    const schedule=()=>{if(!frame)frame=requestAnimationFrame(update);};
    function update(time:number){
      frame=0;
      if(!el)return;
      const target=motion.matches?1:Math.max(0,Math.min(1,(scrollY-start)/Math.max(1,end-start)));
      // Position follows the page directly so the whole section never rebounds
      // after a wheel step. Only motion inside the illustration is damped.
      if((kind==='voice'||kind==='timeline') && travel!==target){
        travel=target;
        (el.firstElementChild as HTMLElement)?.style.setProperty('--travel', String(travel));
      }
      if(progress===target)return;
      const dt=Math.min(32,time-lastTime);
      lastTime=time;
      // Large wheel steps are interpolated. Snap on first paint, not when changing direction.
      const next=progress+(target-progress)*(1-Math.exp(-dt/55));
      progress=progress<0||motion.matches||Math.abs(next-target)<.0005?target:next;
      paint(el,progress);
      if(progress!==target)schedule();
    }
    function measure(){
      if(!el)return;
      const rect=el.getBoundingClientRect();
      const top=rect.top+scrollY;
      const h=innerHeight;
      if(kind==='voice'){
        start=top;
        end=start+rect.height-(el.firstElementChild?.clientHeight??0);
      }else if(kind==='timeline'){
        // Measure the stationary grid cell, not the phone moving inside it.
        const stage=el.querySelector('.agenda-stage')!.getBoundingClientRect();
        const drift=Math.min(55,Math.max(0,(h-stage.height)/2-12));
        const inset=Math.max(0,(h-stage.height)/2+drift);
        start=Math.max(top,stage.top+scrollY-inset);
        end=start+parseFloat(getComputedStyle(el).paddingBottom)+2*drift;
      }else{
        start=top-h*(kind==='calendar' ? .84 : .96);
        end=kind==='morning'?top+rect.height-h-15:top-Math.max(8,h*.44-rect.height/2);
      }
      schedule();
    }
    const observer=new ResizeObserver(measure);
    observer.observe(el);
    observer.observe(document.body);
    measure();
    motion.addEventListener('change',schedule);
    window.addEventListener('resize',measure);
    window.addEventListener('scroll',schedule,{passive:true});
    return ()=>{
      cancelAnimationFrame(frame);
      observer.disconnect();
      motion.removeEventListener('change',schedule);
      window.removeEventListener('resize',measure);
      window.removeEventListener('scroll',schedule);
    };
  },[kind,paint]);
  return ref;
}
