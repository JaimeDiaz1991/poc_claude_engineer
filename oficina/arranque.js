verVista(); // aquí ya está cargado saco.js (grafico)
cargar();setInterval(cargar,5000);setInterval(()=>{if(!document.hidden)tick()},1000);
setInterval(()=>{if(!document.hidden&&S&&huella)pintar()},60000); // antigüedades («hace 3 h») aunque haya 304
document.addEventListener("visibilitychange",()=>{if(!document.hidden)cargar()});
