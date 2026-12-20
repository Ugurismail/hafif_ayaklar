const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const flush = () => new Promise(resolve => setImmediate(resolve));

function load(filename, elements, globals) {
    const listeners = {};
    const document = {
        hidden: false,
        getElementById: id => elements[id],
        querySelector: () => null,
        addEventListener(name, callback) { (listeners[name] ??= []).push(callback); },
    };
    const source = fs.readFileSync(path.join(__dirname, '../../static/js', filename), 'utf8');
    vm.runInNewContext(source, {document, AbortController, URLSearchParams, ...globals});
    return {document, listeners};
}

test('typing, clearing and closing cancel suggestions before the next debounce fires', async () => {
    const events = {};
    const input = {addEventListener: (name, fn) => events[name] = fn};
    const results = {style: {}, addEventListener() {}, replaceChildren() {}, querySelectorAll: () => []};
    let debounce, resolve, signal;
    const {listeners} = load('base.js', {'search-input': input, 'search-results': results}, {
        setTimeout: fn => { debounce = fn; }, clearTimeout() {},
        fetch(url, options) {
            assert.match(url, /compact=1/);
            signal = options.signal;
            return new Promise(done => { resolve = done; });
        },
    });
    listeners.DOMContentLoaded[0]();
    for (const query of ['martı', 'martılar', '']) {
        events.input.call({value: 'mar'});
        debounce();
        events.input.call({value: query});
        assert.equal(signal.aborted, true);
        // A response can still complete after the browser canceled the request.
        let staleRead = false;
        resolve({ok: true, json: async () => ({get suggestions() { staleRead = true; return []; }})});
        await flush();
        assert.equal(staleRead, false);
        assert.equal(results.style.display, 'none');
    }
    events.input.call({value: 'vapur'});
    debounce();
    events.keydown({key: 'Escape'});
    assert.equal(signal.aborted, true);
});

test('a hidden chat stops polling and ignores late replies; returning keeps the draft', async () => {
    const panelEvents = {};
    const panel = {addEventListener: (name, fn) => panelEvents[name] = fn};
    const element = () => ({style: {}, setAttribute() {}, addEventListener() {}, querySelector: () => null});
    const input = element();
    const messages = {...element(), children: []};
    const elements = {onlineChatPanel: panel, onlineChatInput: input, onlineChatMessages: messages,
        onlineChatUsers: element(), onlineChatForm: element(), onlineChatMeta: element(), onlineChatCount: element()};
    const pending = [];
    const timers = new Set();
    const {document, listeners} = load('online_chat.js', elements, {
        window: {addEventListener() {}, setInterval(cb) { timers.add(cb); return cb; }, clearInterval: cb => timers.delete(cb),
            setTimeout() {}, clearTimeout() {}},
        localStorage: {getItem: () => null, setItem() {}, removeItem() {}},
        bootstrap: {Offcanvas: {getOrCreateInstance: () => ({})}},
        fetch: (url, {signal}) => new Promise(resolve => pending.push({signal, resolve})),
    });
    document.body = {classList: {add() {}, remove() {}}};
    listeners.DOMContentLoaded[0]();
    panelEvents['shown.bs.offcanvas']();
    input.value = 'Yarım mesaj';
    assert.equal(timers.size, 1);
    document.hidden = true;
    listeners.visibilitychange[0]();
    assert.equal(timers.size, 0);
    assert.ok(pending[0].signal.aborted);
    pending[0].resolve({ok: true, json: async () => ({messages: []})});
    await flush();
    assert.equal(messages.innerHTML, undefined);
    document.hidden = false;
    listeners.visibilitychange[0]();
    listeners.visibilitychange[0]();
    assert.equal(timers.size, 1);
    assert.equal(pending.length, 2);
    assert.equal(input.value, 'Yarım mesaj');
    panelEvents['hidden.bs.offcanvas']();
    assert.equal(timers.size, 0);
    assert.ok(pending[1].signal.aborted);
});

