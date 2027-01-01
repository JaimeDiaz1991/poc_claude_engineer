// ARQ-276: portada viva. Una frase dice qué pasa; debajo, el viaje del ticket en curso o el último publicado.
let elegida=null,anchoTrazo=0;
const hhmm=iso=>{const d=new Date(iso);return isNaN(d)?"sin dato":dos(d.getHours())+":"+dos(d.getMinutes())};
const eq=n=>n==null?"sin dato":n.toLocaleString("es-ES",{minimumFractionDigits:2,maximumFractionDigits:2});
const cuantas=(n,una,varias)=>n+" "+(n===1?una:varias);
function cuando(iso){ // «las 18:02», y con el día si no es hoy
 const d=new Date(iso);if(isNaN(d))return"";
 return(d.toDateString()===new Date().toDateString()?"":"el "+d.toLocaleDateString("es-ES",{weekday:"long",day:"numeric"})+" a ")+"las "+hhmm(iso);
}
const enCurso=()=>S.despachador.modo==="trabajando";
const viajeActual=()=>{const v=S.viaje||null;return enCurso()?(v&&v.en_curso&&v.clave===S.despachador.ticket?v:{clave:S.despachador.ticket,en_curso:true}):v&&!v.en_curso?v:null};
/* Avisos de que el agente se acerca a donde se corta solo: 80 % del tope o de su tiempo máximo */
function cerca(v){
 const avisos=[];if(!v||!v.en_curso)return avisos;
 if(v.coste!=null&&v.tope>0&&v.coste>=.8*v.tope)avisos.push(v.coste>=v.tope?`Ha llegado a su tope de gasto: ${eq(v.coste)} de ${eq(v.tope)} $eq.`:`Cerca de su tope de gasto: ${eq(v.coste)} de ${eq(v.tope)} $eq.`);
 if(v.limite_min&&v.paso_desde){const m=pasados(v.paso_desde)/60;
  if(m>=.8*v.limite_min)avisos.push(`Cerca de su tiempo máximo: lleva ${Math.floor(m)} de ${v.limite_min} min y después se corta.`)}
 return avisos;
}
/* [frase, detalle]. «Todo va bien» solo si el despachador da señales y nada avisa */
function frase(ok){
 const ds=S.despachador,lt=S.latido,v=viajeActual(),m=ds.motivo||"";
 if(!ok)return[`Sin conexión. Lo que ves es de las ${ultimoDato?dos(ultimoDato.getHours())+":"+dos(ultimoDato.getMinutes()):"sin dato"}.`,"Los agentes siguen su trabajo aunque este panel no responda."];
 const anterior=enCurso()&&v&&v.inicio&&lt&&Date.parse(v.inicio)>Date.parse(lt.fin); // el latido es de la pasada de antes
 if(lt&&lt.error&&!anterior)return[`El despachador falla desde ${cuando(lt.fin)}.`,lt.motivo||"Motivo: sin dato"];
 if(lt&&lt.viejo&&!anterior)return[`El despachador está parado desde ${cuando(lt.fin)}.`,"Nadie está cogiendo tickets. Puede que el Mac se durmiera: pulsa «Despertar ya»."];
 if(enCurso()){
  if(!ds.ticket)return["Trabajando sin clave conocida.",""];
  if(cerca(v).length)return[`Trabajando en ${ds.ticket}. Está cerca de su límite.`,""];
  return[`Trabajando en ${ds.ticket}.${lt&&!lt.error?" Todo va bien.":""}`,lt&&lt.error?"La pasada anterior falló: "+(lt.motivo||"motivo sin dato"):""];
 }
 if(ds.franjas&&ds.franjas.fuera)return["Esperando: fuera de horario.",ds.franjas.vuelve?"Vuelvo "+ds.franjas.vuelve+".":""];
 const p=m.match(/^(límite de uso|pausa manual) hasta (\S+) (\S+)$/),hasta=p?p[2]+"T"+p[3]:ds.motor!=="opencode"&&ds.pausa_hasta;
 if(hasta&&Date.parse(hasta)>Date.now())return[`Esperando hasta ${cuando(hasta)}.`,p&&p[1]==="pausa manual"?"Está en pausa manual. Puedes reanudarla con «Reanudar».":"Se ha agotado la cuota del motor de IA."];
 if(ds.modo==="durmiendo"&&!p){const[a,b]=traducir(ds),t=a.replace(/^Zzz… (espero: )?/,"");return["Esperando: "+t.replace(/\.$/,"")+".",b]}
 if(ds.modo==="celebrando"&&ds.ticket)return[`${ds.ticket} ya está publicado.`,""];
 if(ds.modo==="bloqueado")return[`${ds.ticket||"El último ticket"} se ha bloqueado y ha vuelto a la cola.`,m.replace(/^BLOQUEADO [A-Z0-9-]+:\s*/,"")];
 if(ds.modo==="ocupado")return["Hay otra pasada en marcha.",""];
 if(ds.modo==="desconocido")return["Sin dato de lo que hace el despachador.",""];
 if(S.cola?.titulo_motores_en_espera)return[S.cola.titulo_motores_en_espera,""];
 return["En reposo.",S.cola&&S.cola.siguiente?"":"No hay ningún ticket que pueda coger ahora."];
}
function pintarSaludo(ok=true){
 const[f,d]=frase(ok),a=S.atencion||{},n=a.total||0,c=S.cola||{},v=viajeActual();
 const partes=[["bloqueados","bloqueado","bloqueados"],["humanos","PR espera tu visto bueno","PR esperan tu visto bueno"],["tallas","talla por confirmar","tallas por confirmar"],["xl","XL por partir","XL por partir"]]
  .filter(([k])=>(a[k]||[]).length).map(([k,una,varias])=>cuantas(a[k].length,una,varias));
 const mostrarTodos=!enCurso()&&!c.siguiente;
 const motivos=ok?(c.motores_en_espera||[]).filter(m=>mostrarTodos||m.accion):[];
 poner($("saludo"),`<p class="frase">${esc(f)}</p>${d?`<p class="porque">${esc(d)}</p>`:""}
  ${motivos.length?`<ul>${motivos.map(({motor,motivo,accion})=>`<li><strong>${esc(NOMBRE_MOTOR[motor]||motor)}</strong> · ${esc(motivo)}${accion?`<br>${esc(accion)}`:""}</li>`).join("")}</ul>`:""}
  ${n?`<p class="pendiente"><a id="te-espera" href="#atencion">${cuantas(n,"cosa te espera","cosas te esperan")}</a>${partes.length?" <span>"+partes.join(" · ")+"</span>":""}</p>`:motivos.some(m=>m.accion)?"":'<p class="pendiente">Nada te espera.</p>'}
  ${v&&v.en_curso?"":`<p class="proximo">Siguiente previsto: <strong>${esc(c.siguiente||"ninguno elegible")}</strong>. Próxima pasada a las ${hhmm(S.despachador.siguiente)}.</p>`}`);
 atr($("banda"),"class",ok?"":"apagada");
}
function relato(v,p,i){
 const est=estadoDe(p,i),sf=S.semaforo&&v&&S.semaforo.ticket===v.clave?S.semaforo:null;
 if(p.grupo&&enAgentes(i))return"Los agentes están con ello, pero no hay dato de en qué fase van.";
 if(est==="pendiente")return p.a<0?"Sin dato de ningún viaje.":i===5&&v.correcciones?"No pasó a la primera: repetirá la validación cuando acabe la corrección.":"Todavía no ha llegado aquí.";
 const pr=i===6&&sf?{verde:" Los tests están en verde.",rojo:" Los tests están en rojo.",pendiente:" Los tests siguen en marcha.",sin_pr:" Todavía no se ve el PR.",desconocido:" No se puede consultar el PR."}[sf.estado]||"":"";
 if(est==="actual")return(i===3&&v.correcciones?`Corrigiendo lo que falló: es la vuelta ${v.correcciones}.`:"En ello ahora mismo.")+pr;
 if(i===8)return"En producción"+(v.version?", versión "+v.version:"; versión: sin dato")+".";
 const t=tiempoHecha(v,i);return"Ya pasó por aquí."+(i<2||t==="hecha"||!t?"":t==="sin dato"?" No hay dato de cuánto tardó.":" Tardó "+t+".");
}
function pintarTrazo(v,p){
 anchoTrazo=$("via").clientWidth;const svg=$("trazo");
 // el SVG se compone con innerHTML del propio <svg>: así sus hijos nacen en su espacio de nombres
 if(anchoTrazo)poner(svg,trazoHtml(v,p,anchoTrazo));
}
function pintarPortada(){
 const v=viajeActual(),p=posicion(v),ficha=v&&S.tickets.find(t=>t.clave===v.clave),sf=S.semaforo&&v&&S.semaforo.ticket===v.clave?S.semaforo:null;
 pintarSaludo();
 texto($("antes"),!v?"Último viaje":v.en_curso?"En curso":"Lo último que se publicó");
 texto($("ticket"),v?(v.clave||"Trabajando sin clave conocida")+(ficha?": "+ficha.resumen:""):"Sin ticket activo ni viajes publicados con traza");
 const lleva=v&&v.inicio?v.en_curso?`<span data-desde="${esc(v.inicio)}">${reloj(pasados(v.inicio))}</span>`:v.fin?dura((Date.parse(v.fin)-Date.parse(v.inicio))/1000):"sin dato":"sin dato";
 const datos=!v?[]:[["Talla",esc(ficha&&ficha.talla||"sin dato")],["Motor",esc(v.motor?NOMBRE_MOTOR[v.motor]||v.motor:"sin dato")],["Modelo",esc(v.modelo||"sin dato")],
  v.en_curso?["Empezó",v.inicio?hhmm(v.inicio):"sin dato"]:["Publicado",v.fin?cuando(v.fin).replace(/^las /,""):"sin dato"],[v.en_curso?"Lleva":"Total",lleva],["Correcciones",v.correcciones==null?"sin dato":String(v.correcciones)]];
 if(sf&&sf.estado!=="sin_pr"){const t={verde:"tests en verde",rojo:"tests en rojo",pendiente:"tests en marcha"}[sf.estado]||"sin dato";
  datos.push(["PR",/^https:\/\//.test(sf.url||"")?`<a href="${esc(sf.url)}" target="_blank" rel="noopener">${t}</a>`:t])}
 poner($("ficha-datos"),datos.map(([k,x])=>`<div data-key="${k}"><dt>${k}</dt><dd${x==="sin dato"?' class="sin"':""}>${x}</dd></div>`).join(""));
 poner($("cerca"),cerca(v).map((a,i)=>`<p data-key="c${i}"><span aria-hidden="true">▲</span> ${esc(a)}</p>`).join(""));
 const sel=elegida??(p.a<0?0:Math.min(p.a,8)),marcada=p.grupo&&enAgentes(sel)?2:sel;
 poner($("estaciones"),estacionesHtml(v,p,marcada));
 const e=ESTACIONES[marcada],grupo=p.grupo&&marcada===2;
 poner($("cartel"),p.a<0?"":p.a>8?"<b>Publicado</b>":`<b>${p.grupo?"Agentes trabajando":ESTACIONES[p.a].nombre}</b> <b>${p.grupo?"fase: sin dato":tiempoEstacion(v,p,p.a)}</b>`);
 pintarTrazo(v,p);
 const pct=v&&v.coste!=null&&v.tope>0?Math.min(100,100*v.coste/v.tope):null;
 poner($("coste"),!v?"":`<p class="cifras"><strong>${v.coste==null?"Coste: sin dato":eq(v.coste)+" de "+eq(v.tope)+" $eq"}</strong> <span class="mut">${
  v.coste==null?(v.sin_contar?"Se sabrá cuando acabe el agente. ":"")+"Tope: "+eq(v.tope)+(v.tope==null?"":" $eq"):v.sin_contar?"Falta sumar el agente que está en marcha":v.en_curso?"Gastado hasta ahora frente al tope":"Coste total frente al tope"}</span></p>
  <div class="tubo${pct==null?" vacio":""}" aria-hidden="true">${pct==null?"":`<i style="width:${pct.toFixed(1)}%"></i>`}</div>`);
 poner($("detalle"),`<h3>${grupo?"Planifica, implementa y revisa":e.nombre}</h3><p>${grupo?"Los agentes hacen el plan, escriben el código y lo revisan.":e.que}</p><p>${esc(relato(v,p,marcada))}</p>`);
}
function tickPortada(){
 for(const el of document.querySelectorAll("#portada [data-desde]"))texto(el,reloj(pasados(el.dataset.desde)));
}
$("estaciones").addEventListener("click",ev=>{const b=ev.target.closest("[data-estacion]");if(b&&S){elegida=+b.dataset.estacion;pintarPortada()}});
new ResizeObserver(()=>{if(S&&$("via").clientWidth!==anchoTrazo){const v=viajeActual();pintarTrazo(v,posicion(v))}}).observe($("via"));
