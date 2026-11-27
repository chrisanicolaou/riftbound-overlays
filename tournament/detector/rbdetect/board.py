"""Board tracking: which cards are on the table, and which one was just played.

Works on the overhead camera's picture of the board (already cropped to the scene), a couple of frames a second.
Players sit left and right of the picture, as in the overlay, so each player's mat is one half of the picture, with
its left and right edges along the picture's top and bottom.

- Motion: each frame is compared with the one before, at low resolution. Anywhere within a card of something that
  moved is busy.
- Changes: each frame is also compared with a reference picture of the board. A change is only looked at once all of
  it has been still for `settle_s` (so no hand over it). Then the reference is updated there.
- Naming: the matcher names the cards in and around a settled change, with its strict thresholds, and a named card
  must also be the size of a card lying on the table (a card held above the board looks bigger). A named card is
  part of the change if enough of it changed; cards beside the change that didn't change are only noted.
- The card list: the same name where a listed card was (turned sideways, nudged), or in place of a listed card whose
  spot has changed since (moved), is that card. Otherwise it's a new card.
- A new card is shown only if it's a unit, gear or spell; isn't on a trash pile; isn't a player's chosen champion;
  and is named again in a later frame (or wherever it's moved to next) within `confirm_s`. Everything else is noted
  in the list without being shown, so it isn't shown later either.
- Trash piles: each mat's two outer columns (along its left and right edges, from the player to the middle) hold
  the decks, the legend, the chosen champion and the trash pile. With players left and right of the picture, they're
  the strips along the top and bottom of each player's half. Those strips are trash zone, `trash_column` card lengths
  deep, or deeper to cover a deck (a card-sized block of plain sleeve colour) or a legend found near that edge. A
  card first seen there is never shown: it may have been discarded, not played.
- Chosen champion: each player's chosen champion is a copy of their legend's champion ("Rengar, Trophy Hunter" for
  the legend Rengar). The legends come from the control panel (`set_legends`) and the legend cards named on the
  board. The first copy of each legend's champion in a game (one per player with that legend) is taken to be the
  chosen champion and isn't shown; later copies are, and so are other champions (a Nidalee in a Rengar deck). While
  no legend is known, the first champion unit seen on each side is taken to be the chosen champion.
- A change is looked at again (`confirm_tries` times within `confirm_s`) when a card in it was nearly named, unless
  that near miss is a card that was named in the same look.
- At the start, and whenever the camera's picture changes as a whole, everything on the board is noted without
  being shown.
- A reset (a game recorded, a new match) starts the list again. Cards from the game before still count as known
  while they stay where they were, and for `previous_game_s` after they leave, so clearing the board doesn't show
  anything.

`Tracker.process(frame, t)` returns what happened as `Event`s; the caller shows the cards and prints the rest.
"""
import itertools
from collections import Counter, deque
from dataclasses import dataclass, field

import cv2
import numpy as np

from .cards import is_shown, name_key
from .match import Thresholds, accept

SMALL_WIDTH = 320       # width of the low-resolution picture used for motion and changes
CARD_ASPECT = 1.39      # a card's long side / short side (measured on camera: 1.37-1.40)
NEAR_MISS_INLIERS = 8   # a card-shaped candidate with this many lined-up matches is worth another look


@dataclass
class Settings:
    settle_s: float = 1.0           # a change is looked at once all of it has been still this long
    motion_level: int = 18          # grey-level step between frames that counts as motion
    change_level: int = 28          # colour step from the reference picture that counts as a change
    min_change: float = 0.3         # changes smaller than this many cards' area are ignored
    camera_change: float = 0.35     # this much of the board changing at once: the camera moved or the light changed
    card_frac: float = 0.104        # a card's short side as a fraction of the board picture's height, until measured
    card_px: float = 0.0            # or a fixed short side in pixels (0: measure it)
    size_tolerance: tuple = (0.82, 1.22)  # a named card's size, as a fraction of a card lying on the table
    min_overlap: float = 0.35       # a named card is part of a change if this fraction of it changed
    confirm_s: float = 10.0         # a new card must be named again within this many seconds to be shown
    confirm_tries: int = 3          # ...in at most this many still frames
    confirm_still: float = 0.9      # ...once this fraction of its spot is still (a hand nearby mustn't hold it up)
    start_quiet_s: float = 5.0      # cards first named this soon after the starting look are noted, not shown
    previous_game_s: float = 180.0  # after a reset, the last game's cards count as known until this long after they leave
    stacks_every_s: float = 5.0     # how often to look for decks
    stack_keep_s: float = 120.0     # a deck not seen for this long (e.g. covered) no longer counts
    trash_column: float = 1.35      # depth of each mat's outer columns (trash zone), in card lengths from the edge
    trash_column_max: float = 2.2   # ...deepened to cover a deck or legend near that edge, up to this
    max_windows: int = 12           # most matcher looks for one change
    thresholds: Thresholds = field(default_factory=Thresholds)

    @classmethod
    def from_dict(cls, d, thresholds=None):
        """From settings.json's "tracker" (d) and "thresholds" objects."""
        known = {k: v for k, v in (d or {}).items() if k in cls.__dataclass_fields__ and k != 'thresholds'}
        s = cls(**known)
        if isinstance(s.size_tolerance, list):
            s.size_tolerance = tuple(s.size_tolerance)
        th = {k: v for k, v in (thresholds or {}).items() if k in Thresholds.__dataclass_fields__}
        s.thresholds = Thresholds(**th)
        return s


