"""Unit tests for the card detector. Run from tournament/detector:  python -m unittest discover -s tests
No card art is needed: the matching test draws its own made-up cards."""
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from rbdetect.camera import apply_crop
from rbdetect.cards import build_index, card_record, hf_record, is_shown, load_index, name_key
from rbdetect.config import parse_config_js
from rbdetect.match import Identification, Identifier, Thresholds, _quad_ok, accept
from rbdetect.obs import obs_auth, read_tournament_message, tournament_message


class ObsProtocol(unittest.TestCase):
    def test_auth_matches_the_protocol_docs_example(self):
        # The worked example in obs-websocket's protocol.md.
        self.assertEqual(obs_auth('supersecretpassword', 'lM1GncleQOaCu9lT1yeUZhFYnqhsLLP1G5lAGo3ixaI=',
                                  '+IxH4CnCiqpX1rM9scsNynZzbOe4KhDeYcTNS3PDaeY='),
                         '1Ct943GAT+6YQUUX47Ia/ncufilbe6+oD6lY+5kaCu4=')

    def test_spotlight_message_shape(self):
        m = tournament_message('spotlight', spotlight={'image': 'cards/x.webp', 'name': 'X'})
        self.assertEqual(m, {'rb': 'tournament', 'type': 'spotlight', 'from': 'detector',
                             'spotlight': {'image': 'cards/x.webp', 'name': 'X'}})

    def test_reads_control_state_but_not_own_or_foreign_messages(self):
        state = {'rb': 'tournament', 'type': 'state', 'from': 'control', 'state': {'games': [1, 0, 0]}}
        self.assertEqual(read_tournament_message('CustomEvent', state), state)
        self.assertIsNone(read_tournament_message('CustomEvent', tournament_message('spotlight')))
        self.assertIsNone(read_tournament_message('CustomEvent', {'rb': 'other', 'type': 'state'}))
        self.assertIsNone(read_tournament_message('SceneChanged', state))


class Config(unittest.TestCase):
    def test_parses_config_js(self):
        text = """// comment
window.RB_CONFIG = {
  obsHost: '127.0.0.1',
  obsPort: 4455,
  // obsPassword: 'old one',
  obsPassword: "p\\"w//d",
  cardHoldMs: 5000 // how long
};"""
        self.assertEqual(parse_config_js(text), {'obsHost': '127.0.0.1', 'obsPort': 4455, 'obsPassword': 'p"w//d',
                                                 'cardHoldMs': 5000})

    def test_single_quoted_escapes(self):
        self.assertEqual(parse_config_js("obsPassword: 'it\\'s'")['obsPassword'], "it's")


class Crop(unittest.TestCase):
    def test_crop_in_source_pixels_scales_with_the_screenshot(self):
        img = np.zeros((1080, 1920, 3), np.uint8)
        self.assertEqual(apply_crop(img, (340, 0, 340, 0), (1920, 1080)).shape[:2], (1080, 1240))
        half = np.zeros((540, 960, 3), np.uint8)  # a half-size screenshot of the same source
        self.assertEqual(apply_crop(half, (340, 0, 340, 0), (1920, 1080)).shape[:2], (540, 620))
        uhd = np.zeros((2160, 3840, 3), np.uint8)
        self.assertEqual(apply_crop(uhd, (680, 0, 680, 0), (3840, 2160)).shape[:2], (2160, 2480))


class Cards(unittest.TestCase):
    def test_record_and_types(self):
        c = card_record({'id': 'x', 'riftbound_id': 'OGN-011/298', 'name': 'Master Yi - Honed',
                         'classification': {'type': 'Unit', 'supertype': 'Champion'}, 'tags': ['Master Yi'],
                         'set': {'set_id': 'OGN'}, 'metadata': {'alternate_art': True}, 'media': {'image_url': 'u'}})
        self.assertEqual(c['id'], 'ogn-011_298')
        self.assertTrue(is_shown(c))
        self.assertTrue(c['alternate_art'])
        for t, sup, shown in [('Spell', '', True), ('Gear', '', True), ('Rune', '', False), ('Legend', '', False),
                              ('Battlefield', '', False), ('Unit', 'Token', False), ('', '', False)]:
            self.assertEqual(is_shown({'type': t, 'supertype': sup}), shown, (t, sup))

    def test_hugging_face_record(self):
        showcase = hf_record({'cardCode': 'rad-SP1-005', 'name': 'Ahri', 'subtitle': 'Confident', 'fullName': 'Ahri, Confident',
                              'setCode': 'rad', 'cardNumber': 'sp1-005', 'rarity': 'Showcase', 'domain': 'Calm',
                              'cardType': 'Unit', 'cardTypeLabels': ['Unit', 'Champion'],
                              'imageUrl': 'https://cmsassets.rgpub.io/x-744x1039.png'})
        self.assertEqual((showcase['id'], showcase['name'], showcase['set']), ('rad-sp1-005', 'Ahri, Confident', 'RAD'))
        self.assertEqual((showcase['type'], showcase['supertype'], showcase['domains']), ('Unit', 'Champion', ['Calm']))
        self.assertTrue(showcase['alternate_art'] and is_shown(showcase))
        alt = hf_record({'cardCode': 'unl-143a-219', 'cardNumber': '143a-219', 'rarity': 'Epic', 'cardType': 'Gear',
                         'cardTypeLabels': ['Gear'], 'name': 'X', 'imageUrl': 'u'})
        self.assertTrue(alt['alternate_art'])
        sig = hf_record({'cardCode': 'unl-182-219', 'cardNumber': '182-219', 'name': 'Curtain Call', 'cardType': 'Spell',
                         'cardTypeLabels': ['Spell', 'Signature'], 'imageUrl': 'u'})
        self.assertTrue(sig['signature'] and is_shown(sig) and not sig['alternate_art'])
        for ctype, labels in [('Rune', ['Rune', 'Basic']), ('Legend', ['Legend']), ('Battlefield', ['Battlefield']),
                              ('Unit', ['Unit', 'Token'])]:
            self.assertFalse(is_shown(hf_record({'cardCode': 'x', 'cardType': ctype, 'cardTypeLabels': labels})), ctype)
        self.assertEqual(hf_record({'cardCode': 'b', 'cardType': 'Battlefield'})['orientation'], 'landscape')

    def test_name_key(self):
        self.assertEqual(name_key("Kai'Sa - Survivor"), name_key('Kai Sa, Survivor'))


