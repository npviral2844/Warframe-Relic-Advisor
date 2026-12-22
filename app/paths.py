"""Where Relic Advisor may write. The app only ever writes (a) its own profile folder, (b) temporary OCR files inside it, and
(c) an export file the user picked. This module resolves those targets BEFORE anything is written and refuses the ones
that could touch the game, the application itself, or live profile data. It cannot know every game location (a custom
install in an arbitrarily named folder looks like any other folder), so it recognises the identifiable ones: well-known
folder names (Steam's steamapps, Warframe, Digital Extremes) and the game's own files (Warframe executables, EE.cfg,
Cache.Windows, Packages.bin) in the target folder or any parent. Links (symlinks, junctions) are resolved first, so a link
cannot smuggle a write into a game folder, and a link in the chain is refused outright."""
import json, os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent            # the app folder
INSTALL_DIR = APP_DIR.parent                         # the folder holding the launcher, app and runtime
GAME_FOLDER_NAMES = {"steamapps", "warframe", "digital extremes", "digitalextremes"}
GAME_MARKER_FILES = ("warframe.x64.exe", "warframe.exe", "ee.cfg", "packages.bin", "cache.windows")
PROFILE_FILES = {"userdata.json", "userdata.bak.json", "cache.json", "catalog.json", "providers.json", "quotes.json",
                 "settings.json", "market-prices.json", "relic-ids-cache.json", "refresh.log"}


class UnsafePath(ValueError):
    """The path may not be used for writing (the message says why, in words for the user)."""


def _real(p):
    return Path(os.path.realpath(os.fspath(p)))


def _ancestors(p):
    p = Path(p)
    return [p] + list(p.parents)


def _link_in_chain(p):
    for a in _ancestors(os.path.abspath(os.fspath(p))):
        try:
            if a.exists() and (os.path.islink(a) or (hasattr(os.path, "isjunction") and os.path.isjunction(a))):
                return a
        except OSError:
            continue
    return None


def _game_reason(p):
    """Why `p` (already resolved) looks like game territory, or None."""
    for a in _ancestors(p):
        name = a.name.lower()
        if name in GAME_FOLDER_NAMES:
            return "inside a folder named '%s' (game or launcher location)" % a.name
        try:
            for marker in GAME_MARKER_FILES:
                if (a / marker).exists():
                    return "next to a Warframe game file (%s in %s)" % (marker, a)
        except OSError:
            continue
    return None


def _inside(p, root):
    p, root = os.path.normcase(str(p)), os.path.normcase(str(_real(root)))
    return p == root or p.startswith(root.rstrip("\\/") + os.sep)


def check_folder(folder, what="folder"):
    """Common checks for any folder the app would write into. Returns the resolved folder."""
    link = _link_in_chain(folder)
    if link is not None:
        raise UnsafePath("%s is reached through a link (%s); choose the real folder" % (what, link))
    real = _real(folder)
    why = _game_reason(real)
    if why:
        raise UnsafePath("%s %s is %s" % (what, real, why))
    if _inside(real, INSTALL_DIR):
        raise UnsafePath("%s %s is inside the application folder" % (what, real))
    return real


def profile_dir(environ=None):
    """The profile folder: RELIC_ADVISOR_HOME if set (tests, portable use), else LOCALAPPDATA/Relic Advisor. Validated and
    created. Raises UnsafePath with the reason; the application then does not start rather than write somewhere unsafe."""
    env = os.environ if environ is None else environ
    raw = env.get("RELIC_ADVISOR_HOME")
    if not raw:
        base = env.get("LOCALAPPDATA")
        if not base:
            raise UnsafePath("LOCALAPPDATA is not set and RELIC_ADVISOR_HOME is empty")
        raw = os.path.join(base, "Relic Advisor")
    real = check_folder(raw, "profile folder")
    if real.exists() and not real.is_dir():
        raise UnsafePath("profile path %s is not a folder" % real)
    real.mkdir(parents=True, exist_ok=True)
    return real


def check_export_target(path, protected=()):
    """An export may create a new .json file or replace an earlier Relic Advisor export, nothing else. Never inside the
    application folder, a game location or a link; never the live data file, its backup or any other profile file."""
    p = Path(os.fspath(path))
    if p.suffix.lower() != ".json":
        raise UnsafePath("an export must be a .json file")
    if p.name.lower() in PROFILE_FILES:
        raise UnsafePath("%s is one of the application's own data files" % p.name)
    link = _link_in_chain(p)
    if link is not None:
        raise UnsafePath("the export path goes through a link (%s)" % link)
    if p.is_dir():
        raise UnsafePath("the export path is a folder")
    real = _real(p)
    why = _game_reason(real.parent) or _game_reason(real)
    if why:
        raise UnsafePath("export target %s is %s" % (real, why))
    if _inside(real, INSTALL_DIR):
        raise UnsafePath("export target is inside the application folder")
    for q in protected:                                   # the live data file and its backup, whatever they are called
        if os.path.normcase(str(real)) == os.path.normcase(str(_real(q))):
            raise UnsafePath("export target is the application's live data file")
    if real.exists():
        try:
            old = json.loads(real.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            old = None
        if not (isinstance(old, dict) and "inventory" in old and "history" in old):
            raise UnsafePath("%s already exists and is not a Relic Advisor export; it will not be overwritten" % real.name)
    return real


def check_import_source(path):
    """Reading is harmless to a file, but the app does not go looking in game folders either."""
    real = _real(path)
    why = _game_reason(real.parent)
    if why:
        raise UnsafePath("import source %s is %s" % (real, why))
    return real
