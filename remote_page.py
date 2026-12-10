"""The web page phones and tablets open when the laptop shares on Wi-Fi.
(Kept in a .py file so the in-app updater always installs it.)"""

PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#121419"><title>Stem Splitter</title>
<style>
:root{--bg:#121419;--panel:#1c1f27;--panel2:#242833;--line:#2c3140;--text:#e8eaf0;--muted:#8b91a3;--dim:#5d6475;--accent:#6d8dff;--lit:#4fc3ff;--danger:#ff5d5d}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;background:var(--bg);color:var(--text);font-family:-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
body{display:flex;flex-direction:column}
header{padding:12px 16px 8px;display:flex;align-items:center;gap:10px}
header .t{flex:1;min-width:0}
#title{font-size:18px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#sub{font-size:13px;color:var(--muted)}
#dot{width:10px;height:10px;border-radius:50%;background:var(--dim)}
nav{display:flex;gap:4px;padding:0 12px 8px}
nav button{flex:1;background:var(--panel2);color:var(--muted);border:0;border-radius:8px;padding:10px 0;font-size:15px}
nav button.on{background:var(--line);color:var(--text);font-weight:700}
main{flex:1;position:relative;overflow:hidden}
section{position:absolute;inset:0;display:none;flex-direction:column;padding:8px 12px 12px}
section.on{display:flex}
canvas{display:block;width:100%}
.big{font-size:72px;font-weight:800;text-align:center;line-height:1}
.next{color:var(--muted);text-align:center;font-size:22px;margin-top:6px}
.lane{height:56px;border-radius:8px;background:var(--panel)}
#lyrWrap{flex:1;display:flex;flex-direction:column;justify-content:center;gap:10px}
#lyrPrev,#lyrNext{text-align:center;color:var(--muted);font-size:20px;min-height:26px}
#lyrPrev{color:var(--dim)}
#lyrChord{position:absolute;top:8px;left:14px;font-size:26px;font-weight:800;color:var(--text)}
.row{display:flex;gap:8px;align-items:center}
.btn{background:var(--panel2);color:var(--text);border:0;border-radius:10px;padding:14px 16px;font-size:17px;min-width:56px}
.btn.primary{background:var(--accent);color:#0d1020;font-weight:800}
.btn.on{background:var(--accent);color:#0d1020}
.stem{display:flex;align-items:center;gap:8px;background:var(--panel);border-radius:10px;padding:8px 10px;margin-top:6px}
.stem .n{width:64px;font-weight:700}
.stem input{flex:1;accent-color:var(--accent)}
.sm{padding:8px 10px;min-width:40px;font-size:14px;font-weight:700}
.sm.m.on{background:var(--danger)}.sm.s.on{background:#ffd34d}
.msg{color:var(--muted);text-align:center;margin:auto;font-size:16px;padding:20px;line-height:1.5}
#time{color:var(--muted);font-variant-numeric:tabular-nums;width:110px;text-align:center}
#seek{flex:1;accent-color:var(--accent)}
#pinBox{display:none;flex-direction:column;gap:10px;align-items:center;margin:auto}
#pinBox input{font-size:28px;width:140px;text-align:center;background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:10px;padding:8px}
.seg{display:flex;gap:4px;margin-bottom:8px}.seg button{flex:1;padding:8px 0;font-size:14px}
#ctl{overflow-y:auto}
</style></head><body>
<header><div class="t"><div id="title">Waiting for the laptop...</div><div id="sub"></div></div><div id="dot"></div></header>
<nav><button data-v="lyrics" class="on">Lyrics</button><button data-v="chords">Chords</button><button data-v="tab">Tab</button><button data-v="remote">Remote</button></nav>
<main>
 <section id="v-lyrics" class="on"><div id="lyrChord"></div><div id="lyrWrap"><div id="lyrPrev"></div><canvas id="lyrCur" height="70"></canvas><div id="lyrNext"></div></div><canvas id="lane1" class="lane"></canvas></section>
 <section id="v-chords"><div style="flex:1;display:flex;flex-direction:column;justify-content:center"><div id="chBig" class="big"></div><div id="chNext" class="next"></div></div><canvas id="lane2" class="lane"></canvas></section>
 <section id="v-tab"><div class="seg" id="tabSeg"></div><canvas id="tabCv" style="flex:1"></canvas><div class="msg" id="tabMsg" style="display:none"></div></section>
 <section id="v-remote"><div id="pinBox"><div>Enter the PIN shown on the laptop</div><input id="pin" inputmode="numeric" maxlength="4"><button class="btn primary" id="pinGo">Unlock remote</button></div>
  <div id="ctl"><div class="row" style="justify-content:center;margin:6px 0 10px"><button class="btn" data-c="skip" data-a="-10">«10</button><button class="btn primary" id="play" data-c="toggle">▶</button><button class="btn" data-c="skip" data-a="10">10»</button><button class="btn" id="loop" data-c="loop">⟲ Loop</button></div>
  <div class="row"><span id="time">0:00</span><input type="range" id="seek" min="0" max="1000" value="0"></div>
  <div class="row" style="margin:10px 0;justify-content:center"><span style="color:var(--muted)">Speed</span><button class="btn sm" data-c="speed" data-a="-0.05">−</button><b id="spd" style="width:52px;text-align:center">100%</b><button class="btn sm" data-c="speed" data-a="0.05">+</button><span style="color:var(--muted);margin-left:10px">Key</span><button class="btn sm" data-c="key" data-a="-1">−</button><b id="key" style="width:34px;text-align:center">0</b><button class="btn sm" data-c="key" data-a="1">+</button></div>
  <div id="stems"></div></div></section>
</main>
<script>
const $=id=>document.getElementById(id);let state=null,song=null,songRev=-1,pin=localStorage.getItem("ss_pin")||"",view="lyrics",tabKey=null,seeking=false;
const fmt=s=>{s=Math.max(0,Math.floor(s));return Math.floor(s/60)+":"+String(s%60).padStart(2,"0")};
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>{view=b.dataset.v;document.querySelectorAll("nav button").forEach(x=>x.classList.toggle("on",x===b));document.querySelectorAll("section").forEach(s=>s.classList.toggle("on",s.id==="v-"+view));if(view==="remote")checkPin();resize()});
function now(){if(!state)return 0;let t=state.pos;if(state.playing)t+=(performance.now()-state._t)/1000*state.speed;return Math.min(t,state.dur||t)}
async function poll(){try{const r=await fetch("/api/state",{cache:"no-store"});const s=await r.json();s._t=performance.now();state=s;$("dot").style.background="#7bd88f";
 if(s.song_rev!==songRev){songRev=s.song_rev;song=s.song_id?await (await fetch("/api/song",{cache:"no-store"})).json():null;onSong()}updateUI()}catch(e){$("dot").style.background="#ff5d5d"}setTimeout(poll,300)}
function onSong(){$("title").textContent=song?song.title:"No song open on the laptop";buildTabSeg();buildStems()}
function updateUI(){if(!state)return;const k=[];if(state.key)k.push("Key "+state.key);if(state.bpm)k.push(state.bpm+" BPM");$("sub").textContent=k.join(" · ");
 $("play").textContent=state.playing?"❚❚":"▶";$("loop").classList.toggle("on",!!state.loop);$("spd").textContent=Math.round(state.speed*100)+"%";$("key").textContent=(state.semis>0?"+":"")+state.semis;
 (state.stems||[]).forEach((st,i)=>{const row=document.querySelector(`.stem[data-i="${i}"]`);if(!row)return;row.querySelector(".m").classList.toggle("on",st.mute);row.querySelector(".s").classList.toggle("on",st.solo);const r=row.querySelector("input");if(document.activeElement!==r)r.value=Math.round(st.vol*100)})}
// ---- chords
function chordAt(t){if(!song)return["",""];const c=song.chords;for(let i=0;i<c.length;i++){if(c[i][0]<=t&&t<c[i][1]){let n="";for(let j=i+1;j<c.length;j++)if(c[j][2]!=="N.C."){n=c[j][2];break}return[c[i][2]==="N.C."?"":c[i][2],n]}}return["",""]}
function drawLane(cv,t){const ctx=cv.getContext("2d"),w=cv.width,h=cv.height,px=70*devicePixelRatio,head=w*0.22;ctx.clearRect(0,0,w,h);if(!song)return;
 for(const [a,b,lab] of song.chords){const x0=head+(a-t)*px,x1=head+(b-t)*px-3;if(x1<0||x0>w||lab==="N.C.")continue;const act=a<=t&&t<b;ctx.fillStyle=act?"#6d8dff":"#2c3140";ctx.fillRect(x0,6,x1-x0,h-12);
  if(act||x1-x0>34){ctx.fillStyle=act?"#0d1020":"#e8eaf0";ctx.font=`bold ${(act?18:14)*devicePixelRatio}px sans-serif`;ctx.textBaseline="middle";ctx.fillText(lab,Math.max(x0,0)+8*devicePixelRatio,h/2)}}
 ctx.fillStyle="#e8eaf0";ctx.fillRect(head-1,0,2*devicePixelRatio,h)}
// ---- lyrics (same timing rules as the desktop app)
function timedWords(i){const L=song.lyrics.lines,[s,text]=L[i],nx=i+1<L.length?L[i+1][0]:s+6,ws=song.lyrics.words[i];
 if(ws&&ws.length)return ws.map((w,k)=>[w[0],w[1],Math.max(k+1<ws.length?ws[k+1][1]:Math.min(nx,w[1]+0.9),w[1]+0.05)]);
 const toks=text.split(/\s+/).filter(Boolean);if(!toks.length)return[];let end=Math.max(Math.min(nx-0.15,s+Math.max(1.2,0.3*text.length+0.5)),s+0.4);
 const wt=toks.map(w=>w.length+1.5),tot=wt.reduce((a,b)=>a+b,0);let t=s;return toks.map((w,k)=>{const d=(end-s)*wt[k]/tot,r=[w,t,t+d];t+=d;return r})}
function lyricState(t){if(!song||!song.lyrics)return null;const L=song.lyrics.lines;t-=song.lyrics.offset||0;let idx=-1;for(let i=0;i<L.length;i++){if(L[i][0]<=t)idx=i;else break}
 if(idx>=0&&idx+1<L.length&&L[idx+1][0]-L[idx][0]>15&&t-L[idx][0]>8)idx=-1;let prev="",nxt="";for(let j=idx-1;j>=0;j--)if(L[j][1]){prev=L[j][1];break}for(let j=idx+1;j<L.length;j++)if(L[j][1]){nxt=L[j][1];break}
 return{words:idx>=0&&L[idx][1]?timedWords(idx):[],t,prev,nxt}}
function drawKaraoke(cv,words,t){const ctx=cv.getContext("2d"),w=cv.width,h=cv.height;ctx.clearRect(0,0,w,h);if(!words.length)return;let size=34*devicePixelRatio,full;
 do{ctx.font=`800 ${size}px sans-serif`;full=ctx.measureText(words.map(x=>x[0]).join(" ")).width;size-=1}while(full>w-20&&size>12);
 const sp=ctx.measureText(" ").width;let x=(w-full)/2;ctx.textBaseline="middle";for(const [wd,a,b] of words){let k=t>=b?wd.length:t<=a?0:Math.round(wd.length*(t-a)/Math.max(.01,b-a));const lit=wd.slice(0,k),rest=wd.slice(k);
  ctx.fillStyle="#4fc3ff";ctx.fillText(lit,x,h/2);const lw=ctx.measureText(lit).width;ctx.fillStyle="#e8eaf0";ctx.fillText(rest,x+lw,h/2);x+=ctx.measureText(wd).width+sp}}
// ---- tab
function buildTabSeg(){const seg=$("tabSeg");seg.innerHTML="";const keys=song?Object.keys(song.tabs||{}):[];if(!keys.includes(tabKey))tabKey=keys[0]||null;
 keys.forEach(k=>{const b=document.createElement("button");b.className="btn"+(k===tabKey?" on":"");b.textContent=song.tabs[k].label;b.onclick=()=>{tabKey=k;buildTabSeg()};seg.appendChild(b)});
 $("tabMsg").style.display=keys.length?"none":"block";$("tabCv").style.display=keys.length?"block":"none";$("tabMsg").textContent="No tab yet. On the laptop, open the Tabs view and click Find the notes."}
function drawTab(cv,t){if(!song||!tabKey)return;const tb=song.tabs[tabKey],ctx=cv.getContext("2d"),w=cv.width,h=cv.height,n=tb.strings.length,d=devicePixelRatio,gap=Math.min(44*d,(h-50*d)/n),top=30*d,px=120*d,head=w*0.25;ctx.clearRect(0,0,w,h);
 for(let i=0;i<n;i++){const y=top+i*gap;ctx.strokeStyle="#3a4154";ctx.lineWidth=d;ctx.beginPath();ctx.moveTo(30*d,y);ctx.lineTo(w,y);ctx.stroke();ctx.fillStyle="#8b91a3";ctx.font=`bold ${12*d}px sans-serif`;ctx.textBaseline="middle";ctx.fillText(tb.strings[i],10*d,y)}
 for(const [s,e,str,fret] of tb.notes){const x0=head+(s-t)*px,x1=head+(e-t)*px;if(x1<0||x0>w)continue;const y=top+(n-1-str)*gap,act=s<=t&&t<e;ctx.fillStyle=act?"#6d8dff":"#4d5a85";ctx.fillRect(x0,y-2*d,Math.max(4*d,x1-x0),4*d);
  ctx.beginPath();ctx.arc(x0,y,12*d,0,7);ctx.fillStyle=act?"#6d8dff":"#2b3245";ctx.fill();ctx.fillStyle=act?"#0d1020":"#e8eaf0";ctx.font=`bold ${12*d}px sans-serif`;ctx.textAlign="center";ctx.fillText(fret,x0,y);ctx.textAlign="left"}
 ctx.fillStyle="#e8eaf0";ctx.fillRect(head,0,2*d,h)}
// ---- remote
function buildStems(){const box=$("stems");box.innerHTML="";(state&&state.stems||[]).forEach((st,i)=>{const r=document.createElement("div");r.className="stem";r.dataset.i=i;
 r.innerHTML=`<span class="n" style="color:${st.color}">${st.label}</span><button class="btn sm m">M</button><button class="btn sm s">S</button><input type="range" min="0" max="150" value="${Math.round(st.vol*100)}">`;
 r.querySelector(".m").onclick=()=>cmd("mute",i,!state.stems[i].mute);r.querySelector(".s").onclick=()=>cmd("solo",i,!state.stems[i].solo);r.querySelector("input").onchange=e=>cmd("volume",i,e.target.value/100);box.appendChild(r)})}
document.querySelectorAll("[data-c]").forEach(b=>b.onclick=()=>{const c=b.dataset.c,a=b.dataset.a;cmd(c,a!==undefined?parseFloat(a):(c==="loop"?!state.loop:undefined))});
$("seek").oninput=()=>{seeking=true};$("seek").onchange=e=>{seeking=false;if(state)cmd("seek",e.target.value/1000*state.dur)};
async function cmd(action,a,b){const r=await fetch("/api/cmd",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({pin,action,a,b})});if(r.status===403){pin="";localStorage.removeItem("ss_pin");checkPin()}}
function checkPin(){const ok=!!pin;$("pinBox").style.display=ok?"none":"flex";$("ctl").style.display=ok?"block":"none"}
$("pinGo").onclick=async()=>{pin=$("pin").value.trim();const r=await fetch("/api/cmd",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({pin,action:"ping"})});
 if(r.ok){localStorage.setItem("ss_pin",pin)}else{pin="";alert("That PIN isn't right. Check the laptop.")}checkPin()};
// ---- drawing loop
function resize(){document.querySelectorAll("canvas").forEach(c=>{const r=c.getBoundingClientRect();if(r.width){c.width=r.width*devicePixelRatio;c.height=r.height*devicePixelRatio}})}
addEventListener("resize",resize);
function frame(){const t=now();if(view==="lyrics"){const s=lyricState(t);drawKaraoke($("lyrCur"),s?s.words:[],s?s.t:0);$("lyrPrev").textContent=s?s.prev:"";$("lyrNext").textContent=s?s.nxt:(song?"No lyrics for this song yet.":"");$("lyrChord").textContent=chordAt(t)[0];drawLane($("lane1"),t)}
 else if(view==="chords"){const [c,n]=chordAt(t);$("chBig").textContent=c||"–";$("chNext").textContent=n?"next: "+n:"";drawLane($("lane2"),t)}
 else if(view==="tab")drawTab($("tabCv"),t);
 else if(view==="remote"&&state){$("time").textContent=fmt(t)+" / "+fmt(state.dur);if(!seeking)$("seek").value=state.dur?t/state.dur*1000:0}
 requestAnimationFrame(frame)}
resize();checkPin();poll();requestAnimationFrame(frame);
</script></body></html>
"""
