const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const template = readFileSync(join(__dirname, '../../core/templates/core/saved_collections.html'), 'utf8');
const script = template.split('<script>')[1].split('</script>')[0]
  .replace('{% url "update_saved_item_collections" 0 %}', '/collections/saved-item/0/update/');

function fixture(fetch) {
  const badges = {
    children: [], replaceChildren() { this.children = []; },
    appendChild(el) { this.children.push(el); },
  };
  const card = {dataset: {collectionIds: '3'}, querySelector: () => badges};
  const button = {
    dataset: {savedItemId: '12', savedItemLabel: 'Başlık'},
    closest: () => card, addEventListener(_, handler) { this.open = handler; },
  };
  const choices = [{value: '3'}, {value: '4'}];
  const save = {disabled: false};
  const form = {
    querySelectorAll: () => choices, querySelector: () => save,
    addEventListener(_, handler) { this.submit = () => handler({preventDefault() {}}); },
  };
  const elements = {savedCollectionAssignForm: form, savedCollectionAssignModal: {},
    savedCollectionAssignItemId: {}, savedCollectionAssignLabel: {}, savedCollectionError: {}};
  const document = {
    getElementById: id => elements[id], createElement: () => ({}),
    querySelector: () => card,
    querySelectorAll: selector => selector === '.manage-collections-btn' ? [button] : [],
    addEventListener: (_, handler) => handler(),
  };
  let visible = false;
  const bootstrap = {Modal: class { show() { visible = true; } hide() { visible = false; } }};
  vm.runInNewContext(script, {document, bootstrap, fetch, FormData: class {}});
  button.open();
  return {form, card, badges, choices, save, error: elements.savedCollectionError, visible: () => visible};
}

test('collection names remain plain text and a double tap makes one request', async () => {
  const requests = [];
  const ui = fixture(async url => {
    requests.push(url);
    return {ok: true, json: async () => ({collections: [{id: 4, name: 'A <b> & B'}]})};
  });
  assert.deepEqual(ui.choices.map(c => c.checked), [true, false]);
  await Promise.all([ui.form.submit(), ui.form.submit()]);
  assert.deepEqual(requests, ['/collections/saved-item/12/update/']);
  assert.equal(ui.card.dataset.collectionIds, '4');
  assert.equal(ui.badges.children[0].textContent, 'A <b> & B');
  assert.equal(ui.visible(), false);
});

test('a failed save keeps the selection and a retry can clear the final badge', async () => {
  let attempts = 0;
  const ui = fixture(async () => {
    if (++attempts === 1) throw new Error('offline');
    if (attempts === 2) return {ok: false, json: async () => ({error: 'Hata'})};
    return {ok: true, json: async () => ({collections: []})};
  });
  ui.choices[0].checked = false;
  for (let attempt = 1; attempt <= 2; attempt++) {
    await ui.form.submit();
    assert.ok(ui.error.textContent);
    assert.equal(ui.save.disabled, false);
    assert.equal(ui.choices[0].checked, false);
    assert.equal(ui.visible(), true);
    assert.equal(ui.card.dataset.collectionIds, '3');
  }
  await ui.form.submit();
  assert.equal(ui.visible(), false);
  assert.equal(ui.card.dataset.collectionIds, '');
  assert.match(ui.badges.children[0].textContent, /eklenmedi/);
});
