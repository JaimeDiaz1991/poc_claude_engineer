const AGENTE_FASE={planificacion:"Planificador",desarrollo:"Programador",ci:"Revisor",deploy:"Publicador"};
const COLS=[["por_hacer","Por hacer","var(--suave)",[]],["en_curso","En curso","var(--agente)",[["Planificador","#7c5cff"],["Programador","#0ea5e9"]]],
 ["revision","En revisión","var(--motor)",[["Revisor","#f59e0b"]]],["hecho","Finalizada","var(--bien)",[["Publicador","#10b981"]]]];
const fig=(c,w=44)=>`<svg viewBox="0 0 56 90" aria-hidden="true"><circle cx="28" cy="16" r="12" fill="#f2c9a0" stroke="#333" stroke-width="2"/><circle cx="23" cy="14" r="1.8" fill="#333"/><circle cx="33" cy="14" r="1.8" fill="#333"/><path d="M23 20q5 4 10 0" stroke="#333" fill="none" stroke-width="1.6"/><path d="M16 10q12-14 24 0" fill="${c}" stroke="#333" stroke-width="2"/><rect x="14" y="30" width="28" height="32" rx="8" fill="${c}" stroke="#333" stroke-width="2"/><rect x="8" y="64" width="40" height="8" rx="3" fill="#8b6b4a" stroke="#333" stroke-width="2"/><path d="M22 72v14M34 72v14" stroke="#333" stroke-width="3"/></svg>`;
function boss(modo){ // el despachador: dormido (ojos cerrados, cama) o despierto
 const dorm=modo==="dormido",c="#6b7280";
 const ojos=dorm?`<path d="M63 40q4 4 8 0M79 40q4 4 8 0" stroke="#333" fill="none" stroke-width="2.5"/>`:`<circle cx="67" cy="40" r="3" fill="#333"/><circle cx="83" cy="40" r="3" fill="#333"/>`;
 const boca=dorm?`<ellipse cx="75" cy="54" rx="4" ry="3" fill="#333"/>`:`<path d="M68 52q7 7 14 0" stroke="#333" fill="none" stroke-width="2.5"/>`;
 const gorro=dorm?`<path d="M58 30Q75 -4 98 22l-6 6Q75 10 62 34z" fill="#7c5cff" stroke="#333" stroke-width="2"/><circle cx="98" cy="24" r="5" fill="#fff" stroke="#333" stroke-width="2"/>`:`<path d="M60 30q15-24 30 0" fill="${c}" stroke="#333" stroke-width="2"/>`;
 return `<rect x="4" y="86" width="102" height="20" rx="5" fill="#8b6b4a" stroke="#333" stroke-width="2"/><rect x="4" y="76" width="102" height="14" rx="6" fill="#e8e4ff" stroke="#333" stroke-width="2"/>
 <circle cx="75" cy="42" r="22" fill="#f2c9a0" stroke="#333" stroke-width="2"/>${gorro}${ojos}${boca}
 <rect x="10" y="50" width="42" height="28" rx="10" fill="${c}" stroke="#333" stroke-width="2"/>`+(dorm?"":`<text x="14" y="16" font-size="22">☕</text>`);
}
const $=id=>document.getElementById(id);
const esc=v=>String(v??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
let despertando=false,marca=null,S=null,modoCol="",huella="",modoPrev="",nitroPrev=null,motorPrev=null;
const NOMBRE_MOTOR={claude:"Claude",opencode:"opencode (local)",codex:"Codex",auto:"Auto",invalido:"no válido"};
function liberacion(m){const q=(m||"").match(/se libera ((?:mañana |el \d\d\/\d\d )?a las \d\d:\d\d)/);return q?q[1]:""}
function anunciar(){const ds=S.despachador;
 if(nitroPrev!==null&&ds.nitro!==nitroPrev)$("estado").textContent=ds.nitro?"Modo Nitro activado":"Modo Nitro desactivado";
 nitroPrev=ds.nitro;
 const mo=ds.motor||"claude";if(motorPrev!==null&&mo!==motorPrev)$("estado").textContent="Motor del despachador: "+(NOMBRE_MOTOR[mo]||mo)+", desde la próxima pasada";
 motorPrev=mo;if(ds.modo===modoPrev)return;
 if(modoPrev)$("estado").textContent="Despachador: "+traducir(ds)[0].replace(/^Zzz… /,"");modoPrev=ds.modo}
let ultimoDato=null,enVuelo=null,repetir=false;
function frescura(ok){
 const hora=ultimoDato?ultimoDato.toLocaleTimeString("es-ES"):"sin dato";
 oculto($("desconexion"),ok);
 atr($("frescura"),"class",ok?"al-dia":"caido");
 if(S)pintarSaludo(ok);
 texto($("frescura"),ok?"● Datos al día":"▲ Sin conexión · último dato: "+hora);
}
async function consultar(){
 try{
  // «huella» es el ETag de lo pintado: vacía (tras una acción o una caída) obliga a repintar
  const respuesta=await fetch("/estado.json",{cache:"no-store",headers:huella?{"If-None-Match":huella}:{},signal:AbortSignal.timeout(30000)});
  if(respuesta.status!==304){
   if(!respuesta.ok)throw new Error("Servicio no disponible");
   S=await respuesta.json();huella=respuesta.headers.get("ETag")||"";pintar();anunciar();tick()}
  ultimoDato=new Date();frescura(true)}
 catch(e){huella="";frescura(false);texto($("bubble"),"No llego al servidor de la oficina")}}
function cargar(){if(document.hidden)return Promise.resolve(); // en segundo plano no se consulta
 if(enVuelo){repetir=true;return enVuelo} // una consulta a la vez: una respuesta vieja no pisa a una nueva
 return enVuelo=(async()=>{do{repetir=false;await consultar()}while(repetir);enVuelo=null})()}
