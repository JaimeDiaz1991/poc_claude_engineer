// ARQ-278: tablero compacto; buscar y filtrar usa los tickets ya recibidos, sin pedir nada al servidor.
const proyectoDe=c=>c.slice(0,c.lastIndexOf("-"));
function opciones(sel,valores){
 poner(sel,`<option value="">${sel.dataset.todos}</option>`+valores.map(v=>`<option data-key="${esc(v)}" value="${esc(v)}">${esc(v)}</option>`).join(""));
}
function pintarTablero(){
 const ds=S.despachador,trab=ds.modo==="trabajando";
 opciones($("f-proyecto"),[...new Set(S.tickets.map(t=>proyectoDe(t.clave)))].sort());
 opciones($("f-talla"),["XS","S","M","L","XL","sin dato"]);
 const q=$("buscar").value.trim().toLocaleLowerCase("es"),pr=$("f-proyecto").value,ta=$("f-talla").value;
 const pasa=t=>(!q||(t.clave+" "+t.resumen).toLocaleLowerCase("es").includes(q))&&(!pr||proyectoDe(t.clave)===pr)&&(!ta||(t.talla||"sin dato")===ta);
 poner($("board"),COLS.map(([id,nom,col,crew])=>{
  const ts=S.tickets.filter(t=>t.estado===id&&pasa(t));
  return`<div class="col" data-key="${id}"><h2 style="background:${col};color:var(--sobre)"><span>${nom}</span><span aria-label="${ts.length} tickets">${ts.length}</span></h2>
  <div class="crew">${crew.map(([n,c])=>{const act=trab&&AGENTE_FASE[ds.fase]===n;return`<div class="a ${act?"on":"off"}">${fig(c,22)}${n}${act?" trabajando":" <span aria-hidden=\"true\">💤</span><span class=\"ocultar\"> inactivo</span>"}</div>`}).join("")}</div>
  <ul id="col-${id}" class="list" role="list" tabindex="0" aria-label="Tickets en ${nom}">${ts.map(t=>`<li data-key="${esc(t.clave)}" class="t ${t.bloqueado?"bloq":""} ${trab&&t.clave===ds.ticket?"act":""} ${id}"><button type="button" data-abrir="${esc(t.clave)}" aria-haspopup="dialog" title="${esc(t.resumen)}"><b>${esc(t.clave)}</b>${trab&&ds.ticket&&t.clave===ds.ticket?" <strong>Activo</strong>":""}${t.bloqueado?` <span aria-hidden="true">🔒</span><span class="ocultar">bloqueado</span>`:""}${t.talla?(t.talla_propuesta?` <i class="propuesta">talla ${esc(t.talla)}?</i>`:` <i>talla ${esc(t.talla)}</i>`):""}<span class="res">${esc(t.resumen)}</span></button></li>`).join("")}
  ${ts.length?"":`<li class="mas" data-key="nada">${q||pr||ta?"Ningún ticket coincide":"Vacía ahora mismo"}</li>`}</ul></div>`}).join(""));
}
for(const id of ["buscar","f-proyecto","f-talla"])$(id).addEventListener("input",()=>{if(S)pintarTablero()});
// ARQ-374: vista de cola. Agrupa los tickets ya recibidos por lo que les falta para que el despachador los coja.
const GRUPOS_COLA=[["elegibles","Elegibles","El despachador puede cogerlos; el primero es el siguiente."],
 ["marcha","En marcha","En curso o en revisión."],
 ["dependencias","Esperan dependencias","Antes tienen que terminar otros tickets."],
 ["especificacion","Esperan especificación","Faltan criterios de aceptación o aprobar la especificación."],
 ["motor","Esperan motor o cuota","Pausa, presupuesto, motor elegido o CI de main."],
 ["persona","Esperan una acción humana","Bloqueo, talla, revisión, decisión o trabajo manual."],
 ["otros","Otros","Épicas y tickets que no se despachan."],
 ["finalizadas","Finalizadas","Solo las más recientes."]];
