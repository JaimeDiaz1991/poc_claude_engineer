const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("la portada muestra cada motor y la acción para recuperar la sesión", () => {
    const elementos = {};
    const S = {
        despachador: {modo: "ocioso", siguiente: "2026-12-31T14:00:00"},
        cola: {
            siguiente: null,
            titulo_motores_en_espera: "Ningún motor puede coger un ticket ahora.",
            motores_en_espera: [
                {motor: "claude", motivo: "Sesión cerrada", accion: "Acción pendiente. Ejecuta claude auth login."},
                {motor: "codex", motivo: "Cuota agotada. Se reinicia a las 13:00."},
                {motor: "opencode", motivo: "Sin tickets admisibles"},
            ],
        },
    };
    const contexto = vm.createContext({
        S,
        NOMBRE_MOTOR: {claude: "Claude", codex: "Codex", opencode: "opencode (local)"},
        esc: text => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;"),
        dos: n => String(n).padStart(2, "0"),
        $: id => ({id, addEventListener() {}}),
        poner: (el, html) => { elementos[el.id] = html; },
        atr: () => {},
        ResizeObserver: class { observe() {} },
    });
    vm.runInContext(readFileSync(join(__dirname, "../oficina/portada.js"), "utf8"), contexto);
    vm.runInContext("pintarSaludo()", contexto);
    assert.match(elementos.saludo, /Ningún motor puede coger un ticket ahora/);
    assert.match(elementos.saludo, /Claude<\/strong> · Sesión cerrada<br>Acción pendiente.*claude auth login/);
    assert.match(elementos.saludo, /Codex<\/strong> · Cuota agotada.*13:00/);
    assert.match(elementos.saludo, /opencode \(local\)<\/strong> · Sin tickets admisibles/);
    assert.doesNotMatch(elementos.saludo, /Nada te espera/);

    S.cola = {
        siguiente: "ARQ-1",
        motores_en_espera: [
            {motor: "claude", motivo: "Sesión cerrada", accion: "Acción pendiente. Ejecuta claude auth login."},
            {motor: "codex", motivo: "Sesión cerrada", accion: "Acción pendiente. Ejecuta codex login."},
        ],
    };
    vm.runInContext("pintarSaludo()", contexto);
    assert.match(elementos.saludo, /Siguiente previsto: <strong>ARQ-1/);
    assert.match(elementos.saludo, /Acción pendiente.*claude auth login/);
    assert.match(elementos.saludo, /Acción pendiente.*codex login/);
    assert.doesNotMatch(elementos.saludo, /Ningún motor puede coger un ticket ahora|Nada te espera/);

    S.cola = {siguiente: "ARQ-1"};
    vm.runInContext("pintarSaludo()", contexto);
    assert.match(elementos.saludo, /Siguiente previsto: <strong>ARQ-1/);
    assert.doesNotMatch(elementos.saludo, /Acción pendiente/);
});
