$("deshacer").onclick=()=>{$("aviso").hidden=true;const v=vuelta;vuelta=null;$($("control").open?"cerrar-control":"frescura").focus({preventScroll:true});if(v)v()};
$("reiniciar").onclick=()=>{if(!confirm("¿Reiniciar el servidor de la oficina? El panel dejará de responder unos segundos; el ticket en curso no se toca."))return;
 const b=$("reiniciar");accion(b,async()=>{b.textContent="Reiniciando…";
  await enviar("/reiniciar").catch(()=>{});
  for(let i=0;i<40;i++){await new Promise(r=>setTimeout(r,500)); // espera a que el servidor nuevo responda y recarga
   try{if((await fetch("/estado.json",{cache:"no-store"})).ok){location.reload();return true}}catch(e){}}
  b.textContent="↻ Reiniciar";$("bubble").textContent="El servidor no volvió: relánzalo a mano";return false})};
$("despertar").onclick=()=>accion($("despertar"),async()=>{
 let msg,ok=false;try{const r=await enviar("/despertar");let d={};try{d=await r.json()}catch(e){}
  if(r.status===409)msg="Ya hay una pasada en curso";
  else if(r.status===503)msg="El despachador está apagado: ./scripts/despachador-control.sh encender";
  else if(r.ok){ok=true;msg=d.aviso||"Despertando al despachador…";despertando=true;marca=S?S.despachador.ultima_pasada+"|"+((S.latido||{}).fin||""):null;setTimeout(()=>{despertando=false},60000)}
  else msg="No se pudo despertar al despachador ("+r.status+")"}catch(e){msg="No llego al servidor de la oficina"}
 avisar(msg);if(despertando)$("bubble").textContent="Despertando…";
 huella="";cargar();return ok});
// envía, avisa y repinta; devuelve si salió bien
async function ordenar(ruta,cuerpo,bien,mal,deshacer){
 let r=null;try{r=await enviar(ruta,cuerpo)}catch(e){}
 const ok=!!(r&&r.ok),msg=ok?bien:r?mal+" ("+r.status+")":"No llego al servidor de la oficina";
 avisar(msg,ok?deshacer:null);huella="";await cargar();return ok}
$("pausar").onclick=()=>accion($("pausar"),()=>ordenar("/pausar",{horas:3},"Despachador en pausa 3 h","No se pudo pausar",S&&S.despachador.pausa_hasta?null:()=>$("reanudar").click())); // con una pausa previa no hay deshacer: la quitaría entera
$("reanudar").onclick=()=>accion($("reanudar"),()=>ordenar("/reanudar",undefined,"Pausa quitada","No se pudo reanudar"));
const ponerNitro=activo=>accion($("nitro"),()=>ordenar("/nitro",{activo},activo?"Modo Nitro activado":"Modo Nitro desactivado","No se pudo cambiar el Modo Nitro",activo?()=>ponerNitro(false):null));
// ARQ-372: la confirmación la escribe el servidor desde la configuración, recién leída; sin ella no se activa
let confirmando=false; // un doble clic no abre dos confirmaciones
async function confirmarNitro(){
 if(confirmando||$("nitro").dataset.estado==="pendiente")return;
 confirmando=true;try{await cargar()}finally{confirmando=false}
 const aviso=$("desconexion").hidden&&S&&S.despachador.nitro_aviso;
 if(!aviso)return avisar("No puedo leer la configuración: Nitro no se ha activado");
 if(confirm(aviso))ponerNitro(true)}
$("nitro").onclick=()=>$("nitro").getAttribute("aria-pressed")==="true"?ponerNitro(false):confirmarNitro();
const versionados=p=>p.disponibles.filter(k=>!(p.locales||[]).includes(k)); // los añadidos en este Mac solo se atienden si se marcan (ARQ-352)
function pintarProyectos(p){if(!p)return;
 pintarLocales();
 const c=$("proyectos-casillas");if($("proyectos").dataset.estado==="pendiente")return; // no pisar lo que se está enviando

 poner(c,p.disponibles.map(k=>`<label data-key="${esc(k)}" style="margin-right:12px"><input type="checkbox" class="proy" value="${esc(k)}"${p.activos.includes(k)?" checked":""}> ${esc(k)}</label>`).join(""));
 texto($("proyectos-aviso"),"Activos: "+p.activos.join(", ")+(p.origen==="logs/proyectos"?" (elegidos aquí)":((p.locales||[]).length?" (los de siempre)":" (todos)"))+(p.valido?"":". logs/proyectos no es válido: el despachador atiende "+versionados(p).join(", "))+(p.aviso?". Aviso: "+p.aviso:"")+". El cambio se aplica en el siguiente ciclo.")}