class Shapes(unittest.TestCase):
    ref = (300, 419)

    def quad(self, pts):
        return np.float32(pts).reshape(4, 1, 2)

    def test_upright_and_rotated_cards_pass(self):
        self.assertTrue(_quad_ok(self.quad([[0, 0], [300, 0], [300, 419], [0, 419]]), self.ref)[0])
        self.assertTrue(_quad_ok(self.quad([[419, 0], [419, 300], [0, 300], [0, 0]]), self.ref)[0])  # sideways
        self.assertTrue(_quad_ok(self.quad([[300, 419], [0, 419], [0, 0], [300, 0]]), self.ref)[0])  # upside down

    def test_mirrored_skewed_and_wrong_size_fail(self):
        self.assertEqual(_quad_ok(self.quad([[300, 0], [0, 0], [0, 419], [300, 419]]), self.ref)[1], 'mirrored')
        self.assertFalse(_quad_ok(self.quad([[0, 0], [300, 0], [300, 150], [0, 150]]), self.ref)[0])
        self.assertEqual(_quad_ok(self.quad([[0, 0], [300, 0], [300, 419], [0, 419]]), self.ref, 100)[1],
                         'wrong size')

    def test_accept_is_strict(self):
        th = Thresholds(min_inliers=18, min_ratio=3.0, min_coverage=0.12)
        good = Identification(card='a', inliers=30, second=5, coverage=0.4, valid_shape=True)
        self.assertTrue(accept(good, th))
        for change in ({'inliers': 17}, {'second': 11}, {'coverage': 0.05}, {'valid_shape': False}, {'card': None}):
            bad = Identification(**{**good.__dict__, **change})
            self.assertFalse(accept(bad, th), change)

    def test_two_ways_in(self):
        th = Thresholds()  # 12 matches over 20% of the card, or 20 matches over 12%
        card = lambda inliers, coverage, second=0: Identification(  # noqa: E731
            card='a', inliers=inliers, second=second, coverage=coverage, valid_shape=True)
        self.assertTrue(accept(card(12, 0.20), th))
        self.assertTrue(accept(card(20, 0.12), th))   # many matches, bunched in the art (blurry text box)
        self.assertFalse(accept(card(11, 0.40), th))
        self.assertFalse(accept(card(19, 0.15), th))
        self.assertFalse(accept(card(30, 0.11), th))
        self.assertFalse(accept(card(30, 0.30, second=11), th))  # the runner-up rule applies to both
        self.assertFalse(accept(card(25, 0.15), Thresholds(many_inliers=0)))  # the second way in can be turned off


def fake_card(seed):
    """A made-up card: random shapes and text-like marks, 744x1039."""
    rng = np.random.default_rng(seed)
    img = np.full((1039, 744, 3), rng.integers(30, 200, 3), np.uint8)
    for _ in range(60):
        c = tuple(int(x) for x in rng.integers(0, 255, 3))
        p = tuple(int(x) for x in rng.integers(0, 744, 2))
        if rng.random() < 0.5:
            cv2.circle(img, p, int(rng.integers(10, 120)), c, -1)
        else:
            q = tuple(int(x) for x in rng.integers(0, 1039, 2))
            cv2.rectangle(img, p, q, c, -1)
    for i in range(6):
        cv2.putText(img, f'Card {seed} line {i}', (40, 700 + 50 * i), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)
    return img


class Matching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.cards = [fake_card(i) for i in range(25)]
        entries = []
        for i, img in enumerate(cls.cards):
            cv2.imwrite(str(d / f'c{i}.png'), img)
            entries.append((f'c{i}', f'Card {i}', d / f'c{i}.png'))
        build_index(entries[:20], d / 'index.npz', log=lambda *_: None)  # cards 20-24 are unknown
        cls.ident = Identifier(load_index(d / 'index.npz'))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_finds_known_cards_and_never_names_unknown_ones(self):
        from rbdetect.synth import render
        rng = np.random.default_rng(3)
        right = 0
        for i in list(range(0, 20, 2)) + list(range(20, 25)):
            others = [self.cards[j] for j in rng.choice(25, 6)]
            pic, centre, _ = render(self.cards[i], others, 190, rng)
            r = self.ident.identify(pic, card_px=190, center=centre)
            if i >= 20:
                self.assertFalse(r.accepted(), f'unknown card {i} was named {r.name}')
            elif r.accepted():
                self.assertEqual(r.card, f'c{i}')
                right += 1
        self.assertGreaterEqual(right, 7)


if __name__ == '__main__':
    unittest.main()
