$("reiniciar").onclick=async()=>{if(!confirm("¿Reiniciar el servidor de la oficina?"))return;
 const b=$("reiniciar");b.disabled=true;b.textContent="Reiniciando…";
 try{await fetch("/reiniciar",{method:"POST",headers:{"X-Oficina":"1"}})}catch(e){}
 for(let i=0;i<40;i++){await new Promise(r=>setTimeout(r,500)); // espera a que el servidor nuevo responda y recarga
  try{if((await fetch("/estado.json",{cache:"no-store"})).ok){location.reload();return}}catch(e){}}
 b.disabled=false;b.textContent="↻ Reiniciar";$("bubble").textContent="El servidor no volvió: relánzalo a mano"};
$("despertar").onclick=async()=>{const b=$("despertar"),st=$("estado");b.disabled=true;
 let msg;try{const r=await fetch("/despertar",{method:"POST",headers:{"X-Oficina":"1"}});let d={};try{d=await r.json()}catch(e){}
  if(r.status===409)msg="Ya hay una pasada en curso";
  else if(r.status===503)msg="El despachador está apagado: ./scripts/despachador-control.sh encender";
  else if(r.ok){msg=d.aviso||"Despertando al despachador…";despertando=true;marca=S?S.despachador.ultima_pasada+"|"+((S.latido||{}).fin||""):null;setTimeout(()=>{despertando=false},60000)}
  else msg="No se pudo despertar al despachador ("+r.status+")"}catch(e){msg="No llego al servidor de la oficina"}
 st.textContent=msg;if(despertando)$("bubble").textContent="Despertando…";
 huella="";cargar();setTimeout(()=>{b.disabled=false},10000)};
for(const [id,ruta,cuerpo,ok] of [["pausar","/pausar",'{"horas":3}',"Despachador en pausa 3 h"],["reanudar","/reanudar",null,"Pausa quitada"]])
 $(id).onclick=async()=>{const b=$(id),st=$("estado");b.disabled=true;let msg;
  try{const r=await fetch(ruta,{method:"POST",headers:{"X-Oficina":"1"},body:cuerpo});msg=r.ok?ok:"No se pudo ("+r.status+")"}catch(e){msg="No llego al servidor de la oficina"}
  st.textContent=msg;huella="";cargar();setTimeout(()=>{b.disabled=false},3000)};
$("nitro").onclick=async()=>{const activo=$("nitro").getAttribute("aria-pressed")!=="true";
 if(activo&&!confirm("Modo Nitro: el despachador ignora el presupuesto de ritmo y puede gastar sin límite diario, semanal ni de ventana. Se apaga solo a las 2 h. ¿Activarlo?"))return;
 const b=$("nitro");b.disabled=true;
 try{const r=await fetch("/nitro",{method:"POST",headers:{"X-Oficina":"1","Content-Type":"application/json"},body:JSON.stringify({activo})});
  if(r.ok){huella="";await cargar();tick()}else $("estado").textContent="No se pudo cambiar el Modo Nitro"}
 catch(e){$("estado").textContent="No se pudo cambiar el Modo Nitro"}
 b.disabled=false};
function pintarProyectos(p){if(!p)return;
 const c=$("proyectos-casillas");if(c.contains(document.activeElement))return; // no robar el foco al refrescar
 c.innerHTML=p.disponibles.map(k=>`<label style="margin-right:12px"><input type="checkbox" class="proy" value="${esc(k)}"${p.activos.includes(k)?" checked":""}> ${esc(k)}</label>`).join("");
 $("proyectos-aviso").textContent="Activos: "+p.activos.join(", ")+(p.origen==="logs/proyectos"?" (elegidos aquí)":" (todos)")+(p.valido?"":". logs/proyectos no es válido: el despachador atiende todos")+". El cambio se aplica en el siguiente ciclo."}
