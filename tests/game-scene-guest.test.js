// Unit tests for game-scene's !guest chat command, which sets the guest camera's name tag in the duo layout.
// Run: node --test tests/game-scene-guest.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const load = require('./load-widget');

const g = load('game-scene');
const fields = { guestName: 'willwin' };

test('!guest sets the guest name', () => {
  assert.equal(g.guestCommand('!guest Priya K'), 'Priya K');
  assert.equal(g.guestCommand('!GUEST   mulligan_enjoyer  '), 'mulligan_enjoyer');
  assert.equal(g.guestCommand(`!guest ${'x'.repeat(40)}`), 'x'.repeat(24));
});
test('!guest on its own goes back to the setting', () => assert.equal(g.guestCommand('!guest'), ''));
test('other messages are not guest names', () => {
  for (const text of ['!guests foo', '!title foo', 'guest foo']) assert.equal(g.guestCommand(text), null, text);
});
test('a saved guest name wins over the setting', () => {
  assert.equal(g.guestToShow({ guest: 'Priya K' }, fields), 'Priya K');
  assert.equal(g.guestToShow({ guest: '' }, fields), 'willwin');
  assert.equal(g.guestToShow(null, fields), 'willwin');
  assert.equal(g.guestToShow({ guest: 5 }, fields), 'willwin');
  assert.equal(g.guestToShow(null, {}), '');
});
