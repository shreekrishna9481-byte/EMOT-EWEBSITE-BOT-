const $=i=>document.getElementById(i);let timer,emotes=[],cat='all';
const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x)e.textContent=x;return e};
// kind: error (লাল), ok (সবুজ), info (স্টিল)
function say(text,kind='error'){const m=$('msg');m.hidden=true;void m.offsetWidth;m.className=kind;
 m.setAttribute('role',kind==='error'?'alert':'status');
 m.querySelector('i').textContent={error:'✕',ok:'✓',info:'»'}[kind];
 m.querySelector('b').textContent={error:'ERROR',ok:'SUCCESS',info:'PLEASE WAIT'}[kind];
 m.querySelector('span').textContent=text;m.hidden=false;clearTimeout(timer);timer=setTimeout(()=>m.hidden=true,3200)}
function invalid(field,text){field.classList.remove('bad');void field.offsetWidth;field.classList.add('bad');
 field.scrollIntoView({block:'center',behavior:'smooth'});if(field.focus)field.focus({preventScroll:true});say(text)}
document.addEventListener('input',e=>e.target.closest('.bad')?.classList.remove('bad'));
document.addEventListener('change',e=>e.target.closest('.bad')?.classList.remove('bad'));
async function api(url,body){const o=body===undefined?{}:{method:'POST',headers:{'X-Panel':'1'},body};
 if(body&&!(body instanceof FormData)){o.body=JSON.stringify(body);o.headers['Content-Type']='application/json'}
 if(!url.startsWith('/'))url=location.pathname.replace(/\/?$/,'/')+url;
 let r;try{r=await fetch(url,o)}catch(e){throw new Error("Can't reach the server. Is the bot running?")}
 const d=await r.json().catch(()=>({}));
 if(!r.ok){const x=new Error(d.error||'Something went wrong ('+r.status+')');x.status=r.status;throw x}return d}
const run=async f=>{try{await f()}catch(e){say(e.message);if(e.status===401&&($('coins')||$('wipe')||$('cp')))setTimeout(()=>location.reload(),1500)}};
function draw(pick,label,remove){const q=$('search').value.trim().toLowerCase();
 const list=emotes.filter(e=>(cat==='all'||e.cat===cat)&&(e.name+' '+e.code).toLowerCase().includes(q));
 $('count').textContent=list.length;
 $('grid').replaceChildren(...list.map(e=>{const w=el('div','item'),c=el('button','card');c.type='button';
  const m=el('img');if(e.img)m.src='/uploads/'+e.img;m.alt='';m.loading='lazy';m.decoding='async';
  c.append(m,el('b','',e.name||'Emote'),el('small','',e.code),el('span','send',label));c.onclick=()=>pick(e);if(label==='SEND')m.onclick=ev=>{ev.stopPropagation();copy(e.code)};w.append(c);
  if(remove){const d=el('button','del','✕');d.type='button';d.setAttribute('aria-label','Delete '+(e.name||e.code));d.onclick=()=>remove(e);w.append(d)}
  return w}));
 if(!list.length)$('grid').append(el('p','empty',emotes.length?'Nothing found here.':'No emotes yet. They will appear after the admin adds them.'))}
// বড় ছবিকে ছোট (320px WebP) করে; অ্যানিমেটেড বা ছোট না হলে আসলটাই ফেরত
async function shrink(file){try{
 const head=await file.slice(0,65536).text();if(head.includes('acTL')||head.includes('ANIM'))return file;
 const i=await createImageBitmap(file),k=Math.min(1,320/Math.max(i.width,i.height)),c=el('canvas');
 c.width=Math.max(1,Math.round(i.width*k));c.height=Math.max(1,Math.round(i.height*k));c.getContext('2d').drawImage(i,0,0,c.width,c.height);
 const b=await new Promise(r=>c.toBlob(r,'image/webp',.85));return b&&b.size<file.size?b:file}catch(e){return file}}
function setup(redraw){for(const b of $('tabs').children)b.onclick=()=>{cat=b.dataset.c;for(const x of $('tabs').children)x.setAttribute('aria-pressed',x===b);redraw()};$('search').oninput=redraw}
// ছবিতে চাপ দিলে ইমোট কোড কপি হয় (http তে clipboard না থাকলে পুরনো পদ্ধতি)
async function copy(code){let ok=false;
 try{await navigator.clipboard.writeText(code);ok=true}catch(e){const t=el('textarea');t.value=code;t.readOnly=true;document.body.append(t);t.select();t.setSelectionRange(0,code.length);try{ok=document.execCommand('copy')}catch(x){}t.remove()}
 say(ok?'Code copied: '+code:'Could not copy the code',ok?'ok':'error');return ok}
