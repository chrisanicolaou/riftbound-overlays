"""The reference card set: every card's image, type and name, plus the matching index built from them.

`build-references` (run once at home, online) downloads the full card list and every card's image into
tournament/cards/. The list comes from the Wysme/riftbound-cards dataset on Hugging Face (one file, refreshed
automatically from Riot's card gallery), or from the Riftcodex API (https://riftcodex.com) if that fails. Both point
at Riot's own card images (744x1039). It writes:
  <id>.webp     each card's image, also what the overlay shows (cards/ is git-ignored)
  cards.json    each card's name, type, supertype, tags, set and image path
  index.npz     SIFT features of every card, for matching
Run it again when a new set comes out; images already downloaded are kept.
"""
import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from . import config

HF_CARDS = 'https://huggingface.co/datasets/Wysme/riftbound-cards/resolve/main/cards.json'
API = 'https://api.riftcodex.com'
USER_AGENT = 'riftbound-overlays-card-detector/1.0 (+https://github.com/chrisanicolaou/riftbound-overlays)'

# Matching parameters baked into index.npz. Changing them means rebuilding the index (build-references --reindex).
REF_SHORT_SIDE = 300   # reference images are scaled so their short side is this many pixels
REF_FEATURES = 500     # SIFT features kept per reference card
INDEX_VERSION = 1

SHOWN_TYPES = {'unit', 'gear', 'spell'}


# ---- Card records ------------------------------------------------------------------------------------------------

def name_key(name):
    """Cards with the same name are interchangeable for matching (reprints, alt arts, signature versions)."""
    return re.sub(r'[^a-z0-9]+', ' ', name.lower()).strip()


def is_shown(card):
    """Only units, gear and spells are announced. Tokens never are, nor any type we don't know."""
    return card.get('type', '').lower() in SHOWN_TYPES and 'token' not in card.get('supertype', '').lower()


def hf_record(c):
    """A card from the Hugging Face dataset (camelCase fields, e.g. cardType 'Unit', cardTypeLabels ['Unit',
    'Champion'], cardNumber '143a-219' for a showcase art)."""
    code = str(c.get('cardCode') or '').lower()
    ctype = c.get('cardType') or ''
    labels = [x for x in (c.get('cardTypeLabels') or []) if x and x != ctype]
    number = str(c.get('cardNumber') or '')
    name = c.get('fullName') or ' - '.join(x for x in (c.get('name'), c.get('subtitle')) if x)
    return {
        'id': re.sub(r'[^a-z0-9-]+', '_', code),
        'riftbound_id': code,
        'name': name,
        'type': ctype,
        'supertype': ' '.join(labels),
        'domains': c.get('domains') or ([c['domain']] if c.get('domain') else []),
        'tags': c.get('tags') or [],
        'set': str(c.get('setCode') or '').upper(),
        'collector_number': number,
        'alternate_art': (c.get('rarity') == 'Showcase') or bool(re.match(r'^\d+[a-z]', number)),
        'overnumbered': False,
        'signature': 'Signature' in labels,
        'orientation': 'landscape' if ctype.lower() == 'battlefield' else 'portrait',
        'image_url': c.get('imageUrl') or '',
    }


def card_record(c):
    """A card from the Riftcodex API."""
    rid = str(c.get('riftbound_id') or c.get('id')).lower()
    cl = c.get('classification') or {}
    md = c.get('metadata') or {}
    return {
        'id': re.sub(r'[^a-z0-9-]+', '_', rid),
        'riftbound_id': rid,
        'name': c.get('name', ''),
        'type': cl.get('type') or '',
        'supertype': cl.get('supertype') or '',
        'domains': cl.get('domain') or [],
        'tags': c.get('tags') or [],
        'set': (c.get('set') or {}).get('set_id', ''),
        'collector_number': c.get('collector_number'),
        'alternate_art': bool(md.get('alternate_art')),
        'overnumbered': bool(md.get('overnumbered')),
        'signature': bool(md.get('signature')),
        'orientation': c.get('orientation') or 'portrait',
        'image_url': (c.get('media') or {}).get('image_url', ''),
    }


