const ETAPAS_SACO=[["refinado","Refinado"],["planificado","Plan"],["construyendo","Código"],["validando","Validación"],["en_pr","PR"],["desplegado","Publicado"]];
const CATS_SACO=[["util","Ticket útil","#7cc49a"],["soporte","Refinado, validación y retro","#6cb8d8"],["descarte","Descarte (fallos sin PR)","#b48ef0"],["bucles","Bucles de corrección","#e8a33d"]];
let etapaSacoPrev=null;
function fraseSaco(S){
 const ds=S.despachador,c=S.cuota||{},nom=(ETAPAS_SACO.find(([k])=>k===S.etapa)||[])[1];
 if(ds.nitro)return"🚀 Nitro: el saco se vacía sin pedir permiso.";
 if(ds.modo==="trabajando")return"🪙 Monedas en vuelo"+(ds.ticket?": "+ds.ticket:"")+(nom?", ahora en "+nom.toLowerCase():"")+".";
 if(c.semana!==undefined&&c.semana>=90)return"Queda poco saco esta semana. El despachador camina de puntillas. 🤏";
 if(c.sesion!==undefined&&c.sesion>=90)return"Ventana de 5 h casi agotada: nos vemos tras el reinicio ☕";
 if(ds.modo==="durmiendo")return"Saco en reposo: el despachador espera a que el presupuesto respire.";
 return"Saco tranquilo. Nadie tira tickets, ni siquiera los lunes.";}
function nivelSaco(pct,titulo,reinicio,color){
 const quedan=Math.max(0,Math.min(100,100-pct)),txt=+quedan.toFixed(1);
 return `<figure class="saco-mini"><div class="saco-bolsa" role="img" aria-label="${esc(titulo)}: queda ${txt} %"><div class="saco-nivel" style="height:${quedan}%;background:${color}"></div><div class="saco-txt"><strong>${txt} %</strong><span>queda</span></div></div><figcaption><b>${esc(titulo)}</b><br><span class="mut">${reinicio?"se reinicia "+esc(reinicio):""}</span></figcaption></figure>`;}
function volarMonedas(desde,hasta){
 if(matchMedia("(prefers-reduced-motion: reduce)").matches||!desde||!hasta)return;
 const s=desde.getBoundingClientRect(),d=hasta.getBoundingClientRect();
 const x0=s.left+s.width/2,y0=s.top+s.height*.7,x1=d.left+d.width/2,y1=d.top+Math.min(40,d.height/2);
 for(let i=0;i<6;i++){const c=document.createElement("span");c.className="moneda-saco";c.textContent="🪙";c.setAttribute("aria-hidden","true");document.body.appendChild(c);
  const dx=x1-x0+(Math.random()-.5)*30,dy=y1-y0;
  const a=c.animate([{transform:`translate(${x0-8}px,${y0-8}px) scale(1)`,opacity:1},{transform:`translate(${x0-8+dx*.4}px,${y0-8+dy*.4-70}px) scale(1.2)`,opacity:1,offset:.4},{transform:`translate(${x0-8+dx}px,${y0-8+dy}px) scale(.5)`,opacity:0}],{duration:900+i*90,easing:"ease-in-out",delay:i*120});
  a.onfinish=()=>c.remove();}}
function pintarSaco(S){
 const c=S.cuota||{},ds=S.despachador,cuerpo=$("saco-cuerpo");
 $("saco-frase").textContent=fraseSaco(S);
 const niveles=[];
 if(c.sesion!==undefined)niveles.push(nivelSaco(c.sesion,"Sesión (5 h)",c.reinicio_sesion?"a las "+c.reinicio_sesion:"","#eab308"));
 if(c.semana!==undefined)niveles.push(nivelSaco(c.semana,"Semana",c.reinicio_semana||"","#ca8a04"));
 const sinDato=!niveles.length?'<p class="mut" style="grid-column:1/-1;margin:0">Sin dato de /usage todavía: el saco se llena solo cuando hay una sesión de Claude Code abierta.</p>':"";
 const actual=ds.modo==="trabajando"?S.etapa:null,iAct=ETAPAS_SACO.findIndex(([k])=>k===actual);
 const pipe=`<ol class="saco-pipe" aria-label="Etapa del ticket en curso">${ETAPAS_SACO.map(([k,n],i)=>`<li class="${i===iAct?"activa":iAct>i?"hecha":""}"${i===iAct?' aria-current="step"':""}>${n}</li>`).join("")}</ol>`;
 const d=S.saco||{total:0,categorias:{}},tot=d.total||0;
 const desg=`<div class="saco-desg">${CATS_SACO.map(([k,n,col])=>{const v=(d.categorias||{})[k]||0,p=tot?Math.round(v/tot*100):0;
  return `<div><span>${n} · <b>${v.toFixed(2)} $eq</b> <small>(${p} %)</small></span><div class="barra" role="img" aria-label="${n}: ${p} %"><i style="width:${p}%;background:${col}"></i></div></div>`}).join("")}
  <small class="mut">Gasto medido por ejecución (logs/consumo.jsonl), en $eq. No es tu cuota de /usage. Total: ${tot.toFixed(2)} $eq.</small></div>`;
 const bloques=[`<div style="display:flex;gap:10px;flex-wrap:wrap;justify-content:center">${niveles.join("")}${sinDato}</div>`,pipe,desg];
 cuerpo.innerHTML=bloques.map(b=>`<div>${b}</div>`).join("");
 if(actual&&etapaSacoPrev!==null&&etapaSacoPrev!==actual){
  const bolsa=cuerpo.querySelector(".saco-bolsa"),col=document.getElementById(iAct>=2?"col-revision":"col-en_curso")||document.getElementById("col-en_curso");
  volarMonedas(bolsa,col);}
 etapaSacoPrev=actual;}
