// ARQ-325: entregas en la portada y en la vista #entregas. Las cifras vienen de /ritmo-entregas.json; aquí solo se dibuja.
const entregasDe={};let agrupacion="dia",periodoElegido=null,tramos=null,falloEntregas=false,enlaceViejo=false;
const hayDato=v=>v!=null&&v!=="sin dato";
const nEntregas=n=>n+(n===1?" entrega":" entregas");
const enHoras=m=>hayDato(m)?m/60:null;
function nombrePeriodo(p,agr){
 const d=new Date(p.desde+"T12:00:00"),f=o=>d.toLocaleDateString("es-ES",o);
 if(agr==="mes")return f({month:"long",year:"numeric"});
 return agr==="semana"?"Semana del "+f({day:"numeric",month:"short",year:"numeric"}):f({weekday:"short",day:"numeric",month:"short"});
}
function pintarLinea(){
 const trozo=(k,rotulo,antes)=>{const t=tramos&&tramos[k]||{},v=x=>hayDato(x)?String(x):"sin dato";
  return`<span data-key="${k}">${rotulo}: <strong>${v(t.actual)}</strong> <small class="mut">(${antes}: ${v(t.anterior)})</small></span>`};
 poner($("entregas-linea"),`<a data-key="titulo" href="#entregas">Entregas</a>`+trozo("dia","hoy","ayer a esta hora")+
  trozo("semana","esta semana","la anterior a estas alturas")+trozo("mes","este mes","el anterior a estas alturas")+
  (enlaceViejo||falloEntregas&&tramos?'<span data-key="viejo" class="mut">Datos desactualizados.</span>':""));
}
function detallePeriodo(p){
 const tickets=p.tickets.map(t=>`<li data-key="${esc(t.clave)}">${/^https?:\/\//.test(t.enlace)?`<a href="${esc(t.enlace)}" target="_blank" rel="noopener">${esc(t.clave)}</a>`:esc(t.clave)} ${esc(t.titulo)} <small class="mut">${t.clase==="factoria"?"factoría":"producto"} · ${esc(t.fecha)}</small></li>`).join("");
 const hitos=p.hitos.map((h,i)=>`<li data-key="h${i}">${esc(h.fecha)}: ${h.clave?esc(h.clave)+" ":""}${esc(h.texto)}</li>`).join("");
 return`<p><strong>${esc(nombrePeriodo(p,agrupacion))}</strong></p>`+
  (tickets?`<ul>${tickets}</ul>`:`<p class="mut">${p.con_entregas?"Ninguna entrega en este periodo.":"Sin dato."}</p>`)+
  (hitos?`<p>Hitos</p><ul>${hitos}</ul>`:"");
}
function tiempoPeriodo(p){
 const m=p.minutos_parados,con=typeof m==="object";
 const filas=[["Trabajo",p.minutos_trabajo,"var(--bien)"],["Cuota",con?m.cuota:null,"var(--motor)"],["Espera de PR",p.espera_pr_total_minutos,"var(--persona)"],
  ["Paradas",con?m.temporizador+m.sin_tickets+m.pausa:null,"var(--control)"]].map(([nombre,min,color])=>({nombre,valor:enHoras(min),color}));
 if(con)filas[3].nota=`temporizador ${(m.temporizador/60).toFixed(1)} h · sin tickets ${(m.sin_tickets/60).toFixed(1)} h · pausa ${(m.pausa/60).toFixed(1)} h`;
 return grafico("Tiempo en "+nombrePeriodo(p,agrupacion),"h",filas,"Trabajo, cuota y paradas salen del log (cada ejecución cuenta 60 min como mucho); la espera de PR suma la de cada ticket entregado y puede solaparse con lo demás.",[],{decimales:1,nota:""});
}
function pintarEntregas(){
 pintarLinea();
 if($("entregas").hidden)return;
 const d=entregasDe[agrupacion];
 texto($("e-estado"),!d?(falloEntregas?"Sin dato: no se pueden leer las entregas.":"Cargando…"):
  [falloEntregas||d.desactualizado?"Datos desactualizados.":"",d.consumo_integro?"":"El registro de consumo está incompleto: el coste puede quedarse corto."].join(" ").trim());
 if(!d||!d.periodos.length){for(const id of ["e-barras","e-coste","e-ciclo","e-detalle","e-tiempo"])poner($(id),'<p class="mut">Sin dato.</p>');return}
 const p=d.periodos.find(x=>x.desde===periodoElegido)||d.periodos[d.periodos.length-1],base=x=>({nombre:nombrePeriodo(x,agrupacion),id:x.desde});
 const suma=(x,c)=>Object.values(x.entregas).reduce((s,e)=>s+e[c],0);
 poner($("e-barras"),grafico("Entregas por periodo","entregas",d.periodos.map(x=>{
  if(!x.con_entregas)return{...base(x),valor:null,mas:["sin dato","sin dato"]};
  const pr=suma(x,"producto"),fa=suma(x,"factoria");
  return{...base(x),valor:x.total_entregas,cifra:`${nEntregas(x.total_entregas)} (${pr} producto, ${fa} factoría)`,
   partes:[{valor:pr,color:"var(--agente)"},{valor:fa,color:"var(--motor)"}],mas:[pr,fa]}}),
  "Elige un periodo para ver sus tickets.",["Producto","Factoría"],{decimales:0,nota:"",elegida:p.desde}));
 poner($("e-coste"),grafico("Coste por entrega","$eq",d.periodos.map(x=>{const c=x.coste_por_entrega,con=typeof c==="object",usd=con&&hayDato(c.usd)?c.usd:null;
  const supuesto=typeof x.coste_supuesto==="object"&&(x.coste_supuesto.eq_usd||x.coste_supuesto.usd);
  return{...base(x),valor:con&&hayDato(c.eq_usd)?c.eq_usd:null,
   nota:[usd==null?"":`+ ${usd.toFixed(2)} USD de Codex`,supuesto?"hay coste sin verificar, no incluido":""].filter(Boolean).join(" · "),mas:[usd?usd.toFixed(2):"sin dato"]}}),
  "Gasto del periodo, también el de tickets sin terminar, entre sus entregas.",["USD (Codex)"]));
 poner($("e-ciclo"),grafico("Mediana hasta la entrega","h",d.periodos.map(x=>{const c=x.ciclo_minutos,casos=c.n+(c.n===1?" caso":" casos");
  return{...base(x),valor:enHoras(c.mediana),nota:c.n?casos:"",mas:[c.n]}}),"Desde que un agente empieza el ticket hasta que queda finalizado.",["Casos"],{decimales:1,nota:""}));
 poner($("e-detalle"),detallePeriodo(p));
 poner($("e-tiempo"),tiempoPeriodo(p));
}
async function pedirEntregas(){
 const agr=agrupacion;pintarEntregas();
 try{const r=await fetch(`/ritmo-entregas.json?agrupacion=${agr}&ultimos=1`,{cache:"no-store",signal:AbortSignal.timeout(90000)});
  if(!r.ok)throw 0;const d=await r.json();entregasDe[agr]=d;tramos=d.tramos;enlaceViejo=d.desactualizado;falloEntregas=false}
 catch(e){falloEntregas=true}
 pintarEntregas();
}
$("e-agrupacion").addEventListener("click",ev=>{const b=ev.target.closest("[data-agrupacion]");if(!b)return;
 agrupacion=b.dataset.agrupacion;periodoElegido=null;
 for(const x of $("e-agrupacion").children)x.setAttribute("aria-pressed",String(x===b));
 pedirEntregas()});
$("e-barras").addEventListener("click",ev=>{const b=ev.target.closest("[data-elige]");if(b){periodoElegido=b.dataset.elige;pintarEntregas()}});
pedirEntregas();setInterval(()=>{if(!document.hidden)pedirEntregas()},60000);
