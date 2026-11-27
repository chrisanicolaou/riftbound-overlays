"""Paths and settings. The OBS connection comes from tournament/config.js (the same file the overlay uses), so the
password is only ever typed in one place."""
import json
import re
from pathlib import Path

DETECTOR_DIR = Path(__file__).resolve().parent.parent
TOURNAMENT_DIR = DETECTOR_DIR.parent
CARDS_DIR = TOURNAMENT_DIR / 'cards'          # reference images + cards.json + index.npz (git-ignored)
CAPTURES_DIR = DETECTOR_DIR / 'captures'      # capture mode's recordings (git-ignored)
SETTINGS_FILE = DETECTOR_DIR / 'settings.json'  # optional local overrides (git-ignored)

DEFAULTS = {
    'scene': 'Live Tournaments',
    'source': 'Overhead Camera',
}

_BLOCK_COMMENT = re.compile(r'/\*.*?\*/', re.S)
_PAIR = re.compile(r"""(\w+)\s*:\s*('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?|true|false)""")


def _js_value(raw):
    if raw in ('true', 'false'):
        return raw == 'true'
    if raw[0] == '"':
        return json.loads(raw)
    if raw[0] == "'":
        return re.sub(r'\\(.)', r'\1', raw[1:-1])
    return float(raw) if '.' in raw else int(raw)


def parse_config_js(text):
    """Reads the `key: value` pairs of config.js's RB_CONFIG object. Commented-out lines are skipped."""
    text = _BLOCK_COMMENT.sub('', text)
    out = {}
    for line in text.splitlines():
        if line.strip().startswith('//'):
            continue
        for key, raw in _PAIR.findall(line):
            out[key] = _js_value(raw)
    return out


def load_obs_config():
    values = {'obsHost': '127.0.0.1', 'obsPort': 4455, 'obsPassword': ''}
    example = TOURNAMENT_DIR / 'config.example.js'
    real = TOURNAMENT_DIR / 'config.js'
    if example.exists():
        values.update(parse_config_js(example.read_text(encoding='utf-8')))
    if not real.exists():
        raise SystemExit(f'{real} is missing. Copy config.example.js to config.js and add the OBS WebSocket password '
                         '(see tournament/README.md, "Setup").')
    values.update(parse_config_js(real.read_text(encoding='utf-8')))
    return {'host': str(values['obsHost']), 'port': int(values['obsPort']), 'password': str(values['obsPassword'])}


def load_settings(overrides=None):
    settings = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        settings.update(json.loads(SETTINGS_FILE.read_text(encoding='utf-8')))
    for k, v in (overrides or {}).items():
        if v is not None:
            settings[k] = v
    return settings
