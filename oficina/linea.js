// ARQ-276: la línea del ticket, con las nueve estaciones y formas de docs/diseno/oficina-maqueta.html
const ESTACIONES=[
 ["Ticket","externo","M5 3h10v14H5zM8 7.500h4M8 11h4","Alguien describe en Jira qué hace falta y cómo se sabrá que está bien."],
 ["Despachador","control","M2 10h6l5-5.500h5M8 10l5 5.500h5","Elige el siguiente ticket por prioridad, comprueba que cabe en el presupuesto y le prepara una copia aparte del código."],
 ["Planifica","agente","M3 5h1M8 5h9M3 10h1M8 10h9M3 15h1M8 15h5","Un agente lee el ticket y el código, y decide cómo hacerlo. Todavía no toca nada."],
 ["Implementa","agente","M7 5l-5 5 5 5M13 5l5 5-5 5","Se escriben los tests y el código que los cumple."],
 ["Revisa","agente","M8.500 2.500a6 6 0 1 0 0 12 6 6 0 0 0 0-12zM13 13l5 5","Se buscan fallos en el cambio antes de darlo por bueno."],
 ["Validación","puerta","M3 10.500l4.500 4.500L17 5","Se ejecutan los tests y se comprueban los criterios del ticket. Si algo falla, vuelve a Implementa."],
 ["PR + CI","puerta","M5 7v6M5 3a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM5 13a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM15 13a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM15 13V8a3 3 0 0 0-3-3H9","Se abre el PR y GitHub repite los tests por su cuenta. Mientras no estén en verde, nadie lo fusiona."],
 ["Fusión","puerta","M4 3c0 7 6 5 6 10v5M16 3c0 7-6 5-6 10","El cambio entra en la rama principal. Si el riesgo es alto, antes lo aprueba una persona."],
 ["Publicación","externo","M10 17V4M4.500 9.500L10 4l5.500 5.500","Sale a producción con su número de versión y el ticket se cierra solo."],
].map(([nombre,tipo,dibujo,que],i)=>({nombre,tipo,dibujo,que,alta:i>1&&i<5}));
const AGENTES=[2,3,4],enAgentes=i=>i>1&&i<5;
const CUERPOS={
 externo:`<rect class="aro discontinuo" x="2" y="2" width="68" height="48" rx="3"/><rect class="cuerpo" x="8" y="8" width="56" height="36" rx="2"/>`,
 control:`<rect class="aro" x="2" y="2" width="68" height="48" rx="12"/><rect class="cuerpo" x="7" y="7" width="58" height="38" rx="8"/>`,
 agente:`<rect class="cuerpo" x="2" y="4" width="68" height="44" rx="22"/>`,
 puerta:`<path class="cuerpo" d="M16 3H56L69 16V36L56 49H16L3 36V16z"/>`};
const forma=e=>`<span class="forma"><span class="halo"></span><svg viewBox="0 0 72 52" aria-hidden="true">${CUERPOS[e.tipo]}<path class="dibujo" transform="translate(26 16)" d="${e.dibujo}"/></svg></span>`;
/* Dónde está el ticket: {a: estación actual (9 = publicado, -1 = no hay viaje), grupo: hay agentes pero no se sabe en qué fase}.
   viaje.fase es la última fase confirmada, así que lo que ocurre ahora es la siguiente. Codex confirma todas al
   acabar: mientras trabaja, «iniciada» no dice nada. */