def read_image(path):
    """cv2.imread can't open non-ASCII paths on Windows; this can."""
    data = np.fromfile(str(path), np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def write_webp(path, img, quality=90):
    ok, buf = cv2.imencode('.webp', img, [cv2.IMWRITE_WEBP_QUALITY, quality])
    if not ok:
        raise OSError(f'could not encode {path}')
    Path(path).write_bytes(buf.tobytes())


# ---- Downloading the catalogue -----------------------------------------------------------------------------------

def _get(url, tries=4, timeout=60):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': '*/*'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # network hiccups: back off and retry
            if attempt == tries - 1:
                raise RuntimeError(f'{url}: {e}') from e
            time.sleep(1.5 * (attempt + 1))


def fetch_hf(log=print):
    log(f'  {HF_CARDS}')
    data = json.loads(_get(HF_CARDS, timeout=120))
    if isinstance(data, dict):
        data = data.get('cards') or data.get('items') or []
    cards = [hf_record(c) for c in data if c.get('cardCode') and c.get('imageUrl')]
    if len(cards) < 100:
        raise RuntimeError(f'only {len(cards)} usable cards in the file')
    return cards


PAGE = 50


def _fetch_pass(sort, log):
    cards, total, page = [], None, 1
    while True:
        url = f'{API}/cards?page={page}&size={PAGE}' + (f'&sort={sort}' if sort else '')
        data = json.loads(_get(url))
        items = data.get('items', []) if isinstance(data, dict) else data
        if isinstance(data, dict):
            total = data.get('total', total)
        cards.extend(items)
        log(f'    page {page}: {len(cards)} cards')
        if not items or len(items) < PAGE or (total is not None and len(cards) >= total):
            return cards, total
        page += 1


def fetch_riftcodex(log=print):
    """Every card from Riftcodex. Paging can skip or repeat cards whose sort keys tie, so two passes with different
    sort orders are merged by id."""
    by_id, total = {}, None
    for sort in (None, 'name'):
        cards, t = _fetch_pass(sort, log)
        total = t if t is not None else total
        for c in cards:
            by_id[c.get('id') or c.get('riftbound_id')] = c
        log(f'  catalogue pass (sort={sort or "default"}): {len(cards)} cards, {len(by_id)} unique so far'
            + (f', API says {total}' if total is not None else ''))
        if total is not None and len(by_id) >= total:
            break
    return [card_record(c) for c in by_id.values()]


SOURCES = {'huggingface': fetch_hf, 'riftcodex': fetch_riftcodex}


def fetch_catalogue(source=None, log=print):
    """The card list from `source`, or from each source in turn until one works."""
    errors = []
    for name in ([source] if source else list(SOURCES)):
        log(f'Fetching the card list from {name}...')
        try:
            cards = SOURCES[name](log)
            log(f'  {len(cards)} cards')
            return cards
        except Exception as e:
            log(f'  failed: {e}')
            errors.append(f'{name}: {e}')
    raise SystemExit("Couldn't download the card list from any source:\n  " + '\n  '.join(errors)
                     + '\nCheck the internet connection and try again later.')


def build_references(reindex_only=False, source=None, log=print):
    out = config.CARDS_DIR
    out.mkdir(parents=True, exist_ok=True)
    if reindex_only:
        cards = json.loads((out / 'cards.json').read_text(encoding='utf-8'))
    else:
        by_id = {}
        for c in fetch_catalogue(source, log):
            by_id.setdefault(c['id'], c)
        cards = list(by_id.values())
        seen = {}
        for c in cards:  # ids must be unique file names
            if c['id'] in seen:
                seen[c['id']] += 1
                c['id'] = f"{c['id']}_{seen[c['id']]}"
            else:
                seen[c['id']] = 0
        for c in cards:
            c['image'] = f"cards/{c['id']}.webp"
        missing = [c for c in cards if not (out / f"{c['id']}.webp").exists() and c['image_url']]
        log(f'{len(cards)} cards; downloading {len(missing)} images (the rest are already here)...')
        failed = []

        def download(c):
            try:
                img = cv2.imdecode(np.frombuffer(_get(c['image_url']), np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    raise RuntimeError('not an image')
                write_webp(out / f"{c['id']}.webp", img)
            except Exception as e:
                failed.append((c['id'], str(e)))

        with ThreadPoolExecutor(8) as pool:
            for i, _ in enumerate(pool.map(download, missing), 1):
                if i % 50 == 0 or i == len(missing):
                    log(f'  {i}/{len(missing)}')
        for cid, err in failed[:20]:
            log(f'  failed: {cid}: {err}')
        if failed:
            log(f'{len(failed)} images failed to download. Run build-references.bat again to retry just those; '
                'everything else is kept.')
        cards = [c for c in cards if (out / f"{c['id']}.webp").exists()]
        (out / 'cards.json').write_text(json.dumps(cards, indent=1, ensure_ascii=False), encoding='utf-8')
        summarise(cards, log)
    log('Building the matching index...')
    build_index([(c['id'], c['name'], out / f"{c['id']}.webp") for c in cards], out / 'index.npz', log)
    log(f'Done: {out}')


def summarise(cards, log=print):
    from collections import Counter
    types = Counter(c['type'] or '?' for c in cards)
    log('By type: ' + ', '.join(f'{k} {v}' for k, v in types.most_common()))
    sets = Counter(c['set'] or '?' for c in cards)
    log('By set: ' + ', '.join(f'{k} {v}' for k, v in sets.most_common()))
    log(f"Alternate arts {sum(c['alternate_art'] for c in cards)}, signatures {sum(c['signature'] for c in cards)}, "
        f"shown when played {sum(is_shown(c) for c in cards)}")
    sizes = Counter()
    for c in cards[:: max(1, len(cards) // 40)]:  # a sample of image sizes
        img = read_image(config.CARDS_DIR / f"{c['id']}.webp")
        if img is not None:
            sizes[f'{img.shape[1]}x{img.shape[0]}'] += 1
    log('Image sizes (sample): ' + ', '.join(f'{k} {v}' for k, v in sizes.most_common()))


# ---- Matching index ----------------------------------------------------------------------------------------------

def make_clahe():
    return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))


def ref_features(img, sift, clahe):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    s = REF_SHORT_SIDE / min(gray.shape[:2])
    gray = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    kps, des = sift.detectAndCompute(clahe.apply(gray), None)
    xy = np.array([k.pt for k in kps], np.float32).reshape(-1, 2)
    return xy, des, (gray.shape[1], gray.shape[0])


def build_index(entries, path, log=print):
    """entries: (id, name, image path). Saves descriptors (float16), keypoint positions, and which card each belongs
    to."""
    sift = cv2.SIFT_create(nfeatures=REF_FEATURES)
    clahe = make_clahe()
    ids, names, sizes, xys, dess, owners = [], [], [], [], [], []
    for i, (cid, name, img_path) in enumerate(entries):
        img = read_image(img_path)
        if img is None:
            log(f'  skipped unreadable {img_path}')
            continue
        xy, des, size = ref_features(img, sift, clahe)
        if des is None or len(des) < 10:
            log(f'  skipped {cid}: too few features')
            continue
        owners.append(np.full(len(des), len(ids), np.int32))
        ids.append(cid)
        names.append(name)
        sizes.append(size)
        xys.append(xy)
        dess.append(des)
        if (i + 1) % 200 == 0:
            log(f'  {i + 1}/{len(entries)}')
    np.savez_compressed(path, version=INDEX_VERSION, ids=np.array(ids), names=np.array(names),
                        sizes=np.array(sizes, np.int32), xy=np.concatenate(xys), des=np.concatenate(dess).astype(np.float16),
                        owner=np.concatenate(owners), params=json.dumps({'short_side': REF_SHORT_SIDE,
                                                                         'features': REF_FEATURES}))
    log(f'  index: {len(ids)} cards, {sum(len(d) for d in dess)} features')


def load_index(path):
    z = np.load(path)
    if int(z['version']) != INDEX_VERSION:
        raise SystemExit('The card index is out of date: run build-references.bat again.')
    return {k: z[k] for k in z.files}


def load_cards():
    path = config.CARDS_DIR / 'cards.json'
    if not path.exists():
        raise SystemExit(f'{path} is missing: run build-references.bat (once, online).')
    return {c['id']: c for c in json.loads(path.read_text(encoding='utf-8'))}


# ---- Comparing sources -------------------------------------------------------------------------------------------

def _code_key(card):
    return re.sub(r'[^a-z0-9]+', '-', card['riftbound_id'].lower()).strip('-')


def _loose_key(card):
    return (card['set'].lower(), name_key(card['name']).replace(' ', ''), str(card.get('collector_number') or '').lower())


def compare_sources(log=print):
    """Downloads Riftcodex's card list and compares it with cards.json (the Hugging Face list). Writes
    cards/compare-sources.txt and keeps Riftcodex's list as cards/riftcodex.json."""
    out = config.CARDS_DIR
    hf = json.loads((out / 'cards.json').read_text(encoding='utf-8'))
    log('Fetching the card list from Riftcodex (this can take a minute)...')
    rc = fetch_riftcodex(log)
    (out / 'riftcodex.json').write_text(json.dumps(rc, indent=1, ensure_ascii=False), encoding='utf-8')

    hf_codes = {_code_key(c): c for c in hf}
    rc_codes = {_code_key(c): c for c in rc}
    hf_loose = {_loose_key(c) for c in hf}
    rc_loose = {_loose_key(c) for c in rc}
    hf_imgs = {c['image_url'].rsplit('/', 1)[-1] for c in hf}
    rc_imgs = {c['image_url'].rsplit('/', 1)[-1] for c in rc}

    def missing(src, other_codes, other_loose, other_imgs):
        # missing = not matched by code, by set+name+number, or by the very same image file
        return [c for c in src if _code_key(c) not in other_codes and _loose_key(c) not in other_loose
                and c['image_url'].rsplit('/', 1)[-1] not in other_imgs]

    only_rc = missing(rc, hf_codes, hf_loose, hf_imgs)
    only_hf = missing(hf, rc_codes, rc_loose, rc_imgs)
    from collections import Counter
    sets = sorted({c['set'] for c in hf} | {c['set'] for c in rc})
    hf_sets, rc_sets = Counter(c['set'] for c in hf), Counter(c['set'] for c in rc)

    lines = [f'Hugging Face: {len(hf)} cards. Riftcodex: {len(rc)} cards.', '', 'Per set (Hugging Face / Riftcodex):']
    lines += [f'  {s or "?":6s} {hf_sets[s]:5d} / {rc_sets[s]:<5d}' for s in sets]
    lines += [f'  same image files in both: {len(hf_imgs & rc_imgs)}', '']
    for title, cards in ((f'Only in Riftcodex ({len(only_rc)}):', only_rc), (f'Only in Hugging Face ({len(only_hf)}):', only_hf)):
        lines.append(title)
        for c in sorted(cards, key=lambda c: (c['set'], str(c.get('collector_number')), c['name'])):
            lines.append(f"  {c['set']:5s} {str(c.get('collector_number') or ''):12s} {c['type']:12s} "
                         f"{c['supertype']:10s} {c['name']}  [{c['riftbound_id']}]")
        lines.append('')
    report = '\n'.join(lines)
    (out / 'compare-sources.txt').write_text(report, encoding='utf-8')
    log(report)
    log(f'Saved: {out / "compare-sources.txt"}')
