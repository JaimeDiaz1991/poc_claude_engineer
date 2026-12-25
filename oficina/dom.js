// ARQ-275: la página se actualiza por clave (id o data-key) y solo toca lo que cambia.
const quieto=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;
let conEntrada=false; // la primera pintura no se anima
const texto=(el,v)=>{if(el.textContent!==v)el.textContent=v};
const atr=(el,k,v)=>{if(el.getAttribute(k)!==v)el.setAttribute(k,v)};
const oculto=(el,v)=>{if(el.hidden!==v)el.hidden=v};
const clave=n=>n.nodeType===1?n.id||n.getAttribute("data-key")||"":"";
const CONSERVAR=["open","data-estado","aria-busy","aria-disabled"]; // estado que pone el usuario, no los datos
function anima(el,fotogramas,ms){if(conEntrada&&el&&el.animate&&!quieto())el.animate(fotogramas,{duration:ms,easing:"ease-out"})}
const entra=n=>anima(n.nodeType===1?n:null,[{opacity:0,transform:"translateY(-6px)"},{opacity:1,transform:"none"}],350);
function igualar(a,b){
 if(a.nodeType!==1){if(a.nodeValue!==b.nodeValue){const numero=/\d/.test(b.nodeValue);a.nodeValue=b.nodeValue;
   if(numero)anima(a.parentElement,[{opacity:.25,transform:"translateY(-3px)"},{opacity:1,transform:"none"}],300)}return}
 if(a.isEqualNode(b)){if(a.type==="checkbox")a.checked=b.defaultChecked;
  if(!a.querySelector("input[type=checkbox]"))return}
 for(const {name} of [...a.attributes])if(!b.hasAttribute(name)&&!CONSERVAR.includes(name))a.removeAttribute(name);
 for(const {name,value} of [...b.attributes])atr(a,name,value);
 if(a.type==="checkbox")a.checked=b.defaultChecked;
 fundir(a,b);
}
function fundir(viejo,nuevo){
 const nuevas=new Set([...nuevo.childNodes].map(clave)),porClave=new Map();
 for(const n of [...viejo.childNodes]){const k=clave(n);if(!k)continue;
  if(!nuevas.has(k)){n.remove();continue} // primero las bajas: así no hay que mover (y desenfocar) lo que sigue
  if(!porClave.has(k))porClave.set(k,[]);porClave.get(k).push(n)}
 let ref=viejo.firstChild;
 for(const n of [...nuevo.childNodes]){
  const k=clave(n),m=k?porClave.get(k)?.shift():ref&&!clave(ref)?ref:null;
  if(m&&m.nodeName===n.nodeName){if(m===ref)ref=ref.nextSibling;else viejo.insertBefore(m,ref);igualar(m,n)}
  else{viejo.insertBefore(n,ref);entra(n)}
 }
 while(ref){const s=ref.nextSibling;ref.remove();ref=s}
}
function poner(el,html){
 const molde=el.cloneNode(false),foco=document.activeElement;molde.innerHTML=html;
 fundir(el,molde);
 if(foco!==document.activeElement&&foco.isConnected)foco.focus({preventScroll:true});
}
// Tickets que cambian de sitio: se anota dónde estaban y, tras pintar, viajan hasta el nuevo.
const tickets=()=>[...document.querySelectorAll("#board .t[data-key]")];
const sitios=()=>new Map(tickets().map(li=>[li.dataset.key,{caja:li.getBoundingClientRect(),col:li.parentElement.id}]));
function moverTickets(antes){
 if(quieto()||!conEntrada)return;
 for(const li of tickets()){const a=antes.get(li.dataset.key);if(!a)continue;
  const caja=li.getBoundingClientRect(),dx=a.caja.left-caja.left,dy=a.caja.top-caja.top,cambia=a.col!==li.parentElement.id;
  if(!cambia){if(dx||dy)anima(li,[{transform:`translate(${dx}px,${dy}px)`},{transform:"none"}],350);continue}
  // entre columnas viaja una copia fija: las listas recortan lo que se sale de ellas
  const copia=li.cloneNode(true);copia.removeAttribute("data-key");copia.setAttribute("aria-hidden","true");copia.classList.add("viajero");
  Object.assign(copia.style,{left:caja.left+"px",top:caja.top+"px",width:caja.width+"px"});document.body.appendChild(copia);
  anima(li,[{opacity:0},{opacity:0,offset:.99},{opacity:1}],600);
  const viaje=copia.animate([{transform:`translate(${dx}px,${dy}px)`},{transform:"none"}],{duration:600,easing:"ease-in-out"});
  viaje.onfinish=viaje.oncancel=()=>copia.remove();
 }
}
// Respuesta inmediata de los botones: pendiente → hecho | error. Sin «disabled», que quitaría el foco.
function marcar(el,estado){
 clearTimeout(el.reloj);el.dataset.estado=estado;atr(el,"aria-busy",String(estado==="pendiente"));
 if(estado!=="pendiente")el.reloj=setTimeout(()=>{delete el.dataset.estado;el.removeAttribute("aria-busy")},3000);
}
async function accion(el,hacer){
 if(el.dataset.estado==="pendiente")return;
 marcar(el,"pendiente");let ok=false;
 try{ok=await hacer()}catch(e){}
 marcar(el,ok?"hecho":"error");
}
let relojAviso=null,vuelta=null;
function ocultarAviso(){
 const aviso=$("aviso");if(aviso.matches(":hover,:focus-within")){relojAviso=setTimeout(ocultarAviso,2000);return} // no se quita mientras se usa
 aviso.hidden=true;vuelta=null;
}
function avisar(mensaje,deshacer){
 clearTimeout(relojAviso);vuelta=deshacer;texto($("estado"),mensaje);texto($("control-estado"),mensaje);
 $("aviso-texto").textContent=mensaje;$("aviso").hidden=false;$("deshacer").hidden=!deshacer;
 relojAviso=setTimeout(ocultarAviso,8000);
}
const enviar=(ruta,cuerpo)=>fetch(ruta,{method:"POST",headers:{"X-Oficina":"1","Content-Type":"application/json"},body:cuerpo===undefined?undefined:JSON.stringify(cuerpo)});
