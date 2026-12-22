"""Persistent local user data: component inventory, mastered equipment, reward history.
Atomic writes, one rolling known-good backup, corruption recovery, import/export. No network, no game access.

Every change is built on a copy and committed to memory only after it reached the disk, so a failed save
(disk full, denied write) leaves memory and disk identical and raises OSError for the caller to show."""
import copy, datetime as dt, json, os, pathlib, shutil, tempfile, uuid
import paths

VERSION = 1
HISTORY_CAP = 500
MAX_QTY = 9999


def blank():
    return {"version": VERSION, "inventory": {}, "mastered": [], "wanted": [], "history": []}


def _parse_at(s):
    try:
        return dt.datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf")


def check_shape(raw):
    """Strict validation of a whole data file, nested content included. Raises ValueError with a plain reason; never
    repairs and never drops anything. Sanitizing first would turn corrupt-but-parsable data (null, [], wrong types) into
    an empty profile and defeat recovery, so everything that sanitize() would discard is rejected here instead."""
    if not isinstance(raw, dict):
        raise ValueError("not a Relic Advisor data file")
    if "version" in raw and (type(raw["version"]) is not int or raw["version"] > VERSION or raw["version"] < 1):
        raise ValueError("data file version %r is not supported by this app" % (raw["version"],))
    if not isinstance(raw.get("inventory"), dict):
        raise ValueError("inventory missing or not a table")
    for f in ("mastered", "wanted", "history"):
        if f in raw and not isinstance(raw[f], list):
            raise ValueError("%s is not a list" % f)
    seen = set()
    for k, v in raw["inventory"].items():
        if not isinstance(k, str) or not k.strip() or type(v) is not int or not 0 <= v <= MAX_QTY:
            raise ValueError("inventory entry %r is invalid" % (k,))
        if k.casefold() in seen:
            raise ValueError("inventory lists %r twice" % (k,))
        seen.add(k.casefold())
    for f in ("mastered", "wanted"):
        for x in raw.get(f, []):
            if not isinstance(x, str) or not x.strip():
                raise ValueError("%s contains an invalid entry %r" % (f, x))
    ids = set()
    for e in raw.get("history", []):
        if not isinstance(e, dict) or not isinstance(e.get("at"), str) or _parse_at(e["at"]) is None:
            raise ValueError("a history entry has no valid timestamp")
        rewards = e.get("rewards")
        if not isinstance(rewards, list):
            raise ValueError("a history entry is malformed")
        for r in rewards:
            if not isinstance(r, dict) or not isinstance(r.get("name"), str) or not r["name"].strip():
                raise ValueError("a history reward is malformed")
            for f in ("plat", "ducats"):
                if r.get(f) is not None and (not _is_num(r[f]) or r[f] < 0):
                    raise ValueError("a history reward has an invalid %s" % f)
            q = r.get("quantity")
            if q is not None and (type(q) is not int or not 1 <= q <= MAX_QTY):
                raise ValueError("a history reward has an invalid quantity")
            if r.get("countable") is not None and not isinstance(r["countable"], bool):
                raise ValueError("a history reward has an invalid countable flag")
        if "id" in e and (not isinstance(e["id"], str) or not e["id"] or e["id"] in ids):
            raise ValueError("a history entry has a missing or repeated id")
        ids.add(e.get("id"))
        taken = e.get("taken")
        if taken is not None and (type(taken) is not int or not 1 <= taken <= len(rewards)):
            raise ValueError("a history entry records a selection outside its rewards")
        ap = e.get("applied")
        if ap is not None:
            if not (isinstance(ap, dict) and isinstance(ap.get("name"), str) and ap["name"].strip() and type(ap.get("qty")) is int
                    and 1 <= ap["qty"] <= MAX_QTY) or taken is None:
                raise ValueError("a history entry has an invalid applied count")