function pintarEnfoque(p){if(!p)return;
 const c=$("enfoque-casillas");if(c.contains(document.activeElement))return;
 c.innerHTML=p.disponibles.map(k=>`<label style="margin-right:12px"><input type="checkbox" class="enf" value="${esc(k)}"${p.activos.includes(k)?" checked":""}> ${esc(k)}</label>`).join("");
 $("enfoque-aviso").textContent=(p.activos.length?"Solo Claude con: "+p.activos.join(", "):"Sin enfoque (todos los departamentos)")+(p.origen==="logs/enfoque"?" (elegido aquí)":" (config/despachador.json)")+". Urgentes (Highest) y arregla-main pasan siempre. El cambio se aplica en el siguiente ciclo."}
$("enfoque-casillas").onchange=async()=>{
 const enfoque=[...document.querySelectorAll("#enfoque-casillas .enf:checked")].map(i=>i.value);
 try{const r=await fetch("/enfoque",{method:"POST",headers:{"X-Oficina":"1","Content-Type":"application/json"},body:JSON.stringify({enfoque})});
  if(r.ok){huella="";document.activeElement.blur();await cargar();$("estado").textContent="Enfoque actualizado, desde el siguiente ciclo"}else $("estado").textContent="No se pudo cambiar el enfoque"}
 catch(e){$("estado").textContent="No se pudo cambiar el enfoque"}};
$("proyectos-casillas").onchange=async()=>{
 const proyectos=[...document.querySelectorAll("#proyectos-casillas .proy:checked")].map(i=>i.value);
 try{const r=await fetch("/proyectos",{method:"POST",headers:{"X-Oficina":"1","Content-Type":"application/json"},body:JSON.stringify({proyectos})});
  if(r.ok){huella="";document.activeElement.blur();await cargar();$("estado").textContent="Proyectos del despachador actualizados, desde el siguiente ciclo"}else $("estado").textContent="No se pudieron cambiar los proyectos"}
 catch(e){$("estado").textContent="No se pudieron cambiar los proyectos"}};
$("motor").onclick=async()=>{const ds=S?S.despachador:{},actual=ds.motor||"claude";
 const motores=["claude",...(ds.codex&&ds.codex.disponible?["codex"]:[]),"opencode"];
 const motor=motores[(motores.indexOf(actual)+1+motores.length)%motores.length]; // desde «invalido» vuelve a Claude
 if(motor==="opencode"&&!ds.ollama&&!confirm("Ollama no responde en esta máquina: con opencode el despachador no cogerá tickets hasta que arranque. ¿Cambiar a opencode igualmente?"))return;
 const b=$("motor");b.disabled=true;
 try{const r=await fetch("/motor",{method:"POST",headers:{"X-Oficina":"1","Content-Type":"application/json"},body:JSON.stringify({motor})});
  if(r.ok){huella="";await cargar();tick()}else if(r.status===503){let d={};try{d=await r.json()}catch(e){};$("estado").textContent="No se puede activar Codex: "+((d.codex||{}).detalle||"diagnóstico no disponible")}
  else $("estado").textContent="No se pudo cambiar el motor"}
 catch(e){$("estado").textContent="No se pudo cambiar el motor"}
 b.disabled=false;b.focus()};
async function ajustarHoy(cuerpo){try{const r=await fetch("/hoy",{method:"POST",headers:{"X-Oficina":"1","Content-Type":"application/json"},body:JSON.stringify(cuerpo)});
 if(r.ok){huella="";await cargar();tick()}else $("estado").textContent="No se pudo cambiar el contador de hoy"}
 catch(e){$("estado").textContent="No se pudo cambiar el contador de hoy"}}
$("meter").addEventListener("click",e=>{const b=e.target.closest("button");if(!b)return;
 if(b.id==="hoy-reiniciar"){if(confirm("¿Reiniciar el contador de hoy? Cuenta desde ahora; no se borra ningún registro de gasto."))ajustarHoy({accion:"reiniciar"})}
 else if(b.id==="hoy-ignorar"){const ign=b.getAttribute("aria-pressed")!=="true";if(!ign||confirm("¿Ignorar el tope diario? El despachador podrá gastar más de lo previsto hoy; siguen la ventana de 5 h y la semana."))ajustarHoy({ignorar:ign})}});
