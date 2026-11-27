"""The live detector: watches the overhead camera through OBS and sends each card played to the overlay.

It's meant to run unattended for a whole OBS session (obs-start-detector.lua starts it when OBS opens):

- Waiting: while OBS isn't recording or streaming, or the tournament scene isn't on program, it takes no
  screenshots. It checks OBS every 2 seconds.
- Watching: otherwise it takes 2 screenshots a second, crops them like the scene does, and hands them to the board
  tracker (board.py). Cards the tracker shows go to the overlay as `spotlight` messages. The control panel's `state`
  messages reset the card list when a game is recorded or a new match starts.
- Quiet: after a minute with nothing moving on the board (between games, a break), one look every 2 seconds and no
  frames saved, until something moves.
- With --with-obs it exits by itself once OBS has been gone for a minute. Only one detector runs at a time.

For checking things afterwards ("Checking a problem later" in the detector's README says how):
- logs/<started>.log: everything it decided, in words. logs/<started>.jsonl: the same, plus evidence, one JSON object
  a line. logs/<started>/: a picture of each card it named. logs/<started>-code.zip: the code that was running.
  Logs are never deleted.
- captures/<started>_live/: each stretch of recording or streaming, with the frames (so replay.bat can run the
  tracker over it again), the control panel's states, flags, shown cards and OBS's load. The oldest recordings are
  deleted once they pass `recordings_gb` (30 GB), except flagged ones.
- The control panel's Flag button marks a moment (a wrong, late or missing card); the recording it falls in is kept.
- Every 10 seconds the detector sends its status to the control panel.

It runs at below-normal priority and keeps OpenCV to two threads, so OBS always comes first.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from datetime import datetime
from pathlib import Path

import cv2

from . import config
from .board import Settings, Tracker
from .camera import ObsCamera, apply_crop, decode_jpeg
from .cards import load_cards, load_index
from .match import Identifier
from .obs import ObsClient, ObsError, read_tournament_message, tournament_message

LOGS_DIR = config.DETECTOR_DIR / 'logs'
LOCK_FILE = config.DETECTOR_DIR / '.detector.lock'

POLL_OBS_S = 2.0          # how often to check whether OBS is recording or streaming the tournament scene
QUIET_AFTER_S = 60.0      # board still this long: quiet
QUIET_INTERVAL_S = 2.0    # ...and look this often
HEARTBEAT_S = 10.0        # status to the control panel
STATUS_EVERY_S = 30.0     # status line in the log, and OBS's load in the recording
GEOMETRY_EVERY_S = 30.0   # re-read the camera's resolution and crop
PRUNE_EVERY_S = 600.0     # check the recordings' size
EXIT_WITHOUT_OBS_S = 60.0  # --with-obs: OBS gone this long, stop
FLAG_KEEPS_LAST_S = 600.0  # a flag while waiting marks the recording that ended this recently


def add_arguments(p):
    p.add_argument('--fps', type=float, default=2.0, help='screenshots per second while watching (default 2)')
    p.add_argument('--quality', type=int, default=85, help='screenshot JPEG quality, 1-100 (default 85)')
    p.add_argument('--no-send', action='store_true', help="don't send cards to the overlay, only log them")
    p.add_argument('--no-save-frames', action='store_true', help="don't record frames into captures\\")
    p.add_argument('--always', action='store_true',
                   help='watch whenever the camera has a picture, not only while OBS records or streams the scene')
    p.add_argument('--with-obs', action='store_true', help='started by OBS: stop once OBS has been gone for a minute')
    p.add_argument('--save-frames', action='store_true', help=argparse.SUPPRESS)  # the default now; still accepted
    p.add_argument('--scene', help='scene name (default "Live Tournaments")')
    p.add_argument('--source', help='camera source name (default "Overhead Camera")')


# ---- Pieces shared with replay, and tested on their own -----------------------------------------------------------

def reset_reason(before, after):
    """Why the card list should start again, going from one control panel state to the next, or None. A game is
    recorded when a game result appears; a new match clears them. Nothing else resets (e.g. the timer)."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return None
    played = lambda s: sum(1 for g in (s.get('games') or []) if g in (1, 2))  # noqa: E731
    a, b = played(before), played(after)
    if b > a:
        return 'Game recorded'
    if b < a:
        return 'New match' if b == 0 else 'Game result cleared'
    return None


