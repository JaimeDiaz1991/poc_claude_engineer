// E2E de recorrido contra la preview del PR (ARQ-95). Sin webServer: la URL llega en E2E_BASE_URL.
import { defineConfig } from "@playwright/test";

if (!process.env.E2E_BASE_URL) throw new Error("Falta E2E_BASE_URL");

export default defineConfig({
  // Carpeta aparte para que la config local (testDir «e2e») no ejecute estos recorridos
  testDir: "e2e-preview",
  retries: 1,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL,
    browserName: "chromium",
    viewport: { width: 390, height: 844 },
    locale: "es-ES",
    timezoneId: "Europe/Madrid",
    serviceWorkers: "block",
  },
});