@dataclass
class Event:
    t: float
    kind: str           # shown | new | not-shown | moved | dropped | start | reset | camera | stacks | warning
    text: str
    card: dict = None   # the card's record (cards.json), for card events
    quad: np.ndarray = None
    evidence: dict = None


@dataclass
class Listed:
    uid: int
    card_id: str
    name: str
    group: str
    quad: np.ndarray
    side: int
    status: str          # shown | pending | seen | previous
    why: str = ''        # why it wasn't shown
    moved: bool = False  # its spot has changed since it was last named there
    first_t: float = 0.0
    last_t: float = 0.0
    tries: int = 0
    expires: float = 0.0
    evidence: dict = None

    @property
    def centre(self):
        return self.quad.mean(axis=0)


def quad_sides(quad):
    """(short, long) side of a card outline, averaging opposite edges."""
    q = np.asarray(quad, np.float64).reshape(4, 2)
    lens = np.linalg.norm(np.roll(q, -1, axis=0) - q, axis=1)
    a, b = (lens[0] + lens[2]) / 2, (lens[1] + lens[3]) / 2
    return min(a, b), max(a, b)


def is_champion_unit(card):
    return card.get('type', '').lower() == 'unit' and 'champion' in card.get('supertype', '').lower()


def champion_of(card):
    """The champion a champion unit is ("Rengar, Trophy Hunter" -> "rengar"), casefolded."""
    return card.get('name', '').split(',')[0].strip().casefold()


def trash_columns(board_w, board_h, card_px, s, objects=()):
    """The trash zones: each mat's two outer columns, where the decks, legend, chosen champion and trash pile go. With
    players left and right of the picture, they're the strips along the top and bottom of each player's half,
    `trash_column` card lengths deep. A deck or legend near that edge (objects: [(side, (x0, y0, x1, y1))]) deepens
    its strip to cover it, up to `trash_column_max`. Returns rects (x0, y0, x1, y1)."""
    long_ = card_px * CARD_ASPECT
    most = s.trash_column_max * long_
    out = []
    for side in (0, 1):
        x0, x1 = (0.0, board_w / 2) if side == 0 else (board_w / 2, float(board_w))
        top = bottom = s.trash_column * long_
        for sd, (a, b, c, d) in objects:
            if sd != side:
                continue
            if b < most:                     # near the top edge
                top = max(top, min(d + 0.3 * card_px, most))
            if board_h - d < most:           # near the bottom edge
                bottom = max(bottom, min(board_h - b + 0.3 * card_px, most))
        out.append((x0, 0.0, x1, top))
        out.append((x0, board_h - bottom, x1, float(board_h)))
    return out


def find_stacks(small, card_small, settled=None):
    """Card-sized blocks of plain colour with a clear edge, in a low-resolution picture of the board: decks and rune
    decks in plain sleeves. Returns [(cx, cy, short, long, angle, box points)] in the small picture's pixels.

    Plain patches of playmat art can be card-shaped too, but they fade into the art around them, while a sleeve's
    colour stops at its edge: nearly all of a ring around a stack differs clearly from the stack's colour (decks in
    the test recording: 89-100%; a plain patch of mat: 50%)."""
    f = small.astype(np.float32)
    k = max(3, int(round(card_small / 4)) | 1)
    mu = cv2.blur(f, (k, k))
    var = cv2.blur(f * f, (k, k)) - mu * mu
    texture = np.sqrt(np.clip(var, 0, None)).max(axis=2)
    plain = (texture < 5).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(plain, 8)
    lab_colour = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    out = []
    long_small = card_small * CARD_ASPECT
    for i in range(1, n):
        if st[i, 4] < 0.3 * card_small * long_small:
            continue
        mask = lab == i
        if settled is not None and not settled[mask].all():
            continue
        pts = np.column_stack(np.nonzero(mask)[::-1]).astype(np.float32)
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(pts)
        fill = st[i, 4] / (rw * rh + 1e-6)
        rw, rh = rw + k, rh + k  # the texture window eats half a window at each edge
        short, long_ = sorted((rw, rh))
        if not (0.8 * card_small < short < 1.8 * card_small and 0.8 * long_small < long_ < 1.8 * long_small
                and fill > 0.7):
            continue
        box = cv2.boxPoints(((cx, cy), (rw, rh), ang))
        if _edge_contrast(lab_colour, box, (cx, cy)) >= 0.8:
            out.append((cx, cy, short, long_, ang, box))
    return out


