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
    childElementCount: 0,
    appendChild(child) {
      this.childElementCount++;
      this.innerHTML = (this.innerHTML || '') + child.innerHTML;
    },
    setAttribute(name, value) { this[name] = value; },
    removeAttribute(name) { delete this[name]; },
    querySelectorAll() { return []; },
  };
  const status = {};
  const ids = {'show-all-answers': button, 'all-answers': list, 'answers-status': status};
  vm.runInNewContext(source, {
    document: {getElementById: id => ids[id], createElement: () => ({querySelectorAll: () => []})},
    location: {href: '/konu/answer/3/'}, window: {}, fetch,
  });
  return {button, status, list};
}

const fragment = {ok: true, headers: {get: key => key === 'X-Entry-Section' ? 'replies' : null}, text: async () => '<div>Reply</div>'};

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

test('one click loads batches in order, retry keeps the first batch', async () => {
  const cursors = [];
  const {button, list, status} = setup(async (_, options) => {
    cursors.push(options.headers['X-Entry-Cursor']);
    if (cursors.length === 2) throw new Error('offline');
    const first = cursors.length === 1;
    return {
      ok: true,
      headers: {get: key => key === 'X-Entry-Section' ? 'replies' : (first ? 'next' : null)},
      text: async () => first ? 'A' : 'B'
    };
  });
  await button.click();
  assert.equal(list.innerHTML, 'A');
  assert.equal(list.hidden, false);
  assert.match(status.textContent, /Tekrar/);
  await button.click();
  assert.equal(list.innerHTML, 'AB');
  assert.deepEqual(cursors, ['start', 'next', 'next']);
  await button.click();
  await button.click();
  assert.equal(cursors.length, 3);
});

test('collapse pauses the next batch and reopen resumes without duplicates', async () => {
  let release;
  const waiting = new Promise(done => { release = done; });
  let started;
  const inFlight = new Promise(done => { started = done; });
  const cursors = [];
  const {button, list} = setup(async (_, options) => {
    const cursor = options.headers['X-Entry-Cursor'];
    cursors.push(cursor);
    if (cursor === 'second') {
      started();
      await waiting;
    }
    const next = {start: 'second', second: 'last'}[cursor];
    return {
      ok: true,
      headers: {get: key => key === 'X-Entry-Section' ? 'replies' : next},
      text: async () => cursor
    };
  });
  const pending = button.click();
  await inFlight;
  await button.click();
  release();
  await pending;
  assert.equal(list.hidden, true);
  assert.deepEqual(cursors, ['start', 'second']);
  await button.click();
  assert.equal(list.hidden, false);
  assert.equal(list.innerHTML, 'startsecondlast');
  assert.equal(list['aria-busy'], undefined);
});