function pintarEnfoque(p){if(!p)return;
 const c=$("enfoque-casillas");if($("enfoque").dataset.estado==="pendiente")return; // no pisar lo que se está enviando

 poner(c,p.disponibles.map(k=>`<label data-key="${esc(k)}" style="margin-right:12px"><input type="checkbox" class="enf" value="${esc(k)}"${p.activos.includes(k)?" checked":""}> ${esc(k)}</label>`).join(""));
 texto($("enfoque-aviso"),(p.activos.length?"Solo Claude con: "+p.activos.join(", "):"Sin enfoque (todos los departamentos)")+(p.origen==="logs/enfoque"?" (elegido aquí)":" (config/despachador.json)")+". Urgentes (Highest) y arregla-main pasan siempre. El cambio se aplica en el siguiente ciclo.")}
function casillas(id,clase,ruta,campo,bien,mal){
 const caja=$(id),marcadas=()=>[...document.querySelectorAll("#"+id+"-casillas ."+clase+":checked")].map(i=>i.value);
 $(id+"-casillas").onchange=async()=>{
  if(caja.dataset.estado==="pendiente")return; // el envío en curso vuelve a mirar las casillas al acabar
  marcar(caja,"pendiente");let ok,valores;
  do{valores=marcadas();let r=null;try{r=await enviar(ruta,{[campo]:valores})}catch(e){}ok=!!(r&&r.ok)}
  while(ok&&String(valores)!==String(marcadas()));
  marcar(caja,ok?"hecho":"error");avisar(ok?bien:mal);huella="";await cargar()}}
casillas("enfoque","enf","/enfoque","enfoque","Enfoque actualizado, desde el siguiente ciclo","No se pudo cambiar el enfoque");
casillas("proyectos","proy","/proyectos","proyectos","Proyectos del despachador actualizados, desde el siguiente ciclo","No se pudieron cambiar los proyectos");
let motorElegido=null; // marcado en el panel y aún sin aplicar
async function ponerMotor(motor,anterior){const b=$("motor");await accion(b,async()=>{
 let r=null;try{r=await enviar("/motor",{motor})}catch(e){}
 if(r&&r.ok){huella="";await cargar();tick();avisar("Motor: "+(NOMBRE_MOTOR[motor]||motor)+", desde la próxima pasada",anterior?()=>ponerMotor(anterior):null);return true}
 let msg="No se pudo cambiar el motor";
 if(r&&r.status===503){let d={};try{d=await r.json()}catch(e){};msg="No se puede activar Codex: "+((d.codex||{}).detalle||"diagnóstico no disponible")}
 avisar(msg);return false});
 if(S)pintarMotor(S.despachador)} // ya sin «pendiente»: los radios vuelven a lo real
// confirma lo que gasta más (dejar el motor local) o no va a funcionar; si no se acepta, repinta lo real
function pedirMotor(motor){const ds=S?S.despachador:{},actual=ds.motor||"claude";
 if((actual==="opencode"&&motor!=="opencode"&&!confirm("Con "+(NOMBRE_MOTOR[motor]||motor)+" el despachador vuelve a gastar cuota de pago desde la próxima pasada. ¿Cambiar de motor?"))
  ||(motor==="opencode"&&!ds.ollama&&!confirm("Ollama no responde en esta máquina: con opencode el despachador no cogerá tickets hasta que arranque. ¿Cambiar a opencode igualmente?")))return pintarMotor(ds);
 ponerMotor(motor,["claude","codex","opencode","auto"].includes(actual)?actual:null)}
$("vetoclaude").onclick=()=>{const b=$("vetoclaude"),activo=!(S&&S.despachador.veto_claude);
 if(!activo&&!confirm("¿Quitar el veto? El despachador volverá a poder usar Claude."))return;
 accion(b,async()=>{let r=null;try{r=await enviar("/veto-claude",{activo})}catch(e){}
  if(r&&r.ok){huella="";await cargar();tick();avisar(activo?"Claude vetado":"Veto a Claude quitado");return true}
  avisar("No se pudo cambiar el veto a Claude");return false})};
// elegir no aplica: con las flechas se pasa por los demás motores sin activarlos
$("motor").onchange=e=>{motorElegido=e.target.value};
$("motor-cambiar").onclick=()=>{const m=motorElegido;motorElegido=null;
 if(!m||(S&&m===(S.despachador.motor||"claude")))return avisar("Ese motor ya está elegido");pedirMotor(m)};
function pintarMotor(ds){const mo=ds.motor||"claude",codex=ds.codex||{},t=ds.motor_trabajando;
 atr($("vetoclaude"),"aria-pressed",ds.veto_claude?"true":"false");
 texto($("auto-nota"),mo==="auto"&&t?"Trabajando ahora con "+(NOMBRE_MOTOR[t]||t)+".":"En cada ticket, el primer motor disponible.");
 if($("motor").dataset.estado==="pendiente")return;
 for(const i of document.querySelectorAll("#motor input")){i.checked=i.value===(motorElegido||mo);if(i.value==="codex")i.disabled=!(ds.codex&&ds.codex.disponible)}
 texto($("codex-nota"),ds.codex&&ds.codex.disponible?"Alternativa en la nube, con su propia cuota.":"No disponible: "+(codex.detalle||"sin dato")+".")}
