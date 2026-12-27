const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

const read = file => fs.readFileSync(path.join(__dirname, '../..', file), 'utf8');
const script = read('static/js/site_details.js');
const css = read('static/css/site_details.css');

function editor(value = '') {
    const text = Object.assign(new EventTarget(), {
        value, style: {}, classList: new Set(),
    });
    const head = { querySelector: () => new EventTarget() };
    const form = { querySelector: () => text, prepend() {} };
    vm.runInNewContext(script, { document: {
        addEventListener(type, callback) {
            if (type === 'DOMContentLoaded') callback();
        },
        createElement: () => head,
        createComment: () => ({}),
        querySelector: () => null,
        querySelectorAll: selector => selector === '.reply-composer' ? [form] : [],
        getElementById: () => null,
    } });
    return text;
}

test('empty reply starts compact and expands with a viewport bound', () => {
    const text = editor();
    assert.equal(text.classList.has('writing'), false);
    text.dispatchEvent(new Event('focus'));
    assert.equal(text.classList.has('writing'), true);
    assert.equal(text.style.height, undefined);
    assert.match(css, /textarea\[name=answer_text\]\.writing\s*\{height:clamp\(/);
    assert.match(css, /textarea\[name=answer_text\]\s*\{[^}]*max-height:48dvh/);
});

test('leaving the editor for draft or preview does not move the controls', () => {
    const text = editor();
    text.dispatchEvent(new Event('focus'));
    text.dispatchEvent(new Event('blur'));
    assert.equal(text.classList.has('writing'), true);
});

test('prefilled draft opens expanded and input does not change manual height', () => {
    const text = editor('taslak');
    assert.equal(text.classList.has('writing'), true);
    text.style.height = '310px';
    for (const name of ['focus', 'input', 'blur', 'focus']) {
        text.dispatchEvent(new Event(name));
        assert.equal(text.style.height, '310px');
    }
});

for (const name of ['edit_answer', 'single_answer', 'question_detail']) {
    test(name + ' has no competing click-to-triple height rule', () => {
        const template = read('core/templates/core/' + name + '.html');
        assert.doesNotMatch(template, /dataset\.initialHeight|base\s*\*\s*3/);
        assert.match(template, name === 'edit_answer' ? /answer-edit-form/ : /reply-composer/);
    });
}
