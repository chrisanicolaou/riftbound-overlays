"""Board tracker tests on made-up boards: a textured mat, made-up cards, plain-coloured decks, and a hand that
passes over the board whenever something changes. Run from tournament/detector:
    .venv\\Scripts\\python.exe -m unittest discover -s tests
"""
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from rbdetect.board import Settings, Tracker, find_stacks, quad_sides, trash_columns
from rbdetect.cards import build_index, load_index
from rbdetect.detect import reset_reason
from rbdetect.match import Identifier, Thresholds
from test_detector import fake_card

W, H = 960, 760
CARD = 130        # a card's short side on the made-up board, in pixels
STEP = 0.5        # seconds between frames (2 frames a second, as live)

# Made-up cards: id -> (type, supertype). c13 and c14 are left out of the index (unknown cards).
TYPES = {0: ('Unit', ''), 1: ('Unit', ''), 2: ('Unit', ''), 3: ('Spell', ''), 4: ('Gear', ''), 5: ('Unit', ''),
         6: ('Spell', ''), 7: ('Rune', 'Basic'), 8: ('Legend', ''), 9: ('Unit', 'Champion'),
         10: ('Unit', 'Champion'), 11: ('Battlefield', ''), 12: ('Unit', 'Token'), 13: ('Unit', ''), 14: ('Spell', '')}


