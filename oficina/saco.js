const ETAPAS_SACO=[["refinado","Refinado"],["planificado","Plan"],["construyendo","Código"],["validando","Validación"],["en_pr","PR"],["desplegado","Publicado"]];
const CATS_SACO=[["util","Ticket útil","var(--bien)"],["soporte","Refinado, validación y retro","var(--agente)"],["descarte","Descarte (fallos sin PR)","var(--persona)"],["bucles","Bucles de corrección","var(--motor)"]];
const NO_FACTURA="$eq no es una factura: es lo que costaría pagado por uso.";
// Componente único de gráfico: barras SVG con su cifra a la vista y la misma información en tabla.
// op (ARQ-325): decimales, nota al pie y `elegida` (id marcado: los rótulos pasan a ser botones).
// Cada fila puede traer su `cifra` escrita y `partes` ({valor,color}) para una barra apilada.
function grafico(titulo,unidad,filas,pie="",extra=[],op={}){
 if(!filas.length)return'<p class="mut">Sin dato.</p>';
 const{decimales=2,nota=NO_FACTURA,elegida}=op,num=f=>f.valor==null?"sin dato":f.valor.toFixed(decimales);
 const max=Math.max(...filas.map(f=>f.valor||0),.01),cifra=f=>f.cifra??(f.valor==null?"sin dato":num(f)+" "+unidad);
 const ancho=v=>(100*(v||0)/max).toFixed(1);
 const barras=f=>{let x=0;return(f.partes||[f]).map(p=>{const r=`<rect x="${ancho(x)}" width="${ancho(p.valor)}" height="8" style="fill:${p.color||"var(--control)"}"/>`;x+=p.valor||0;return r}).join("")};
 const rotulo=f=>elegida===undefined?esc(f.nombre):`<button type="button" data-elige="${esc(f.id)}" aria-pressed="${f.id===elegida}">${esc(f.nombre)}</button>`;
 return`<ul class="graf" aria-label="${esc(titulo)}, en ${esc(unidad)}">${filas.map(f=>`<li data-key="${esc(f.nombre)}"><span>${rotulo(f)}${f.nota?` <small class="mut">${esc(f.nota)}</small>`:""}</span><b>${cifra(f)}</b><svg viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true"><rect class="pista" width="100" height="8"/>${barras(f)}</svg></li>`).join("")}</ul><p class="mut graf-pie">${pie?esc(pie)+" ":""}${nota}</p>`
  +tabla(`${titulo} (${unidad})`,["Concepto",unidad,...extra],filas.map(f=>[f.nombre,num(f),...(f.mas||[])]))}
let etapaSacoPrev=null;
function fraseSaco(S){
 const ds=S.despachador,c=S.cuota||{},nom=(ETAPAS_SACO.find(([k])=>k===S.etapa)||[])[1];
 if(ds.nitro)return"🚀 Nitro: el saco se vacía sin pedir permiso.";
 if(ds.modo==="trabajando")return"🪙 Monedas en vuelo"+(ds.ticket?": "+ds.ticket:"")+(nom?", ahora en "+nom.toLowerCase():"")+".";
 if(c.semana!==undefined&&c.semana>=90)return"Queda poco saco esta semana. El despachador camina de puntillas. 🤏";
 if(c.sesion!==undefined&&c.sesion>=90)return"Ventana de 5 h casi agotada: nos vemos tras el reinicio ☕";
 if(ds.modo==="durmiendo")return"Saco en reposo: el despachador espera a que el presupuesto respire.";
 return"Saco tranquilo. Nadie tira tickets, ni siquiera los lunes.";}
function nivelSaco(pct,titulo,reinicio,color){
 const quedan=pct===undefined?null:Math.max(0,Math.min(100,100-pct));
 const cuando=reinicio?(/^\d/.test(reinicio)&&reinicio.length<=5?"a las ":"")+reinicio:"";
 return `<figure class="saco-mini" data-key="${esc(titulo)}"><div class="saco-bolsa" aria-hidden="true"><div class="saco-nivel" style="height:${quedan??0}%;background:${color}"></div></div><figcaption><b>${esc(titulo)}</b><strong>${quedan===null?"sin dato":"queda "+ +quedan.toFixed(1)+" %"}</strong><span class="mut">${cuando?"se reinicia "+esc(cuando):"reinicio: sin dato"}</span></figcaption></figure>`;}
