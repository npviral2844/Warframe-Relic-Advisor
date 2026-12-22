"""Prime item catalog from warframe.market's public item list (names, slugs, ducat values).

Equipment grouping is derived from the item name ("Ash Prime Systems" -> equipment "Ash Prime"); the public list
carries no set membership or mastery rank, so neither is invented here."""
import json, pathlib, re
import advisor, providers

URL = "https://api.warframe.market/v2/items"
VAULT_URL = "https://api.warframestat.us/wfinfo/filtered_items"
PATH = pathlib.Path("catalog.json")
REFRESH = 86400
TAGS = ("warframe", "primary", "secondary", "melee", "archwing", "sentinel", "companion", "kubrow", "kavat", "pet", "archgun", "archmelee", "set", "component", "blueprint")
EQUIP = re.compile(r"^(.*? Prime)\b")


def equipment_of(name):
    m = EQUIP.match(name)
    return m.group(1) if m else None


def parse_items(text):
    data = json.loads(text)["data"]
    items, sets = {}, {}
    for it in data:
        en = (it.get("i18n") or {}).get("en") or {}
        name, slug = en.get("name"), it.get("slug")
        tags = it.get("tags") or []
        if not isinstance(name, str) or not isinstance(slug, str) or " Prime" not in name or "prime" not in tags:
            continue
        d = it.get("ducats")
        rec = {"name": name, "slug": slug, "ducats": d if isinstance(d, int) and not isinstance(d, bool) and d >= 0 else None,
               "tags": [x for x in tags if x in TAGS]}
        k = advisor.key(name)
        if name.endswith(" Set"):
            sets[k] = rec
        else:
            items[k] = rec
    if len(items) < 400:
        raise ValueError("market item list incomplete")
    # equipment -> parts, only from items that are actually parts
    equipment = {}
    for k, r in items.items():
        eq = equipment_of(r["name"])
        if eq:
            equipment.setdefault(advisor.key(eq), {"name": eq, "parts": []})["parts"].append(k)
            r["equipment"] = advisor.key(eq)
    for k, s in sets.items():
        eq = advisor.key(s["name"][:-4])
        if eq in equipment:
            equipment[eq]["set_slug"] = s["slug"]
            equipment[eq]["type"] = next((t for t in s["tags"] if t not in ("set",)), None)
    return {"items": items, "equipment": equipment}


def parse_vaulted(text):
    """part key -> True/False from the WFInfo filtered item list."""
    out = {}
    for eq in json.loads(text)["eqmt"].values():
        for name, part in (eq.get("parts") or {}).items():
            if isinstance(part.get("vaulted"), bool):
                out[advisor.key(name)] = part["vaulted"]
    if len(out) < 400:
        raise ValueError("vault list incomplete")
    return out


def add_vaulted(new, old, get):
    """Optional extra: a failure keeps the flags already stored and never blocks the catalog."""
    try:
        flags = parse_vaulted(get(VAULT_URL, None, None, providers.TIMEOUT, 8_000_000).text)
    except Exception:
        flags = {k: r["vaulted"] for k, r in ((old or {}).get("items") or {}).items() if "vaulted" in r}
    for k, r in new["items"].items():
        v = flags.get(k)
        if v is None and k.endswith(" blueprint"):
            v = flags.get(k[:-10].strip())
        if v is not None:
            r["vaulted"] = v


def load():
    c = providers._load(PATH, {})
    return c if c.get("items") and c.get("equipment") else None


def refresh(get=providers.http_get, t=None, force=False):
    """Returns (catalog|None, note). Own backoff entry; a failure never discards the stored catalog."""
    t = t or providers.now()
    c = load()
    s = providers.state()
    e = providers.entry(s, "catalog")
    if c and not force:
        a = providers.age_s(c.get("fetched_at"), t)
        if a is not None and 0 <= a < REFRESH:
            return c, "cached"
    if not providers.may_try(e, t, force):
        return c, "waiting to retry (%s)" % providers.why(e.get("error"))
    try:
        res = get(URL, None, None, providers.TIMEOUT, 8_000_000)
        new = parse_items(res.text)
        add_vaulted(new, c, get)
        new["fetched_at"] = providers.iso(t)
        providers._atomic(PATH, new)
        providers.update_state("catalog", lambda e: providers.record_ok(e, t, res))
        return new, "refreshed"
    except Exception as ex:
        providers.update_state("catalog", lambda e: providers.record_fail(e, t, ex))
        return c, "refresh failed: " + providers.why(providers.classify(ex))


def lookup(cat, name):
    """Catalog record for a drop-table/OCR reward name (tries the bare and ' Blueprint' forms)."""
    if not cat:
        return None
    k = advisor.key(name)
    return cat["items"].get(k) or cat["items"].get(advisor.key(name + " Blueprint")) or (
        cat["items"].get(k[:-10].strip()) if k.endswith(" blueprint") else None)
