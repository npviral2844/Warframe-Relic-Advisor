"""Small validated local settings. No dependencies or network."""
import json, os, re, tempfile
from pathlib import Path

DEFAULTS = {'auto': True, 'shortcut': 'Ctrl + Alt + R', 'duration': 10, 'opacity': 100, 'style': 'All rewards',
            'headline': 'Platinum', 'min_plat': 0,
            'overlay_scale': 100, 'overlay_dx': 0, 'overlay_dy': 0,
            'show_ducats': True, 'show_best': True, 'show_collection': True, 'show_vaulted': True, 'show_set': False, 'show_volume': False, 'clipboard': False,
            'color_plat': 'ffcf77', 'color_ducat': 'e8a24c', 'color_collect': '6fdc9f'}
KEYS = {'Ctrl + Alt + R': (0x4003, ord('R')), 'Ctrl + Shift + R': (0x4006, ord('R')), 'Ctrl + Alt + F8': (0x4003, 0x77),
        'F8': (0x4000, 0x77), 'F9': (0x4000, 0x78), 'F10': (0x4000, 0x79)}
CHOICES = {'shortcut': tuple(KEYS), 'style': ('All rewards', 'Best only'), 'headline': ('Platinum', 'Ducats', 'Collection first')}
RANGES = {'duration': (2, 20), 'opacity': (60, 100), 'min_plat': (0, 1000), 'overlay_scale': (70, 160),
          'overlay_dx': (-150, 150), 'overlay_dy': (-150, 150)}
BOOLS = ('auto', 'show_best', 'show_ducats', 'show_collection', 'show_vaulted', 'show_set', 'show_volume', 'clipboard')
COLORS = ('color_plat', 'color_ducat', 'color_collect')
HEX = re.compile(r'[0-9a-fA-F]{6}')


def validated(raw):
    d = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return d
    for k, options in CHOICES.items():
        if isinstance(raw.get(k), str) and raw[k] in options:
            d[k] = raw[k]
    for k in BOOLS:
        if type(raw.get(k)) is bool:
            d[k] = raw[k]
    for k, (lo, hi) in RANGES.items():
        if type(raw.get(k)) is int and lo <= raw[k] <= hi:
            d[k] = raw[k]
    for k in COLORS:
        v = raw.get(k)
        if isinstance(v, str) and HEX.fullmatch(v.lstrip('#')):
            d[k] = v.lstrip('#').lower()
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
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()
    return d
