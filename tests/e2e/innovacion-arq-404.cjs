const assert = require('node:assert/strict');
const { chromium } = require('playwright');

(async () => {
  const origen = process.argv[2] || 'http://127.0.0.1:18765';
  const captura = process.argv[3];
  const navegador = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE });
  try {
    for (const width of [1440, 390]) {
      const pagina = await navegador.newPage({ viewport: { width, height: 900 } });
      await pagina.goto(origen, { waitUntil: 'domcontentloaded' });
      await pagina.getByRole('link', { name: 'Innovación' }).click();
      await pagina.getByRole('link', { name: 'ARQ-404 · Qwen Code por GitHub' }).click();
      await pagina.getByRole('heading', { name: 'ARQ-404 · Qwen Code por GitHub' }).waitFor();
      assert.equal(await pagina.getByRole('link', { name: 'Innovación' }).getAttribute('aria-current'), 'page');
      await pagina.getByRole('link', { name: 'Técnica', exact: true }).click();
      await pagina.getByRole('heading', { name: 'Canal', exact: true }).waitFor();
      await pagina.getByRole('link', { name: 'Decisión', exact: true }).click();
      await pagina.getByRole('table').waitFor();
      await pagina.getByText('0–2 min', { exact: false }).waitFor();
      const presentacion = pagina.getByRole('link', { name: 'Abrir la presentación de 16 minutos' });
      assert.equal(await presentacion.getAttribute('href'), '/innovacion/arq-404-canal/presentacion.md');
      await pagina.getByRole('link', { name: 'Demo y evidencias', exact: true }).click();
      const marco = pagina.frameLocator('iframe[title="Demo de Qwen Code por GitHub"]');
      await marco.getByRole('heading', { name: 'Conversor de temperatura', exact: false }).waitFor();
      const campo = marco.getByLabel('Temperatura en Celsius', { exact: false });
      const boton = marco.getByRole('button', { name: 'Convertir' });
      for (const [celsius, fahrenheit] of [['0', '32 °F'], ['100', '212 °F'], ['-40', '-40 °F']]) {
        await campo.fill(celsius);
        if (width === 390) await boton.press('Enter');
        else await boton.click();
        await marco.getByText(fahrenheit, { exact: true }).waitFor();
        assert.equal((await marco.locator('#resultado').textContent()).trim(), fahrenheit);
      }
      await campo.fill('');
      await boton.click();
      assert.doesNotMatch(await marco.locator('#resultado').textContent(), /\d+\s*°F/);
      const sandbox = await pagina.locator('iframe').getAttribute('sandbox');
      assert.match(sandbox, /allow-scripts/);
      assert.doesNotMatch(sandbox, /allow-same-origin/);
      assert.ok(await pagina.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert.ok(await marco.locator('body').evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (captura) {
        await campo.fill('100');
        await boton.click();
        await pagina.screenshot({ path: `${captura}-${width}.png`, fullPage: true });
      }
      await pagina.close();
      console.log(`Oficina → Innovación → ARQ-404 → demo · ${width}px · OK`);
    }
  } finally { await navegador.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; });