def sanitize(raw):
    """Return a clean data dict from untrusted JSON; unknown or malformed pieces are dropped, never guessed."""
    d = blank()
    if not isinstance(raw, dict):
        return d
    inv = raw.get("inventory")
    if isinstance(inv, dict):
        for k, v in inv.items():
            if isinstance(k, str) and type(v) is int and 0 < v <= MAX_QTY:
                d["inventory"][k.casefold()] = v
    for field in ("mastered", "wanted"):
        v = raw.get(field)
        if isinstance(v, list):
            d[field] = sorted({x.casefold() for x in v if isinstance(x, str) and x})
    h = raw.get("history")
    if isinstance(h, list):
        for e in h:
            if isinstance(e, dict) and isinstance(e.get("at"), str) and isinstance(e.get("rewards"), list):
                rewards = [r for r in e["rewards"] if isinstance(r, dict) and isinstance(r.get("name"), str)]
                taken = e.get("taken") if type(e.get("taken")) is int else None
                ap = e.get("applied")
                applied = {"name": ap["name"].casefold(), "qty": ap["qty"]} if (isinstance(ap, dict) and isinstance(ap.get("name"), str) and type(ap.get("qty")) is int and ap["qty"] > 0) else None
                d["history"].append({"id": e["id"] if isinstance(e.get("id"), str) and e["id"] else uuid.uuid4().hex,
                                     "at": e["at"], "rewards": rewards, "taken": taken, "applied": applied})
        d["history"] = _ordered(d["history"])
    return d


def _when(e):
    try:
        t = dt.datetime.fromisoformat(e["at"])
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except (ValueError, TypeError):
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)


def _ordered(entries):
    """Oldest first (stable), capped to the newest HISTORY_CAP."""
    return sorted(entries, key=_when)[-HISTORY_CAP:]


