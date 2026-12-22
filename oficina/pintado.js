function pintar(){
 const foco=document.activeElement,grupo=foco.closest("details")?.id;
 const abiertos=[...document.querySelectorAll("details[open]")].map(d=>d.id);
 const desplazamientos=[...document.querySelectorAll(".list,details ul,#log")].map(el=>[el.id,el.scrollTop]);
 const ds=S.despachador;paneles();pintarSacos(S.sacos);pintarRacha(S.racha);
 if(!(Date.parse(ds.siguiente)-Date.now()<=15000&&ds.modo!=="trabajando")){
  let [a,b]=traducir(ds);if(ds.pausa_hasta)b="⏸ Pausa manual hasta "+ds.pausa_hasta;
  if(ds.nitro&&ds.modo!=="nitro")b="🚀 Modo Nitro: sin límite de ritmo"+(b?" · "+b:"");
  a=esc(a);b=esc(b);
  $("bubble").innerHTML=a+(b?`<small>${b}</small>`:"");
  if(despertando){const m=ds.ultima_pasada+"|"+((S.latido||{}).fin||"");
   if(marca===null)marca=m;if(m===marca)$("bubble").textContent="Despertando…";else despertando=false}}
 const nb=$("nitro");nb.setAttribute("aria-pressed",ds.nitro?"true":"false");nb.textContent=ds.nitro?"🚀 Nitro activo"+(ds.nitro_restante?" · "+Math.floor(ds.nitro_restante/60)+" min":""):"🚀 Nitro";
 const mb=$("motor"),mo=ds.motor||"claude",codex=ds.codex||{};mb.setAttribute("aria-pressed",mo!=="claude"&&mo!=="invalido"?"true":"false");mb.textContent="Motor: "+(NOMBRE_MOTOR[mo]||mo);
 const am=$("avisomotor"),motorErr=mo==="invalido"||(mo==="opencode"&&!ds.ollama)||(mo==="codex"&&!codex.disponible);am.hidden=!motorErr;
 if(!am.hidden)am.textContent=mo==="invalido"?"logs/motor tiene un valor no válido: el despachador no arrancará. Pulsa «Motor» para volver a Claude.":mo==="codex"?"Codex no disponible: "+(codex.detalle||"preflight fallido")+". No se cogerán tickets hasta que el diagnóstico sea correcto.":"Motor opencode elegido, pero Ollama no responde: el despachador no cogerá tickets hasta que arranque.";
 pintarProyectos(ds.proyectos);pintarEnfoque(ds.enfoque);pintarFranjas(ds.franjas,ds.ritmo);
 const m=[...(S.consumo||"").matchAll(/(hoy|5 h|semana) ([\d.]+)\/([\d.]+)/g)];
 $("cuota").innerHTML=bloqueCuota(S.cuota,S.limite);
 $("bars").innerHTML=bloqueDespachador(m,ds);
 pintarSaco(S);
 const trab=ds.modo==="trabajando";
 const actividad=trab?(ds.ticket||"Trabajando sin clave conocida"):"Sin ticket activo";
 if($("ticket").textContent!==actividad)$("ticket").textContent=actividad;
 const sf=trab&&S.semaforo&&S.semaforo.ticket===ds.ticket?S.semaforo:null;
 const SF={verde:["🟢","check tests en verde"],rojo:["🔴","check tests en rojo"],pendiente:["🟡","check tests pendiente"],sin_pr:["⚪","sin PR todavía"],desconocido:["⚪","PR no consultable"]};
 const sft=sf?" "+SF[sf.estado][0]+" PR: "+SF[sf.estado][1]:"";
 if($("semaforo").textContent!==sft)$("semaforo").textContent=sft;
 $("board").innerHTML=COLS.map(([id,nom,col,crew])=>{
  const ts=S.tickets.filter(t=>t.estado===id);
  const shown=id==="por_hacer"?ts.slice(0,10):ts;
  return`<div class="col"><h2 style="background:${col};color:var(--sobre)"><span>${nom}</span><span aria-label="${ts.length} tickets">${ts.length}</span></h2>
  <div class="crew">${crew.map(([n,c])=>{const act=trab&&AGENTE_FASE[ds.fase]===n;return`<div class="a ${act?"on":"off"}">${fig(c)}${n}${act?" trabajando":" <span aria-hidden=\"true\">💤</span><span class=\"ocultar\"> inactivo</span>"}</div>`}).join("")}</div>
  <ul id="col-${id}" class="list" role="list" tabindex="0" aria-label="Tickets en ${nom}">${shown.map(t=>`<li class="t ${t.bloqueado?"bloq":""} ${trab&&t.clave===ds.ticket?"act":""} ${id}" title="${esc(t.resumen)}"><b>${esc(t.clave)}</b>${trab&&ds.ticket&&t.clave===ds.ticket?" <strong>Activo</strong>":""}${t.bloqueado?`<span aria-hidden="true">🔒</span><span class="ocultar">bloqueado</span>`:""}${t.talla?(t.talla_propuesta?`<i class="propuesta">talla ${esc(t.talla)}?</i>`:`<i>talla ${esc(t.talla)}</i>`):""}<div>${esc(t.resumen.slice(0,48))}${t.resumen.length>48?"…":""}</div></li>`).join("")}
  ${ts.length>shown.length?`<li class="mas">+${ts.length-shown.length} más</li>`:""}</ul></div>`}).join("");
 for(const id of abiertos)if($(id))$(id).open=true;
 if(!foco.isConnected){
  const nuevo=foco.id?$(foco.id):[...document.querySelectorAll("button[data-clave],.list")].find(el=>
   foco.dataset.clave?el.dataset.clave===foco.dataset.clave:el.getAttribute("aria-label")===foco.getAttribute("aria-label"));
  (nuevo||$("grupo-"+grupo))?.focus({preventScroll:true});
 }
 $("log").innerHTML=S.eventos.slice().reverse().map(e=>`<p><span class="mut">${esc(e.ts.slice(11))}</span> ${esc(e.msg)}</p>`).join("");
 for(const [id,y] of desplazamientos)if($(id))$(id).scrollTop=y;
}
