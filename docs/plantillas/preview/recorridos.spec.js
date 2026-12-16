// Recorridos de usuario contra la preview (ARQ-95). Copiar a e2e-preview/.
// Selectores tomados de los e2e de BOLO; SIN VERIFICAR contra una preview desplegada.
import { expect, test } from "@playwright/test";

const conciertos = "#listing li.concert";
const captura = (page, nombre) => page.screenshot({ path: `capturas/${nombre}.png` });

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(conciertos).first()).toBeVisible();
});

test("próximos conciertos", async ({ page }) => {
  await captura(page, "proximos-conciertos");
});

test("filtro por fecha", async ({ page }) => {
  await page.locator("#dates-toggle").click();
  await page.locator("#preset-weekend").click();
  await page.locator("#dates-panel .show-results").click();
  await expect(page).toHaveURL(/from=.*&to=/);
  await captura(page, "filtro-por-fecha");
});

test("favoritos", async ({ page }) => {
  const boton = page.locator("button.fav").first();
  await boton.click();
  await expect(boton).toHaveAttribute("aria-pressed", "true");
  await page.goto("/favorites");
  await expect(page.locator(conciertos).first()).toBeVisible();
  await captura(page, "favoritos");
});

test("enlace a entradas", async ({ page }) => {
  // Solo se comprueba el destino: no se visita el sitio externo
  const enlace = page.locator(`${conciertos} a.tickets`).first();
  await expect(enlace).toHaveAttribute("href", /^https:\/\//);
  await enlace.scrollIntoViewIfNeeded();
  await captura(page, "enlace-entradas");
});