test('full-screen chat stays closed on mobile navigation and fits the keyboard without losing drafts', () => {
    const events = {}, viewportEvents = {}, properties = {};
    const storage = new Map([['onlineChatPanelOpen', '1'], ['onlineChatDraft', 'Taslak']]);
    const viewport = {
        scale: 1, height: 844, offsetTop: 0,
        addEventListener(name, callback) { viewportEvents[name] = callback; },
        removeEventListener(name, callback) {
            assert.equal(viewportEvents[name], callback);
            delete viewportEvents[name];
        },
    };
    const panel = {
        addEventListener(name, callback) { events[name] = callback; },
        style: {
            setProperty(key, value) { properties[key] = value; },
            removeProperty(key) { delete properties[key]; },
        },
    };
    let shown = 0, hidden = 0;
    function init(innerWidth) {
        const el = () => ({style: {}, setAttribute() {}, addEventListener() {}});
        const input = el();
        const {document, listeners} = load('online_chat.js', {
            onlineChatPanel: panel, onlineChatInput: input, onlineChatMessages: el(),
            onlineChatUsers: el(), onlineChatForm: el(), onlineChatMeta: el(), onlineChatCount: el(),
        }, {
            window: {innerWidth, visualViewport: viewport, clearInterval() {},
                addEventListener(name, callback) { events[name] = callback; }},
            localStorage: {getItem: key => storage.get(key), setItem: (k, v) => storage.set(k, v),
                removeItem: key => storage.delete(key)},
            bootstrap: {Offcanvas: {getOrCreateInstance: () => ({
                show() { shown++; }, hide() { hidden++; },
            })}},
        });
        document.hidden = true; // Keep polling out of this test.
        document.body = {classList: {add() {}, remove() {}}};
        listeners.DOMContentLoaded[0]();
        assert.equal(input.value, 'Taslak');
    }
    init(390);
    assert.equal(shown, 0);
    assert.equal(storage.has('onlineChatPanelOpen'), false);
    events['show.bs.offcanvas']();
    events['shown.bs.offcanvas']();
    assert.equal(storage.has('onlineChatPanelOpen'), false);
    viewport.height = 340;
    viewportEvents.resize();
    viewport.offsetTop = 70;
    viewportEvents.scroll();
    assert.deepEqual(properties, {'--chat-top': '70px', '--chat-height': '340px'});
    events.pageshow({persisted: true});
    assert.equal(hidden, 1);
    events['hidden.bs.offcanvas']();
    assert.deepEqual(viewportEvents, {});
    storage.set('onlineChatPanelOpen', '1');
    init(1280);
    assert.equal(shown, 1);
});

test('a competing visible tab uses the shared badge counts, with a fallback poll', async () => {
    const badge = {textContent: '0', style: {}};
    let channel, poll, now = 10000, calls = 0, locked = true, owner = '22';
    class BroadcastChannel {
        constructor(name) { this.name = name; channel = this; }
        postMessage(data) { this.sent = data; }
    }
    const {listeners} = load('navbar_status.js', {
        'notification-badge': badge, mainNavbar: {dataset: {statusUser: '11'}},
    }, {
        Date: {now: () => now}, BroadcastChannel,
        window: {BroadcastChannel, addEventListener() {}, navigator: {locks: {
            request: (name, opts, fn) => fn(locked ? null : {}),
        }}},
        setTimeout() {}, clearTimeout() {}, setInterval(fn) { poll = fn; }, clearInterval() {},
        fetch: async () => {
            calls++;
            return {ok: true, headers: {get: k => k === 'X-Status-User' ? owner : 'application/json'},
                json: async () => ({notification_count: 6})};
        },
    });
    listeners.DOMContentLoaded[0]();
    await flush();
    assert.equal(calls, 0);
    assert.equal(channel.name, 'hafif-navbar-11');
    channel.onmessage({data: {notification_count: 3}});
    assert.equal(badge.textContent, '3');
    locked = false;
    now += 15000;
    await poll();
    assert.equal(calls, 1);
    assert.equal(badge.textContent, '3');
    assert.equal(channel.sent, undefined);
    owner = '11';
    now += 15000;
    await poll();
    assert.equal(channel.sent.notification_count, 6);
    assert.equal(badge.textContent, '6');
});

test('message polling stays at 5 seconds while roster refreshes are less frequent', async () => {
    const events = {};
    const el = () => ({style: {}, setAttribute() {}, addEventListener() {}, querySelector: () => null});
    const users = el();
    let now = 0, poll;
    const urls = [];
    const {document, listeners} = load('online_chat.js', {
        onlineChatPanel: {addEventListener(name, cb) { events[name] = cb; }},
        onlineChatUsers: users, onlineChatForm: el(), onlineChatMessages: {...el(), children: []},
        onlineChatMeta: el(), onlineChatInput: el(), onlineChatCount: el(),
    }, {
        Date: {now: () => now},
        window: {
            addEventListener() {}, setTimeout() {}, clearTimeout() {}, clearInterval() {},
            setInterval(cb, ms) { assert.equal(ms, 5000); poll = cb; return 1; },
        },
        localStorage: {getItem: () => null, setItem() {}, removeItem() {}},
        bootstrap: {Offcanvas: {getOrCreateInstance: () => ({})}},
        fetch: async url => {
            urls.push(url);
            const data = {messages: []};
            if (!url.includes('roster=0')) data.online_users = [{username: 'Güncel' + now}];
            return {ok: true, json: async () => data};
        },
    });
    document.body = {classList: {add() {}, remove() {}}};
    listeners.DOMContentLoaded[0]();
    events['shown.bs.offcanvas']();
    await flush();
    for (now = 5000; now < 60000; now += 5000) {
        await poll();
        assert.ok(users.innerHTML.includes('Güncel' + (now - now % 25000)));
    }
    assert.equal(urls.length, 12);
    assert.equal(urls.filter(url => !url.includes('roster=0')).length, 3);
    document.hidden = true;
    listeners.visibilitychange[0]();
    document.hidden = false;
    listeners.visibilitychange[0]();
    await flush();
    assert.ok(users.innerHTML.includes('Güncel60000'));
});

