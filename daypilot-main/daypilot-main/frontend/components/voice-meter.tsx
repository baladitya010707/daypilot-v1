'use client';

import { useEffect, useRef } from 'react';

// Project a rippling sphere onto the canvas. Only voice activity advances its phase.
function paint(ctx: CanvasRenderingContext2D, phase:number, level:number, treble:number) {
  const tau = Math.PI * 2;
  const radius = 73 + 16 * level;
  ctx.clearRect(-300,-130,600,260);
  const light = ctx.createRadialGradient(0,0,30,0,0,130 + level*150);
  light.addColorStop(0,'#ffd76966');
  light.addColorStop(.45,'#80f5bd25');
  light.addColorStop(1,'#6bd8b000');
  ctx.fillStyle = light;
  ctx.fillRect(-300,-130,600,260);
  if (level > 0) {
    const strand = ctx.createLinearGradient(-300,0,300,0);
    strand.addColorStop(0,'#67dfad00');
    strand.addColorStop(.24,'#8ff1cf');
    strand.addColorStop(.65,'#ffe36c');
    strand.addColorStop(1,'#ffcc4700');
    ctx.strokeStyle = strand;
    ctx.lineWidth = 1.35;
    for (let i=0;i<28;i++) {
      ctx.beginPath();
      ctx.globalAlpha = level * (.16 + i/70);
      for (let x=-300;x<=300;x+=3) {
        const t=x/300;
        const amp=level*(1-t*t);
        const y=amp*(66*Math.sin(t*8-phase+i*.096)+treble*38*Math.cos(13*t+phase*2+i*.17));
        ctx.lineTo(x,y);
      }
      ctx.stroke();
    }
    ctx.globalAlpha=1;
  }
  ctx.save();
  ctx.beginPath();
  for (let i=0;i<160;i++) {
    const a=tau*i/160;
    const r=radius*(1+level*(.08*Math.sin(a*3+phase)+treble*.055*Math.sin(a*5-phase)));
    ctx.lineTo(r*Math.cos(a),r*Math.sin(a));
  }
  ctx.closePath();
  const pearl=ctx.createRadialGradient(-31,-39,3,-8,-9,radius*1.17);
  pearl.addColorStop(0,'#ffffef');
  pearl.addColorStop(.24,'#fff5ab');
  pearl.addColorStop(.57,'#ffce46');
  pearl.addColorStop(.77,'#ed9035');
  pearl.addColorStop(.93,'#fae796');
  pearl.addColorStop(1,'#fffedf');
  ctx.fillStyle=pearl;
  ctx.fill();
  ctx.clip();
  ctx.rotate(-.56+level*.22*Math.sin(phase));
  const shine=ctx.createLinearGradient(0,-radius,0,radius);
  shine.addColorStop(0,'#ffffff00');
  shine.addColorStop(.46,'#fffbe646');
  shine.addColorStop(.82,'#52c79c');
  shine.addColorStop(1,'#1e785b');
  ctx.fillStyle=shine;
  ctx.fillRect(-115,-115,230,230);
  for (let k=0;k<42;k++) {
    const lat=(k-21)*.071;
    ctx.beginPath();
    for(let j=0;j<=64;j++) {
      const a=j*Math.PI/64;
      const wave=lat+(.22+level*.18)*Math.sin(a*2.4+lat*2+phase)*Math.cos(lat);
      const x=Math.cos(wave)*Math.cos(a);
      const y=Math.sin(wave);
      const z=Math.cos(wave)*Math.sin(a);
      ctx.lineTo(radius*x,radius*(y*.93+.367*z));
    }
    ctx.strokeStyle='rgba(255,255,230,'+(.09+.35*Math.sin(k*.15)**4)+')';
    ctx.lineWidth=1.25;
    ctx.stroke();
  }
  ctx.restore();
}

export function VoiceMeter({active,reduced,onSound}:{active:boolean;reduced:boolean;onSound:()=>void}) {
  const canvas=useRef<HTMLCanvasElement>(null);
  useEffect(()=>{
    const ctx=canvas.current?.getContext('2d');
    if(!ctx)return;
    ctx.setTransform(2,0,0,2,600,260);
    paint(ctx,0,0,0);
    if(!active||!navigator.mediaDevices?.getUserMedia||!window.AudioContext)return;
    let stream:MediaStream|undefined, context:AudioContext|undefined;
    let frame=0, closed=false;
    function release(){
      closed=true;
      cancelAnimationFrame(frame);
      stream?.getTracks().forEach(track=>track.stop());
      if(context)void context.close().catch(()=>{});
    }
    async function start(){
      const source=await navigator.mediaDevices.getUserMedia({audio:{noiseSuppression:true,echoCancellation:true}});
      if(closed){source.getTracks().forEach(t=>t.stop());return;}
      stream=source;
      context=new AudioContext();
      const analyser=context.createAnalyser();
      analyser.fftSize=1024;
      analyser.smoothingTimeConstant=.54;
      context.createMediaStreamSource(source).connect(analyser);
      const bins=new Uint8Array(analyser.frequencyBinCount);
      const samples=new Float32Array(analyser.fftSize);
      const hz=context.sampleRate/analyser.fftSize;
      let phase=0, level=0, last=0;
      function draw(now:number){
        if(closed)return;
        frame=requestAnimationFrame(draw);
        if(now-last<23)return;
        const delta=Math.min(64,now-last);
        last=now;
        analyser.getFloatTimeDomainData(samples);
        analyser.getByteFrequencyData(bins);
        let energy=0, bass=0, treble=0;
        for(const v of samples)energy+=v*v;
        const rms=Math.sqrt(energy/samples.length);
        for(let i=Math.ceil(95/hz);i<Math.min(bins.length,3600/hz);i++){
          if(i*hz<900)bass=Math.max(bass,bins[i]);
          else treble=Math.max(treble,bins[i]);
        }
        const speech=rms>.012 && bass>88 && treble>40;
        if(speech)onSound();
        if(reduced||(!speech && !level))return;
        const target=speech?Math.min(1,Math.sqrt(rms*10)):0;
        level+=(target-level)*(speech ? .52 : .34);
        if(level<.025)level=0;
        if(speech)phase+=delta*.004*level;
        paint(ctx!,phase,level,treble/255);
      }
      frame=requestAnimationFrame(draw);
      if(context.state==='suspended')await context.resume();
    }
    // Speech recognition can still work without a second local analysis stream.
    start().catch(release);
    return release;
  },[active,reduced,onSound]);
  return <canvas ref={canvas} width={1200} height={520} aria-hidden="true"/>;
}