function volarMonedas(desde,hasta){
 if(matchMedia("(prefers-reduced-motion: reduce)").matches||!desde||!hasta)return;
 const s=desde.getBoundingClientRect(),d=hasta.getBoundingClientRect();
 const x0=s.left+s.width/2,y0=s.top+s.height*.7,x1=d.left+d.width/2,y1=d.top+Math.min(40,d.height/2);
 for(let i=0;i<6;i++){const c=document.createElement("span");c.className="moneda-saco";c.textContent="🪙";c.setAttribute("aria-hidden","true");document.body.appendChild(c);
  const dx=x1-x0+(Math.random()-.5)*30,dy=y1-y0;
  const a=c.animate([{transform:`translate(${x0-8}px,${y0-8}px) scale(1)`,opacity:1},{transform:`translate(${x0-8+dx*.4}px,${y0-8+dy*.4-70}px) scale(1.2)`,opacity:1,offset:.4},{transform:`translate(${x0-8+dx}px,${y0-8+dy}px) scale(.5)`,opacity:0}],{duration:900+i*90,easing:"ease-in-out",delay:i*120});
  a.onfinish=()=>c.remove();}}
function pintarSaco(S){
 const{d:c,aviso,nota,hay}=cuotaEfectiva(S.cuota,S.limite),ds=S.despachador,cuerpo=$("saco-cuerpo");
 texto($("saco-frase"),fraseSaco({...S,cuota:c}));
 poner(cuerpo,aviso+`<div class="sacos-cuota">${nivelSaco(c.sesion,"Sesión (5 h)",c.reinicio_sesion,"var(--motor)")}${nivelSaco(c.semana,"Semana",c.reinicio_semana,"var(--control)")}</div><p class="mut graf-pie">${hay?esc(nota):"Sin dato de /usage todavía: se rellena solo cuando hay una sesión de Claude Code abierta."}</p>`+tabla("Cuota de Claude (% de la ventana)",["Ventana","Usado","Queda","Se reinicia"],filasCuota(c)));
 const actual=ds.modo==="trabajando"?S.etapa:null,iAct=ETAPAS_SACO.findIndex(([k])=>k===actual);
 poner($("saco-pipe"),`<ol class="saco-pipe" aria-label="Etapa del ticket en curso">${ETAPAS_SACO.map(([k,n],i)=>`<li class="${i===iAct?"activa":iAct>i?"hecha":""}"${i===iAct?' aria-current="step"':""}>${n}</li>`).join("")}</ol>`);
 const d=S.saco||{total:0,categorias:{}},tot=d.total||0;
 poner($("g-categorias"),grafico("Gasto por categoría","$eq",tot?CATS_SACO.map(([k,n,color])=>{const v=(d.categorias||{})[k]||0;return{nombre:n,valor:v,color,nota:Math.round(v/tot*100)+" %",mas:[Math.round(v/tot*100)+" %"]}}):[],
  `Gasto medido por ejecución (logs/consumo.jsonl), no es tu cuota de /usage. Total: ${tot.toFixed(2)} $eq.`,["Parte del total"]));
 if(actual&&etapaSacoPrev!==null&&etapaSacoPrev!==actual){
  const bolsa=cuerpo.querySelector(".saco-bolsa"),col=document.getElementById(iAct>=2?"col-revision":"col-en_curso")||document.getElementById("col-en_curso");
  if(bolsa&&bolsa.offsetParent&&col&&col.offsetParent)volarMonedas(bolsa,col);}
 etapaSacoPrev=actual;}
function pintarMetricas(S){
 const m=S.metricas_factoria||{},r=S.racha||{},v=(x,f)=>x==null?"sin dato":f(x),pct=x=>x+" %";
 const filas=[["Acierto a la primera",v(m.exito_primera,pct)],["Vueltas de revisión por ticket",v(m.vueltas_revision,x=>x.toFixed(1))],["Coste por PR fusionado",v(m.coste_por_pr,x=>x.toFixed(2)+" $eq")],["Del ticket a producción",v(m.tiempo_ciclo_min,x=>Math.round(x)+" min")],["Sin intervención",v(m.pct_sin_humano,pct)],["Tasa de rollback",v(m.tasa_rollback,pct)],["Tickets medidos",v(m.n,String)],["Racha sin incidencias",v(r.dias,x=>x+" días")],["Récord de racha",v(r.record,x=>x+" días")]];
 poner($("metricas"),filas.map(([n,x])=>`<div data-key="${esc(n)}"><dt>${esc(n)}</dt><dd>${esc(x)}</dd></div>`).join(""));}
