let calMes=new Date().toISOString().slice(0,7);
async function calendario(){try{const r=await fetch("/calendario.json?mes="+calMes);if(!r.ok)throw 0;const c=await r.json();
 texto($("cal-mes"),c.mes);
 const cab=["L","M","X","J","V","S","D"].map(d=>`<div class="dia cab" role="columnheader">${d}</div>`).join("");
 const vacios='<div></div>'.repeat(c.primer_dia_semana);
 poner($("cal-grid"),cab+vacios+c.dias.map(d=>{const n=+d.fecha.slice(8);
  const t=[d.versiones.map(v=>"🏷 "+v),d.bloqueos.map(()=>"⛔ bloqueo"),d.reinicio_cuota.map(k=>"🔄 cuota "+k),d.hitos.map(h=>"📌 "+h)].flat();
  const g=d.gasto>0?"$"+d.gasto.toFixed(2):"";
  return`<div class="dia g-${esc(d.nivel_gasto)}" role="gridcell"><b>${n}</b> ${esc(g)}${t.map(x=>"<div>"+esc(x)+"</div>").join("")}</div>`}).join(""));
 const f=c.franjas||{},txt=l=>(l||[]).map(x=>(x.dias||[]).join("/")+" "+x.desde+"–"+x.hasta).join(", ");
  texto($("cal-franjas"),"Franjas — permitidas: "+(txt(f.permitidas)||"todas")+" · prohibidas: "+(txt(f.prohibidas)||"ninguna"));
 }catch(e){texto($("cal-grid"),"No se pudo cargar el calendario")}}
function calMover(n){const [a,m]=calMes.split("-").map(Number),d=new Date(Date.UTC(a,m-1+n,1));calMes=d.toISOString().slice(0,7);calendario()}
$("calendario").addEventListener("toggle",e=>{if(e.target.open)calendario()});$("cal-prev").addEventListener("click",()=>calMover(-1));$("cal-next").addEventListener("click",()=>calMover(1));
function pintarSacos(x){const el=$("sacos-cuerpo");if(!el)return;
 if(!x||!x.tickets||!x.tickets.length){poner(el,'<p class="mut">Sin datos de consumo.</p>');return}
 const max=Math.max(...x.tickets.map(t=>t.coste),.01);
 const sac=t=>{const h=Math.round(24+56*t.coste/max),w=Math.round(h*.8),c=t.ok?"var(--bien)":"var(--mal)",ty=t.tope?Math.max(4,90-Math.round(h*Math.min(1,t.tope/Math.max(t.coste,t.tope)))):null;
  return`<li data-key="${esc(t.clave)}" style="list-style:none;display:inline-block;margin:4px;text-align:center;font-size:11px"><svg viewBox="0 0 80 90" width="70" role="img" aria-label="${esc(t.clave)}: ${t.coste.toFixed(2)} $eq, ${t.ok?"correcto":"fallo"}${t.supera_tope?", supera el tope":""}"><path d="M${40-w/2} 88 q-4-${h*.6} 6-${h*.8} l${w/2-10} -6 l${w/2-10} 6 q10 ${h*.2} 6 ${h*.8}z" fill="${c}" stroke="#333" stroke-width="2"/>${t.tope?`<line x1="2" x2="78" y1="${ty}" y2="${ty}" stroke="#f59e0b" stroke-width="2" stroke-dasharray="4 3"/>`:""}</svg><div><b>${esc(t.clave)}</b> ${t.coste.toFixed(2)} $eq${t.supera_tope?" ⚠":""}</div>
  <details><summary>${t.ejecuciones.length} ejec.</summary><ul>${t.ejecuciones.map(e=>`<li>${esc((e.inicio||"").slice(5,16))} ${esc(e.fase)} ${(+e.coste).toFixed(2)}</li>`).join("")}</ul></details></li>`};
 const res=o=>Object.entries(o).map(([k,v])=>esc(k)+": "+v.toFixed(2)).join(" · ");
 poner(el,`<ul style="padding:0;margin:0">${x.tickets.map(sac).join("")}</ul><p class="mut" style="font-size:11px">Línea discontinua = tope de la talla. Verde ok, rojo fallo. El coste no se registra por subagente.</p><p>Por proyecto — ${res(x.resumen.por_proyecto)}</p><p>Por talla — ${res(x.resumen.por_talla)}</p><p>Por tipo — ${res(x.resumen.por_tipo)}</p>`)}
let rachaRecord=null;
function pintarRacha(r){const el=$("racha");if(!r){oculto(el,true);return}
 oculto(el,false);const d=r.dias,pl=n=>n+(n===1?" día":" días");
 const base=`<span>🛡️ Sin incidencias</span><strong>${pl(d)}</strong><span class="mut">Récord: ${pl(r.record)} · ARQ y BOLO juntos${r.ultima?"":" · sin incidencias registradas"}</span>`;
 poner(el,base+(r.record_batido?"<span>🏆 ¡Récord batido!</span>":""));
 if(r.record_batido&&rachaRecord!==d){rachaRecord=d;const c=["#ef4444","#f59e0b","#10b981","#3b82f6","#a855f7"];
  for(let i=0;i<30;i++){const e=document.createElement("i");e.className="confeti";e.setAttribute("aria-hidden","true");
   e.style.left=Math.random()*100+"%";e.style.background=c[i%5];e.style.animationDelay=Math.random()*.6+"s";el.appendChild(e);setTimeout(()=>e.remove(),3200)}}}
