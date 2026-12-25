'use client';

import { useChapter } from './use-chapter';
import { BrandMark } from './ui';
import { BatteryFull, Signal, Wifi, ArrowUpRight } from 'lucide-react';
import { appointments } from './plan-sequence';
import { AccountLink } from './account-transition';
import Image from 'next/image';

const clamp = (n: number) => Math.max(0, Math.min(1, n));

function easeBetween(value: number, start: number, end: number) {
  const t = clamp((value - start) / (end - start));
  return t * t * (3 - 2 * t);
}

function arrange(el: HTMLElement, p: number) {
  // Two equal legs with a short stretch of scroll centered on the meeting.
  const meeting=easeBetween(p,.10,.39);
  const gym=easeBetween(p,.49,.78);
  el.style.setProperty('--cursor',String((meeting+gym)/2));
  el.style.setProperty('--slot-1',String(easeBetween(p,.10,.32)));
  el.style.setProperty('--slot-2',String(easeBetween(p,.49,.71)));
  el.style.setProperty('--alert',String(easeBetween(p,.80,.96)));
}

function expand(el: HTMLElement, p: number) {
  el.style.setProperty('--week', String(easeBetween(p, .05, .39)));
  el.style.setProperty('--month', String(easeBetween(p, .61, .96)));
  el.style.setProperty('--agenda', String(1 - easeBetween(p, .52, .68)));
}

function sunrise(el: HTMLElement, p: number) {
  el.style.setProperty('--rise', String(easeBetween(p, .08, .94)));
}

export function TimelineChapter() {
  const ref = useChapter<HTMLElement>('timeline',arrange);
  return <section ref={ref} id="calm" className="timeline-chapter">
    <div className="chapter-inner">
      <div className="chapter-copy">
        <h2>Everything in<br/><em>its own time.</em></h2>
        <p>See what’s next, from your first deadline to your last workout. Set a reminder for the moments that need a head start.</p>
      </div>
      <div className="agenda-stage">
        <div className="phone">
          <div className="phone-screen">
            <div className="phone-status" aria-hidden="true">
              <time>17:30</time><i/><span><Signal size={14}/><Wifi size={14}/><BatteryFull size={17}/></span>
            </div>
            <div className="phone-brand"><BrandMark/>DayPilot</div>
            <div className="timeline-paper">
              <header><strong>Thursday</strong><span>24 October</span></header>
              <ol>{appointments.map(([time, title, kind], i) =>
                <li key={time}>
                  <time>{time}</time>
                  <span className="rail-node" aria-hidden="true"/>
                  {i === 0 && <span className="travel-dot" aria-hidden="true"/>}
                  <div className="rail-task"><strong>{title}</strong><small>{kind}</small></div>
                </li>
              )}</ol>
            </div>
            <div className="reminder-toast">
              <BrandMark/>
              <div><small>DayPilot</small><strong>Gym session in 30 minutes</strong></div>
              <time>now</time>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>;
}

const weekdays = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];

export function CalendarChapter() {
  const ref = useChapter<HTMLDivElement>('calendar',expand);
  return <section className="calendar-chapter">
    <div className="chapter-inner">
      <div className="chapter-copy">
        <h2>One day.<br/><em>The whole month.</em></h2>
        <p>Zoom out from Thursday’s schedule to the week, then see where it fits in October.</p>
      </div>
      <div className="calendar-stage" ref={ref}>
        <div className="calendar-print">
          <div className="binding" aria-hidden="true">{Array.from({length:9},(_,i) => <i key={i}/>)}</div>
          <header>
            <strong>October <em>2024</em></strong>
            <div className="zoom-legend">{['Day','Week','Month'].map(label => <span key={label} data-label={label}>{label}</span>)}</div>
          </header>
          <div className="calendar-body">
            <div className="day-leaf">
              <b>24</b><span>Thursday</span>
            </div>
            <div className="date-sheet" aria-label="October 2024 with Thursday the 24th selected">
              <div className="zoom-weekdays">{weekdays.map(name => <span key={name}>{name}</span>)}</div>
              {Array.from({length:5},(_,row) => <div className={'zoom-row' + (row === 3 ? ' selected-week' : '')}
                key={row} style={{'--row':row} as React.CSSProperties}>
                {weekdays.map((weekday,col) => {
                  const date = row * 7 + col;
                  if (date < 1 || date > 31) return <span key={weekday}/>;
                  return <div key={weekday} className={'zoom-date' + (date === 24 ? ' chosen' : '')}>
                    <b>{date}</b>{date === 24 && <span className="date-marks"><i/><i/><i/></span>}
                  </div>;
                })}
              </div>)}
            </div>
            <div className="zoom-agenda">
              {appointments.map(([time,title]) => <p key={time}><time>{time}</time>{title}</p>)}
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>;
}

export function ClosingChapter() {
  const ref = useChapter<HTMLDivElement>('morning',sunrise);
  return <section className="landing-final">
    <div ref={ref} className="morning">
      <div className="sky" aria-hidden="true">
        <Image unoptimized src="/sunny.webp" alt="" width={860} height={860} className="sunny"/>
        {['far-left','far-right','near-left','near-right'].map(side=>
          <Image unoptimized key={side} className={'cloud '+side} src="/cotton.webp" alt="" width={860} height={860}/>
        )}
      </div>
      <div className="morning-copy">
        <h2>Good morning, <em>tomorrow.</em></h2>
        <AccountLink className="hero-cta" href="/signup">Plan your first day <ArrowUpRight size={19}/></AccountLink>
      </div>
    </div>
  </section>;
}
