const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const script = fs.readFileSync(__dirname + '/../../static/js/login_submit.js', 'utf8');

function setup() {
    const button = {disabled: false, textContent: 'Giriş Yap'};
    const callbacks = {};
    const form = {
        querySelector: () => button,
        addEventListener: (key, fn) => callbacks[key] = fn
    };
    vm.runInNewContext(script, {
        document: {getElementById: () => form}, window: form,
        setTimeout(fn) { callbacks.retry = fn; },
        clearTimeout() { delete callbacks.retry; }
    });
    function submit() {
        const event = {preventDefault() { this.defaultPrevented = true; }};
        callbacks.submit(event);
        return event;
    }
    return {button, submit, callbacks};
}

test('login uses native submission once and recovers on back navigation', () => {
    const {button, submit, callbacks} = setup();
    assert.ok(!submit().defaultPrevented);
    assert.equal(button.textContent, 'Giriş yapılıyor…');
    assert.ok(submit().defaultPrevented);
    callbacks.pageshow();
    assert.equal(button.textContent, 'Giriş Yap');
    assert.ok(!submit().defaultPrevented);
});

test('cancelled or interrupted submissions can be retried', async () => {
    const {button, submit, callbacks} = setup();
    submit().preventDefault();
    await Promise.resolve();
    assert.equal(button.disabled, false);
    submit();
    callbacks.retry();
    assert.equal(button.disabled, false);
});