const TANDA=20,PRIORIDAD_COLA={Highest:0,High:1,Medium:2,Low:3,Lowest:4};
let plegadoCola={},visiblesCola={};
function situacionCola(t,c,a,esperas){
 const et=t.etiquetas||[],dep=esperas.get(t.clave)||"";
 if(t.estado==="hecho")return["finalizadas",""];
 if(t.epica)return["otros","Épica: no se despacha"];
 if(t.bloqueado)return["persona",t.motivo_bloqueo||"Bloqueado"];
 if(t.estado==="en_curso"||t.estado==="revision")return et.includes("revision-humana")?["persona","PR a la espera de una persona"]:["marcha",""];
 if(t.estado!=="por_hacer")return["otros","Estado sin reconocer"];
 if(et.includes("manual"))return["persona","manual: lo hace una persona"];
 if((a.decisiones||[]).some(x=>x.clave===t.clave))return["persona","Decisión pendiente"];
 if(et.includes("aplazado"))return["persona","aplazado"];
 if(dep.startsWith("depende de "))return["dependencias",dep];
 if(/especificaci|criterios/i.test(dep))return["especificacion",dep];
 if(/sin confirmar$|^sin talla$|^XL por partir$|^proyecto sin marcar/.test(dep))return["persona",dep];
 if(dep==="XL ya dividida"||dep.startsWith("Fuera de los primeros"))return["otros",dep];
 if(dep)return["motor",dep];
 // Sin motivo propio: si no hay siguiente, o solo entra la alternativa local, la espera es general.
 if(t.clave!==c.siguiente&&c.motivo&&(!c.siguiente||c.motivo.includes("Alternativa local")))return["motor",c.motivo];
 return["elegibles",t.clave===c.siguiente?"Siguiente en la cola":""];
}
function filaCola(t,motivo){
 const k=esc(t.clave),deps=(t.bloqueantes||[]).filter(d=>!motivo.includes(d));
 const nota=[motivo.startsWith("depende de ")?"Espera por dependencia · "+motivo:motivo,deps.length?"depende de "+deps.join(", "):""].filter(Boolean).join(" · ");
 return `<li data-key="${k}"><button type="button" data-abrir="${k}" aria-haspopup="dialog"><b>${k}</b> <span>${esc(t.resumen)}</span></button>
  <dl><div><dt>Estado</dt><dd>${esc(ESTADO_T[t.estado]||"sin dato")}</dd></div><div><dt>Proyecto</dt><dd>${esc(proyectoDe(t.clave))}</dd></div>
  <div><dt>Talla</dt><dd>${esc(t.talla||"sin dato")}${t.talla_propuesta?" (propuesta)":""}</dd></div><div><dt>Antigüedad</dt><dd>${esc(antig(t.creado)||"sin dato")}</dd></div>
  <div class="motivo"><dt>Bloqueo o dependencia</dt><dd>${esc(nota||"Ninguno")}</dd></div></dl></li>`;
}
function pintarCola(){
 const c=S.cola||{siguiente:null,esperando:[]},a=S.atencion||{},esperas=new Map(c.esperando.map(x=>[x.clave,x.motivo]));
 poner($("cola-resumen"),(S.despachador.motor==="opencode"?"<p>El presupuesto de Claude no limita a opencode. Se mantienen los descansos por fallo.</p>":S.freno?`<p>${esc(S.freno.replace(/^Freno actual: /,"Freno: "))}</p>`:"")+
  (c.tope_informativo?`<p>Tope informativo: ${esc(c.tope_informativo)}.</p>`:"")+
  `<p>Siguiente: <strong>${esc(c.siguiente||"ninguno elegible")}</strong> <span class="mut">${esc(c.motivo||"Previsión con los datos actuales. Puede cambiar antes de la siguiente pasada.")}</span></p>`);
 opciones($("cola-proyecto"),[...new Set(S.tickets.map(t=>proyectoDe(t.clave)))].sort());
 const q=$("cola-buscar").value.trim(),pr=$("cola-proyecto").value,es=$("cola-estado").value,buscado=q.toLocaleLowerCase("es");
 const ts=S.tickets.filter(t=>(!q||(t.clave+" "+t.resumen).toLocaleLowerCase("es").includes(buscado))&&(!pr||proyectoDe(t.clave)===pr)&&(!es||t.estado===es));
 const filtros=[q&&`Texto «${q}»`,pr&&`Proyecto ${pr}`,es&&`Estado ${ESTADO_T[es]}`].filter(Boolean);
 texto($("cola-total"),`${ts.length} de ${S.tickets.length} tickets`);
 texto($("cola-activos-texto"),filtros.length?"Filtros activos: "+filtros.join(" · "):"Sin filtros activos");
 oculto($("cola-limpiar"),!filtros.length);
 const grupos=new Map(GRUPOS_COLA.map(([id])=>[id,[]]));
 const orden=(x,y)=>(y.clave===c.siguiente)-(x.clave===c.siguiente)||(PRIORIDAD_COLA[x.prioridad]??2)-(PRIORIDAD_COLA[y.prioridad]??2)||String(x.creado||"").localeCompare(String(y.creado||""));
 for(const t of ts.toSorted(orden)){const[g,m]=situacionCola(t,c,a,esperas);grupos.get(g).push(filaCola(t,m))}
 poner($("cola-grupos"),GRUPOS_COLA.filter(([id])=>grupos.get(id).length).map(([id,titulo,nota])=>{
  const filas=grupos.get(id),n=visiblesCola[id]||TANDA,resto=filas.length-n;
  return `<details id="cola-${id}" data-grupo="${id}"><summary id="grupo-cola-${id}">${titulo} <b>${filas.length}</b></summary><p class="mut">${nota}</p>
   <ul aria-labelledby="grupo-cola-${id}">${filas.slice(0,n).join("")}</ul>${resto>0?`<button type="button" class="mas-cola" data-mas="${id}">Mostrar ${Math.min(TANDA,resto)} más de ${titulo.toLocaleLowerCase("es")} (quedan ${resto})</button>`:""}</details>`}).join("")||"<p>Ningún ticket coincide.</p>");
 // Abierto: lo que haya elegido la persona; si no, lo accionable (o todo lo que coincide al filtrar).
 for(const d of $("cola-grupos").querySelectorAll("details"))d.open=plegadoCola[d.dataset.grupo]??(filtros.length>0||["elegibles","marcha"].includes(d.dataset.grupo));
}
$("cola-grupos").addEventListener("click",e=>{
 const s=e.target.closest("summary");if(s){const d=s.parentElement;plegadoCola[d.dataset.grupo]=!d.open;return}
 const b=e.target.closest("button[data-mas]");if(!b)return;
 const id=b.dataset.mas,n=visiblesCola[id]||TANDA;visiblesCola[id]=n+TANDA;pintarCola();
 $("cola-"+id).querySelectorAll("li button")[n]?.focus(); // el foco sigue en lo recién mostrado
});
function filtrarCola(){plegadoCola={};visiblesCola={};if(S)pintarCola()}
for(const id of ["cola-buscar","cola-proyecto","cola-estado"])$(id).addEventListener("input",filtrarCola);
$("cola-limpiar").addEventListener("click",()=>{for(const id of ["cola-buscar","cola-proyecto","cola-estado"])$(id).value="";filtrarCola();$("cola-buscar").focus()});