function chatSession() {
    const events = {}, requests = [];
    const element = () => ({style: {}, setAttribute() {}, addEventListener() {}});
    const meta = element();
    const messages = {
        innerHTML: '<div class="online-chat-empty">Mesajlar yükleniyor...</div>',
        children: [{}],
        querySelector(selector) {
            return this.innerHTML.includes(selector.slice(1, -1)) ? {} : null;
        },
    };
    let poll, timeout;
    const {document, listeners} = load('online_chat.js', {
        onlineChatPanel: {addEventListener(name, callback) { events[name] = callback; }},
        onlineChatUsers: element(), onlineChatForm: element(), onlineChatMessages: messages,
        onlineChatMeta: meta, onlineChatInput: element(), onlineChatCount: element(),
    }, {
        window: {
            addEventListener() {}, setInterval(cb) { poll = cb; return 1; }, clearInterval() {},
            setTimeout(cb) { timeout = cb; }, clearTimeout() {},
        },
        localStorage: {
            getItem: key => key === 'onlineChatLastMessageId' ? '999' : null,
            setItem() {}, removeItem() {},
        },
        bootstrap: {Offcanvas: {getOrCreateInstance: () => ({})}},
        fetch: (url, {signal}) => new Promise((resolve, reject) => {
            signal.addEventListener('abort', () => reject(new Error('abort')));
            requests.push({url, respond: data => resolve({ok: true, json: async () => data})});
        }),
    });
    document.body = {classList: {add() {}, remove() {}}};
    listeners.DOMContentLoaded[0]();
    assert.equal(requests.length, 0);
    events['shown.bs.offcanvas']();
    return {messages, meta, requests, poll, timeout};
}

test('empty history replaces the placeholder, and empty updates keep the first real message', async () => {
    const {messages, requests, poll} = chatSession();
    requests[0].respond({messages: [], online_users: []});
    await flush();
    assert.match(messages.innerHTML, /Henüz mesaj yok/);
    assert.doesNotMatch(messages.innerHTML, /yükleniyor/);
    const received = poll();
    assert.doesNotMatch(requests[1].url, /after=/);
    requests[1].respond({messages: [{id: 42, body: 'Merhaba', username: 'Ada'}]});
    await received;
    assert.match(messages.innerHTML, /Merhaba/);
    assert.doesNotMatch(messages.innerHTML, /Henüz mesaj yok/);
    const next = poll();
    assert.match(requests[2].url, /after=42/);
    requests[2].respond({messages: []});
    await next;
    assert.match(messages.innerHTML, /Merhaba/);
});

test('a timed-out first request retries full history and restores status without a reload', async () => {
    const {meta, messages, requests, poll, timeout} = chatSession();
    messages.innerHTML = '';
    timeout();
    await flush();
    assert.match(meta.textContent, /Yeniden deneniyor/);
    assert.doesNotMatch(messages.innerHTML, /Henüz mesaj yok/);
    const retry = poll();
    assert.doesNotMatch(requests[1].url, /after=|roster=0/);
    requests[1].respond({messages: [{id: 1, body: 'Selam'}], online_users: []});
    await retry;
    assert.doesNotMatch(meta.textContent, /Yeniden deneniyor/);
    assert.match(messages.innerHTML, /Selam/);
});

test('Bootstrap modals follow the keyboard, respect zoom and detach on close', () => {
    const viewportEvents = {}, properties = {}, attributes = new Set(), events = {};
    const viewport = {
        height: 650, offsetTop: 0, scale: 1,
        addEventListener(name, fn) { viewportEvents[name] = fn; },
        removeEventListener(name, fn) {
            assert.equal(viewportEvents[name], fn);
            delete viewportEvents[name];
        }
    };
    const modal = {
        classList: {contains: name => name === 'modal'},
        style: {
            setProperty(name, value) { properties[name] = value; },
            removeProperty(name) { delete properties[name]; }
        },
        toggleAttribute(name, enabled) { enabled ? attributes.add(name) : attributes.delete(name); },
        removeAttribute(name) { attributes.delete(name); },
        addEventListener(name, fn) { events[name] = fn; }
    };
    const window = {visualViewport: viewport};
    const {listeners} = load('base.js', {}, {window});
    const open = () => listeners['shown.bs.modal'][0]({target: modal});
    open();
    assert.equal(properties['--modal-visible-height'], '650px');
    viewport.height = 285;
    viewportEvents.resize();
    assert.ok(attributes.has('data-short-viewport'));
    viewport.offsetTop = 85;
    viewportEvents.scroll();
    assert.deepEqual(properties, {'--modal-visible-height': '285px', '--modal-visible-top': '85px'});
    viewport.scale = 1.5;
    viewportEvents.resize();
    assert.deepEqual(properties, {});
    assert.equal(attributes.size, 0);
    viewport.scale = 1;
    viewportEvents.resize();
    events['hidden.bs.modal']();
    assert.deepEqual(viewportEvents, {});
    assert.deepEqual(properties, {});
    assert.equal(attributes.size, 0);
    delete window.visualViewport;
    open();
    assert.deepEqual(properties, {});
});