def mat(seed=7):
    """A playmat-like background: colour blobs with fine texture and some lines, nothing card-like."""
    rng = np.random.default_rng(seed)
    low = cv2.resize(rng.integers(50, 190, (12, 16, 3)).astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)
    fine = cv2.resize(rng.normal(0, 28, (H // 6, W // 6, 3)).astype(np.float32), (W, H),
                      interpolation=cv2.INTER_CUBIC)
    img = np.clip(low + fine, 0, 255).astype(np.uint8)
    for _ in range(25):
        p, q = tuple(int(v) for v in rng.integers(0, W, 2)), tuple(int(v) for v in rng.integers(0, H, 2))
        cv2.line(img, (p[0], p[1] % H), (q[0], q[1] % H), tuple(int(v) for v in rng.integers(0, 255, 3)), 2)
    return cv2.GaussianBlur(img, (0, 0), 1.0)


def paste(canvas, img, cx, cy, short, angle):
    """Pastes a card image centred at (cx, cy), `short` pixels wide, turned by `angle` degrees."""
    h, w = img.shape[:2]
    s = short / w
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, s)
    M[:, 2] += (cx - w / 2, cy - h / 2)
    warped = cv2.warpAffine(img, M, (canvas.shape[1], canvas.shape[0]), flags=cv2.INTER_AREA)
    mask = cv2.warpAffine(np.full((h, w), 255, np.uint8), M, (canvas.shape[1], canvas.shape[0]))
    m = (mask.astype(np.float32) / 255)[..., None]
    canvas[:] = (canvas * (1 - m) + warped * m).astype(np.uint8)


def deck(canvas, cx, cy, colour):
    """A plain-sleeved deck: a block of colour a little bigger than a card, with a darker edge."""
    w, h = int(CARD * 1.05), int(CARD * 1.05 * 1.39)
    x0, y0 = int(cx - w / 2), int(cy - h / 2)
    cv2.rectangle(canvas, (x0 - 3, y0 - 3), (x0 + w + 3, y0 + h + 3), tuple(int(c * 0.6) for c in colour), -1)
    cv2.rectangle(canvas, (x0, y0), (x0 + w, y0 + h), colour, -1)


class Scene:
    """What's on the made-up board: cards [(id, cx, cy, angle, size factor)], decks [(cx, cy, colour)]."""

    def __init__(self, cards_img):
        self.cards_img = cards_img
        self.base = mat()
        self.cards = []
        self.decks = []

    def picture(self, hand=None):
        img = self.base.copy()
        for cx, cy, colour in self.decks:
            deck(img, cx, cy, colour)
        for cid, cx, cy, angle, f in self.cards:
            paste(img, self.cards_img[cid], cx, cy, CARD * f, angle)
        if hand:
            cv2.ellipse(img, hand, (int(CARD * 1.1), int(CARD * 0.8)), 30, 0, 360, (120, 150, 210), -1)
        return img


class TrackerScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.imgs = [fake_card(100 + i) for i in range(15)]
        entries = []
        for i, img in enumerate(cls.imgs):
            cv2.imwrite(str(d / f'c{i}.png'), img)
            entries.append((f'c{i}', f'Card {i}', d / f'c{i}.png'))
        build_index(entries[:13], d / 'index.npz', log=lambda *_: None)
        cls.ident = Identifier(load_index(d / 'index.npz'))
        cls.records = {f'c{i}': {'id': f'c{i}', 'name': f'Card {i}', 'type': t, 'supertype': sup,
                                 'image': f'cards/c{i}.webp'} for i, (t, sup) in TYPES.items()}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.scene = Scene(self.imgs)
        # The made-up board is shorter than the real one (5.8 card lengths tall, not 6.9), so its outer columns are
        # shallower: 0.6 card lengths (109 px), up to 1 card length to cover a deck or legend.
        self.settings = Settings(card_px=CARD, trash_column=0.6, trash_column_max=1.0)
        self.tracker = Tracker(self.ident, self.records, self.settings)
        self.t = 0.0
        self.events = []

    def frames(self, n=4, hand=None):
        for i in range(n):
            self.events += self.tracker.process(self.scene.picture(hand if i == 0 else None), self.t)
            self.t += STEP

    def start(self):
        self.frames(4)
        self.assertTrue(self.tracker.started)
        while self.t <= self.tracker.quiet_until:  # past the few seconds after the start when nothing is shown
            self.frames(1)

    def play(self, cid, cx, cy, angle=0, f=1.0):
        """A hand comes over (cx, cy), leaves the card there, and goes."""
        self.scene.cards.append((cid, cx, cy, angle, f))
        self.frames(1, hand=(cx, cy))
        self.frames(5)

    def move(self, cid, cx, cy, angle=0):
        i = next(i for i, c in enumerate(self.scene.cards) if c[0] == cid)
        old = self.scene.cards[i]
        self.scene.cards[i] = (cid, cx, cy, angle, old[4])
        self.frames(1, hand=(int((old[1] + cx) / 2), int((old[2] + cy) / 2)))
        self.frames(5)

    def shown(self):
        return [e.card['id'] for e in self.events if e.kind == 'shown']

    def why_not(self, cid):
        return [e.text for e in self.events if e.kind == 'not-shown' and e.card and e.card['id'] == cid]

    # ---- Scenarios ---------------------------------------------------------------------------------------------

    def test_a_played_card_is_shown_once_even_when_moved_or_turned(self):
        self.start()
        self.play(0, 480, 380)
        self.assertEqual(self.shown(), ['c0'])
        self.move(0, 480, 560)
        self.move(0, 480, 560, angle=90)  # exhausted
        self.assertEqual(self.shown(), ['c0'])
        self.play(4, 650, 300)
        self.assertEqual(self.shown(), ['c0', 'c4'])

    def test_cards_already_on_the_board_at_the_start_are_not_shown(self):
        self.scene.cards += [(0, 400, 300, 0, 1.0), (11, 480, 560, 90, 1.0)]
        self.start()
        self.assertEqual(self.shown(), [])
        self.assertEqual({c.card_id for c in self.tracker.list}, {'c0', 'c11'})
        self.move(0, 600, 300)
        self.assertEqual(self.shown(), [])

    def test_runes_legends_battlefields_and_tokens_are_not_shown(self):
        self.start()
        for i, (cid, x) in enumerate(((7, 300), (8, 480), (12, 660))):
            self.play(cid, x, 250 + 250 * (i % 2))
        self.assertEqual(self.shown(), [])
        self.assertTrue(self.why_not('c7') and self.why_not('c8') and self.why_not('c12'))

    def test_unknown_cards_are_not_shown(self):
        self.start()
        self.play(13, 480, 380)
        self.play(14, 300, 380)
        self.assertEqual(self.shown(), [])

    def test_a_card_first_seen_on_a_trash_pile_is_never_shown(self):
        self.scene.decks = [(240, 110, (200, 70, 230)), (120, 640, (60, 160, 60)),
                            (W - 120, 110, (230, 120, 40))]
        self.start()
        top_left = self.tracker.trash[0]
        self.assertAlmostEqual(top_left[3], CARD * 1.39, delta=1)  # deepened from 109 px towards the deck, to the cap
        self.play(3, 90, 110)          # straight onto the trash beside the left deck
        self.play(6, W - 260, 110)     # and beside the right deck
        self.assertEqual(self.shown(), [])
        self.assertIn('trash', ' '.join(self.why_not('c3') + self.why_not('c6')))
        self.play(5, 480, 380)         # the middle of the board is as usual
        self.assertEqual(self.shown(), ['c5'])

    def test_a_trash_pile_in_the_legends_column_with_no_deck_there(self):
        # Like the right player in the dry run: decks along one edge, trash in the corner of the legend's column.
        self.settings.trash_column = 0.3                # a shallow column, so only the legend deepens it
        self.scene.cards.append((8, 800, 95, 90, 1.0))  # the right player's legend, sideways, reaching y=160
        self.start()
        right_top, left_top = self.tracker.trash[2], self.tracker.trash[0]
        self.assertGreater(right_top[3], 160)           # covers the legend's column
        self.assertLess(left_top[3], 60)                # no legend or deck on the left: just the 0.3 card lengths
        self.play(6, 620, 100, angle=90)                # straight onto the trash, in the legend's column
        self.assertEqual(self.shown(), [])
        self.assertIn('trash', ' '.join(self.why_not('c6')))

    def test_a_card_played_in_the_middle_then_trashed_is_shown_once(self):
        self.scene.decks = [(240, 110, (200, 70, 230))]
        self.start()
        self.play(3, 480, 380)
        self.move(3, 90, 110)
        self.assertEqual(self.shown(), ['c3'])

    def test_the_first_champion_on_each_side_is_the_chosen_one(self):
        self.start()
        self.play(9, 250, 500)         # left player's chosen champion
        self.play(10, 700, 500)        # right player's
        self.assertEqual(self.shown(), [])
        self.play(10, 300, 250)        # another champion on the left: shown
        self.assertEqual(self.shown(), ['c10'])

    def name_cards(self, **names):
        """Gives made-up cards real names and tags (c9='Rengar, Trophy Hunter'), for this test's tracker only."""
        self.tracker.cards = {k: dict(v) for k, v in self.records.items()}
        for cid, name in names.items():
            self.tracker.cards[cid]['name'] = name
            self.tracker.cards[cid]['tags'] = [name.split(',')[0]]

    def test_with_legends_known_only_the_legends_champion_is_the_chosen_one(self):
        # Like the test game: a Nidalee in a Rengar deck was played before Rengar was seen, and was hidden.
        self.name_cards(c9='Rengar, Trophy Hunter', c10='Nidalee, Cat Form')
        self.tracker.set_legends(["Kai'Sa", 'Rengar'])
        self.start()
        self.play(10, 700, 500)        # Nidalee from the hand: not the chosen champion
        self.assertEqual(self.shown(), ['c10'])
        self.play(9, 760, 120)         # Rengar in its zone, in the outer column: the chosen champion, not trash
        self.assertEqual(self.shown(), ['c10'])
        self.assertIn('chosen champion', ' '.join(self.why_not('c9')))
        self.play(9, 600, 380)         # a second Rengar
        self.assertEqual(self.shown(), ['c10', 'c9'])

    def test_the_chosen_champion_is_counted_by_champion_not_by_side(self):
        # Like the dry run: Kai'Sa's chosen champion was on the left, and a second Kai'Sa was played in the right half.
        self.name_cards(c9="Kai'Sa, Survivor")
        self.tracker.set_legends(["Kai'Sa", 'Rengar'])
        self.start()
        self.play(9, 250, 500)
        self.play(9, 700, 380)
        self.assertEqual(self.shown(), ['c9'])

    def test_two_players_with_the_same_legend_have_a_chosen_champion_each(self):
        self.name_cards(c9="Kai'Sa, Survivor")
        self.tracker.set_legends(["Kai'Sa", "Kai'Sa"])
        self.start()
        self.play(9, 250, 500)
        self.play(9, 700, 500)
        self.assertEqual(self.shown(), [])
        self.play(9, 480, 380)
        self.assertEqual(self.shown(), ['c9'])

    def test_a_legend_card_on_the_board_names_the_chosen_champion(self):
        # No legends in the control panel: the legend card seen on the board says whose champion is the chosen one.
        self.name_cards(c8='Pridestalker', c9='Rengar, Trophy Hunter', c10='Nidalee, Cat Form')
        self.tracker.cards['c8']['tags'] = ['Rengar']
        self.scene.cards.append((8, 760, 330, 0, 1.0))
        self.start()
        self.play(10, 650, 500)
        self.play(9, 760, 120)
        self.assertEqual(self.shown(), ['c10'])

    def test_a_card_nearly_named_beside_a_named_card_is_looked_at_again(self):
        # Like Grim Apothecary laid down beside a Noxus Hopeful in the dry run: one look named the card that was
        # nudged, and only nearly named the new one beside it. The new one is looked at again, and shown.
        self.start()
        self.play(0, 380, 380)
        real, weak = self.tracker._name_cards, [1]

        def first_look_weak(frame, windows, near_misses=None):
            found = real(frame, windows, near_misses)
            if weak[0] and any(i.card == 'c1' for i, _ in found):
                weak[0] = 0
                if near_misses is not None:
                    near_misses += [(i, q) for i, q in found if i.card == 'c1']
                return [(i, q) for i, q in found if i.card != 'c1']
            return found

        self.tracker._name_cards = first_look_weak
        self.scene.cards[0] = (0, 420, 380, 0, 1.0)                  # the card already there, nudged...
        self.scene.cards.append((1, int(420 + CARD * 0.95), 400, 0, 1.0))  # ...as the new one goes down against it
        self.frames(1, hand=(470, 380))
        self.frames(6)
        self.assertEqual(weak, [0])
        self.assertEqual(self.shown(), ['c0', 'c1'])

    def test_a_second_copy_is_shown_while_the_first_stays_put(self):
        self.start()
        self.play(1, 300, 380)
        self.play(1, 620, 380)
        self.assertEqual(self.shown(), ['c1', 'c1'])

    def glimpse(self, cid, cx, cy):
        """Plays a card the matcher can only nearly name (its bar is out of reach for a moment)."""
        strict = self.settings.thresholds
        self.settings.thresholds = Thresholds(min_inliers=10_000, many_inliers=10_000)
        self.play(cid, cx, cy)
        self.frames(4)  # its retries run out too
        self.settings.thresholds = strict
        self.assertTrue(any(c.status == 'glimpse' and c.card_id == f'c{cid}' for c in self.tracker.list))

    def test_a_card_missed_when_played_is_not_shown_late_when_it_moves(self):
        self.start()
        self.glimpse(0, 480, 380)
        self.frames(16)                # some time later...
        self.move(0, 480, 560)         # ...it moves and is named: too late to show
        self.assertEqual(self.shown(), [])
        self.assertIn('missed when it was played', ' '.join(self.why_not('c0')))

    def test_a_card_glimpsed_then_named_after_a_nudge_is_shown(self):
        self.start()
        self.glimpse(0, 480, 380)
        self.move(0, 490, 410)         # nudged a few seconds after it landed, and named
        self.assertEqual(self.shown(), ['c0'])

    def test_a_card_held_up_over_the_board_is_not_shown(self):
        self.start()
        self.play(2, 480, 380, f=1.45)
        self.assertEqual(self.shown(), [])

    def test_after_a_reset_the_last_games_cards_are_not_shown_while_cleared(self):
        self.start()
        self.play(0, 480, 380)
        self.tracker.reset(self.t, 'Game recorded')
        self.move(0, 250, 600)         # gathered up while clearing the board
        self.assertEqual(self.shown(), ['c0'])
        self.assertTrue(self.why_not('c0'))
        self.play(9, 250, 250)         # the next game's chosen champion
        self.assertEqual(self.shown(), ['c0'])


class TrashColumnsOnTheRealBoard(unittest.TestCase):
    """The default trash zones against positions from the two real recordings (1240x1080 board, cards 112 px)."""
    zones = trash_columns(1240, 1080, 112, Settings())

    def inside(self, x, y):
        return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in self.zones)

    def test_trash_piles_are_in_a_zone(self):
        for where in ((155, 130),    # first recording: Falling Star beside the left player's main deck
                      (247, 117),    # dry run: the left player's trash beside the main deck
                      (1107, 84)):   # dry run: the right player's trash, in the corner of the legend's column
            self.assertTrue(self.inside(*where), where)

    def test_cards_played_in_the_middle_are_not(self):
        played = [(347, 532), (362, 589), (430, 643),                                 # first recording
                  (828, 554), (359, 484), (862, 383), (383, 516), (893, 606), (890, 405), (427, 371), (427, 576),
                  (837, 544), (478, 322), (466, 542), (419, 552), (873, 674), (865, 454),  # dry run, shown
                  (489, 642), (866, 494), (459, 534), (862, 552), (412, 618)]           # dry run, missed
        for where in played:
            self.assertFalse(self.inside(*where), where)


