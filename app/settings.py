"""The three things a user can change. Small, validated, local."""
import json, os, re, tempfile
from pathlib import Path

DEFAULTS = {'duration': 10, 'color_frame': 'ffcf77', 'color_price': 'ffcf77'}
MIN_SECONDS, MAX_SECONDS = 3, 30
COLORS = ('color_frame', 'color_price')
KEY_COLOR = 'ff00ff'                 # the overlay's transparent colour: choosing it would make the frame invisible
HEX = re.compile(r'[0-9a-f]{6}')


def validated(raw):
    d = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return d
    v = raw.get('duration')
    if type(v) is int and MIN_SECONDS <= v <= MAX_SECONDS:
        d['duration'] = v
    for k in COLORS:
        v = raw.get(k)
        if isinstance(v, str):
            v = v.lstrip('#').lower()
            if HEX.fullmatch(v) and v != KEY_COLOR:
                d[k] = v
    return d


def load(path):
    try:
        return validated(json.loads(Path(path).read_text(encoding='utf8')))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(path, raw):
    path = Path(path)
    d = validated(raw)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump(d, f, indent=2)
        os.replace(tmp, path)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()
    return d
