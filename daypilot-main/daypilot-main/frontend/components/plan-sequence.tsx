'use client';

import { useEffect, useRef, useState } from 'react';
import { AudioLines, Bell, RotateCcw } from 'lucide-react';

export function useStoryEntrances() {
  const root = useRef<HTMLElement>(null);
  useEffect(() => {
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('in-frame');
        observer.unobserve(entry.target);
      }
    }, { threshold: 0.18 });
    root.current?.querySelectorAll('.deck-intro, .landing-marquee, .landing-footer').forEach(el => observer.observe(el));
    return () => observer.disconnect();
  }, []);
  return root;
}

export const appointments = [
  ['10:00', 'Finish Python assessment', 'Deadline'],
  ['15:00', 'Club meeting', 'Scheduled'],
  ['18:00', 'Gym session', 'Scheduled'],
];

function Signal() {
  return <svg className="plan-signal" viewBox="0 0 480 100" preserveAspectRatio="none" aria-hidden="true">
    {Array.from({ length: 17 }, (_, band) => {
      const points = Array.from({ length: 121 }, (_, index) => {
        const t = index / 120;
        const envelope = Math.sin(Math.PI * t) ** 1.6;
        const y = 50 + envelope * (32 * Math.sin(12 * t + band * .14) + band - 8);
        return (index === 0 ? 'M' : 'L') + (t * 480).toFixed(1) + ' ' + y.toFixed(1);
      }).join(' ');
      return <path key={band} d={points} pathLength="1" />;
    })}
  </svg>;
}

export function PlanSequence() {
  const scene = useRef<HTMLElement>(null);
  const [visible, setVisible] = useState(false);
  const [take, setTake] = useState(0);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setVisible(true);
        observer.disconnect();
      }
    }, { threshold: .25 });
    if (scene.current) observer.observe(scene.current);
    return () => observer.disconnect();
  }, []);
  return <section ref={scene} aria-label="Example of turning a voice note into a plan" className="plan-scene">
    <header><span><AudioLines size={18}/> Voice note</span><span className="example-label">Example</span></header>
    <div key={take} className={'plan-take' + (visible ? ' playing' : '')}>
      <blockquote>“Tomorrow, finish my Python assessment by ten, club meeting at three, gym at six.”</blockquote>
      <Signal/>
      <div className="plan-sheet">
        <h2>Tomorrow</h2>
        <ol>{appointments.map(([time, title, kind]) =>
          <li key={title}><time>{time}</time><span>{title}</span><small>{kind}</small></li>
        )}</ol>
        <div className="plan-alert"><Bell size={15}/> Assessment reminder <strong>09:30</strong></div>
      </div>
    </div>
    <button className="plan-replay" onClick={() => setTake(n => n + 1)}><RotateCcw size={15}/> Replay example</button>
  </section>;
}

