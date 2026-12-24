$("deshacer").onclick=()=>{$("aviso").hidden=true;const v=vuelta;vuelta=null;$("frescura").focus({preventScroll:true});if(v)v()};
$("reiniciar").onclick=()=>{if(!confirm("¿Reiniciar el servidor de la oficina?"))return;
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
$("nitro").onclick=()=>{const activo=$("nitro").getAttribute("aria-pressed")!=="true";
 if(activo&&!confirm("Modo Nitro: el despachador ignora el presupuesto de ritmo y puede gastar sin límite diario, semanal ni de ventana. También ignora el tope de tickets. Puede quedar activo sin caducidad. ¿Activarlo?"))return;
 ponerNitro(activo)};
function pintarProyectos(p){if(!p)return;
 const c=$("proyectos-casillas");if($("proyectos").dataset.estado==="pendiente")return; // no pisar lo que se está enviando

 poner(c,p.disponibles.map(k=>`<label data-key="${esc(k)}" style="margin-right:12px"><input type="checkbox" class="proy" value="${esc(k)}"${p.activos.includes(k)?" checked":""}> ${esc(k)}</label>`).join(""));
 texto($("proyectos-aviso"),"Activos: "+p.activos.join(", ")+(p.origen==="logs/proyectos"?" (elegidos aquí)":" (todos)")+(p.valido?"":". logs/proyectos no es válido: el despachador atiende todos")+". El cambio se aplica en el siguiente ciclo.")}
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
function ponerMotor(motor,anterior){const b=$("motor");accion(b,async()=>{
 let r=null;try{r=await enviar("/motor",{motor})}catch(e){}
 if(r&&r.ok){huella="";await cargar();tick();avisar("Motor: "+(NOMBRE_MOTOR[motor]||motor),anterior?()=>ponerMotor(anterior):null);return true}
 let msg="No se pudo cambiar el motor";
 if(r&&r.status===503){let d={};try{d=await r.json()}catch(e){};msg="No se puede activar Codex: "+((d.codex||{}).detalle||"diagnóstico no disponible")}
 avisar(msg);return false})}
$("vetoclaude").onclick=()=>{const b=$("vetoclaude"),activo=!(S&&S.despachador.veto_claude);
 if(!activo&&!confirm("¿Quitar el veto? El despachador volverá a poder usar Claude."))return;
 accion(b,async()=>{let r=null;try{r=await enviar("/veto-claude",{activo})}catch(e){}
  if(r&&r.ok){huella="";await cargar();tick();avisar(activo?"Claude vetado":"Veto a Claude quitado");return true}
  avisar("No se pudo cambiar el veto a Claude");return false})};
$("motor").onclick=()=>{const ds=S?S.despachador:{},actual=ds.motor||"claude";
 const motores=["claude",...(ds.codex&&ds.codex.disponible?["codex"]:[]),"opencode","auto"];
 const motor=motores[(motores.indexOf(actual)+1+motores.length)%motores.length]; // desde «invalido» vuelve a Claude
 if(motor==="opencode"&&!ds.ollama&&!confirm("Ollama no responde en esta máquina: con opencode el despachador no cogerá tickets hasta que arranque. ¿Cambiar a opencode igualmente?"))return;
 ponerMotor(motor,motores.includes(actual)?actual:null)};
const ajustarHoy=(b,cuerpo)=>accion(b,async()=>{const ok=await ordenar("/hoy",cuerpo,"Contador de hoy actualizado","No se pudo cambiar el contador de hoy");tick();return ok});
$("meter").addEventListener("click",e=>{const b=e.target.closest("button");if(!b)return;
 if(b.id==="hoy-reiniciar"){if(confirm("¿Reiniciar el contador de hoy? Cuenta desde ahora; no se borra ningún registro de gasto."))ajustarHoy(b,{accion:"reiniciar"})}
 else if(b.id==="hoy-ignorar"){const ign=b.getAttribute("aria-pressed")!=="true";if(!ign||confirm("¿Ignorar el tope diario? El despachador podrá gastar más de lo previsto hoy; siguen la ventana de 5 h y la semana."))ajustarHoy(b,{ignorar:ign})}});
