// Unit tests for the tournament overlay's card effects: the list (tournament/effects/index.js), matching card names to
// effects, each effect's script, and the Falling Star plan. Run: node --test tests/tournament-effects.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const DIR = path.join(__dirname, '..', 'tournament');

// Runs effects/index.js in a sandbox. Its CARD_EFFECTS is a top-level const, which a vm context only reaches by name.
const box = { console };
vm.createContext(box);
vm.runInContext(fs.readFileSync(path.join(DIR, 'effects', 'index.js'), 'utf8'), box, { filename: 'tournament/effects/index.js' });
const list = structuredClone(vm.runInContext('CARD_EFFECTS', box));
const MAX_MS = vm.runInContext('CARD_EFFECT_MAX_MS', box);
const fx = {};
for (const name of ['cardKey', 'cardEffectFor', 'cardEffectById']) fx[name] = (...args) => structuredClone(box[name](...args));

// Runs an effect's script with a stand-in defineCardEffect and returns what it registered.
function loadEffect(id) {
  const defs = {};
  const sandbox = { console, defineCardEffect: (name, def) => { defs[name] = def; } };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(DIR, 'effects', id, 'effect.js'), 'utf8'), sandbox, { filename: `tournament/effects/${id}/effect.js` });
  return defs;
}

// A seeded random number generator (mulberry32), so a failing plan can be reproduced.
function seeded(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

test('card names match whatever the case, accents and punctuation', () => {
  assert.equal(fx.cardKey("Kai’Sa, Survivor"), 'kai sa survivor');
  assert.equal(fx.cardKey("KAI'SA SURVIVOR"), 'kai sa survivor');
  assert.equal(fx.cardKey('Pokémon'), 'pokemon');
  assert.equal(fx.cardEffectFor('falling star').id, 'falling-star');
  assert.equal(fx.cardEffectFor('  Falling   Star ').id, 'falling-star');
  assert.equal(fx.cardEffectFor('Falling Comet'), null);
  assert.equal(fx.cardEffectFor(''), null);
  assert.equal(fx.cardEffectFor(undefined), null);
});

test('every effect in the list has its folder, a script and sensible settings', () => {
  const ids = new Set();
  const names = new Map();
  for (const e of list) {
    assert.match(e.id, /^[a-z0-9-]+$/, `${e.id}: ids are folder names`);
    assert.ok(!ids.has(e.id), `${e.id} is listed twice`);
    ids.add(e.id);
    assert.ok(fs.existsSync(path.join(DIR, 'effects', e.id, 'effect.js')), `effects/${e.id}/effect.js is missing`);
    assert.ok(Array.isArray(e.cards) && e.cards.length > 0, `${e.id} needs at least one card name`);
    for (const c of e.cards) {
      const key = fx.cardKey(c);
      assert.ok(!names.has(key), `"${c}" sets off both ${names.get(key)} and ${e.id}`);
      names.set(key, e.id);
    }
    if (e.sound) assert.match(e.sound, /^[^/\\]+\.(mp3|ogg|wav|m4a)$/, `${e.id}: sound is a file name in its folder`);
    if (e.volume !== undefined) assert.ok(e.volume >= 0 && e.volume <= 1, `${e.id}: volume is 0 to 1`);
    if (e.sample) assert.match(e.sample, /^cards\//, `${e.id}: sample is a picture in cards/`);
  }
});

test('every effect registers itself, with a duration and the look the list asks for', () => {
  for (const e of list) {
    const def = loadEffect(e.id)[e.id];
    assert.ok(def, `effects/${e.id}/effect.js doesn't call defineCardEffect('${e.id}', ...)`);
    assert.equal(typeof def.play, 'function');
    assert.ok(def.durationMs > 0, `${e.id}: durationMs is missing`);
    if (e.look) assert.ok(def.looks && e.look in def.looks, `${e.id}: no look called "${e.look}"`);
  }
});

test('no effect lasts longer than 2 seconds, start to finish', () => {
  assert.equal(MAX_MS, 2000, 'the limit is 2 s (see effects/index.js)');
  for (const e of list) {
    const def = loadEffect(e.id)[e.id];
    assert.ok(def.durationMs <= MAX_MS, `${e.id} lasts ${def.durationMs} ms: card effects are over in 2 s`);
  }
});

const cardsJson = path.join(DIR, 'cards', 'cards.json');
test('the listed card names are real cards (needs cards/cards.json)', { skip: !fs.existsSync(cardsJson) && 'no cards/cards.json' }, () => {
  const known = new Set(JSON.parse(fs.readFileSync(cardsJson, 'utf8')).map((c) => fx.cardKey(c.name)));
  for (const e of list) for (const c of e.cards) assert.ok(known.has(fx.cardKey(c)), `${e.id}: no card called "${c}"`);
});

test('Falling Star: two strikes, one on each half of the board, clear of the edges and the score bar', () => {
  const def = loadEffect('falling-star')['falling-star'];
  const W = 1240;
  const H = 1080;
  for (let seed = 1; seed <= 300; seed++) {
    const p = def.plan(seeded(seed), W, H);
    assert.equal(p.strikes.length, 2);
    assert.deepEqual(p.strikes.map((s) => s.at), def.strikesMs);
    const xs = p.strikes.map((s) => s.x).sort((a, b) => a - b);
    assert.ok(xs[0] < W / 2 && xs[1] > W / 2, `seed ${seed}: both strikes on one half`);
    for (const s of p.strikes) {
      assert.ok(s.x >= 0.15 * W && s.x <= 0.85 * W, `seed ${seed}: strike x ${s.x}`);
      assert.ok(s.y >= 0.3 * H && s.y <= 0.75 * H, `seed ${seed}: strike y ${s.y}`);
      assert.ok(s.sx < s.x && s.sy < s.y, `seed ${seed}: strikes come in from the top left`);
    }
  }
});

test('Falling Star: everything has finished before the effect ends', () => {
  const def = loadEffect('falling-star')['falling-star'];
  for (let seed = 1; seed <= 300; seed++) {
    const p = def.plan(seeded(seed), 1240, 1080);
    for (const m of p.shooting) {
      assert.ok(m.t0 >= 0, `seed ${seed}: shooting star starts before the effect`);
      assert.ok(m.t0 + m.life < def.durationMs, `seed ${seed}: shooting star still burning at ${m.t0 + m.life} ms`);
    }
    for (const s of p.strikes) {
      assert.ok(s.at - 320 >= 0, `seed ${seed}: strike at ${s.at} would start before the effect`);
      const last = Math.max(
        ...s.sparkles.map((x) => x.t + x.life),
        ...s.sparks.map((x) => s.at + x.life),
        ...s.embers.map((x) => s.at + x.delay + x.life),
        s.at + def.glowMs // the glow where it landed
      );
      assert.ok(last < def.durationMs, `seed ${seed}: strike at ${s.at} still showing at ${last} ms`);
    }
  }
});

test('Falling Star: the same random numbers give the same shower', () => {
  const def = loadEffect('falling-star')['falling-star'];
  assert.deepEqual(structuredClone(def.plan(seeded(7), 1240, 1080)), structuredClone(def.plan(seeded(7), 1240, 1080)));
});