function posicion(v){
 if(!v)return{a:-1,grupo:false};
 if(!v.en_curso)return{a:9,grupo:false};
 const fijo={refinado:2,correccion:3,validacion:5,pr:6,publicacion:8}[v.paso];
 if(fijo)return{a:fijo,grupo:false};
 const a=v.fase==="iniciada"&&v.motor==="codex"?null:{iniciada:2,planificada:3,implementada:4,revisada:5,completada:5}[v.fase];
 return a?{a,grupo:false}:{a:2,grupo:true};
}
const estadoDe=(p,i)=>p.grupo&&enAgentes(i)?"actual":i<p.a?"hecha":i===p.a?"actual":"pendiente";
const dura=seg=>{if(seg<59.5)return Math.round(seg)+" s";const m=Math.round(seg/60);return m<60?m+" min":Math.floor(m/60)+" h"+(m%60?" "+m%60+" min":"")};
const reloj=seg=>{seg=Math.max(0,Math.floor(seg));const h=Math.floor(seg/3600);return(h?h+":":"")+dos(Math.floor(seg/60)%60)+":"+dos(seg%60)};
const pasados=iso=>(Date.now()-Date.parse(iso))/1000;
// La hora de un paso solo vale para la estación que abre: dentro de un mismo agente no se sabe cuándo cambió de fase
const desdeCuando=(v,p)=>v.paso==="agente"&&(p.grupo||p.a!==2)?null:v.paso_desde;
// Duración entre dos etapas de la traza; tras una corrección la traza no vuelve atrás y ya no sirve
function tiempoHecha(v,i){
 const tramo={5:["validando","en_pr"],6:["en_pr","desplegado"]}[i],hora=e=>Date.parse((v.etapas||[]).find(x=>x.etapa===e)?.ts);
 if(i<2)return"";
 if(i>6)return v.en_curso?"":"hecha";
 if(!tramo||v.correcciones!==0)return"sin dato";
 const s=(hora(tramo[1])-hora(tramo[0]))/1000;return s>=0?dura(s):"sin dato";
}
function tiempoEstacion(v,p,i){
 const e=estadoDe(p,i);
 if(e==="hecha")return tiempoHecha(v,i);
 if(e==="pendiente")return"";
 const d=desdeCuando(v,p);return d?`<span data-desde="${esc(d)}">${reloj(pasados(d))}</span>`:"sin dato";
}
function estacionesHtml(v,p,elegida){
 return ESTACIONES.map((e,i)=>{
  if(p.grupo&&enAgentes(i)&&i>2)return"";
  const grupo=p.grupo&&i===2,est=estadoDe(p,i),t=tiempoEstacion(v,p,i);
  return`<li data-key="${grupo?"grupo":"e"+i}" class="est ${e.tipo}${e.alta?" alta":""}${grupo?" grupo":""}" data-paso="${est}"><button type="button" data-estacion="${i}" aria-pressed="${elegida===i}"${est==="actual"?' aria-current="step"':""}>
   <span class="formas">${grupo?AGENTES.map(k=>forma(ESTACIONES[k])).join(""):forma(e)}</span><span class="nombre">${grupo?"Agentes trabajando":e.nombre}</span>
   <span class="ocultar">${{hecha:"hecha",actual:"en curso",pendiente:"pendiente"}[est]}</span><span class="tiempo${t==="sin dato"?" sin":""}">${grupo?"fase: sin dato":t}</span></button></li>`}).join("");
}
function trazoHtml(v,p,ancho){
 const X=i=>ancho*(i+.5)/9,Y=i=>84+(ESTACIONES[i].alta?0:72);
 const camino=i=>{const m=(X(i)+X(i+1))/2;return Y(i)===Y(i+1)?`M${X(i)} ${Y(i)}H${X(i+1)}`:`M${X(i)} ${Y(i)}C${m} ${Y(i)} ${m} ${Y(i+1)} ${X(i+1)} ${Y(i+1)}`};
 const tramos=ESTACIONES.slice(0,8).map((e,i)=>`<path data-key="t${i}" class="${i<p.a?"hecho "+e.tipo:"falta"}" d="${camino(i)}"/>`).join("");
 let vuelta="";
 if(v&&v.correcciones>0){
  const de=(v.etapas||[]).some(x=>x.etapa==="en_pr")?6:5,x1=X(de),x2=X(3),y=14,r=18,fin=Y(3)-32;
  vuelta=`<g data-key="vuelta" class="vuelta"><path d="M${x1} ${Y(de)-(p.a===de?42:32)}V${y+r}Q${x1} ${y} ${x1-r} ${y}H${x2+r}Q${x2} ${y} ${x2} ${y+r}V${fin-6}"/><path class="punta" d="M${x2-6} ${fin-9}h12l-6 9z"/><text x="${(x1+x2)/2}" y="${y}">vuelta ${v.correcciones}</text></g>`;
 }
 const vivo=v&&v.en_curso&&!p.grupo&&p.a<8&&!quieto();
 return tramos+vuelta+(vivo?`<circle data-key="testigo${p.a}" class="testigo ${ESTACIONES[p.a].tipo}" r="8"><animateMotion dur="2.4s" repeatCount="indefinite" path="${camino(p.a)}"/></circle>`:"");
}
