let calMes=new Date().toISOString().slice(0,7);
async function calendario(){try{const r=await fetch("/calendario.json?mes="+calMes);if(!r.ok)throw 0;const c=await r.json();
 texto($("cal-mes"),c.mes);
 const cab=["L","M","X","J","V","S","D"].map(d=>`<div class="dia cab" role="columnheader">${d}</div>`).join("");
 const vacios='<div></div>'.repeat(c.primer_dia_semana);
 poner($("cal-grid"),cab+vacios+c.dias.map(d=>{const n=+d.fecha.slice(8);
  const t=[d.versiones.map(v=>"🏷 "+v),d.bloqueos.map(()=>"⛔ bloqueo"),d.reinicio_cuota.map(k=>"🔄 cuota "+k),d.hitos.map(h=>"📌 "+h)].flat();
   const g=d.gasto>0?"$"+d.gasto.toFixed(2):"";
  return`<div class="dia g-${esc(d.nivel_gasto)}" role="gridcell"><b>${n}</b> ${esc(g)}${t.map(x=>"<div>"+esc(x)+"</div>").join("")}</div>`}).join(""));
 poner($("g-evolucion"),grafico("Gasto diario de "+c.mes,"$eq",c.dias.filter(d=>d.gasto>0).map(d=>({nombre:d.fecha,valor:d.gasto})),"Solo aparecen los días con gasto registrado."));
 const f=c.franjas||{},txt=l=>(l||[]).map(x=>(x.dias||[]).join("/")+" "+x.desde+"–"+x.hasta).join(", ");
  texto($("cal-franjas"),"Franjas — permitidas: "+(txt(f.permitidas)||"todas")+" · prohibidas: "+(txt(f.prohibidas)||"ninguna"));
 }catch(e){texto($("cal-grid"),"No se pudo cargar el calendario");texto($("g-evolucion"),"No se pudo cargar la evolución")}}
function calMover(n){const [a,m]=calMes.split("-").map(Number),d=new Date(Date.UTC(a,m-1+n,1));calMes=d.toISOString().slice(0,7);calendario()}
$("cal-prev").addEventListener("click",()=>calMover(-1));$("cal-next").addEventListener("click",()=>calMover(1));
// Vistas propias (#consumo, #entregas, #cola, #eventos, #board): el resto de la portada se oculta mientras una está abierta.
// ARQ-374: #cola y #board también son vistas; el tablero además sigue en la portada, por eso no se oculta.
const VISTAS_OFICINA=["consumo","entregas","cola","eventos","board","innovacion"];
function verVista(){const h=location.hash.slice(1).split("/")[0],propia=VISTAS_OFICINA.includes(h);
 for(const v of VISTAS_OFICINA){const abre=h===v;document.querySelector("main").classList.toggle("ver-"+v,abre);if(v!=="board")$(v).hidden=!abre;
  const enlace=document.querySelector(`nav a[href="#${v}"]`);abre?enlace.setAttribute("aria-current","page"):enlace.removeAttribute("aria-current")}
 if(propia){if(h==="consumo")calendario();if(h==="entregas")pedirEntregas();if(h==="eventos")pedirEventos();$(h==="board"?"board":"h-"+h).focus({preventScroll:true});scrollTo(0,0)}
 else if(/^[A-Za-z][A-Za-z0-9_\-:.]*$/.test(h))$(h)?.scrollIntoView()}
addEventListener("hashchange",verVista);
function pintarSacos(x){const el=$("sacos-cuerpo");if(!el)return;
 if(!x||!x.tickets||!x.tickets.length){poner(el,'<p class="mut">Sin datos de consumo.</p>');return}
 const filas=x.tickets.map(t=>({nombre:t.clave,valor:t.coste,color:t.ok?"var(--bien)":"var(--mal)",nota:(t.ok?"correcto":"fallo")+(t.supera_tope?" · ⚠ supera el tope":""),
  mas:[t.ok?"correcto":"fallo",t.tope?t.tope.toFixed(2)+(t.supera_tope?" (superado)":""):"sin dato",t.ejecuciones.map(e=>`${(e.inicio||"").slice(5,16)} ${e.fase} ${(+e.coste).toFixed(2)}`).join("; ")]}));
 const res=o=>Object.entries(o).map(([k,v])=>esc(k)+": "+v.toFixed(2)+" $eq").join(" · ");
 poner(el,grafico("Coste por ticket","$eq",filas,"El coste no se registra por subagente.",["Resultado","Tope de la talla","Ejecuciones"])+`<p>Por proyecto — ${res(x.resumen.por_proyecto)}</p><p>Por talla — ${res(x.resumen.por_talla)}</p><p>Por tipo — ${res(x.resumen.por_tipo)}</p>`)}
let rachaRecord=null;
function pintarRacha(r){const el=$("racha");if(!r){oculto(el,true);return}
 oculto(el,false);const d=r.dias,pl=n=>n+(n===1?" día":" días");
 const base=`<span>🛡️ Sin incidencias</span><strong>${pl(d)}</strong><span class="mut">Récord: ${pl(r.record)} · todos los proyectos${r.ultima?"":" · sin incidencias registradas"}</span>`;
 poner(el,base+(r.record_batido?"<span>🏆 ¡Récord batido!</span>":""));
 if(r.record_batido&&rachaRecord!==d){rachaRecord=d;const c=["#ef4444","#f59e0b","#10b981","#3b82f6","#a855f7"];
  for(let i=0;i<30;i++){const e=document.createElement("i");e.className="confeti";e.setAttribute("aria-hidden","true");
   e.style.left=Math.random()*100+"%";e.style.background=c[i%5];e.style.animationDelay=Math.random()*.6+"s";el.appendChild(e);setTimeout(()=>e.remove(),3200)}}}