def watching_wanted(recording, streaming, program_scene, scene, always=False):
    """(watch?, why not) from OBS's outputs and program scene."""
    if always:
        return True, ''
    if not (recording or streaming):
        return False, 'OBS is not recording or streaming'
    if program_scene != scene:
        return False, f'the scene on program is "{program_scene}", not "{scene}"'
    return True, ''


class Pace:
    """Watching or quiet: quiet once nothing has moved on the board for `after_s` and no card is waiting to be named
    again; watching again as soon as something moves."""

    def __init__(self, after_s=QUIET_AFTER_S):
        self.after_s = after_s
        self.last_motion = None
        self.quiet = False

    def update(self, t, moving, busy):
        """Returns 'quiet', 'watching' when that changes, else None."""
        if self.last_motion is None or moving or busy:
            self.last_motion = t
        quiet = t - self.last_motion >= self.after_s
        if quiet != self.quiet:
            self.quiet = quiet
            return 'quiet' if quiet else 'watching'
        return None

    def wake(self, t):
        self.last_motion, self.quiet = t, False


def to_prune(recordings, max_bytes):
    """recordings: [(name, bytes, keep)], oldest first. Returns the names to delete, oldest first, so that all of
    them together fit in max_bytes. Kept ones (flagged, or the one being recorded) are never deleted."""
    total = sum(b for _, b, _ in recordings)
    out = []
    for name, size, keep in recordings:
        if total <= max_bytes:
            break
        if not keep:
            out.append(name)
            total -= size
    return out


