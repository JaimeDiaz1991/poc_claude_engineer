function pintar(){
 const foco=document.activeElement,grupo=foco.closest("details,#atencion .grupo")?.id,antes=sitios();
 const ds=S.despachador;paneles();pintarSacos(S.sacos);pintarMetricas(S);pintarRacha(S.racha);pintarPortada();
 if(!(Date.parse(ds.siguiente)-Date.now()<=15000&&ds.modo!=="trabajando")){
  let [a,b]=traducir(ds);if(ds.pausa_hasta)b="⏸ Pausa manual hasta "+ds.pausa_hasta;
  if(ds.nitro&&ds.modo!=="nitro")b="🚀 Modo Nitro: sin límite de ritmo"+(b?" · "+b:"");
  a=esc(a);b=esc(b);
  let bocadillo=a+(b?`<small>${b}</small>`:"");
  if(despertando){const m=ds.ultima_pasada+"|"+((S.latido||{}).fin||"");
   if(marca===null)marca=m;if(m===marca)bocadillo="Despertando…";else despertando=false}
  poner($("bubble"),bocadillo)}
 const nb=$("nitro");atr(nb,"aria-pressed",ds.nitro?"true":"false");texto(nb,ds.nitro?"🚀 Nitro activo"+(ds.nitro_restante===null?" · sin caducidad":ds.nitro_restante?" · "+Math.floor(ds.nitro_restante/60)+" min":""):"🚀 Nitro");
 const mo=ds.motor||"claude",codex=ds.codex||{};pintarMotor(ds);pintarChips(ds);
 const am=$("avisomotor"),motorErr=mo==="invalido"||(mo==="opencode"&&!ds.ollama)||(mo==="codex"&&!codex.disponible);oculto(am,!motorErr);
 if(!am.hidden)texto(am,mo==="invalido"?"logs/motor tiene un valor no válido: el despachador no arrancará. Elige Claude en Control para volver.":mo==="codex"?"Codex no disponible: "+(codex.detalle||"preflight fallido")+". No se cogerán tickets hasta que el diagnóstico sea correcto.":"Motor opencode elegido, pero Ollama no responde: el despachador no cogerá tickets hasta que arranque.");
 pintarProyectos(ds.proyectos);pintarEnfoque(ds.enfoque);pintarFranjas(ds.franjas,ds.ritmo);
 const m=[...(S.consumo||"").matchAll(/(hoy|5 h|semana) ([\d.]+)\/([\d.]+)/g)];
 poner($("cuota"),bloqueCuota(S.cuota,S.limite));
 poner($("bars"),bloqueDespachador(m,ds));
 pintarSaco(S);
 pintarTablero();
 moverTickets(antes);
 if(!foco.isConnected){
  const nuevo=foco.id?$(foco.id):[...document.querySelectorAll("button[data-clave],button[data-abrir],.list")].find(el=>el.checkVisibility()&&(
   foco.dataset.clave?el.dataset.clave===foco.dataset.clave:foco.dataset.abrir?el.dataset.abrir===foco.dataset.abrir:
   foco.matches(".list")&&el.getAttribute("aria-label")===foco.getAttribute("aria-label")));
  (nuevo||$("grupo-"+grupo))?.focus({preventScroll:true});
 }
 poner($("log"),S.eventos.slice().reverse().map(e=>`<p data-key="${esc(e.ts+e.msg)}"><span class="mut">${esc(e.ts.slice(11))}</span> ${esc(e.msg)}</p>`).join(""));
 conEntrada=true;
}
