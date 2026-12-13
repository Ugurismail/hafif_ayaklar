const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../static/js/entry_replies.js'), 'utf8');

function setup(fetch) {
  const button = {
    classList: {toggle() {}},
    addEventListener(type, handler) { this[type] = handler; },
    setAttribute(name, value) { this[name] = value; },
  };
  const list = {
    hidden: true,
    get childElementCount() { return this.innerHTML ? 1 : 0; },
    setAttribute(name, value) { this[name] = value; },
    removeAttribute(name) { delete this[name]; },
    querySelectorAll() { return []; },
  };
  const status = {};
  const ids = {'show-all-answers': button, 'all-answers': list, 'answers-status': status};
  vm.runInNewContext(source, {
    document: {getElementById: id => ids[id]},
    location: {href: '/konu/answer/3/'}, window: {}, fetch,
  });
  return {button, status, list};
}

const fragment = {ok: true, headers: {get: () => 'replies'}, text: async () => '<div>Reply</div>'};

test('entry link waits for click, ignores repeated clicks, and keeps the loaded replies', async () => {
  const requests = [];
  let resolve;
  const {button, list} = setup((url, options) => {
    requests.push({url, options});
    return new Promise(done => { resolve = done; });
  });
  assert.equal(requests.length, 0);
  const pending = button.click();
  assert.equal(button.disabled, true);
  await button.click();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].options.headers['X-Entry-Section'], 'replies');
  assert.equal(requests[0].options.headers['X-Requested-With'], 'XMLHttpRequest');
  resolve(fragment);
  await pending;
  assert.equal(list.hidden, false);
  assert.equal(button['aria-expanded'], 'true');
  await button.click();
  assert.equal(list.hidden, true);
  await button.click();
  assert.equal(list.hidden, false);
  assert.equal(requests.length, 1);
});

test('a full page, server error or connection failure never replaces the replies and can be retried', async () => {
  let attempt = 0;
  const {button, list, status} = setup(async () => {
    if (++attempt === 1) throw new Error('offline');
    if (attempt === 2) return {...fragment, ok: false};
    if (attempt === 3) return {...fragment, headers: {get: () => null}};
    return fragment;
  });
  for (let i = 0; i < 3; i++) {
    await button.click();
    assert.equal(list.hidden, true);
    assert.equal(list.childElementCount, 0);
    assert.equal(button.disabled, false);
    assert.match(status.textContent, /Tekrar/);
  }
  await button.click();
  assert.equal(status.textContent, '');
  assert.equal(list.childElementCount, 1);
});
