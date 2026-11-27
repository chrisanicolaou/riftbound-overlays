"""Capture mode: records what the detector will see, for testing and tuning.

Saves the overhead camera's screenshots exactly as OBS returns them (full frame, uncropped JPEG), plus:
  session.json  the source's resolution and its crop in the scene
  frames.csv    one row per frame: time, how long OBS took to answer, size
  stats.csv     OBS's own stats every 5 s (CPU, render time, skipped frames), to see whether capturing slows OBS
  notes.csv     a timestamp each time you press Enter in this window (type a card name first if you like)
  events.jsonl  the control panel's `state` messages (game results, legends), as they arrive

The first `--baseline` seconds only record OBS's stats, without screenshots, so there is something to compare with.
"""
import csv
import json
import shutil
import sys
import threading
import time
from datetime import datetime

from . import config
from .camera import ObsCamera
from .obs import ObsClient, ObsError, read_tournament_message

STATS_EVERY_S = 5.0
STAT_FIELDS = ['cpuUsage', 'memoryUsage', 'activeFps', 'averageFrameRenderTime', 'renderSkippedFrames',
               'renderTotalFrames', 'outputSkippedFrames', 'outputTotalFrames']


def add_arguments(p):
    p.add_argument('--fps', type=float, default=2.0, help='screenshots per second (default 2)')
    p.add_argument('--quality', type=int, default=85, help='JPEG quality, 1-100 (default 85)')
    p.add_argument('--minutes', type=float, default=0, help='stop after this many minutes (default: until Ctrl+C)')
    p.add_argument('--baseline', type=float, default=20, help='seconds of OBS stats before screenshots start')
    p.add_argument('--scene', help='scene name (default "Live Tournaments")')
    p.add_argument('--source', help='camera source name (default "Overhead Camera")')


def run(args):
    settings = config.load_settings({'scene': args.scene, 'source': args.source})
    obs_cfg = config.load_obs_config()
    t0 = time.monotonic()
    now = lambda: time.monotonic() - t0  # noqa: E731
    early_events, events_file = [], None

    def on_event(event_type, event_data):
        msg = read_tournament_message(event_type, event_data)
        if msg and msg.get('type') == 'state':
            line = json.dumps({'t': round(now(), 3), 'state': msg.get('state')}) + '\n'
            if events_file is None:
                early_events.append(line)
            else:
                events_file.write(line)
                events_file.flush()

    client = ObsClient(obs_cfg['host'], obs_cfg['port'], obs_cfg['password'], on_event=on_event)
    try:
        client.connect()
        cam = ObsCamera(client, settings['scene'], settings['source'])
        size, crop = cam.refresh_geometry()
        version = client.request('GetVersion')
    except ObsError as e:
        print(f'Error: {e}')
        return 1

    session = config.CAPTURES_DIR / datetime.now().strftime('%Y-%m-%d_%H%M%S')
    frames_dir = session / 'frames'
    frames_dir.mkdir(parents=True)
    events_file = open(session / 'events.jsonl', 'a', encoding='utf-8')
    events_file.writelines(early_events)
    (session / 'session.json').write_text(json.dumps({
        'started': datetime.now().isoformat(timespec='seconds'),
        'scene': settings['scene'], 'source': settings['source'],
        'source_size': size, 'crop_ltrb': crop,
        'fps': args.fps, 'quality': args.quality, 'baseline_s': args.baseline,
        'obs_version': version.get('obsVersion'), 'obs_websocket_version': version.get('obsWebSocketVersion'),
    }, indent=2), encoding='utf-8')

    print(f'Recording "{settings["source"]}" at {size[0]}x{size[1]} (crop L{crop[0]} T{crop[1]} R{crop[2]} '
          f'B{crop[3]}) into:\n  {session}')
    print(f'For the first {args.baseline:.0f} s only OBS stats are recorded, then screenshots start at '
          f'{args.fps:g} per second.')
    print('Press Enter whenever a card is played (type its name first if you like). Ctrl+C stops.\n')

    notes = open(session / 'notes.csv', 'a', newline='', encoding='utf-8')
    notes_w = csv.writer(notes)
    notes_w.writerow(['t_s', 'note'])

    def read_notes():
        for line in sys.stdin:
            notes_w.writerow([round(now(), 3), line.strip()])
            notes.flush()
            print(f'  note at {now():.1f} s' + (f': {line.strip()}' if line.strip() else ''))

    threading.Thread(target=read_notes, daemon=True).start()

    frames = open(session / 'frames.csv', 'w', newline='', encoding='utf-8')
    frames_w = csv.writer(frames)
    frames_w.writerow(['index', 't_s', 'request_ms', 'bytes', 'file'])
    stats = open(session / 'stats.csv', 'w', newline='', encoding='utf-8')
    stats_w = csv.writer(stats)
    stats_w.writerow(['t_s', 'capturing'] + STAT_FIELDS + ['detector_cpu_s'])

    interval = 1.0 / args.fps
    end = args.minutes * 60 + args.baseline if args.minutes else float('inf')
    n, total_bytes, latencies = 0, 0, []
    next_shot, next_stats = args.baseline, 0.0
    last_skipped = None
    try:
        while now() < end:
            t = now()
            if t >= next_stats:
                next_stats = t + STATS_EVERY_S
                s = client.request('GetStats')
                capturing = t >= args.baseline
                stats_w.writerow([round(t, 3), int(capturing)] + [s.get(f) for f in STAT_FIELDS]
                                 + [round(time.process_time(), 2)])
                stats.flush()
                skipped = (s.get('renderSkippedFrames', 0), s.get('outputSkippedFrames', 0))
                d_sk = (skipped[0] - last_skipped[0], skipped[1] - last_skipped[1]) if last_skipped else (0, 0)
                last_skipped = skipped
                avg = sum(latencies[-20:]) / len(latencies[-20:]) if latencies else 0
                free_gb = shutil.disk_usage(session).free / 1e9
                print(f'{t:7.1f} s  frames {n:5d}  OBS answers in {avg:4.0f} ms  OBS CPU {s.get("cpuUsage", 0):5.1f}%'
                      f'  render {s.get("averageFrameRenderTime", 0):5.2f} ms  skipped +{d_sk[0]} render '
                      f'+{d_sk[1]} output  {total_bytes / 1e6:7.0f} MB saved, {free_gb:.0f} GB free'
                      + ('' if capturing else '  (baseline)'))
            if t >= next_shot:
                next_shot = max(next_shot + interval, t)
                r0 = time.monotonic()
                data = cam.screenshot_jpeg(quality=args.quality)
                ms = (time.monotonic() - r0) * 1000
                name = f'{n:06d}.jpg'
                (frames_dir / name).write_bytes(data)
                frames_w.writerow([n, round(t, 3), round(ms, 1), len(data), name])
                n += 1
                total_bytes += len(data)
                latencies.append(ms)
                if n % 20 == 0:
                    frames.flush()
            time.sleep(max(0.0, min(next_shot, next_stats) - now()))
    except KeyboardInterrupt:
        pass
    except ObsError as e:
        print(f'\nStopped: {e}')
    finally:
        for f in (frames, stats, notes, events_file):
            f.close()
        client.close()
    if latencies:
        latencies.sort()
        print(f'\nSaved {n} frames ({total_bytes / 1e6:.0f} MB). OBS answered in {latencies[len(latencies) // 2]:.0f} ms '
              f'(median), {latencies[int(len(latencies) * 0.95)]:.0f} ms (95th percentile).')
    print(f'Folder: {session}')
    return 0