def _edge_contrast(lab_colour, box, centre):
    """The fraction of a ring just outside the box whose colour differs clearly from the inside's."""
    def scaled(f):
        return ((box - centre) * f + centre).astype(np.int32)
    shape = lab_colour.shape[:2]
    inner, edge, outer = (np.zeros(shape, np.uint8) for _ in range(3))
    cv2.fillPoly(inner, [scaled(0.7)], 1)
    cv2.fillPoly(edge, [scaled(1.08)], 1)
    cv2.fillPoly(outer, [scaled(1.35)], 1)
    ring = (outer > 0) & (edge == 0)
    if not inner.any() or not ring.any():
        return 0.0
    colour = lab_colour[inner > 0].mean(axis=0)
    return float((np.linalg.norm(lab_colour[ring] - colour, axis=1) > 20).mean())


class Tracker:
    def __init__(self, identifier, cards, settings=None):
        self.ident = identifier
        self.cards = cards
        self.s = settings or Settings()
        self.board = None          # (w, h) of the board picture
        self.list = []
        self._uids = itertools.count(1)
        self.sizes = deque(maxlen=60)   # short sides of named cards, for the card size
        self.retries = []          # changes to look at again: {'mask', 'stats', 't', 'tries'}
        self.stacks = []           # {'rect', 'side', 'seen'}
        self.trash = []            # strips (x0, y0, x1, y1)
        self.chosen = [False, False]   # while no legend is known: has each side's first champion been seen?
        self.chosen_by_name = Counter()  # champion units taken for chosen champions this game, by champion
        self._chosen_uids = set()
        self.legends = []          # the players' legends from the control panel ("Kai'Sa"), casefolded
        self.started = False
        self.quiet_until = -1.0
        self.last_stacks = -1e9
        self.frames = 0
        self.moving = False        # did anything move since the last frame?

    # ---- Geometry ------------------------------------------------------------------------------------------------

    def _setup(self, w, h):
        self.board = (w, h)
        self.k = SMALL_WIDTH / w
        self.small_size = (SMALL_WIDTH, max(8, round(h * self.k)))
        self.ref = None
        self.prev = None
        self.still_since = np.zeros(self.small_size[::-1], np.float64)
        self.default_px = self.s.card_px or self.s.card_frac * h
        self.sizes.clear()
        self.retries = []
        self._frame = self._changed = self._settled = None
        self.started = False

    @property
    def card_px(self):
        """A card's short side in board pixels: measured from named cards once there are a few."""
        if self.s.card_px:
            return self.s.card_px
        if len(self.sizes) >= 5:
            return float(np.median(self.sizes))
        return self.default_px

    def _measure(self, quad):
        """Learns the card size from named cards."""
        short, _ = quad_sides(quad)
        if 0.6 < short / self.default_px < 1.6:
            self.sizes.append(short)

    def _table_sized(self, quad):
        """Is this card the size of a card lying on the table? (A card held up over the board looks bigger.)"""
        lo, hi = self.s.size_tolerance
        return lo <= quad_sides(quad)[0] / self.card_px <= hi

    def set_legends(self, names):
        """The players' legends from the control panel (e.g. "Kai'Sa", "Rengar")."""
        self.legends = [n.strip().casefold() for n in names if isinstance(n, str) and n.strip()]

    def _legend_counts(self):
        """How many players have each champion as their legend: from the control panel and the legend cards named on
        the board, whichever says more. Empty while neither is known."""
        board = Counter()
        for c in self.list:
            r = self.cards.get(c.card_id, {})
            if c.status != 'glimpse' and r.get('type', '').lower() == 'legend':
                board.update({tag.casefold() for tag in r.get('tags', [])})
        return Counter(self.legends) | board

    def _is_chosen(self, rec, side):
        """Would this champion unit be a player's chosen champion? Each player has one: a copy of their legend's
        champion. While no legend is known, it's taken to be the first champion seen on each side."""
        legends = self._legend_counts()
        if legends:
            name = champion_of(rec)
            return self.chosen_by_name[name] < legends[name]
        return not self.chosen[side]

    def _count_chosen(self, c, rec):
        if c.uid not in self._chosen_uids:
            self._chosen_uids.add(c.uid)
            self.chosen_by_name[champion_of(rec)] += 1
            self.chosen[c.side] = True

    def _side(self, centre):
        return 0 if centre[0] < self.board[0] / 2 else 1

    def _in_trash(self, centre):
        x, y = float(centre[0]), float(centre[1])
        return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in self.trash)

    def _quad_mask(self, quad):
        m = np.zeros(self.small_size[::-1], np.uint8)
        cv2.fillPoly(m, [np.round(np.asarray(quad) * self.k).astype(np.int32)], 1)
        return m.astype(bool)

    # ---- Frames --------------------------------------------------------------------------------------------------

    def process(self, frame, t):
        """frame: the board picture (BGR, cropped like the scene). t: its time in seconds. Returns events."""
        ev = []
        h, w = frame.shape[:2]
        if self.board != (w, h):
            if self.board:
                ev.append(Event(t, 'camera', f'The camera picture changed size to {w}x{h}: starting again.'))
            self._setup(w, h)
        self.frames += 1
        small = cv2.GaussianBlur(cv2.resize(frame, self.small_size, interpolation=cv2.INTER_AREA), (3, 3), 0)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        card_small = self.card_px * self.k
        self.moving = False
        if self.prev is not None:
            moving = (cv2.absdiff(gray, self.prev) > self.s.motion_level).astype(np.uint8)
            moving = cv2.morphologyEx(moving, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            # Something about a fifth of a card's size moved since the last frame (a hand, a card).
            self.moving = moving.sum() > 0.2 * card_small * card_small * CARD_ASPECT
            r = max(3, int(round(card_small)) | 1)
            moving = cv2.dilate(moving, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))
            self.still_since[moving > 0] = t
        else:
            self.still_since[:] = t
        self.prev = gray
        settled = (t - self.still_since) >= self.s.settle_s - 1e-6

        if not self.started:
            if settled.mean() >= 0.9:
                self._start(frame, small, t, ev)
            return ev

        diff = small.astype(np.float32) - self.ref
        diff -= np.median(diff.reshape(-1, 3), axis=0)  # an overall change in brightness isn't a change
        changed = (np.abs(diff).max(axis=2) > self.s.change_level).astype(np.uint8)
        k_open = max(3, int(round(card_small / 5)) | 1)
        changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, np.ones((k_open, k_open), np.uint8))
        changed = cv2.morphologyEx(changed, cv2.MORPH_CLOSE, np.ones((k_open, k_open), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(changed, 8)
        min_area = self.s.min_change * card_small * card_small * CARD_ASPECT
        ready = [i for i in range(1, n) if st[i, 4] >= min_area and settled[lab == i].all()]

        if sum(st[i, 4] for i in ready) > self.s.camera_change * changed.size:
            ev.append(Event(t, 'camera', 'Most of the board changed at once (camera moved, or the light changed): '
                                         'looking at the whole board again, without showing anything.'))
            for c in self.list:
                c.moved = True
            self._scan(frame, t, ev, why='seen when the board was looked at again')
            self.ref = small.astype(np.float32)
        else:
            self._frame, self._changed, self._settled = frame, changed.astype(bool), settled
            comps = [lab == i for i in ready]
            for comp in comps:  # first every spot that changed, so a card that moved isn't taken for a new one
                self._mark_moved(comp, t)
            grow = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_open * 2 + 1, k_open * 2 + 1))
            for i, comp in zip(ready, comps):
                if not self._look(frame, comp, st[i], t, ev):
                    self.retries.append({'mask': comp, 'stats': st[i], 't': t, 'tries': 0})
                area = cv2.dilate(comp.astype(np.uint8), grow).astype(bool)
                self.ref[area] = small[area]
            self._retry(frame, settled, comps, t, ev)
        # Let the reference follow slow changes of light where nothing is happening.
        calm = settled & (changed == 0)
        self.ref[calm] = 0.9 * self.ref[calm] + 0.1 * small[calm]

        self._confirm(frame, settled, t, ev)
        self._forget_previous(t)
        if t - self.last_stacks >= self.s.stacks_every_s:
            self._update_stacks(small, settled, t, ev)
        return ev

    @property
    def busy(self):
        """A card is waiting to be named again, or a change to be looked at again: don't slow down now."""
        return bool(self.retries) or any(c.status == 'pending' for c in self.list)

    def resync(self, why='on the board when watching resumed'):
        """After a stretch without watching (not recording, no camera): the next still frame is looked at as a whole
        and everything on it is noted without being shown, as at the start. The card list is kept."""
        if self.board:
            self.started, self.prev, self.retries = False, None, []
            self._start_why = why

    def _start(self, frame, small, t, ev):
        why = getattr(self, '_start_why', 'on the board when the detector started')
        self.started = True
        self.ref = small.astype(np.float32)
        self._update_stacks(small, None, t, ev, announce=False)
        self._scan(frame, t, ev, why=why)
        self._update_trash()  # now with the legends
        self.quiet_until = t + self.s.start_quiet_s
        names = ', '.join(sorted({c.name for c in self.list if c.status != 'previous'})) or 'none'
        sides = [sum(1 for st in self.stacks if st['side'] == i and st['looks'] >= 2) for i in (0, 1)]
        ev.append(Event(t, 'start', f'Watching. Card size {self.card_px:.0f} px. On the board (not shown): '
                                    f'{names}. Decks found: left {sides[0]}, right {sides[1]}.'))

    def reset(self, t, reason):
        """A game was recorded or a new match started: the list starts again. The last game's cards still count as
        known while they stay put, and for `previous_game_s` after they leave their spot."""
        for c in self.list:
            if c.status != 'previous':
                c.status = 'previous'
                c.expires = t + self.s.previous_game_s if c.moved else float('inf')
        self._forget_previous(t)
        self.chosen = [False, False]
        self.chosen_by_name.clear()
        self._chosen_uids.clear()
        return Event(t, 'reset', f'{reason}: the list of cards starts again.')

    def _forget_previous(self, t):
        self.list = [c for c in self.list if not (c.status == 'previous' and c.expires <= t)]

    # ---- Looking at a change -------------------------------------------------------------------------------------

    def _windows(self, x0, y0, x1, y1):
        """Matcher windows covering a box (board pixels), each about two card lengths square."""
        w, h = self.board
        win = 2.8 * self.card_px
        if x1 - x0 <= 1.3 * win and y1 - y0 <= 1.3 * win:
            return [(max(0, int(x0)), max(0, int(y0)), min(w, int(x1)), min(h, int(y1)))]
        step = win / 2
        xs = np.arange(x0, max(x0 + 1, x1 - win + step), step)
        ys = np.arange(y0, max(y0 + 1, y1 - win + step), step)
        out = []
        for y in ys:
            for x in xs:
                a, b = max(0, int(min(x, x1 - win))), max(0, int(min(y, y1 - win)))
                out.append((a, b, min(w, int(a + win)), min(h, int(b + win))))
        return list(dict.fromkeys(out))

    def _name_cards(self, frame, windows, near_misses=None):
        """Accepted, table-sized cards in the windows, one per card: [(Identification, quad in board pixels)].
        Cards that were card-shaped and table-sized but fell short of the thresholds go into near_misses, if given."""
        found = []
        for x0, y0, x1, y1 in windows:
            if x1 - x0 < 16 or y1 - y0 < 16:
                continue
            for idn in self.ident.identify_all(frame[y0:y1, x0:x1], card_px=self.card_px):
                quad = idn.quad.reshape(4, 2) + (x0, y0)
                if not accept(idn, self.s.thresholds):
                    if near_misses is not None and idn.inliers >= NEAR_MISS_INLIERS and self._table_sized(quad):
                        near_misses.append((idn, quad))
                    continue
                self._measure(quad)
                if self._table_sized(quad):
                    found.append((idn, quad))
        found.sort(key=lambda f: -f[0].inliers)
        out = []
        for idn, quad in found:
            c = quad.mean(axis=0)
            if not any(name_key(o.name) == name_key(idn.name) and np.linalg.norm(oq.mean(axis=0) - c) < 0.5 * self.card_px
                       for o, oq in out):
                out.append((idn, quad))
        return out

    def _mark_moved(self, comp, t):
        """Listed cards whose spot is part of this change may have moved."""
        for c in self.list:
            qm = self._quad_mask(c.quad)
            if qm.any() and (qm & comp).sum() >= 0.25 * qm.sum():
                if c.status == 'previous' and not c.moved:
                    c.expires = t + self.s.previous_game_s
                c.moved = True

    def _part_changed(self, quad, comp):
        qm = self._quad_mask(quad)
        return (qm & comp).sum() / max(1, qm.sum())

    def _look(self, frame, comp, stats, t, ev):
        """Names the cards in and around a settled change. Returns False if a card in the change came close to being
        named but wasn't (worth another look in the next frames), True otherwise."""
        x, y, cw, ch = stats[:4]
        x0, y0, x1, y1 = x / self.k, y / self.k, (x + cw) / self.k, (y + ch) / self.k
        m = 0.5 * self.card_px * CARD_ASPECT
        misses = []
        named = self._name_cards(frame, self._windows(x0 - m, y0 - m, x1 + m, y1 + m)[:self.s.max_windows], misses)
        grown = cv2.dilate(comp.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        in_change = False
        for idn, quad in named:
            changed = self._part_changed(quad, grown) >= self.s.min_overlap
            in_change |= changed
            self._sighting(idn, quad, t, ev, changed=changed)
        near_misses = [(idn, q) for idn, q in misses if self._part_changed(q, grown) >= self.s.min_overlap]
        for idn, q in near_misses:
            self._glimpse(idn, q, t)
        # A near miss away from every card named here is another card (one being laid down beside or across a card
        # that was named): worth another look, even though the change had a card in it.
        unexplained = [q for _, q in near_misses
                       if all(np.linalg.norm(q.mean(axis=0) - nq.mean(axis=0)) >= 0.5 * self.card_px for _, nq in named)]
        return not unexplained

    def _retry(self, frame, settled, new_comps, t, ev):
        """Looks again at changes where a card was nearly named: the matcher's evidence varies from frame to frame
        (glare, noise). Each look still needs the full thresholds, and showing a card still needs a second one."""
        keep = []
        for r in self.retries:
            if r['t'] >= t:
                keep.append(r)
                continue
            if r['tries'] >= self.s.confirm_tries or t - r['t'] > self.s.confirm_s:
                continue
            if any((r['mask'] & c).any() for c in new_comps):
                continue  # it changed again: that look takes over
            if settled[r['mask']].mean() < self.s.confirm_still:
                keep.append(r)
                continue
            r['tries'] += 1
            if not self._look(frame, r['mask'], r['stats'], t, ev):
                keep.append(r)
        self.retries = keep

    def _still_in_place(self, c):
        """Is the listed card c verifiably still where it was? Its spot hasn't changed, and it's named there again."""
        qm = self._quad_mask(c.quad)
        if not qm.any() or self._changed[qm].mean() >= 0.25 or not self._settled[qm].all():
            return False
        m = 0.6 * self.card_px
        xs, ys = c.quad[:, 0], c.quad[:, 1]
        x0, y0 = int(max(0, xs.min() - m)), int(max(0, ys.min() - m))
        x1, y1 = int(min(self.board[0], xs.max() + m)), int(min(self.board[1], ys.max() + m))
        idn = self.ident.identify(self._frame[y0:y1, x0:x1], card_px=self.card_px, center=tuple(c.centre - (x0, y0)))
        return bool(idn.card and accept(idn, self.s.thresholds) and name_key(idn.name) == c.group
                    and self._table_sized(idn.quad.reshape(4, 2)))

    def _evidence(self, idn):
        return {'inliers': idn.inliers, 'coverage': round(float(idn.coverage), 3), 'second': idn.second}

    def _sighting(self, idn, quad, t, ev, changed, silent_why=None):
        rec = self.cards.get(idn.card, {'id': idn.card, 'name': idn.name})
        group = name_key(idn.name)
        centre = quad.mean(axis=0)
        long_ = self.card_px * CARD_ASPECT
        dist = lambda c: np.linalg.norm(c.centre - centre)  # noqa: E731
        same = [c for c in self.list if c.group == group and c.status not in ('previous', 'glimpse')]
        glimpses = [c for c in self.list if c.group == group and c.status == 'glimpse']
        near = [c for c in same if dist(c) < 0.6 * long_]
        near_glimpse = min((c for c in glimpses if dist(c) < 0.6 * long_), key=dist, default=None)
        if near or (not changed and not silent_why):
            # The same card where it was (turned, nudged), or a card beside a change that was there all along.
            c = min(near, key=dist) if near else None
            if c is None:
                moved = [c for c in same if c.moved]
                c = min(moved, key=dist) if moved else None
            if c is None:
                if near_glimpse:
                    self._glimpse_named(near_glimpse, idn, quad, t, 'already on the board')
                else:
                    self._add(idn, quad, t, 'seen', 'already on the board')
                return
            self._update(c, idn, quad, t, ev)
            return
        moved = [c for c in same if c.moved]
        if not moved and not silent_why:
            # Its spot may not have been looked at yet (a hand still near it): only a copy that is verifiably
            # still in place makes this one a second copy.
            moved = [c for c in same if not self._still_in_place(c)]
            for c in moved:
                c.moved = True
        if moved:
            c = min(moved, key=dist)
            if c.status in ('shown', 'seen'):
                ev.append(Event(t, 'moved', f'{c.name} moved', rec, quad, self._evidence(idn)))
            self._update(c, idn, quad, t, ev)
            return
        prev = [c for c in self.list if c.group == group and c.status == 'previous' and c.expires > t]
        if prev:
            # Most likely the last game's copy being cleared away. It stays a card of the last game.
            c = min(prev, key=dist)
            c.quad, c.moved, c.expires, c.last_t = np.asarray(quad, np.float64), False, float('inf'), t
            if is_champion_unit(rec) and self._is_chosen(rec, c.side):
                self._count_chosen(c, rec)  # most likely the chosen champion, back in its zone for this game
            ev.append(Event(t, 'not-shown', f'{idn.name}: in play in the game before', rec, quad,
                            self._evidence(idn)))
            return
        # A card glimpsed (nearly named) when it landed: named within `confirm_s` of that, where it landed or after a
        # nudge, it's new as usual. Named later, it was missed when it was played (it's probably being moved now):
        # showing it would be late, so it's noted instead.
        if not silent_why and self._changed is not None:
            for g in glimpses:  # a glimpsed card whose spot is busy or has changed may be the one moving here
                qm = self._quad_mask(g.quad)
                if g is not near_glimpse and qm.any() and (self._changed[qm].mean() >= 0.25
                                                            or not self._settled[qm].all()):
                    g.moved = True
        g = near_glimpse or min((c for c in glimpses if c.moved), key=dist, default=None)
        if g is not None:
            if not silent_why and t - g.first_t <= self.s.confirm_s:
                self.list.remove(g)
            else:
                why = silent_why or 'missed when it was played'
                self._glimpse_named(g, idn, quad, t, why)
                if not silent_why:
                    ev.append(Event(t, 'not-shown', f'{idn.name}: {why}', rec, quad, self._evidence(idn)))
                return

        side = self._side(centre)
        chosen = is_champion_unit(rec) and self._is_chosen(rec, side)
        why = silent_why
        if why is None:
            if not is_shown(rec):
                why = (rec.get('supertype', '') + ' ' + rec.get('type', 'unknown type')).strip().lower()
            elif chosen and self._legend_counts():
                why = 'chosen champion'  # usually first seen in its zone, beside the legend in an outer column
            elif self._in_trash(centre):
                why = 'first seen on a trash pile'
            elif chosen:
                why = 'chosen champion'
            elif t < self.quiet_until:
                why = 'on the board when the detector started'
        if why:
            c = self._add(idn, quad, t, 'seen', why)
            if is_champion_unit(rec) and (silent_why or why == 'chosen champion'):
                self._count_chosen(c, rec)  # accounted for: the next copy of this champion is shown
            if silent_why is None:
                ev.append(Event(t, 'not-shown', f'{idn.name}: {why}', rec, quad, self._evidence(idn)))
            return
        self._add(idn, quad, t, 'pending', '')
        ev.append(Event(t, 'new', f'{idn.name}: new, waiting to name it again', rec, quad, self._evidence(idn)))

    def _glimpse_named(self, g, idn, quad, t, why):
        """A glimpsed card is now named: it joins the list as noted, not shown."""
        g.status, g.why, g.card_id, g.name = 'seen', why, idn.card, idn.name
        g.quad, g.moved, g.last_t, g.evidence = np.asarray(quad, np.float64), False, t, self._evidence(idn)

    def _glimpse(self, idn, quad, t):
        """Notes a card that was nearly named in a change, unless the list already has that card there."""
        group, centre = name_key(idn.name), quad.mean(axis=0)
        if any(c.group == group and c.status != 'previous'
               and np.linalg.norm(c.centre - centre) < 0.6 * self.card_px * CARD_ASPECT for c in self.list):
            return
        self._add(idn, quad, t, 'glimpse', 'nearly named')

    def _add(self, idn, quad, t, status, why):
        c = Listed(next(self._uids), idn.card, idn.name, name_key(idn.name), np.asarray(quad, np.float64),
                   self._side(quad.mean(axis=0)), status, why, first_t=t, last_t=t, evidence=self._evidence(idn))
        self.list.append(c)
        return c

    def _update(self, c, idn, quad, t, ev):
        """The listed card c was named again at quad."""
        was_pending_since = c.last_t if c.status == 'pending' else None
        c.quad, c.moved = np.asarray(quad, np.float64), False
        c.card_id = idn.card
        if was_pending_since is not None and t > was_pending_since:
            self._show(c, idn, quad, t, ev)
        c.last_t = t

    def _show(self, c, idn, quad, t, ev):
        rec = self.cards.get(idn.card, {'id': idn.card, 'name': idn.name})
        c.status = 'shown'
        ev.append(Event(t, 'shown', f'{c.name} ({rec.get("type", "?")})', rec, quad,
                        {**(c.evidence or {}), 'confirmed': self._evidence(idn), 'first_t': c.first_t}))

    def _confirm(self, frame, settled, t, ev):
        """Names each waiting card again at its spot, once that spot is still."""
        for c in [c for c in self.list if c.status == 'pending']:
            if t - c.first_t > self.s.confirm_s or c.tries >= self.s.confirm_tries:
                c.status, c.why = 'seen', 'not named again in the next frames'
                ev.append(Event(t, 'dropped', f'{c.name}: {c.why}, so not shown', self.cards.get(c.card_id), c.quad))
                continue
            if c.moved or c.last_t >= t:
                continue
            qm = self._quad_mask(c.quad)
            if not qm.any() or settled[qm].mean() < self.s.confirm_still:
                continue
            m = 0.6 * self.card_px
            xs, ys = c.quad[:, 0], c.quad[:, 1]
            x0, y0 = int(max(0, xs.min() - m)), int(max(0, ys.min() - m))
            x1, y1 = int(min(self.board[0], xs.max() + m)), int(min(self.board[1], ys.max() + m))
            idn = self.ident.identify(frame[y0:y1, x0:x1], card_px=self.card_px,
                                      center=tuple(c.centre - (x0, y0)))
            c.tries += 1
            if idn.card and accept(idn, self.s.thresholds) and name_key(idn.name) == c.group:
                quad = idn.quad.reshape(4, 2) + (x0, y0)
                if self._table_sized(quad):
                    self._update(c, idn, quad, t, ev)

    def _scan(self, frame, t, ev, why):
        """Names everything on the board, showing nothing."""
        w, h = self.board
        for idn, quad in self._name_cards(frame, self._windows(0, 0, w, h)):
            self._sighting(idn, quad, t, ev, changed=True, silent_why=why)

    # ---- Decks and trash zones -----------------------------------------------------------------------------------

    def _update_stacks(self, small, settled, t, ev, announce=True):
        """Finds the decks. A new one counts once it's been seen in two looks in a row (so a card back being handled
        doesn't), except at the start. One that isn't seen (covered by a hand) still counts for `stack_keep_s`."""
        self.last_stacks = t
        w, h = self.board
        found = []
        for cx, cy, short, long_, ang, box in find_stacks(small, self.card_px * self.k, settled):
            pts = box / self.k
            centre = pts.mean(axis=0)
            side = self._side(centre)
            if min(pts[:, 1].min(), h - pts[:, 1].max()) > 0.75 * self.card_px:
                # Decks sit at the mat's edge, in an outer column (within 61 px of the picture's edge in both test
                # recordings). Anything further in is a face-down card or a plain patch of playmat art.
                continue
            if any(c.status != 'previous' and np.linalg.norm(c.centre - centre) < 0.5 * self.card_px for c in self.list):
                continue
            found.append({'rect': (pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()),
                          'side': side, 'seen': t, 'looks': 1})

        def centre(s):
            return (s['rect'][0] + s['rect'][2]) / 2, (s['rect'][1] + s['rect'][3]) / 2

        def same_spot(a, b):
            (ax, ay), (bx, by) = centre(a), centre(b)
            return np.hypot(ax - bx, ay - by) < self.card_px

        before = [sum(1 for s in self.stacks if s['side'] == i and s['looks'] >= 2) for i in (0, 1)]
        for f in found:
            old = next((o for o in self.stacks if same_spot(o, f)), None)
            f['looks'] = 2 if old is None and not announce else (old['looks'] + 1 if old else 1)
        keep = [o for o in self.stacks if o['looks'] >= 2 and t - o['seen'] < self.s.stack_keep_s
                and not any(same_spot(o, f) for f in found)]
        self.stacks = found + keep
        self._update_trash()
        after = [sum(1 for s in self.stacks if s['side'] == i and s['looks'] >= 2) for i in (0, 1)]
        if announce and after != before:
            ev.append(Event(t, 'stacks', f'Decks found: left {after[0]}, right {after[1]}.'))

    def _update_trash(self):
        """Trash zones: each mat's outer columns, deep enough to cover the decks and legends found in them."""
        objects = [(s['side'], s['rect']) for s in self.stacks if s['looks'] >= 2]
        for c in self.list:
            if c.status != 'previous' and self.cards.get(c.card_id, {}).get('type', '').lower() == 'legend':
                q = c.quad
                objects.append((c.side, (q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max())))
        self.trash = trash_columns(self.board[0], self.board[1], self.card_px, self.s, objects)