class Store:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.bak = self.path.with_suffix(".bak.json")
        self.data = blank()
        self.note = ""
        self.load()

    def _read_valid(self, p):
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
        check_shape(raw)
        return sanitize(raw)

    def load(self):
        self.note = ""
        for p, label in ((self.path, ""), (self.bak, "restored from backup")):
            try:
                self.data = self._read_valid(p)
                self.note = label
                if p == self.bak:
                    # The primary was missing or unreadable: put the recovered snapshot back so every later copy of the
                    # primary (export, import safety copy) is the data actually in use. A failure here is not fatal.
                    try:
                        self.save()
                    except (OSError, ValueError):
                        self.note += "; the data file could not be rewritten"
                return
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                if p == self.path and p.exists():
                    try:
                        shutil.copy2(p, p.with_name(p.stem + ".corrupt-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S") + ".json"))
                    except OSError:
                        pass
        self.data = blank()
        if self.path.exists() or self.bak.exists():
            self.note = "your data file could not be read; started empty (a .corrupt copy was kept in the data folder)"

    def save(self, data=None):
        """Write `data` (default: current memory) atomically. The old file becomes the backup only if it was itself valid."""
        data = self.data if data is None else data
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent, delete=False) as f:
                tmp = pathlib.Path(f.name)
                json.dump(data, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            if self.path.exists():
                try:
                    self._read_valid(self.path)
                    shutil.copy2(self.path, self.bak)
                except (OSError, ValueError):
                    pass        # never overwrite a known-good backup with a file that does not validate
            os.replace(tmp, self.path)
        finally:
            if tmp is not None and tmp.exists():
                tmp.unlink()

    def _commit(self, new):
        check_shape(new)        # a change that would not reload is refused before anything is written
        self.save(new)          # raises OSError before memory changes
        self.data = new

    # inventory
    def owned(self, key):
        return self.data["inventory"].get(key.casefold(), 0)

    def set_owned(self, key, qty):
        new = copy.deepcopy(self.data)
        qty = max(0, min(MAX_QTY, int(qty)))
        if qty:
            new["inventory"][key.casefold()] = qty
        else:
            new["inventory"].pop(key.casefold(), None)
        self._commit(new)

    def adjust(self, key, delta):
        self.set_owned(key, self.owned(key) + delta)

    # mastery / wanted
    def is_mastered(self, eq):
        return eq.casefold() in self.data["mastered"]

    def _flag(self, field, eq, flag):
        new = copy.deepcopy(self.data)
        s = set(new[field])
        (s.add if flag else s.discard)(eq.casefold())
        new[field] = sorted(s)
        self._commit(new)

    def set_mastered(self, eq, flag):
        self._flag("mastered", eq, flag)

    def is_wanted(self, eq):
        return eq.casefold() in self.data["wanted"]

    def set_wanted(self, eq, flag):
        self._flag("wanted", eq, flag)

    # history
    def log_result(self, rewards, when=None):
        """rewards: [{name, plat, ducats, ...}] as shown. Returns the new entry (it carries an id; use take(entry, slot))."""
        e = {"id": uuid.uuid4().hex, "at": (when or dt.datetime.now(dt.timezone.utc)).isoformat(), "rewards": rewards, "taken": None, "applied": None}
        new = copy.deepcopy(self.data)
        new["history"] = _ordered(new["history"] + [e])
        self._commit(new)
        return next((x for x in self.data["history"] if x["id"] == e["id"]), e)

    def take(self, entry, slot):
        """Record that the player chose slot (1-based) for this reward screen. One selection per screen: repeating the
        same choice changes nothing, changing it reverses the earlier count first. Forma/unknown rewards are logged, not counted."""
        new = copy.deepcopy(self.data)
        cur = next((x for x in new["history"] if x["id"] == entry.get("id")), None)
        if cur is None:
            raise ValueError("that reward screen is no longer in the history")
        if cur["taken"] == slot:
            return
        ap = cur.get("applied")
        if ap:                                    # undo what the previous selection added
            left = new["inventory"].get(ap["name"], 0) - ap["qty"]
            if left > 0:
                new["inventory"][ap["name"]] = left
            else:
                new["inventory"].pop(ap["name"], None)
        cur["applied"] = None
        r = cur["rewards"][slot - 1] if 1 <= slot <= len(cur["rewards"]) else None
        if r and r.get("countable"):
            k = r["name"].casefold()
            qty = 1 if r.get("quantity") is None else r["quantity"]
            if type(qty) is not int or not 1 <= qty <= MAX_QTY:
                raise ValueError("invalid reward quantity %r" % (qty,))
            before = new["inventory"].get(k, 0)
            after = min(MAX_QTY, before + qty)
            new["inventory"][k] = after
            if after > before:
                cur["applied"] = {"name": k, "qty": after - before}
        cur["taken"] = slot
        self._commit(new)
        entry["taken"], entry["applied"] = cur["taken"], cur["applied"]

    def clear_history(self):
        new = copy.deepcopy(self.data)
        new["history"] = []
        self._commit(new)

    # backup / transfer
    def _write_snapshot(self, path, data):
        """Serialise `data` to `path` atomically, then read the file back and prove it reloads to exactly `data`."""
        path = pathlib.Path(path)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp") as f:
                tmp = pathlib.Path(f.name)
                json.dump(data, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            back = json.loads(tmp.read_text(encoding="utf-8-sig"))
            check_shape(back)
            if sanitize(back) != data:
                raise ValueError("the written copy does not match the data in memory")
            os.replace(tmp, path)
            tmp = None
        finally:
            if tmp is not None and tmp.exists():
                tmp.unlink()

    def export_to(self, path):
        """Export what the app is actually using (the validated in-memory snapshot), never a file copy of the primary:
        after a recovery the primary may still be damaged. The copy is verified by reloading it before it replaces `path`."""
        target = paths.check_export_target(path, (self.path, self.bak))       # before a single byte is written
        self._write_snapshot(target, copy.deepcopy(self.data))

    def import_from(self, path, merge=False):
        """Validate strictly (nested content included), then replace (or merge: higher inventory count wins, unions
        elsewhere). The data in use is saved aside first, from memory; if that cannot be done nothing is imported. A file
        that fails validation changes nothing."""
        raw = json.loads(paths.check_import_source(path).read_text(encoding="utf-8-sig"))
        check_shape(raw)
        incoming = sanitize(raw)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._write_snapshot(self.path.with_name("userdata.before-import-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S") + ".json"), copy.deepcopy(self.data))
        if merge:
            cur = copy.deepcopy(self.data)
            for k, v in incoming["inventory"].items():
                cur["inventory"][k] = max(cur["inventory"].get(k, 0), v)
            for f in ("mastered", "wanted"):
                cur[f] = sorted(set(cur[f]) | set(incoming[f]))
            seen = {e["id"] for e in cur["history"]} | {e["at"] for e in cur["history"]}
            cur["history"] = _ordered(cur["history"] + [e for e in incoming["history"] if e["id"] not in seen and e["at"] not in seen])
            new = cur
        else:
            new = incoming
        self._commit(new)