function traducir(d){
 const m=d.motivo||"";
 if(d.franjas&&d.franjas.fuera&&d.modo!=="trabajando")return["Zzz… en pijama, fuera de horario",d.franjas.vuelve?"Vuelvo "+d.franjas.vuelve:"Fuera de las franjas permitidas"];
 if(d.modo==="bloqueado")return["Ticket "+d.ticket+" bloqueado, lo devuelvo a la cola",m.replace(/^BLOQUEADO [A-Z0-9-]+:\s*/,"")];
 if(d.modo==="nitro")return["Nitro: sin esperar presupuesto","Cojo el siguiente ticket en cuanto toca"];
 if(d.modo==="durmiendo"&&d.nitro&&/presupuesto|ventana|descanso|reserva/.test(m))return["Nitro activo: este aviso es de antes de activarlo","Se aplica en la próxima pasada"];
 if(d.modo==="durmiendo"){
  const q=m.match(/presupuesto de (día|ventana de 5 h|semana) \(([\d.]+) \+ ([\d.]+) > ([\d.]+)/);
  if(q){const g=+q[2],med=+q[3],tope=+q[4],c=q[1]==="día"?"hoy":q[1]==="semana"?"esta semana":"la ventana de 5 h";
   if(g>tope)return["Zzz… me he pasado del presupuesto de "+c,"Gastado "+g.toFixed(2)+" de "+tope.toFixed(2)+" $eq."+(liberacion(m)?" Se libera "+liberacion(m)+".":" Reviso Jira en cada pasada")];
   return["Zzz… el siguiente ticket (~"+med.toFixed(2)+" $eq) no cabe en lo que queda de "+c,"Llevo "+g.toFixed(2)+" de "+tope.toFixed(2)+" $eq."+(liberacion(m)?" Se libera "+liberacion(m)+".":" Reviso Jira en cada pasada")];}
  if(/descanso/.test(m))return["Zzz… descanso entre tickets","Me lo he ganado"];
  return["Zzz… espero: "+m,""];}
 if(d.modo==="ocioso")return["En reposo","Última pasada sin asignación"];
 if(d.modo==="trabajando")return[d.ticket?"Vigilando al agente en "+d.ticket:"Trabajando sin clave conocida","Un ticket a la vez"];
 if(d.modo==="celebrando")return["¡Ticket publicado! 🎉",m];
 if(d.modo==="ocupado")return["Otra instancia está en ello","Salgo sin molestar"];
 return["Sin datos del despachador aún",""];}
const dos=n=>String(n).padStart(2,"0");
function tick(){
 if(!S)return;const ds=S.despachador,now=Date.now(),sig=new Date(ds.siguiente).getTime();
 let r=Math.max(0,Math.round((sig-now)/1000));
 tickPortada();
 texto($("cd"),dos(Math.floor(r/60))+":"+dos(r%60));
 const an=$("avisonitro");oculto(an,!(ds.nitro&&ds.modo!=="nitro"&&ds.modo!=="trabajando"));if(!an.hidden)texto(an,"🚀 Nitro activado: se aplicará en la próxima pasada ("+dos(Math.floor(r/60))+":"+dos(r%60)+")");
 const ar=$("avisoruntime"),rd=S.runtime;oculto(ar,!rd);if(rd)texto(ar,"⚠️ Versión "+rd.descartada+" del motor descartada (en uso: "+rd.en_uso+"). Salida de los tests: "+rd.salida);
 const cp=S.copia||{},rv=cp.revisado||{},ref=c=>(c.version?"v"+c.version:"versión sin dato")+" · "+(c.commit?c.commit.slice(0,7):"commit sin dato");
 texto($("copia"),"Copia servida: "+ref(cp)+" · instalada: "+(cp.instalada?new Date(cp.instalada).toLocaleString("es-ES",{dateStyle:"medium",timeStyle:"short"}):"sin dato")+(cp.fijada?" · fijada a mano":""));
 const av=$("avisocopia");oculto(av,!cp.desfasada);if(cp.desfasada)texto(av,"⚠️ La copia instalada ("+ref(cp)+") no coincide con el último checkout revisado ("+ref(rv)+"). Cómo actualizarla: docs/oficina-mac.md.");
 const al=$("avisolatido"),lt=S.latido,hh=x=>{const q=new Date(x);return dos(q.getHours())+":"+dos(q.getMinutes())};
 oculto(al,!(lt&&(lt.error||lt.viejo)));if(!al.hidden){const e=lt.error;const aviso=e?"⛔ Despachador con error desde "+hh(lt.fin)+": "+lt.motivo:"⚠️ Sin pasadas desde "+hh(lt.fin)+" (¿Mac dormido o apagado?)";if(al.textContent!==aviso){al.textContent=aviso;al.style.border="2px solid "+(e?"var(--mal)":"var(--motor)")}}
 const frac=Math.min(1,r/ds.intervalo);const trazo=String(326.7*(1-frac));if($("ring").dataset.trazo!==trazo){$("ring").dataset.trazo=trazo;$("ring").style.strokeDashoffset=trazo}
 const despierto=ds.modo==="trabajando"||ds.modo==="celebrando"||r<=15;
 texto($("bell"),r<=15?"🔔":"⏰");
 texto($("ringtxt"),r<=15?"¡despierta!":"próxima pasada");
 const b=$("boss");atr(b,"class","panel "+(despierto?"despierto":"dormido")+(ds.modo==="trabajando"?" trabajando":""));
 const k=despierto?"d":"z";if(k!==modoCol){modoCol=k;$("bossfig").innerHTML=boss(despierto?"despierto":"dormido");}
 if(r<=15&&ds.modo!=="trabajando"){poner($("bubble"),"¡Ring! Voy a mirar Jira…<small>Pasada en curso</small>");}
}
function anillo(pct,centro,nombre,sub,color){const C=138.2,p=Math.max(0,Math.min(100,pct));
 return`<div style="text-align:center;width:72px"><svg width="64" height="64" viewBox="0 0 56 56" role="img" aria-label="${esc(nombre)}: ${esc(centro)}, ${esc(sub)}"><circle cx="28" cy="28" r="22" fill="none" stroke="var(--linea)" stroke-width="6"/><circle cx="28" cy="28" r="22" fill="none" stroke="${color}" stroke-width="6" stroke-linecap="round" stroke-dasharray="${(p*C/100).toFixed(1)} ${C}" transform="rotate(-90 28 28)"/><text x="28" y="32" text-anchor="middle" font-size="11" font-weight="600" fill="currentColor">${esc(centro)}</text></svg><div style="font-size:11px;font-weight:600">${esc(nombre)}</div><div class="mut" style="font-size:10px">${esc(sub)}</div></div>`}
function hora(iso){const t=new Date(iso),ahora=new Date(),h=t.toLocaleTimeString("es-ES",{hour:"2-digit",minute:"2-digit"});
 return t.toDateString()===ahora.toDateString()?"a las "+h:"el "+t.toLocaleDateString("es-ES",{day:"numeric",month:"short"})+" a las "+h}
// tabla alternativa de cualquier gráfico: la primera columna es el rótulo de la fila
function tabla(titulo,cabeceras,filas){
 return`<details class="alt"><summary>Tabla: ${esc(titulo)}</summary><div class="alt-caja" tabindex="0" role="region" aria-label="${esc(titulo)}"><table><caption>${esc(titulo)}</caption><thead><tr>${cabeceras.map(c=>`<th scope="col">${esc(c)}</th>`).join("")}</tr></thead><tbody>${filas.map(f=>`<tr><th scope="row">${esc(f[0])}</th>${f.slice(1).map(v=>`<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`}
function cuotaEfectiva(c,lim){
 // un límite alcanzado solo manda si es más reciente que el dato de /usage (si no, /usage ya lo refleja)
 const usa=lim&&!(c&&c.anotado&&Date.parse(c.anotado)>Date.parse(lim.detectado||0));
 const aviso=usa?`<div style="font-size:12px;font-weight:600;margin:2px 0 6px;color:var(--mal)">⛔ Límite ${lim.tipo==="5h"?"de 5 h":lim.tipo==="semana"?"semanal":"de uso"} alcanzado · se reinicia ${esc(hora(lim.reinicio))}</div>`:"";
 const d={...(c||{})};
 if(usa&&lim.tipo==="5h"){d.sesion=100;d.reinicio_sesion=hora(lim.reinicio).replace(/^a las /,"")}
 if(usa&&lim.tipo==="semana"){d.semana=100;d.reinicio_semana=hora(lim.reinicio).replace(/^a las /,"")}
 const h=(Date.now()-Date.parse(c&&c.anotado||lim&&lim.detectado))/3600000,viejo=!(h<6)&&!usa;
 const hace=h<1?"hace menos de 1 h":h<48?"hace "+Math.floor(h)+" h":h>=48?"hace "+Math.floor(h/24)+" d":"sin fecha";
 const origen=usa?"Límite alcanzado (lo detectó el despachador)":c&&c.origen==="manual"?"Anotado a mano":"Leído de Claude Code";
 return{d,aviso,viejo,nota:`${origen} ${hace}${viejo?" · desactualizado":""}`,hay:d.sesion!==undefined||d.semana!==undefined}}
const VENTANAS=[["sesion","Sesión"],["semana","Semana"]];
const filasCuota=d=>VENTANAS.map(([k,n])=>[n,d[k]===undefined?"sin dato":Math.round(d[k])+" %",d[k]===undefined?"sin dato":Math.max(0,100-Math.round(d[k]))+" %",d["reinicio_"+k]||"sin dato"]);
function bloqueCuota(c,lim){
 const{d,aviso,viejo,nota,hay}=cuotaEfectiva(c,lim);
 if(!hay)return aviso+'<div class="mut" style="font-size:11px">Sin dato todavía. Se rellena solo cuando hay una sesión de Claude Code abierta.</div>';
 const col=v=>v>=95?"var(--mal)":v>=80?"var(--motor)":"var(--bien)";
 const anillos=VENTANAS.filter(([k])=>d[k]!==undefined).map(([k,n])=>anillo(d[k],Math.round(d[k])+" %",n+" (usado)",d["reinicio_"+k]?"se reinicia "+d["reinicio_"+k]:"",viejo?"var(--borde)":col(d[k]))).join("");
 return aviso+`<div style="display:flex;gap:8px;justify-content:center">${anillos}</div><div class="mut" style="font-size:10px;margin-top:4px">${nota}</div>`+tabla("Cuota de Claude (% de la ventana)",["Ventana","Usado","Queda","Se reinicia"],filasCuota(d))}
function bloqueDespachador(m,ds){
 if(!m.length)return'<div class="mut" style="font-size:11px">Sin datos de consumo.</div>';
 const sin=!!ds.sin_tope_diario,f=m.map(x=>[x[1],+x[2],+x[3]]),cuentan=f.filter(r=>!(sin&&r[0]==="hoy")),sob=cuentan.some(r=>r[1]>r[2]),cer=cuentan.some(r=>r[1]>=.8*r[2]);
 const v=sob?(ds.nitro?"🚀 Nitro: sin límite de ritmo":"⏸ Ritmo agotado"+(liberacion(ds.motivo)?": se libera "+liberacion(ds.motivo):": espera")):cer?"Cerca del ritmo":"✓ Con margen";
 const sub=(n,t)=>n==="hoy"&&sin?"tope ignorado":n==="hoy"&&ds.hoy_desde?"desde las "+ds.hoy_desde.slice(11,16):"de "+t.toFixed(2)+" $eq";
 const anillos=f.map(([n,g,t])=>anillo(100*g/t,g.toFixed(2),n==="hoy"?"Hoy":n==="5 h"?"5 h":"Semana",sub(n,t),g>t&&!ds.nitro&&!(sin&&n==="hoy")?"var(--motor)":"var(--control)")).join("");
 const bt='type="button" style="font:inherit;font-size:11px;padding:3px 9px;border-radius:7px;border:1px solid var(--borde);background:transparent;color:inherit;cursor:pointer"';
 return`<div style="font-size:12px;font-weight:600;margin:2px 0 6px">${v}</div><div style="display:flex;gap:4px;justify-content:center" title="$eq = dólares equivalentes de API, medidos por ejecución">${anillos}</div><div style="display:flex;gap:6px;justify-content:center;margin-top:6px"><button id="hoy-reiniciar" ${bt} title="El contador de hoy cuenta desde ahora; no borra registros">Reiniciar hoy</button><button id="hoy-ignorar" ${bt} aria-pressed="${sin}" title="El despachador no aplica el tope diario; siguen la ventana de 5 h y la semana">Tope diario: ${sin?"ignorado":"activo"}</button></div><div class="mut" style="font-size:10px;margin-top:4px">Gasto medido del despachador frente a su ritmo configurado. No es tu cuota de /usage ni una factura. Con el reinicio semanal empiezan de cero hoy y la semana; las 5 h siguen el bloque real de Claude.</div>`+tabla("Ritmo del despachador ($eq)",["Ventana","Gastado","Tope"],f.map(([n,g,t])=>[n==="hoy"?"Hoy":n==="5 h"?"5 h":"Semana",g.toFixed(2),n==="hoy"&&sin?"ignorado":t.toFixed(2)]))}
