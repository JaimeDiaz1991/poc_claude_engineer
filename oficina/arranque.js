cargar();setInterval(cargar,5000);setInterval(()=>{if(!document.hidden)tick()},1000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)cargar()});
