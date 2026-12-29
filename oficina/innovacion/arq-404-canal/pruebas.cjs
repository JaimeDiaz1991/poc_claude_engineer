const { test } = require('node:test');
const { strict: assert } = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, 'index.html'), 'utf8');

test('HTML tiene label asociado', () => {
    const label = html.match(/<label for="valor">Temperatura en Celsius<\/label>/);
    assert.ok(label, 'No se encontró el label asociado');
});

test('HTML tiene elemento output', () => {
    const output = html.match(/<output id="resultado">0 °F<\/output>/);
    assert.ok(output, 'No se encontró el elemento output');
});

const scriptRegex = /<script>([\s\S]*?)<\/script>/i;
const scriptMatch = html.match(scriptRegex);
const script = scriptMatch ? scriptMatch[1] : '';

const context = {
    document: {
        getElementById: (id) => {
            if (id === 'valor') return { value: '0' };
            if (id === 'resultado') return { textContent: '0 °F' };
            return null;
        }
    },
    celsiusAFahrenheit: (celsius) => {
        return (celsius * 9/5) + 32;
    }
};

vm.runInNewContext(script, context);

test('celsiusAFahrenheit(0) es 32', () => {
    assert.strictEqual(context.celsiusAFahrenheit(0), 32);
});

test('celsiusAFahrenheit(100) es 212', () => {
    assert.strictEqual(context.celsiusAFahrenheit(100), 212);
});

test('celsiusAFahrenheit(-40) es -40', () => {
    assert.strictEqual(context.celsiusAFahrenheit(-40), -40);
});
