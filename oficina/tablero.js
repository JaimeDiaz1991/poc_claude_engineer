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
