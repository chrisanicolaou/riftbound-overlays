"""Identifying a card in a picture of the board.

1. SIFT features in the picture are matched to every reference card's features at once (one FLANN index).
2. A match only counts if it's clearly closer than the nearest feature of a card with a *different name* (Lowe's
   ratio test, by name). Features every card shares (frames, cost gems, text) fail this and drop out, while reprints
   and alt arts of the same card don't compete with each other.
3. The cards with the most matches are checked geometrically: their matches must line up as one flat card
   (a homography, found with RANSAC), and that card's outline must be card-shaped, the right size, not mirrored, and
   cover `center` if one is given (so a neighbouring card can't be mistaken for the new one).

`identify` reports the evidence for the best card in a picture, `identify_all` for every card in it (the board
tracker looks at a patch of board that may hold several). `accept` decides with strict thresholds. Anything uncertain
is not shown.
"""
from collections import defaultdict
from dataclasses import dataclass, field

import cv2
import numpy as np

from .cards import REF_SHORT_SIDE, make_clahe, name_key

QUERY_SCALE_TO = REF_SHORT_SIDE   # small cards are upscaled so they're about the reference size
MAX_UPSCALE = 3.0
K = 8                             # neighbours looked up per feature
RATIO = 0.8                       # Lowe's ratio, against the nearest feature of another name
MIN_MATCHES = 6                   # a card needs this many matches to be checked geometrically
VERIFY_TOP = 6                    # how many cards are checked geometrically (identify)
VERIFY_TOP_ALL = 10               # ...and in identify_all, where a picture may hold several cards
RANSAC_FRACTION = 0.02            # RANSAC tolerance, as a fraction of the card's short side


@dataclass
class Thresholds:
    # Chosen on the two 1080p recordings and the synthetic test with all 1,407 cards (see the detector README,
    # "Choosing the thresholds"). Across 7,000+ card-shaped candidates in real footage and 1,800 synthetic pictures,
    # no card-shaped, table-sized candidate ever had a wrong name, at any number of matches: the geometry (one flat
    # card of the right size) and the runner-up ratio do most of the work. These thresholds keep a margin on top.
    min_inliers: int = 12          # matches that line up as one card
    min_ratio: float = 3.0         # ...and this many times as many as any other name in the same spot
    min_coverage: float = 0.20     # the matches must spread over this fraction of the card
    # A second way in: more matches, spread over less of the card. At 1080p a card's text box is often too blurry to
    # match, so the matches sit in the art (First Mate: 26-35 matches over 20-25%). 0 turns it off.
    many_inliers: int = 20
    many_coverage: float = 0.12


@dataclass
class Identification:
    card: str = None               # best card's id (any validity), or None
    name: str = ''
    inliers: int = 0
    second: int = 0                # inliers of the best card with another name
    coverage: float = 0.0
    quad: np.ndarray = None        # the card's corners in the picture
    valid_shape: bool = False
    keypoints: int = 0
    reason: str = ''
    candidates: list = field(default_factory=list)

    def accepted(self, th=Thresholds()):
        return accept(self, th)


def accept(ident, th=Thresholds()):
    if ident.card is None or not ident.valid_shape or ident.inliers < th.min_ratio * max(ident.second, 1):
        return False
    if ident.inliers >= th.min_inliers and ident.coverage >= th.min_coverage:
        return True
    return bool(th.many_inliers) and ident.inliers >= th.many_inliers and ident.coverage >= th.many_coverage


def _quad_ok(quad, ref_size, expect_short=None):
    """Card-shaped: convex, not mirrored, roughly the reference's aspect ratio, and the expected size."""
    q = quad.reshape(4, 2).astype(np.float64)
    edges = np.roll(q, -1, axis=0) - q
    cross = edges[:, 0] * np.roll(edges, -1, axis=0)[:, 1] - edges[:, 1] * np.roll(edges, -1, axis=0)[:, 0]
    if not (np.all(cross > 0) or np.all(cross < 0)):
        return False, 'not convex'
    if np.all(cross < 0):  # reference corners go clockwise in image coordinates (positive cross); a mirror flips it
        return False, 'mirrored'
    lens = np.linalg.norm(edges, axis=1)
    if lens.min() < 4:
        return False, 'too small'
    if not (0.6 < lens[0] / lens[2] < 1.67 and 0.6 < lens[1] / lens[3] < 1.67):
        return False, 'too skewed'
    w, h = ref_size
    aspect = ((lens[0] + lens[2]) / (lens[1] + lens[3])) / (w / h)
    if not 0.7 < aspect < 1.43:
        return False, 'wrong aspect'
    if expect_short:
        short = min(lens[0] + lens[2], lens[1] + lens[3]) / 2
        if not 0.6 < short / expect_short < 1.6:
            return False, 'wrong size'
    return True, ''


