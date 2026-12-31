// ARQ-375: vista de eventos del despachador. Filtra y pagina el servidor (/eventos.json).
const NIVEL_EVENTO={error:"✖ Error",atencion:"▲ Atención",actividad:"● Actividad",rutina:"○ Rutina"};
const TIPO_EVENTO={trabajo:"Trabajo",bloqueo:"Bloqueo",pausa:"Pausa o cuota",motor:"Motor",revision:"Revisión",publicacion:"Publicación",error:"Error",ciclo:"Ciclo sin novedad"};
const FILTROS_EVENTOS=["q","nivel","tipo","proyecto","ticket"],TANDA_EVENTOS=50;
let limiteEventos=TANDA_EVENTOS,pedidoEventos=0,pendientesEventos=0,esperaEventos=null;
const fechaEvento=new Intl.DateTimeFormat("es-ES",{weekday:"short",day:"numeric",month:"short",hour:"2-digit",minute:"2-digit",second:"2-digit"});
const haceEvento=new Intl.RelativeTimeFormat("es-ES",{numeric:"auto"});
function antiguedadEvento(s){
 for(const [unidad,n] of [["day",86400],["hour",3600],["minute",60]])if(s>=n)return haceEvento.format(-Math.floor(s/n),unidad);
 return "ahora mismo";
}
const momento=ts=>{const d=new Date(ts);return `<time datetime="${esc(ts)}">${esc(fechaEvento.format(d))}</time> · ${antiguedadEvento((Date.now()-d)/1000)}`};
function filaEvento(e){
 const claves=e.claves.map(k=>`<button type="button" data-abrir="${esc(k)}" aria-haspopup="dialog">${esc(k)}</button>`).join("");
 const enlaces=e.enlaces.map(x=>`<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.texto)}</a>`).join("");
 return `<li data-key="ev${esc(e.id)}" class="${esc(e.nivel)}"><p class="meta"><span class="nivel">${NIVEL_EVENTO[e.nivel]}</span> <span class="tipo">${TIPO_EVENTO[e.tipo]}</span> <span>${momento(e.ts)}</span></p>
  <p class="resumen">${esc(e.resumen)}</p>${claves||enlaces?`<p class="referencias">${claves}${enlaces}</p>`:""}
  <details><summary>Detalle técnico</summary><pre tabindex="0">${esc(e.original)}</pre></details></li>`;
}
function pintarEventos(d){
 opciones($("eventos-proyecto"),d.proyectos);
 texto($("eventos-frescura"),!d.legible?"▲ No hay registro que leer: no se sabe qué hace el despachador.":!d.ultimo?"▲ El registro está vacío: sin datos del despachador.":
  d.al_dia?"● Registro al día. Que haya líneas no garantiza que el despachador esté operativo: mira «Salud del despachador».":
  "▲ Registro sin líneas nuevas: puede haber un agente trabajando o el despachador estar parado.");
 atr($("eventos-frescura"),"class",d.al_dia?"al-dia":"caido");
 poner($("eventos-ultima"),d.ultimo?"Última línea: "+momento(d.ultimo):"");
 texto($("eventos-total"),`${d.eventos.length} de ${d.coinciden} eventos que coinciden (${d.total} en el registro)`);
 poner($("eventos-lista"),d.eventos.map(filaEvento).join(""));
 oculto($("eventos-vacio"),!!d.coinciden);
 oculto($("eventos-mas"),d.eventos.length>=d.coinciden||limiteEventos>=5000);
}
async function pedirEventos(){
 if($("eventos").hidden||document.hidden)return;
 const n=++pedidoEventos,p=new URLSearchParams({limite:limiteEventos});
 for(const f of FILTROS_EVENTOS){const v=$("eventos-"+f).value.trim();if(v)p.set(f,v)}
 pendientesEventos++;
 try{
  const r=await fetch("/eventos.json?"+p,{cache:"no-store",signal:AbortSignal.timeout(30000)});
  if(!r.ok)throw new Error("Servicio no disponible");
  const d=await r.json();if(n===pedidoEventos)pintarEventos(d); // una respuesta vieja no pisa a una nueva
 }catch(e){if(n!==pedidoEventos)return;
  texto($("eventos-frescura"),"▲ No se pudo leer el registro: lo que se ve puede estar atrasado.");atr($("eventos-frescura"),"class","caido")}
 finally{pendientesEventos--}
}
function filtrarEventos(){limiteEventos=TANDA_EVENTOS;clearTimeout(esperaEventos);esperaEventos=setTimeout(pedirEventos,200)}
for(const f of FILTROS_EVENTOS)$("eventos-"+f).addEventListener("input",filtrarEventos);
$("eventos-limpiar").addEventListener("click",()=>{for(const f of FILTROS_EVENTOS)$("eventos-"+f).value="";filtrarEventos();$("eventos-q").focus()});
$("eventos-mas").addEventListener("click",async()=>{
 const antes=$("eventos-lista").children.length;limiteEventos+=TANDA_EVENTOS;await pedirEventos();
 const nuevo=$("eventos-lista").children[antes];if(nuevo)nuevo.querySelector("summary").focus(); // el foco sigue en lo recién cargado
});
document.addEventListener("visibilitychange",pedirEventos);
setInterval(()=>{if(!pendientesEventos)pedirEventos()},5000); // el sondeo no descarta una respuesta lenta
