const assert = require('node:assert/strict');
const { chromium } = require('playwright');

(async () => {
  const origen = new URL(process.argv[2] || 'http://127.0.0.1:8765');
  const navegador = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  try {
    for (const width of [1440, 390]) {
      const pagina = await navegador.newPage({ viewport: { width, height: 900 } });
      await pagina.route('**/*', (ruta) => new URL(ruta.request().url()).origin === origen.origin
        ? ruta.continue() : ruta.abort());
      await pagina.goto(new URL('/#innovacion/arq-404-canal/demo', origen).href);
      const video = pagina.getByLabel('Vídeo de la demo de ARQ-404');
      await video.waitFor();
      const datos = await video.evaluate(async (elemento) => {
        if (elemento.readyState < 1) {
          await new Promise((resolver, rechazar) => {
            elemento.addEventListener('loadedmetadata', resolver, { once: true });
            elemento.addEventListener('error', rechazar, { once: true });
          });
        }
        elemento.muted = true;
        await elemento.play();
        return { duracion: elemento.duration, atributos: elemento.controls && elemento.textTracks.length === 1 };
      });
      assert.ok(datos.duracion > 120 && datos.duracion < 180);
      assert.ok(datos.atributos);
      await pagina.waitForFunction(() => document.querySelector('video').currentTime > 0);
      const salto = await video.evaluate(async (elemento) => {
        elemento.pause();
        const seek = new Promise((resolver) => elemento.addEventListener('seeked', resolver, { once: true }));
        elemento.currentTime = 90;
        await seek;
        return { tiempo: elemento.currentTime, pausa: elemento.paused, ancho: elemento.getBoundingClientRect().width };
      });
      assert.ok(Math.abs(salto.tiempo - 90) < 0.5 && salto.pausa && salto.ancho <= width);
      const rango = await pagina.request.get(new URL('/innovacion/arq-404-canal/video.webm', origen).href,
        { headers: { Range: 'bytes=0-63' } });
      assert.equal(rango.status(), 206);
      assert.equal((await rango.body()).length, 64);
      console.log(`Vídeo ${width}px: ${datos.duracion.toFixed(2)} s · reproducción, pausa, salto y subtítulos OK`);
      await pagina.close();
    }
  } finally { await navegador.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; });
