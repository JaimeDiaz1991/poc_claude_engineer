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

    S.despachador.franjas = {fuera: true};
    S.cola.siguiente = null;
    S.cola.motores_en_espera = [{
        ...S.cola.motores_en_espera[1],
        motivo: "límite de uso hasta 2026-12-31 13:05 · Sesión cerrada",
    }];
    vm.runInContext("pintarSaludo()", contexto);
    assert.match(elementos.saludo, /Esperando: fuera de horario/);
    assert.match(elementos.saludo, /Codex<\/strong> · límite de uso hasta .*Sesión cerrada<br>Acción pendiente.*codex login/);
    delete S.despachador.franjas;

    const [dia, hora] = new Date(Date.now() + 3600000).toISOString().slice(0, 16).split("T");
    S.despachador.motivo = `pausa manual hasta ${dia} ${hora}Z`;
    S.cola.motores_en_espera[0].motivo = "Sesión cerrada";
    vm.runInContext("pintarSaludo()", contexto);
    assert.match(elementos.saludo, /Está en pausa manual/);
    assert.match(elementos.saludo, /Codex<\/strong> · Sesión cerrada<br>Acción pendiente.*codex login/);
    delete S.despachador.motivo;

    S.cola = {siguiente: "ARQ-1"};
    vm.runInContext("pintarSaludo()", contexto);
    assert.match(elementos.saludo, /Siguiente previsto: <strong>ARQ-1/);
    assert.doesNotMatch(elementos.saludo, /Acción pendiente/);
});
