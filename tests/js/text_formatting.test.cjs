const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../../static/js/answer_form.js'), 'utf8');
const blockAction = source.match(/  function toggleBlockIndent\(textarea\) \{[\s\S]*?\n  \}\n/)[0];

function editor(value, start = 0, end = value.length) {
  const textarea = { value, selectionStart: start, selectionEnd: end, focus() {} };
  let notifications = 0;
  const context = vm.createContext({ textarea, dispatchAnswerTextChanged(target) {
    assert.equal(target, textarea);
    notifications += 1;
  } });
  vm.runInContext(blockAction, context);
  return { textarea, apply() {
    const previousNotifications = notifications;
    vm.runInContext('toggleBlockIndent(textarea)', context);
    assert.equal(notifications, previousNotifications + 1, 'live preview is notified');
    return textarea.value;
  } };
}

test('indents whole selected lines without absorbing surrounding paragraphs', () => {
  const text = 'Önce\nBen ben\nSen sen\nSonra';
  const state = editor(text, text.indexOf('ben'), text.indexOf('sen') + 2);
  assert.equal(state.apply(), 'Önce\n\n> Ben ben\n> Sen sen\n\nSonra');
  assert.equal(state.textarea.value.slice(state.textarea.selectionStart, state.textarea.selectionEnd), '> Ben ben\n> Sen sen');
  assert.equal(state.apply(), 'Önce\n\nBen ben\nSen sen\n\nSonra');
});

test('selection ending at the next line does not indent that line', () => {
  const state = editor('Ben\nSen\nBiz', 0, 8);
  assert.equal(state.apply(), '> Ben\n> Sen\n\nBiz');
});

test('keeps blank paragraphs inside a single block and preserves existing separators', () => {
  const state = editor('Önce\n\nBir\n\nİki\n\nSonra', 6, 14);
  assert.equal(state.apply(), 'Önce\n\n> Bir\n> \n> İki\n\nSonra');
  assert.equal(state.apply(), 'Önce\n\nBir\n\nİki\n\nSonra');
});

test('cursor without a selection indents its complete line', () => {
  const state = editor('Önce\nSatır devamı\nSonra', 8, 8);
  assert.equal(state.apply(), 'Önce\n\n> Satır devamı\n\nSonra');
});

test('empty editor leaves the cursor ready to type inside the block', () => {
  const state = editor('');
  assert.equal(state.apply(), '> ');
  assert.equal(state.textarea.selectionStart, 2);
  assert.equal(state.textarea.selectionEnd, 2);
  assert.equal(state.apply(), '');
});

test('selection at the beginning of an empty first line keeps following text outside', () => {
  const state = editor('\nSonra', 0, 0);
  assert.equal(state.apply(), '> \n\nSonra');
});

test('mixed quoted and plain lines do not accidentally gain nested indentation', () => {
  const state = editor('> Bir\nİki');
  assert.equal(state.apply(), '> Bir\n> İki');
  assert.equal(state.apply(), 'Bir\nİki');
});

test('removing a level preserves inner quotes and inline formatting', () => {
  const state = editor('> **Bir**\n>> *İki*');
  assert.equal(state.apply(), '**Bir**\n> *İki*');
});