class Identifier:
    def __init__(self, index):
        self.ids = [str(x) for x in index['ids']]
        self.names = [str(x) for x in index['names']]
        self.sizes = index['sizes']
        self.xy = index['xy']
        self.owner = index['owner']
        groups = {}
        card_group = np.array([groups.setdefault(name_key(n), len(groups)) for n in self.names], np.int32)
        self.feat_group = card_group[self.owner]
        self.sift = cv2.SIFT_create()
        self.clahe = make_clahe()
        self.matcher = cv2.FlannBasedMatcher({'algorithm': 1, 'trees': 4}, {'checks': 64})
        self.matcher.add([index['des'].astype(np.float32)])
        self.matcher.train()

    def identify(self, bgr, card_px=None, center=None):
        """bgr: a picture around one card. card_px: the card's expected short side in this picture, if known.
        center: (x, y) the card must cover, if known."""
        res = Identification()
        order, res.keypoints, res.reason = self._evidence(bgr, card_px, center, VERIFY_TOP)
        res.candidates = list(order)
        if not order:
            res.reason = res.reason or 'no candidate'
            return res
        best = order[0]
        res.card, res.name, res.inliers = best['card'], best['name'], best['inliers']
        res.coverage, res.quad, res.valid_shape = best['coverage'], best['quad'], best['ok']
        res.second = _runner_up(best, order)
        res.reason = best['why'] if not best['ok'] else ''
        return res

    def identify_all(self, bgr, card_px=None):
        """Every card-shaped card found in the picture, most lined-up matches first: one Identification per name,
        each with its own runner-up (the strongest other name's lined-up matches inside its outline). Use `accept`
        on each, as for `identify`."""
        order, n_kps, _ = self._evidence(bgr, card_px, None, VERIFY_TOP_ALL)
        out = []
        for c in order:
            if not c['ok']:
                continue
            out.append(Identification(card=c['card'], name=c['name'], inliers=c['inliers'], second=_runner_up(c, order),
                                      coverage=c['coverage'], quad=c['quad'], valid_shape=True, keypoints=n_kps,
                                      candidates=[c]))
        return out

    def _evidence(self, bgr, card_px, center, top):
        """The best candidate of each name (any validity), best first; the picture's keypoint count; a reason if
        there was nothing to check."""
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
        scale = 1.0
        if card_px:
            scale = float(np.clip(QUERY_SCALE_TO / card_px, 1.0, MAX_UPSCALE))
        if scale != 1.0:
            gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        kps, des = self.sift.detectAndCompute(self.clahe.apply(gray), None)
        if des is None or len(kps) < MIN_MATCHES:
            return [], len(kps), 'no detail'
        qxy = np.array([k.pt for k in kps], np.float32)

        per_card = defaultdict(dict)  # card -> {query feature: ref feature}
        for qi, ms in enumerate(self.matcher.knnMatch(des, k=K)):
            if not ms:
                continue
            g1 = self.feat_group[ms[0].trainIdx]
            d2 = next((m.distance for m in ms[1:] if self.feat_group[m.trainIdx] != g1), None)
            if d2 is not None and ms[0].distance >= RATIO * d2:
                continue
            for m in ms:
                if self.feat_group[m.trainIdx] == g1 and (d2 is None or m.distance < RATIO * d2):
                    per_card[int(self.owner[m.trainIdx])].setdefault(qi, m.trainIdx)

        ranked = sorted(per_card.items(), key=lambda kv: -len(kv[1]))[:top]
        expect_short = card_px * scale if card_px else None
        best_by_group = {}
        for card, pairs in ranked:
            if len(pairs) < MIN_MATCHES:
                break
            q = np.array(list(pairs.keys()))
            r = np.array(list(pairs.values()))
            src, dst = self.xy[r], qxy[q]
            w, h = self.sizes[card]
            tol = RANSAC_FRACTION * (expect_short or QUERY_SCALE_TO)
            H, mask = cv2.findHomography(src, dst, cv2.USAC_MAGSAC, max(2.0, tol), maxIters=2000, confidence=0.995)
            if H is None:
                continue
            inl = mask.ravel().astype(bool)
            n_in = int(inl.sum())
            quad = cv2.perspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]).reshape(-1, 1, 2), H)
            ok, why = _quad_ok(quad, (w, h), expect_short)
            area = abs(cv2.contourArea(quad))
            cov = 0.0
            if ok and n_in >= 3 and area > 0:
                cov = cv2.contourArea(cv2.convexHull(dst[inl])) / area
            if ok and center is not None:
                c = (float(center[0]) * scale, float(center[1]) * scale)
                if cv2.pointPolygonTest(quad.reshape(-1, 1, 2), c, False) < 0:
                    ok, why = False, 'not at the expected spot'
            cand = {'card': self.ids[card], 'name': self.names[card], 'matches': len(pairs), 'inliers': n_in,
                    'coverage': round(cov, 3), 'ok': ok, 'why': why, 'quad': quad.reshape(4, 2) / scale,
                    'points': dst[inl] / scale, 'group': name_key(self.names[card])}
            prev = best_by_group.get(cand['group'])
            if prev is None or (cand['ok'], cand['inliers']) > (prev['ok'], prev['inliers']):
                best_by_group[cand['group']] = cand

        order = sorted(best_by_group.values(), key=lambda c: (c['ok'], c['inliers']), reverse=True)
        return order, len(kps), ''


def _runner_up(cand, order):
    """The strongest evidence for a card with another name *in the same spot*: its lined-up matches that fall inside
    this card's outline, whatever shape its own outline has. Cards next to it match too, but elsewhere in the
    picture, so they don't count against it."""
    outline = cand['quad'].reshape(-1, 1, 2).astype(np.float32)
    return max((sum(cv2.pointPolygonTest(outline, (float(x), float(y)), False) >= 0 for x, y in c['points'])
                for c in order if c['group'] != cand['group']), default=0)
