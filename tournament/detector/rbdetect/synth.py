"""Synthetic matching test: how often would the matcher name the right card, or the wrong one, at a given card size?

Builds an index from a folder of card images, holds some cards out (they stand for anything not in the index: an
unknown card, a face-down card, a token), then renders cards the way the overhead camera might see them: small,
rotated (opponent's cards upside down, exhausted cards sideways), slightly tilted, in coloured sleeves with glare,
under tinted light, slightly blurred and noisy, JPEG-compressed, with other cards around them. It then reports, for
a grid of thresholds (min_ratio fixed at 3), how many known cards were named correctly, and how many pictures were
given a wrong name. Synthetic pictures flatter the matcher; real footage is the real test.

  python -m rbdetect synth --refs "C:\\path\\to\\card images" --widths 95 130 190 --trials 300
"""
import json
import re
import time
from pathlib import Path

import cv2
import numpy as np

from .cards import build_index, load_index, read_image
from .match import Identifier, Thresholds, accept

IMAGE_EXT = {'.webp', '.png', '.jpg', '.jpeg'}


def add_arguments(p):
    p.add_argument('--refs', required=True, help='folder of card images (searched recursively)')
    p.add_argument('--widths', type=int, nargs='+', default=[95, 130, 190], help="cards' width on camera, in pixels")
    p.add_argument('--trials', type=int, default=300, help='pictures per width')
    p.add_argument('--holdout', type=float, default=0.2, help='fraction of cards left out of the index')
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--out', default='synth-results.json')
    p.add_argument('--save-examples', type=int, default=0, help='save this many rendered pictures per width')


def folder_entries(folder):
    """(id, name, path) for each card image. Names come from cards.json if the folder has one (tournament/cards
    does), so reprints and alt arts of a card share its name; otherwise from the file name."""
    names = {}
    cards_json = Path(folder) / 'cards.json'
    if cards_json.exists():
        names = {c['id']: c['name'] for c in json.loads(cards_json.read_text(encoding='utf-8'))}
    entries = []
    for p in sorted(Path(folder).rglob('*')):
        if p.suffix.lower() in IMAGE_EXT:
            name = names.get(p.stem) or re.sub(r'^\d+(?:p\d+)?\s+', '', p.stem)  # "3p1 Fizz Trickster" -> "Fizz Trickster"
            entries.append((str(p.relative_to(folder)), name, p))
    return entries


# ---- Rendering ---------------------------------------------------------------------------------------------------

def _shrink(img, target_w):
    s = min(1.0, 2.0 * target_w / img.shape[1])
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else img


def _sleeve(img, rng):
    pad = max(2, int(img.shape[1] * 0.03))
    colour = [int(x) for x in rng.integers(10, 220, 3)]
    out = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=colour)
    sheen = rng.uniform(0.03, 0.15)  # a clear sleeve lifts the blacks a little
    return cv2.addWeighted(out, 1 - sheen, np.full_like(out, 255), sheen, 0)


def _glare(img, rng, strength):
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = rng.uniform(0.1, 0.9) * w, rng.uniform(0.1, 0.9) * h
    sx, sy = rng.uniform(0.15, 0.45) * w, rng.uniform(0.1, 0.35) * h
    a = np.exp(-(((xx - cx) / sx) ** 2 + ((yy - cy) / sy) ** 2)) * strength
    return (img * (1 - a[..., None]) + 255 * a[..., None]).astype(np.uint8)


def _paste(canvas, img, quad):
    h, w = img.shape[:2]
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), quad.astype(np.float32))
    size = (canvas.shape[1], canvas.shape[0])
    warped = cv2.warpPerspective(img, M, size, flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), M, size, flags=cv2.INTER_LINEAR)
    m = (mask.astype(np.float32) / 255)[..., None]
    canvas[:] = (canvas * (1 - m) + warped * m).astype(np.uint8)


def _quad(cx, cy, w, h, angle, persp, rng):
    c = np.array([[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]], np.float64)
    c += rng.normal(0, persp * w, c.shape)
    a = np.deg2rad(angle)
    R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return c @ R.T + [cx, cy]