class Stacks(unittest.TestCase):
    def test_plain_decks_are_found_and_plain_patches_of_mat_are_not(self):
        img = mat()
        deck(img, 200, 200, (200, 70, 230))
        deck(img, 700, 500, (40, 40, 40))
        # a plain patch of mat art that fades into its surroundings, like the one in the test recording
        soft = np.zeros((H, W), np.float32)
        cv2.rectangle(soft, (360, 410), (360 + CARD + 80, 410 + int(CARD * 1.39) + 80), 1.0, -1)
        soft = cv2.GaussianBlur(soft, (0, 0), 30)[..., None]
        colour = img[480:560, 420:500].reshape(-1, 3).mean(axis=0)
        img = (img * (1 - soft) + colour * soft).astype(np.uint8)
        k = 320 / W
        small = cv2.resize(img, (320, round(H * k)), interpolation=cv2.INTER_AREA)
        found = find_stacks(small, CARD * k)
        centres = sorted((round(cx / k), round(cy / k)) for cx, cy, *_ in found)
        self.assertEqual(len(centres), 2, centres)
        self.assertLess(np.hypot(centres[0][0] - 200, centres[0][1] - 200), 20)
        self.assertLess(np.hypot(centres[1][0] - 700, centres[1][1] - 500), 20)

    def test_quad_sides(self):
        self.assertEqual(quad_sides([[0, 0], [100, 0], [100, 140], [0, 140]]), (100, 140))


class Resets(unittest.TestCase):
    def test_game_recorded_and_new_match(self):
        s = lambda games: {'games': games}  # noqa: E731
        self.assertIsNone(reset_reason(None, s([0, 0, 0])))
        self.assertEqual(reset_reason(s([0, 0, 0]), s([1, 0, 0])), 'Game recorded')
        self.assertEqual(reset_reason(s([1, 0, 0]), s([1, 2, 0])), 'Game recorded')
        self.assertEqual(reset_reason(s([1, 2, 0]), s([0, 0, 0])), 'New match')
        self.assertIsNone(reset_reason(s([1, 0, 0]), s([2, 0, 0])))  # a result fixed by hand
        self.assertIsNone(reset_reason(s([1, 0, 0]), {'games': [1, 0, 0], 'round': 'Top 8'}))


if __name__ == '__main__':
    unittest.main()
