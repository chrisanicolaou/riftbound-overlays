"""Replay: runs the board tracker over a recording (capture mode's folder, or the live detector's --save-frames),
exactly as it would have run live, and prints what it would have shown.

If the recording has notes (Enter pressed as each card landed), each note is listed with what was shown after it,
and anything shown with no note before it is flagged.

  python -m rbdetect replay captures\\2026-11-23_180238 [--save-cards]
"""
import csv
import json
import time
from pathlib import Path

import cv2

from . import config
from .camera import apply_crop
from .cards import read_image
from .detect import card_picture, format_event, load_tracker, reset_reason

NOTE_WINDOW_S = (-2.0, 15.0)  # a shown card belongs to a note if it comes this soon before/after it
FLAG_WINDOW_S = (60.0, 10.0)  # decisions this long before / after a flag are listed with it


def add_arguments(p):
    p.add_argument('folder', help='a folder under detector\\captures')
    p.add_argument('--save-cards', action='store_true', help="save a picture of each card it named into <folder>\\replay")
    p.add_argument('--quiet', action='store_true', help='only print shown cards and the summary')


def run(args):
    folder = Path(args.folder)
    if not folder.is_absolute() and not folder.exists():
        folder = config.CAPTURES_DIR / folder
    session = json.loads((folder / 'session.json').read_text(encoding='utf-8'))
    size, crop = session['source_size'], session['crop_ltrb']
    frames = list(csv.DictReader(open(folder / 'frames.csv', encoding='utf-8')))
    states = []
    if (folder / 'events.jsonl').exists():
        states = [json.loads(line) for line in open(folder / 'events.jsonl', encoding='utf-8') if line.strip()]
    notes = []
    if (folder / 'notes.csv').exists():
        notes = [(float(r['t_s']), r['note']) for r in csv.DictReader(open(folder / 'notes.csv', encoding='utf-8'))]
    flags = []
    if (folder / 'flags.csv').exists():
        flags = [(float(r['t_s']), r['time'], r['note']) for r in csv.DictReader(open(folder / 'flags.csv', encoding='utf-8'))]
    out_dir = folder / 'replay'
    if args.save_cards:
        out_dir.mkdir(exist_ok=True)

    print(f'{folder.name}: {len(frames)} frames, {len(notes)} notes, {len(flags)} flags, {len(states)} control panel '
          f'states. Camera {size[0]}x{size[1]}, crop L{crop[0]} T{crop[1]} R{crop[2]} B{crop[3]}.')
    det = session.get('detector')
    if det:
        print(f"Recorded by detector code {det.get('code_sha1')} (git {det.get('git_commit')}"
              f"{', with uncommitted changes' if det.get('git_dirty') else ''}); its log: logs\\{det.get('log')}. "
              f"Replaying with the code and settings here now.")
    tracker = load_tracker(config.load_settings())
    shown, times, state, si, decided = [], [], None, 0, []
    for row in frames:
        t = float(row['t_s'])
        while si < len(states) and states[si]['t'] <= t:
            why = reset_reason(state, states[si]['state'])
            state = states[si]['state']
            si += 1
            tracker.set_legends([p.get('legend') for p in (state or {}).get('players', [])])
            if why:
                print(f'{t:7.1f} s  {format_event(tracker.reset(t, why))}')
        img = read_image(folder / 'frames' / row['file'])
        if img is None:
            continue
        board = apply_crop(img, crop, size)
        t0 = time.perf_counter()
        events = tracker.process(board, t)
        times.append((time.perf_counter() - t0) * 1000)
        for e in events:
            if e.kind == 'shown':
                shown.append(e)
            if e.kind in ('shown', 'new', 'not-shown', 'dropped'):
                decided.append(e)
            if not args.quiet or e.kind in ('shown', 'reset', 'camera'):
                print(f'{t:7.1f} s  {format_event(e)}')
            if args.save_cards and e.card and e.quad is not None and e.kind in ('shown', 'new', 'not-shown'):
                pic = card_picture(board, e.quad)
                if pic is not None:
                    safe = ''.join(ch if ch.isalnum() else '_' for ch in e.card.get('name', ''))[:40]
                    cv2.imwrite(str(out_dir / f'{t:07.1f}_{e.kind}_{safe}.jpg'), pic)

    times.sort()
    print(f'\nTracker time per frame: median {times[len(times) // 2]:.0f} ms, 95th percentile '
          f'{times[int(len(times) * 0.95)]:.0f} ms, slowest {times[-1]:.0f} ms (one CPU core).')
    on_board = sorted(f'{c.name} ({c.status}{": " + c.why if c.why else ""})' for c in tracker.list)
    print(f'Cards on the list at the end: {len(on_board)}')
    for line in on_board:
        print(f'  {line}')
    print(f'\nShown: {len(shown)}')
    for e in shown:
        print(f"  {e.t:7.1f} s  {e.card.get('name')}  (first named at {e.evidence.get('first_t', e.t):.1f} s)")
    if notes:
        print('\nNotes (Enter pressed) and what was shown after each:')
        used = set()
        for i, (nt, text) in enumerate(notes):
            end = notes[i + 1][0] + NOTE_WINDOW_S[0] if i + 1 < len(notes) else float('inf')
            mine = [e for e in shown if nt + NOTE_WINDOW_S[0] <= e.t <= min(nt + NOTE_WINDOW_S[1], end)
                    and id(e) not in used]
            used.update(id(e) for e in mine)
            got = ', '.join(f"{e.card.get('name')} at {e.t - nt:+.1f} s" for e in mine) or 'nothing'
            print(f'  {nt:7.1f} s  {text or "(no name typed)":24s} -> {got}')
        stray = [e for e in shown if id(e) not in used]
        for e in stray:
            print(f"  shown with no note before it: {e.card.get('name')} at {e.t:.1f} s")
    if flags:
        print(f'\nFlags (from the control panel) and what the detector decided in the {FLAG_WINDOW_S[0]:.0f} s before '
              f'and {FLAG_WINDOW_S[1]:.0f} s after each:')
        for ft, when, note in flags:
            print(f'  {ft:7.1f} s  ({when})  {note or "(no note)"}')
            near = [e for e in decided if ft - FLAG_WINDOW_S[0] <= e.t <= ft + FLAG_WINDOW_S[1]]
            for e in near:
                print(f'      {e.t - ft:+6.1f} s  {format_event(e)}')
            if not near:
                print('      (nothing named or shown then)')
    return 0