def folder_bytes(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def detector_recordings(captures_dir):
    """Recordings made by the detector (not by capture.bat), oldest first: [(path, keep)]."""
    out = []
    for d in sorted(Path(captures_dir).glob('*_live')):
        try:
            s = json.loads((d / 'session.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if s.get('from') == 'detector':
            out.append((d, (d / 'KEEP').exists()))
    return out


def prune_recordings(captures_dir, max_bytes, current=None, log=print):
    """Deletes the oldest detector recordings until they fit in max_bytes. Flagged (KEEP) ones and `current` stay."""
    recs = [(d, folder_bytes(d), keep or (current is not None and d.resolve() == Path(current).resolve()))
            for d, keep in detector_recordings(captures_dir)]
    names = to_prune([(str(d), b, k) for d, b, k in recs], max_bytes)
    for name in names:
        size = next(b for d, b, _ in recs if str(d) == name)
        try:
            shutil.rmtree(name)
            log(f'cleanup   deleted the recording {Path(name).name} ({size / 1e9:.1f} GB): recordings are kept under '
                f'{max_bytes / 1e9:.0f} GB')
        except OSError as e:
            log(f'cleanup   could not delete {name}: {e}')
    return names


def format_event(e):
    ev = e.evidence or {}
    detail = ''
    if 'inliers' in ev:
        detail = f"  [{ev['inliers']} matches, {round(100 * ev['coverage'])}% of the card, runner-up {ev['second']}]"
    where = ''
    if e.quad is not None:
        x, y = e.quad.mean(axis=0)
        where = f' at ({x:.0f}, {y:.0f})'
    label = {'shown': 'SHOWN', 'new': 'new', 'not-shown': 'not shown', 'moved': 'moved', 'dropped': 'dropped',
             'start': 'start', 'reset': 'RESET', 'camera': 'camera', 'stacks': 'decks', 'warning': 'WARNING'}
    return f'{label.get(e.kind, e.kind):9s}  {e.text}{where if e.kind in ("shown", "new", "not-shown", "dropped") else ""}{detail}'


def event_record(e):
    """A tracker event as JSON-friendly data, for the .jsonl log."""
    return {'t': round(e.t, 3), 'kind': e.kind, 'text': e.text,
            'card': (e.card or {}).get('id'), 'name': (e.card or {}).get('name'),
            'quad': None if e.quad is None else [[round(float(x), 1), round(float(y), 1)] for x, y in e.quad],
            'evidence': e.evidence}


def card_picture(board, quad, height=240):
    """A small picture of a named card, cropped from the board picture, for the log."""
    xs, ys = quad[:, 0], quad[:, 1]
    m = 0.15 * (xs.max() - xs.min())
    x0, y0 = int(max(0, xs.min() - m)), int(max(0, ys.min() - m))
    x1, y1 = int(min(board.shape[1], xs.max() + m)), int(min(board.shape[0], ys.max() + m))
    crop = board[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    return cv2.resize(crop, (max(1, round(crop.shape[1] * height / crop.shape[0])), height))


def spotlight_for(card):
    return {'image': card.get('image') or f"cards/{card['id']}.webp", 'name': card.get('name', '')}


def load_tracker(settings):
    cards = load_cards()
    index_path = config.CARDS_DIR / 'index.npz'
    if not index_path.exists():
        raise SystemExit(f'{index_path} is missing: run build-references.bat (once, online).')
    return Tracker(Identifier(load_index(index_path)), cards,
                   Settings.from_dict(settings.get('tracker'), settings.get('thresholds')))


def code_files():
    return sorted((config.DETECTOR_DIR / 'rbdetect').glob('*.py'))


def code_fingerprint():
    """What code is running: a hash of rbdetect/*.py, plus the git commit and whether the detector has uncommitted
    changes (when git is there)."""
    h = hashlib.sha1()
    for p in code_files():
        h.update(p.name.encode())
        h.update(p.read_bytes())
    out = {'code_sha1': h.hexdigest()[:12], 'git_commit': None, 'git_dirty': None}
    try:
        kw = {'cwd': config.DETECTOR_DIR, 'capture_output': True, 'text': True, 'timeout': 5}
        if sys.platform == 'win32':
            kw['creationflags'] = 0x08000000  # CREATE_NO_WINDOW
        r = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], **kw)
        if r.returncode == 0:
            out['git_commit'] = r.stdout.strip()
            r = subprocess.run(['git', 'status', '--porcelain', '--', '.'], **kw)
            out['git_dirty'] = bool(r.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return out


def go_easy_on_obs():
    """Below-normal priority and two OpenCV threads, so the detector never competes with OBS."""
    cv2.setNumThreads(2)
    if sys.platform == 'win32':
        import ctypes
        BELOW_NORMAL_PRIORITY_CLASS = 0x4000
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)
    else:
        os.nice(5)


def single_instance():
    """Holds a lock for as long as this process runs. Returns the open lock file, or None if another detector holds
    it (two detectors would show every card twice). The lock goes with the process, even if it crashes."""
    f = open(LOCK_FILE, 'a+')
    try:
        if sys.platform == 'win32':
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


# ---- Logs (kept) and recordings (cleaned up) ----------------------------------------------------------------------

class Log:
    """logs/<stamp>.log in words, logs/<stamp>.jsonl as data, logs/<stamp>/ pictures, logs/<stamp>-code.zip."""

    def __init__(self, stamp):
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        self.stamp = stamp
        self.path = LOGS_DIR / f'{stamp}.log'
        self.pictures = LOGS_DIR / stamp
        self.file = open(self.path, 'a', encoding='utf-8')
        self.data = open(LOGS_DIR / f'{stamp}.jsonl', 'a', encoding='utf-8')
        self.lock = threading.Lock()

    def __call__(self, text):
        line = f'{datetime.now():%H:%M:%S}  {text}'
        with self.lock:
            print(line, flush=True)  # (no console when started by OBS: then only the file)
            self.file.write(line + '\n')
            self.file.flush()

    def record(self, record_type, **data):
        """One line of logs/<stamp>.jsonl: {time, type (start, mode, event, flag, recording, error), ...}."""
        with self.lock:
            self.data.write(json.dumps({'time': datetime.now().isoformat(timespec='milliseconds'),
                                        'type': record_type, **data}, default=str) + '\n')
            self.data.flush()

    def picture(self, t, kind, name, board, quad):
        img = card_picture(board, quad)
        if img is not None:
            self.pictures.mkdir(exist_ok=True)
            safe = ''.join(ch if ch.isalnum() else '_' for ch in name)[:40]
            cv2.imwrite(str(self.pictures / f'{datetime.now():%H%M%S}_{t:07.1f}_{kind}_{safe}.jpg'), img)

    def snapshot_code(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for p in code_files():
                z.write(p, f'rbdetect/{p.name}')
        (LOGS_DIR / f'{self.stamp}-code.zip').write_bytes(buf.getvalue())

    def close(self):
        self.file.close()
        self.data.close()


class Recording:
    """One stretch of recording or streaming, in capture mode's layout (so replay.bat runs over it), plus what
    happened: captures/<stamp>_live/."""

    STAT_FIELDS = ['cpuUsage', 'averageFrameRenderTime', 'activeFps', 'renderSkippedFrames', 'outputSkippedFrames']

    def __init__(self, settings, size, crop, args, info):
        stamp = f'{datetime.now():%Y-%m-%d_%H%M%S}'
        self.dir = config.CAPTURES_DIR / f'{stamp}_live'
        n = 1
        while self.dir.exists():  # two recordings started in the same second
            n += 1
            self.dir = config.CAPTURES_DIR / f'{stamp}-{n}_live'
        (self.dir / 'frames').mkdir(parents=True)
        (self.dir / 'session.json').write_text(json.dumps({
            'started': datetime.now().isoformat(timespec='seconds'), 'scene': settings['scene'],
            'source': settings['source'], 'source_size': list(size), 'crop_ltrb': list(crop), 'fps': args.fps,
            'quality': args.quality, 'baseline_s': 0, 'from': 'detector', **info}, indent=2), encoding='utf-8')
        self.files = {}
        self.writers = {}
        for name, header in (('frames.csv', ['index', 't_s', 'request_ms', 'bytes', 'file', 'mode']),
                             ('shown.csv', ['t_s', 'card', 'name']), ('notes.csv', ['t_s', 'note']),
                             ('flags.csv', ['t_s', 'time', 'note']),
                             ('stats.csv', ['t_s', 'mode', 'frames', 'ms_median', 'ms_max', 'obs_ms_median']
                              + self.STAT_FIELDS + ['detector_cpu_s'])):
            self.files[name] = open(self.dir / name, 'w', newline='', encoding='utf-8')
            self.writers[name] = csv.writer(self.files[name])
            self.writers[name].writerow(header)
        self.events = open(self.dir / 'events.jsonl', 'a', encoding='utf-8')
        self.n = 0
        self.flags = 0

    def row(self, name, values):
        self.writers[name].writerow(values)
        self.files[name].flush()

    def frame(self, t, ms, data, mode):
        name = f'{self.n:06d}.jpg'
        (self.dir / 'frames' / name).write_bytes(data)
        self.writers['frames.csv'].writerow([self.n, round(t, 3), round(ms, 1), len(data), name, mode])
        self.n += 1
        if self.n % 20 == 0:
            self.files['frames.csv'].flush()

    def state(self, t, state):
        self.events.write(json.dumps({'t': round(t, 3), 'state': state}) + '\n')
        self.events.flush()

    def flag(self, t, note):
        self.row('flags.csv', [round(t, 3), datetime.now().isoformat(timespec='seconds'), note])
        (self.dir / 'KEEP').write_text('Flagged from the control panel: kept when old recordings are cleaned up.\n',
                                       encoding='utf-8')
        self.flags += 1

    def close(self):
        for f in self.files.values():
            f.close()
        self.events.close()


def flag_folder(folder, t, note):
    """A flag while waiting: noted in the recording that just ended, which is then kept."""
    with open(folder / 'flags.csv', 'a', newline='', encoding='utf-8') as f:
        csv.writer(f).writerow([round(t, 3), datetime.now().isoformat(timespec='seconds'), note])
    (folder / 'KEEP').write_text('Flagged from the control panel: kept when old recordings are cleaned up.\n',
                                 encoding='utf-8')


# ---- The detector -------------------------------------------------------------------------------------------------

class Detector:
    def __init__(self, args, settings, obs_cfg, log, tracker):
        self.args, self.settings, self.obs_cfg, self.log, self.tracker = args, settings, obs_cfg, log, tracker
        self.max_bytes = float(settings.get('recordings_gb', 30)) * 1e9
        self.t0 = time.monotonic()
        self.inbox = queue.Queue()        # control panel messages, from the WebSocket reader thread
        self.client = self.cam = self.rec = None
        self.last_rec = None              # (folder, ended at) of the recording that ended last
        self.state = None                 # the control panel's last state
        self.mode = 'starting'            # starting | waiting | watching | quiet | no camera | no OBS
        self.why_waiting = ''
        self.pace = Pace()
        self.need_resync = False
        self.shown_game = 0
        self.last_shown = ''
        self.unreachable_since = None
        self.stats = {'frames': 0, 'ms': [], 'obs_ms': []}
        self.obs_before = {}
        self.next = {'poll': 0.0, 'heartbeat': 0.0, 'status': STATUS_EVERY_S, 'geometry': 0.0, 'prune': 0.0}
        self.pruning = None
        self.info = {'detector': {**code_fingerprint(), 'log': log.path.name, 'pid': os.getpid()},
                     'thresholds': vars(tracker.s.thresholds),
                     'tracker': {k: v for k, v in vars(tracker.s).items() if k != 'thresholds'},
                     'cards': len(tracker.cards)}

    def now(self):
        return time.monotonic() - self.t0

    # -- messages --

    def on_event(self, event_type, event_data):
        msg = read_tournament_message(event_type, event_data)
        if msg and msg.get('type') in ('state', 'flag'):
            self.inbox.put(msg)

    def handle_inbox(self):
        while not self.inbox.empty():
            msg = self.inbox.get()
            t = self.now()
            if msg['type'] == 'state' and isinstance(msg.get('state'), dict):
                if self.rec:
                    self.rec.state(t, msg['state'])
                why = reset_reason(self.state, msg['state'])
                self.state = msg['state']
                self.tracker.set_legends([p.get('legend') for p in (self.state or {}).get('players', [])])
                if why:
                    e = self.tracker.reset(t, why)
                    self.shown_game = 0
                    self.log(format_event(e))
                    self.log.record('event', **event_record(e))
            elif msg['type'] == 'flag':
                note = str((msg.get('flag') or {}).get('note') or '')[:200]
                where = 'no recording'
                if self.rec:
                    self.rec.flag(t, note)
                    where = self.rec.dir.name
                elif self.last_rec and t - self.last_rec[1] < FLAG_KEEPS_LAST_S:
                    flag_folder(self.last_rec[0], t, note)
                    where = self.last_rec[0].name + ' (just ended)'
                self.log(f'FLAG      {note or "(no note)"}  [mode {self.mode}; recording: {where}]')
                self.log.record('flag', t=round(t, 3), note=note, mode=self.mode, recording=where)
                self.heartbeat(force=True)

    def heartbeat(self, force=False):
        t = self.now()
        if not force and t < self.next['heartbeat']:
            return
        self.next['heartbeat'] = t + HEARTBEAT_S
        if not (self.client and self.client.connected):
            return
        status = {'mode': self.mode, 'why': self.why_waiting if self.mode == 'waiting' else '',
                  'shown': self.shown_game, 'last': self.last_shown, 'flags': self.rec.flags if self.rec else 0,
                  'recording': self.rec.dir.name if self.rec else '', 'sending': not self.args.no_send}
        try:
            self.client.broadcast(tournament_message('detector', detector=status))
        except ObsError:
            pass

    def set_mode(self, mode, why=''):
        if mode == self.mode and why == self.why_waiting:
            return
        old, self.mode, self.why_waiting = self.mode, mode, why
        text = {'waiting': f'waiting: {why}', 'watching': 'watching the board',
                'quiet': f'quiet: nothing has moved on the board for {QUIET_AFTER_S:.0f} s',
                'no camera': f'no picture from "{self.settings["source"]}": {why}', 'no OBS': f"can't reach OBS: {why}"}
        self.log(f'mode      {text.get(mode, mode)}')
        self.log.record('mode', mode=mode, was=old, why=why)
        self.heartbeat(force=True)

    # -- recordings --

    def start_recording(self):
        if self.args.no_save_frames or self.rec:
            return
        size, crop = self.cam.source_size, self.cam.crop
        self.rec = Recording(self.settings, size, crop, self.args, self.info)
        if self.state is not None:
            self.rec.state(self.now(), self.state)
        self.log(f'recording frames into {self.rec.dir}')
        self.log.record('recording', started=self.rec.dir.name)
        self.prune()

    def end_recording(self):
        if self.rec:
            self.rec.close()
            self.log(f'recording ended: {self.rec.dir.name}, {self.rec.n} frames, {self.rec.flags} flags')
            self.log.record('recording', ended=self.rec.dir.name, frames=self.rec.n, flags=self.rec.flags)
            self.last_rec = (self.rec.dir, self.now())
            self.rec = None

    def prune(self):
        """Cleans up old recordings in the background (it can take a few seconds)."""
        self.next['prune'] = self.now() + PRUNE_EVERY_S
        if self.pruning and self.pruning.is_alive():
            return
        current = self.rec.dir if self.rec else None
        self.pruning = threading.Thread(target=prune_recordings, args=(config.CAPTURES_DIR, self.max_bytes, current),
                                        kwargs={'log': self.log}, daemon=True)
        self.pruning.start()

    # -- OBS --

    def connect(self):
        self.client = ObsClient(self.obs_cfg['host'], self.obs_cfg['port'], self.obs_cfg['password'],
                                on_event=self.on_event)
        self.client.connect()
        self.cam = ObsCamera(self.client, self.settings['scene'], self.settings['source'])
        version = self.client.request('GetVersion')
        self.info['obs_version'] = version.get('obsVersion')
        self.info['obs_websocket_version'] = version.get('obsWebSocketVersion')
        self.log(f'connected to OBS {version.get("obsVersion")}')
        self.client.broadcast(tournament_message('hello'))  # the control panel answers with the match state
        self.unreachable_since = None
        self.next['poll'] = self.next['geometry'] = 0.0

    def obs_wants_watching(self):
        rec = self.client.request('GetRecordStatus').get('outputActive', False)
        stream = self.client.request('GetStreamStatus').get('outputActive', False)
        r = self.client.request('GetCurrentProgramScene')
        scene = r.get('currentProgramSceneName') or r.get('sceneName') or ''
        return watching_wanted(rec, stream, scene, self.settings['scene'], self.args.always)

    def obs_load(self):
        s = self.client.request('GetStats')
        delta = {k: s.get(k, 0) - self.obs_before.get(k, s.get(k, 0)) for k in ('renderSkippedFrames', 'outputSkippedFrames')}
        self.obs_before.update({k: s.get(k, 0) for k in delta})
        return s, delta

    # -- the loop --

    def status_line(self):
        t = self.now()
        self.next['status'] = t + STATUS_EVERY_S
        if self.mode not in ('watching', 'quiet') or not self.stats['ms']:
            return
        ms, om = sorted(self.stats['ms']), sorted(self.stats['obs_ms'])
        on_board = sum(1 for c in self.tracker.list if c.status not in ('previous', 'glimpse'))
        s, delta = self.obs_load()
        self.log(f'status    {self.mode}: {self.stats["frames"]} frames, {ms[len(ms) // 2]:.0f} ms each (slowest '
                 f'{ms[-1]:.0f}), OBS answers in {om[len(om) // 2]:.0f} ms, {on_board} cards on the board, card size '
                 f'{self.tracker.card_px:.0f} px. OBS: CPU {s.get("cpuUsage", 0):.1f}%, render '
                 f'{s.get("averageFrameRenderTime", 0):.2f} ms, skipped +{delta["renderSkippedFrames"]} rendering '
                 f'+{delta["outputSkippedFrames"]} encoding')
        if self.rec:
            self.rec.row('stats.csv', [round(t, 1), self.mode, self.stats['frames'], round(ms[len(ms) // 2], 1),
                                       round(ms[-1], 1), round(om[len(om) // 2], 1)]
                         + [s.get(k) for k in Recording.STAT_FIELDS[:3]]
                         + [delta['renderSkippedFrames'], delta['outputSkippedFrames'], round(time.process_time(), 1)])
        self.stats = {'frames': 0, 'ms': [], 'obs_ms': []}

    def no_camera(self, t, e):
        """The camera source has no picture (or the screenshot failed) while OBS is fine: try again in 5 s."""
        if not self.client.connected:
            raise e
        self.end_recording()
        self.need_resync = True
        self.next['geometry'] = t + 5
        self.set_mode('no camera', str(e))
        return 1.0

    def step(self):
        """One turn of the loop. Returns how long to wait before the next."""
        t = self.now()
        self.handle_inbox()
        if t >= self.next['poll']:
            self.next['poll'] = t + POLL_OBS_S
            want, why = self.obs_wants_watching()
            if not want:
                self.end_recording()
                self.need_resync = True
                self.set_mode('waiting', why)
            elif self.mode in ('waiting', 'starting'):
                self.next['geometry'] = 0.0
                self.mode = 'resuming'
        if self.mode in ('waiting', 'starting'):
            self.heartbeat()
            return 0.5
        if t >= self.next['geometry']:
            self.next['geometry'] = t + GEOMETRY_EVERY_S
            try:
                self.cam.refresh_geometry()
            except ObsError as e:
                return self.no_camera(t, e)
            if self.mode in ('resuming', 'no camera'):
                if self.need_resync:
                    self.tracker.resync()
                    self.need_resync = False
                self.pace.wake(t)
                self.set_mode('watching')
                self.start_recording()
        if self.mode == 'no camera':
            self.heartbeat()
            return 1.0

        r0 = time.monotonic()
        try:
            data = self.cam.screenshot_jpeg(quality=self.args.quality)
        except ObsError as e:
            return self.no_camera(t, e)
        obs_ms = (time.monotonic() - r0) * 1000
        board = apply_crop(decode_jpeg(data), self.cam.crop, self.cam.source_size)
        p0 = time.monotonic()
        try:
            events = self.tracker.process(board, t)
        except Exception:  # a bug mustn't stop the detector mid-match: log it and carry on
            self.log('ERROR     ' + traceback.format_exc().strip().replace('\n', '\n          '))
            self.log.record('error', where='tracker', trace=traceback.format_exc())
            events = []
        self.stats['ms'].append((time.monotonic() - p0) * 1000)
        self.stats['obs_ms'].append(obs_ms)
        self.stats['frames'] += 1
        was_quiet = self.mode == 'quiet'
        if self.rec and (not was_quiet or self.tracker.moving):
            self.rec.frame(t, obs_ms, data, self.mode)
        for e in events:
            self.log.record('event', **event_record(e))
            if e.kind == 'moved':
                continue
            self.log(format_event(e))
            if e.card and e.quad is not None and e.kind in ('shown', 'new', 'not-shown'):
                self.log.picture(t, e.kind, e.card.get('name', ''), board, e.quad)
            if e.kind == 'reset':
                self.shown_game = 0
            if e.kind == 'shown':
                self.shown_game += 1
                self.last_shown = e.card.get('name', '')
                if self.rec:
                    self.rec.row('shown.csv', [round(t, 3), e.card.get('id'), e.card.get('name')])
                if not self.args.no_send:
                    self.client.broadcast(tournament_message('spotlight', spotlight=spotlight_for(e.card)))
                self.heartbeat(force=True)
        change = self.pace.update(t, self.tracker.moving, self.tracker.busy or not self.tracker.started)
        if change:
            self.set_mode(change)
        if t >= self.next['status']:
            self.status_line()
        if t >= self.next['prune']:
            self.prune()
        self.heartbeat()
        interval = QUIET_INTERVAL_S if self.mode == 'quiet' else 1.0 / self.args.fps
        return max(0.0, interval - (self.now() - t))

    def run(self):
        while True:
            try:
                if not (self.client and self.client.connected):
                    self.connect()
                    self.set_mode('starting')
                time.sleep(self.step())
            except ObsError as e:
                t = self.now()
                if self.client:
                    self.client.close()
                self.end_recording()
                self.need_resync = True
                if self.unreachable_since is None:
                    self.unreachable_since = t
                self.set_mode('no OBS', str(e))
                if self.args.with_obs and t - self.unreachable_since > EXIT_WITHOUT_OBS_S:
                    self.log(f'OBS has been gone for over {EXIT_WITHOUT_OBS_S:.0f} s: stopping.')
                    return
                time.sleep(5)
            except (KeyboardInterrupt, SystemExit):
                raise
            except Exception:  # anything else: log it, wait a moment, carry on
                self.log('ERROR     ' + traceback.format_exc().strip().replace('\n', '\n          '))
                self.log.record('error', where='loop', trace=traceback.format_exc())
                time.sleep(2)

    def close(self):
        self.end_recording()
        if self.client:
            if self.client.connected:
                self.mode = 'stopped'
                self.heartbeat(force=True)
            self.client.close()


def run(args):
    lock = single_instance()
    stamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    if lock is None:
        # Another detector is running (OBS started one, say): leave a note and stop.
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOGS_DIR / 'already-running.log', 'a', encoding='utf-8') as f:
            f.write(f'{stamp}  another detector is already running, so this one stopped (pid {os.getpid()})\n')
        print('Another card detector is already running (started by OBS?). Stop it first, or use that one.')
        return 1
    log = Log(stamp)
    detector = None
    try:
        settings = config.load_settings({'scene': args.scene, 'source': args.source})
        obs_cfg = config.load_obs_config()
        go_easy_on_obs()
        log(f'Card detector. Log: {log.path}' + ('  (started by OBS)' if args.with_obs else ''))
        log.snapshot_code()
        log('Loading the card index...')
        tracker = load_tracker(settings)
        detector = Detector(args, settings, obs_cfg, log, tracker)
        d = detector.info['detector']
        log(f'{len(tracker.cards)} cards loaded. Code {d["code_sha1"]}'
            + (f', git {d["git_commit"]}{" + uncommitted changes" if d["git_dirty"] else ""}' if d['git_commit'] else '')
            + f'. Watching "{settings["source"]}" '
            + ('always' if args.always else f'while OBS records or streams "{settings["scene"]}"')
            + ('. Not sending cards to the overlay (--no-send).' if args.no_send else '.')
            + ('' if args.no_save_frames else f' Recordings are kept under {detector.max_bytes / 1e9:.0f} GB.'))
        log.record('start', **detector.info, args=vars(args), settings=settings)
        if sys.stdin and sys.stdin.isatty() and not args.with_obs:
            def read_notes():  # in a console, Enter notes the moment a card lands (for comparing in replay)
                for line in sys.stdin:
                    t = detector.now()
                    if detector.rec:
                        detector.rec.row('notes.csv', [round(t, 3), line.strip()])
                    log(f'note      at {t:.1f} s' + (f': {line.strip()}' if line.strip() else ''))
            threading.Thread(target=read_notes, daemon=True).start()
        detector.run()
    except KeyboardInterrupt:
        log('Stopped (Ctrl+C).')
    except SystemExit as e:
        log(f'Stopped: {e}')
        return 1
    except Exception:
        log('CRASHED   ' + traceback.format_exc().strip().replace('\n', '\n          '))
        log.record('error', where='run', trace=traceback.format_exc())
        return 1
    finally:
        if detector:
            detector.close()
        log('Detector stopped.')
        log.close()
        lock.close()
    return 0
