const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../../static/js/answer_form.js'), 'utf8');
const init = script.slice(script.indexOf('function initAnswerLivePreview()'),
                          script.indexOf('  initAnswerLivePreview();'));

test('mobile editing skips the network, cancels desktop work and keeps the draft', async () => {
    const media = Object.assign(new EventTarget(), { matches: true });
    const root = { innerHTML: '', style: {}, dataset: {} };
    const textarea = Object.assign(new EventTarget(), { value: 'taslak' });
    const document = Object.assign(new EventTarget(), {
        getElementById: id => id === 'answer-live-preview-root' ? root : textarea,
    });
    const window = Object.assign(new EventTarget(), { matchMedia: () => media });
    let timer, finish;
    const requests = [];
    vm.runInNewContext(init + '\ninitAnswerLivePreview();', {
        document, window, AbortController, preventPreviewNavigation() {}, getCsrfToken() {},
        reinitPreviewOverlays() {},
        setTimeout(fn) { timer = fn; return 1; },
        clearTimeout() { timer = null; },
        fetch(url, options) {
            requests.push(options);
            return new Promise(resolve => { finish = () => resolve({
                ok: true, headers: { get: () => 'application/json' },
                json: async () => ({ status: 'ok', html: '<p>taslak</p>' }),
            }); });
        },
    });
    textarea.dispatchEvent(new Event('input'));
    assert.equal(root.style.display, 'none');
    assert.equal(timer, null);
    assert.equal(requests.length, 0);
    const resize = matches => {
        media.matches = matches;
        media.dispatchEvent(new Event('change'));
    };
    resize(false);
    timer();
    resize(true);
    assert.equal(requests[0].signal.aborted, true);
    finish();
    await new Promise(setImmediate);
    assert.equal(root.innerHTML, '');
    assert.equal(timer, null);
    resize(false);
    timer();
    finish();
    await new Promise(setImmediate);
    assert.equal(root.style.display, 'block');
    assert.equal(textarea.value, 'taslak');
});
