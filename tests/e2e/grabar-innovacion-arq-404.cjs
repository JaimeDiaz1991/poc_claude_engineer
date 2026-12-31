const assert = require('node:assert/strict');
const { chromium } = require('playwright');

const oficina = process.argv[2] || 'http://127.0.0.1:8765';
const carpeta = process.argv[3] || '/tmp/arq404-video';
const nombre = 'Ver qué pasó en ARQ-404, Qwen Code por GitHub';

async function rotulo(pagina, titulo, texto) {
  await pagina.evaluate(({ titulo, texto }) => {
    let tarjeta = document.querySelector('#rotulo-grabacion');
    if (!tarjeta) {
      tarjeta = document.createElement('div');
      tarjeta.id = 'rotulo-grabacion';
      Object.assign(tarjeta.style, {
        position: 'fixed', inset: 'auto 20px 20px auto', width: 'min(480px, 42vw)',
        zIndex: 9000, pointerEvents: 'none', background: '#142337', color: '#fff',
        font: '16px/1.45 system-ui', borderRadius: '12px', padding: '16px 20px',
        boxShadow: '0 4px 24px #0005', borderLeft: '5px solid #78c9f8',
      });
      document.body.append(tarjeta);
    }
    const cabecera = document.createElement('strong');
    cabecera.textContent = titulo;
    const cuerpo = document.createElement('div');
    cuerpo.textContent = texto;
    tarjeta.replaceChildren(cabecera, cuerpo);
  }, { titulo, texto });
}

(async () => {
  const navegador = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  const size = { width: 1280, height: 720 };
  const contexto = await navegador.newContext({ viewport: size, recordVideo: { dir: carpeta, size } });
  await contexto.route('**/*', (ruta) => {
    const url = new URL(ruta.request().url());
    return url.origin === new URL(oficina).origin ? ruta.continue() : ruta.abort();
  });
  const pagina = await contexto.newPage();
  const ficha = pagina.getByRole('link', { name: nombre, exact: true });
  const vista = (titulo) => pagina.getByRole('link', { name: titulo, exact: true }).click();
  const mostrar = async (titulo, texto, milisegundos) => {
    await rotulo(pagina, titulo, texto);
    await pagina.waitForTimeout(milisegundos);
  };
  try {
    await pagina.goto(`${oficina}/#innovacion`, { waitUntil: 'domcontentloaded' });
    await ficha.waitFor();
    await mostrar('1 / 5 · Innovación en la Oficina', '¿Puede un motor local resolver un cambio web acotado y devolver evidencia a la factoría?', 12500);
    await ficha.click();
    await vista('Negocio');
    await mostrar('Negocio', 'Coste de API: 0 €. Electricidad, revisión humana y retorno siguen sin medir.', 11500);
    await vista('Técnica');
    await mostrar('2 / 5 · Del issue a Qwen', 'GitHub privado → despachador con cerrojo → Qwen Code 0.34.0 → Qwen3 8B en Ollama local.', 13500);
    await pagina.getByRole('link', { name: 'Volver al histórico' }).click();
    await pagina.getByRole('link', { name: 'Ver qué pasó en ARQ-404, Qwen Code E2E', exact: true }).click();
    await vista('Decisión');
    await mostrar('Otra serie, otro encargo', 'La demo asistida se midió por separado. Sus seis intentos necesitaron intervención humana. No es una línea base equivalente.', 13500);
    await pagina.getByRole('link', { name: 'Volver al histórico' }).click();
    await ficha.click();
    await vista('Demo y evidencias');
    const demo = pagina.frameLocator('iframe[title="Demo de Qwen Code por GitHub"]');
    const campo = demo.getByLabel('Temperatura en Celsius');
    const convertir = demo.getByRole('button', { name: 'Convertir' });
    await campo.waitFor();
    await pagina.locator('iframe[title="Demo de Qwen Code por GitHub"]').scrollIntoViewIfNeeded();
    await mostrar('3 / 5 · Demo real', 'La salida inicial dice 0 °F. Al pulsar Convertir, 0 °C pasa a 32 °F.', 9500);
    for (const [valor, esperado, tiempo] of [['0', '32 °F', 9000], ['100', '212 °F', 10000], ['-40', '-40 °F', 9500]]) {
      await campo.fill(valor);
      if (valor === '-40') await convertir.press('Enter');
      else await convertir.click();
      await demo.getByText(esperado, { exact: true }).waitFor();
      await mostrar('Conversor en funcionamiento', `${valor} °C → ${esperado}${valor === '-40' ? ' con teclado' : ''}.`, tiempo);
    }
    await campo.fill('');
    await convertir.click();
    assert.equal((await demo.locator('#resultado').textContent()).trim(), '');
    await mostrar('Entrada vacía', 'El campo vacío limpia el resultado. La prueba se repitió a 390 y a 1440 px.', 9000);
    await pagina.getByRole('link', { name: 'Resultados de las pruebas' }).click();
    await pagina.getByText('HTML tiene label asociado', { exact: false }).waitFor();
    await mostrar('4 / 5 · Evidencia', 'El intento funcional tardó 137,22 s y pasó las cinco pruebas de Node, además del recorrido en Chromium.', 12500);
    await pagina.goBack({ waitUntil: 'domcontentloaded' });
    await vista('Decisión');
    await mostrar('5 / 5 · Decisión propuesta', 'Iterar en I+D con el mismo encargo y medición de revisión humana. Adopción pendiente.', 16000);
  } finally {
    const video = pagina.video();
    await contexto.close();
    if (video) console.log(await video.path());
    await navegador.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
