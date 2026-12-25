'use client';

import { useChapter } from './use-chapter';
import { BookOpen, Dumbbell, Users } from 'lucide-react';
import { appointments } from './plan-sequence';

const taskIcons = [BookOpen, Users, Dumbbell];
const phrases = ['Finish my Python assessment by ten,', 'club meeting at three,', 'gym at six.'];
const clamp = (n: number) => Math.max(0, Math.min(1, n));
const ease = (n: number) => clamp(n) ** 2 * (3 - 2 * clamp(n));

function draw(stage: HTMLElement, progress: number) {
  stage.style.setProperty('--talk', String(progress));
  const beat = Math.sin(progress * Math.PI * 3) ** 2;
  const syllable = beat * (.3 + .7 * Math.sin(progress * Math.PI * 11) ** 2);
  stage.style.setProperty('--syllable', String(syllable));
  stage.style.setProperty('--nod', String(beat));
  stage.style.setProperty('--blink', String(1 - .95 * Math.max(0,1 - Math.abs(progress - .47) * 40)));
  phrases.forEach((_, i) => {
    const cue = clamp(progress * 3 - i);
    stage.style.setProperty('--card-' + i, String(ease((cue - .12) / .85)));
    stage.style.setProperty('--word-' + i, String(ease(cue * 2)));
  });
}

function Portrait() {
  return <svg className="voice-profile" viewBox="0 0 440 340" aria-hidden="true">
    <defs>
      <linearGradient id="hair" x2=".8" y2="1"><stop stopColor="#35594b"/><stop offset="1" stopColor="#152823"/></linearGradient>
      <linearGradient id="phones" x2="1" y2=".7"><stop stopColor="#fffaf4"/><stop offset=".62" stopColor="#e7ebdc"/><stop offset="1" stopColor="#a3b29c"/></linearGradient>
      <linearGradient id="coat" x1=".2" y1="0" x2=".8" y2=".7"><stop stopColor="#ffdf70"/><stop offset="1" stopColor="#efb628"/></linearGradient>
      <clipPath id="bust"><rect width="345" height="328" rx="120"/></clipPath>
    </defs>
    <circle cx="175" cy="169" r="155" fill="#dce7d6"/>
    <g clipPath="url(#bust)">
      <path d="M104 342 Q105 251 150 237 L154 168 223 191 210 259 264 319" fill="#c96a4a"/>
      <g className="talk-head">
        <path d="M121 205 C72 203 77 166 54 131 S40 48 98 45 C134 -1 210 11 227 56 C266 57 270 107 242 127 L203 196Z" fill="url(#hair)"/>
        <path d="M127 139 C115 56 220 29 250 94 C264 126 254 128 278 153 Q286 162 266 167 L264 181 L252 196 Q263 230 238 228 L221 224 L198 255 136 221Z" fill="#f39b73"/>
        <path d="M188 203 Q215 227 238 228 Q211 241 191 219Z" fill="#bc5e43"/>
        <path d="M225 88 Q244 91 254 81 Q281 56 243 32 Q217 10 184 25 C97 -6 45 97 96 162 L153 192 Q193 180 186 126 Q224 128 225 88Z" fill="url(#hair)"/>
        <path d="M227 120 Q238 112 250 117" fill="none" stroke="#20231f" strokeWidth="5" strokeLinecap="round"/>
        <g className="talk-eye"><ellipse cx="243" cy="133" rx="4" ry="7" fill="#20231f"/><circle cx="244" cy="130" r="1.4" fill="white"/></g>
        <path d="M220 156l-4 6m11-6-4 6m11-6-4 6" stroke="#d25942" strokeWidth="2"/>
        <g className="talk-mouth">
          <path d="M239 181 Q252 184 265 178 Q268 195 257 195 Q246 195 239 181Z" fill="#441e30"/>
          <path d="M243 182 Q254 184 265 178 L263 183 Q255 187 243 185" fill="#fff3e1"/>
          <path d="M250 192 Q256 187 262 193 Q256 197 250 192" fill="#ed6554"/>
        </g>
        <path d="M94 68 Q122 42 157 55 M81 85 Q115 61 138 69 M65 151 Q58 120 84 103" stroke="#60806a" strokeWidth="2.2" strokeLinecap="round" fill="none"/>
        <path d="M134 146 Q114 54 191 29" fill="none" stroke="#99ab96" strokeWidth="21"/>
        <path d="M129 147 Q111 53 191 29" fill="none" stroke="#fffdf8" strokeWidth="13"/>
        <g transform="rotate(-12 146 166)">
          <rect x="118" y="119" width="76" height="96" rx="35" fill="#18332b"/>
          <rect x="101" y="119" width="77" height="95" rx="36" fill="url(#phones)"/>
          <rect x="105" y="124" width="62" height="84" rx="31" fill="#fffcf1"/>
          <path d="M125 166h22m-19 -5a8 8 0 0116 0m-8-16v4m-12 1 3 3m21-3-3 3" stroke="var(--primary-color)" strokeWidth="3" strokeLinecap="round" fill="none"/>
        </g>
      </g>
      <path d="M37 342 Q45 269 123 253 Q110 241 128 215 L208 252 Q228 256 230 275 Q297 291 308 342" fill="url(#coat)"/>
      <path d="M123 253 Q161 274 205 276 M99 303 Q124 293 156 317" stroke="#b68619" strokeWidth="3" fill="none"/>
    </g>
    <g className="sound-arcs" stroke="var(--primary-color)" strokeWidth="4" fill="none" strokeLinecap="round">
      {[0,1,2].map(i=><path key={i} d={`M${289+i*16} ${172-i*10} q${11+i*10} ${14+i*10} 0 ${28+i*20}`}/>)}
    </g>
    <path d="M350 186 C393 186 401 170 440 170" stroke="#798b74" strokeDasharray="2 5" fill="none"/>
  </svg>;
}

export function DraftDeck() {
  const section = useChapter<HTMLElement>('voice',draw);
  return <section ref={section} id="how-it-works" className="draft-section">
    <div className="voice-sequence">
      <div className="deck-intro"><h2>One voice note. <em>Three tasks.</em></h2>
        <p>Scroll to follow the voice note.</p></div>
      <div className="voice-flow">
        <Portrait/>
        <svg className="branches" viewBox="0 0 120 300" preserveAspectRatio="none" aria-hidden="true">
          {[45,150,255].map(y => <g key={y}>
            <path className="spark" pathLength="1" d={`M0 150 C65 150 44 ${y} 120 ${y}`}/>
          </g>)}
        </svg>
        <div className="draft-deck">{appointments.map(([time, title, kind], i) => {
          const Icon = taskIcons[i];
          return <article key={time} className="draft-card">
            <span className="task-stamp"><Icon size={23}/></span>
            <div><small>{kind} · Tomorrow</small><h3>{title}</h3></div>
            <time>{time}</time>
          </article>;
        })}</div>
        <blockquote>“{phrases.map((phrase, i) => <span key={phrase}>{i > 0 && ' '}{phrase}</span>)}”</blockquote>
      </div>
    </div>
  </section>;
}