def render(target, others, card_w, rng):
    """Returns (picture, target centre, glare strength)."""
    S = int(card_w * 3.2)
    pick = lambda: others[int(rng.integers(len(others)))]  # noqa: E731
    bg = pick()
    base = np.array(rng.integers(15, 90, 3), np.uint8)
    canvas = np.empty((S, S, 3), np.uint8)
    canvas[:] = base
    tex = cv2.GaussianBlur(cv2.resize(bg, (S, S)), (0, 0), card_w / 4)
    canvas = cv2.addWeighted(canvas, 0.7, tex, 0.3, 0)

    def card_h(img, w):
        return w * img.shape[0] / img.shape[1]

    # neighbours around the target, some overlapping the picture's edges
    slots = [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (dx, dy) != (0, 0)]
    for i in rng.choice(len(slots), size=int(rng.integers(2, 5)), replace=False):
        dx, dy = slots[i]
        n = _sleeve(_shrink(pick(), card_w), rng)
        nw = card_w * 1.06
        q = _quad(S / 2 + dx * card_w * 1.2, S / 2 + dy * card_w * 1.55, nw, card_h(n, nw),
                  float(rng.choice([0, 90, 180])) + rng.normal(0, 3), 0.02, rng)
        _paste(canvas, n, q)

    img = _sleeve(_shrink(target, card_w), rng)
    glare = float(rng.uniform(0.35, 0.85)) if rng.random() < 0.5 else 0.0
    if glare:
        img = _glare(img, rng, glare)
    tw = card_w * 1.06
    cx, cy = S / 2 + rng.normal(0, card_w * 0.08), S / 2 + rng.normal(0, card_w * 0.08)
    _paste(canvas, img, _quad(cx, cy, tw, card_h(img, tw), float(rng.choice([0, 90, 180, 270])) + rng.normal(0, 4),
                              0.025, rng))

    # light, focus, sensor noise, compression
    f = canvas.astype(np.float32) * rng.uniform(0.6, 1.25) * rng.uniform(0.85, 1.15, 3) + rng.uniform(-15, 15)
    f = 255 * (np.clip(f, 0, 255) / 255) ** rng.uniform(0.8, 1.25)
    f = cv2.GaussianBlur(f, (0, 0), rng.uniform(0.5, 1.2))
    f += rng.normal(0, rng.uniform(1.5, 4), f.shape)
    ok, buf = cv2.imencode('.jpg', np.clip(f, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR), (cx, cy), glare


# ---- Test --------------------------------------------------------------------------------------------------------

# The defaults first, then single rules (the second way in turned off) for a range of thresholds.
GRID = [Thresholds()] + [Thresholds(i, 3.0, c, 0, 0.0) for c in (0.12, 0.2, 0.25, 0.3) for i in (8, 10, 12, 15, 18, 22, 28)]


def run(args):
    rng = np.random.default_rng(args.seed)
    entries = folder_entries(args.refs)
    if len(entries) < 20:
        raise SystemExit(f'only {len(entries)} images in {args.refs}')
    held = set(rng.choice(len(entries), size=int(len(entries) * args.holdout), replace=False).tolist())
    indexed = [e for i, e in enumerate(entries) if i not in held]
    idx_path = Path(args.out).with_suffix('.index.npz')
    t = time.time()
    build_index(indexed, idx_path, log=lambda *_: None)
    ident = Identifier(load_index(idx_path))
    print(f'{len(entries)} images: {len(indexed)} in the index, {len(held)} held out as unknown cards '
          f'(index built in {time.time() - t:.0f} s)')
    images = [read_image(p) for _, _, p in entries]
    names = [n for _, n, _ in entries]

    results = {}
    for w in args.widths:
        rows, t, ex_dir = [], time.time(), None
        if args.save_examples:
            ex_dir = Path(args.out).with_suffix('') / f'w{w}'
            ex_dir.mkdir(parents=True, exist_ok=True)
        for trial in range(args.trials):
            ti = int(rng.integers(len(entries)))
            others = [images[j] for j in rng.choice(len(entries), 8)]
            pic, centre, glare = render(images[ti], others, w, rng)
            if ex_dir and trial < args.save_examples:
                cv2.imwrite(str(ex_dir / f'{trial:03d}.jpg'), pic)
            r = ident.identify(pic, card_px=w, center=centre)
            rows.append({'truth': names[ti], 'known': ti not in held, 'glare': glare, 'got': r.name if r.card else '',
                         'inliers': r.inliers, 'second': r.second, 'coverage': r.coverage, 'valid': r.valid_shape,
                         'keypoints': r.keypoints})
        ms = (time.time() - t) / args.trials * 1000
        print(f'\nCard {w} px wide: {args.trials} pictures, {ms:.0f} ms each')
        print('  coverage  min inliers   right (known cards)   wrong (all pictures)   right with glare')
        table = []
        for th in GRID:
            ok = wrong = known = ok_glare = n_glare = 0
            for row in rows:
                r = type('R', (), {'card': row['got'] or None, 'valid_shape': row['valid'], 'inliers': row['inliers'],
                                   'second': row['second'], 'coverage': row['coverage']})
                acc = accept(r, th)
                known += row['known']
                if row['known'] and row['glare']:
                    n_glare += 1
                if acc and row['known'] and row['got'] == row['truth']:
                    ok += 1
                    ok_glare += bool(row['glare'])
                elif acc and row['got'] != row['truth']:  # (a left-out card named after its own reprint is right)
                    wrong += 1
            table.append({'min_inliers': th.min_inliers, 'coverage': th.min_coverage, 'many_inliers': th.many_inliers,
                          'many_coverage': th.many_coverage, 'right': ok, 'known': known, 'wrong': wrong,
                          'right_glare': ok_glare, 'glare': n_glare})
            label = (f'  {th.min_coverage:8.2f}  {th.min_inliers:11d}' if not th.many_inliers else
                     f'  defaults: {th.min_inliers} & {th.min_coverage:.2f}, or {th.many_inliers} & {th.many_coverage:.2f}\n'
                     f'  {"":21s}')
            print(f'{label}   {ok:4d}/{known:<4d} {100 * ok / max(known, 1):5.1f}%'
                  f'      {wrong:4d}/{len(rows):<4d} {100 * wrong / len(rows):5.2f}%'
                  f'      {ok_glare:4d}/{n_glare:<4d}')
        results[w] = {'ms_per_picture': ms, 'table': table, 'rows': rows}
    Path(args.out).write_text(json.dumps(results, indent=1), encoding='utf-8')
    print(f'\nDetails: {args.out}')
    return 0
