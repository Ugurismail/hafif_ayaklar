const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync(require('node:path').join(__dirname, '../../static/js/file_library.js'), 'utf8');
const getToken = source.match(/    function getCsrfToken\(\) \{[\s\S]*?\n    \}/)[0];
function token(meta, input, cookie) {
  return vm.runInNewContext(getToken + '\ngetCsrfToken()', {
    document: {querySelector: s => s.startsWith('meta') ? meta : input},
    getCookie: () => cookie,
  });
}
test('uses masked page token when HttpOnly hides the cookie', () => {
  assert.equal(token({content:'masked-token'}, null, null), 'masked-token');
});
test('falls back to form token without a meta tag', () => {
  assert.equal(token(null, {value:'form-token'}, null), 'form-token');
});
test('supports legacy readable cookies and detects missing tokens', () => {
  assert.equal(token(null, null, 'cookie-token'), 'cookie-token');
  assert.equal(token(null, null, null), null);
});
