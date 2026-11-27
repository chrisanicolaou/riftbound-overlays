// Card effects: an animation, with a sound, that plays over the board when a significant card is played. The overlay
// plays one when the card detector sends a card named in this list (any printing: alternate arts and reprints share
// the name). The usual card spotlight still fades in bottom right at the same time.
//
// Used by overlay.html (to play them), control.html (its Test button) and tests/tournament-effects.test.js. No DOM
// access at the top level.
//
// No effect lasts longer than 2 seconds from start to finish (CARD_EFFECT_MAX_MS): a card effect is a punctuation mark,
// not a cutscene. The tests fail an effect whose durationMs is longer, and the player cuts it off there anyway.
//
// To add an effect:
//   1. Make a folder effects/<id>/ with an effect.js (falling-star/effect.js shows how) and the sound file.
//   2. Add an entry below.
// Each entry:
//   id      the folder name under effects/
//   cards   the card names that set it off, as the detector names them (case, accents and punctuation don't matter)
//   sample  a card picture the test buttons send along with the name (cards/ is git-ignored, so it may be missing:
//           the effect still plays, only the bottom-right card doesn't show)
//   sound   the sound file in the effect's folder, played as the effect starts. Silent until the file is there.
//   volume  0 to 1, to balance effects against each other (the overall level is the overlay's slider in OBS's mixer)
//   look    which of the effect's looks plays (each effect.js lists its own); leave it out for the first one

const CARD_EFFECTS = [
  {
    id: 'falling-star',
    cards: ['Falling Star'],
    sample: 'cards/ogn-029-298.webp',
    sound: 'falling-star.mp3',
    volume: 1,
    look: 'card'
  }
];

const CARD_EFFECT_MAX_MS = 2000;

// A card name reduced to lowercase letters and digits, so "Kai’Sa", "Kai'Sa" and "KAI SA" all match.
function cardKey(name) {
  return String(name || '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ').trim();
}

// The effect for a card name, or null.
function cardEffectFor(name, list) {
  const key = cardKey(name);
  if (!key) return null;
  return (list || CARD_EFFECTS).find((e) => e.cards.some((c) => cardKey(c) === key)) || null;
}

function cardEffectById(id, list) {
  return (list || CARD_EFFECTS).find((e) => e.id === id) || null;
}