// Panel lateral: <dialog> modal (atrapa el foco, cierra con Escape y lo devuelve al botón). Los avisos entran en él.
$("abrir-control").onclick=()=>{$("control-estado").textContent="";$("control").append($("aviso"));$("control").showModal()};
$("control").addEventListener("close",()=>{document.body.append($("aviso"));motorElegido=null;if(S)pintarMotor(S.despachador)});
// Chips: lo que se aparta del estado normal, cada uno con su forma de quitarlo.
function chipsDe(ds){const c=[],p=ds.proyectos,en=ds.enfoque,mo=ds.motor||"claude",fr=(ds.franjas&&ds.franjas.permitidas)||[];
 if(ds.pausa_hasta)c.push(["pausa","En pausa hasta "+ds.pausa_hasta,"Reanudar"]);
 if(ds.veto_claude)c.push(["veto","Claude vetado","Quitar veto"]);
 if(ds.nitro){const s=ds.nitro_restante;c.push(["nitro","Nitro, "+(s===null?"sin caducidad":s===undefined?"tiempo restante sin dato":"quedan "+Math.max(1,Math.ceil(s/60))+" min"),"Desactivar"])}
 if(mo!=="claude")c.push(["motor","Motor "+(NOMBRE_MOTOR[mo]||mo)+(mo==="auto"&&ds.motor_trabajando?" ("+(NOMBRE_MOTOR[ds.motor_trabajando]||ds.motor_trabajando)+")":""),"Volver a Claude"]);
 if(p&&versionados(p).some(k=>!p.activos.includes(k)))c.push(["proyectos","Solo "+p.activos.join(", "),"Atender todos"]);
 if(en&&en.activos.length)c.push(["enfoque","Enfoque en "+en.activos.join(", "),"Quitar enfoque"]);
 if(ds.sin_tope_diario)c.push(["tope","Sin tope diario","Reactivar tope"]);
 if(fr.length)c.push(["franjas",fr.length>1?fr.length+" franjas horarias":"Horario limitado","Cambiar"]);
 return c}
function pintarChips(ds){
 const tenia=$("chips").contains(document.activeElement);
 poner($("chips"),chipsDe(ds).map(([id,rotulo,quitar])=>`<li data-key="${id}" class="chip chip-${id}"><span>${esc(rotulo)}</span> <button type="button" data-chip="${id}" aria-label="${esc(quitar+": "+rotulo)}">${esc(quitar)}</button></li>`).join(""));
 // una sola acción principal según el estado
 const pausa=!!ds.pausa_hasta,sale=$(pausa?"pausar":"reanudar"),entra=$(pausa?"reanudar":"pausar"),enfocado=document.activeElement===sale;
 oculto(entra,false);oculto(sale,true);if(enfocado)entra.focus({preventScroll:true});
 // quitado el chip que tenía el foco, pasa al siguiente o a «Control»
 if(tenia&&!$("chips").contains(document.activeElement))($("chips").querySelector("button")||$("abrir-control")).focus({preventScroll:true})}
const QUITAR={pausa:()=>$("reanudar").click(),nitro:()=>ponerNitro(false),veto:()=>$("vetoclaude").click(),motor:()=>pedirMotor("claude"),
 proyectos:b=>accion(b,()=>ordenar("/proyectos",{proyectos:[...new Set([...versionados(S.despachador.proyectos),...S.despachador.proyectos.activos])]},"Se atienden todos los proyectos","No se pudieron cambiar los proyectos")),
 enfoque:b=>accion(b,()=>ordenar("/enfoque",{enfoque:[]},"Enfoque quitado, desde el siguiente ciclo","No se pudo quitar el enfoque")),
 tope:b=>ajustarHoy(b,{ignorar:false}),franjas:()=>$("abrir-control").click()};
$("chips").onclick=e=>{const b=e.target.closest("button[data-chip]");if(b)QUITAR[b.dataset.chip](b)};
const ajustarHoy=(b,cuerpo)=>accion(b,async()=>{const ok=await ordenar("/hoy",cuerpo,"Contador de hoy actualizado","No se pudo cambiar el contador de hoy");tick();return ok});
$("meter").addEventListener("click",e=>{const b=e.target.closest("button");if(!b)return;
 if(b.id==="hoy-reiniciar"){if(confirm("¿Reiniciar el contador de hoy? Cuenta desde ahora; no se borra ningún registro de gasto."))ajustarHoy(b,{accion:"reiniciar"})}
 else if(b.id==="hoy-ignorar"){const ign=b.getAttribute("aria-pressed")!=="true";if(!ign||confirm("¿Ignorar el tope diario? El despachador podrá gastar más de lo previsto hoy; siguen la ventana de 5 h y la semana."))ajustarHoy(b,{ignorar:ign})}});
