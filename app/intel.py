"""Reward intelligence: per-reward facts, independent recommendations, a transparent headline rule, relic values.

Nothing here is a hidden score. Every recommendation is one plain rule and carries its rule text."""
import re
import advisor, catalog, odds, providers

REFINEMENTS = ("Intact", "Exceptional", "Flawless", "Radiant")
TRACES = {"Intact": 0, "Exceptional": 25, "Flawless": 50, "Radiant": 100}
RARITY_INDEX = {"Common": 0, "Uncommon": 1, "Rare": 2}
HEADLINES = ("Platinum", "Ducats", "Collection first")


def _top(cards, field):
    vals = [c[field] for c in cards if c.get(field) is not None]
    if not vals:
        return []
    m = max(vals)
    return [c["slot"] for c in cards if c.get(field) == m]


def _likely_vaulted(rec, cache, t):
    """True only on positive grounds: the item is in known relics, none of them is in the official drop tables or a
    current Resurgence offer, and BOTH sources are recent enough to say so. Missing data is never "vaulted"."""
    import refresh
    if not rec.get("relics") or rec.get("availability") != "unknown":
        return False
    return all(advisor.freshness(((cache or {}).get("sources", {}).get(n) or {}).get("at"), t, refresh.AVAIL_CURRENT,
                                 refresh.AVAIL_MAX) in ("current", "stale") for n in ("drops", "world"))


def _market_extras(cache, name, equipment, t):
    """Set price and two-day sold volume from the already downloaded WFInfo table; nothing when the table is too old."""
    out = {"set_plat": None, "sold": None, "extras_stale": False}
    at = (((cache or {}).get("sources") or {}).get("prices") or {}).get("at")
    state = advisor.freshness(at, t, advisor.PRICE_CURRENT, advisor.PRICE_STALE_MAX)
    if not name or state not in ("current", "stale"):
        return out
    rows = cache.get("price_rows") or {}
    row = rows.get(advisor.key(name)) or rows.get(advisor.key(name + " Blueprint")) or {}
    out["sold"] = row.get("v")
    if equipment:
        out["set_plat"] = (rows.get(advisor.key(equipment + " Set")) or {}).get("p")
    out["extras_stale"] = state == "stale"
    return out


def evaluate(cards, cache, cat, quotes, notes, store, prefs, t=None):
    """cards: OCR cards [{slot,item,quantity}]. quotes: {key: quote|None}. Returns the full result dict."""
    t = t or providers.now()
    out, warnings = [], []
    recs = cache.get("records", {}) if cache else {}
    layout_ok = 1 <= len(cards) <= 4 and [c.get("slot") for c in cards] == list(range(1, len(cards) + 1))
    tracking = bool(store and (store.data["inventory"] or store.data["mastered"] or store.data["wanted"]))
    for c in cards:
        name, qty = c.get("item"), c.get("quantity")
        k = advisor.key(name or "")
        rec = recs.get(k) or {}
        special = name == "Forma Blueprint" and qty in (1, 2)
        item = catalog.lookup(cat, name) if (name and not special) else None
        q = quotes.get(k) if (not special and qty == 1) else None
        if q is not None and not providers.valid_quote(q):
            q = None                      # malformed or self-contradictory stored evidence is never ranked
        fresh = providers.freshness(q, t) if q else None
        if fresh in ("expired", "clock"):
            q, fresh = None, None
        conf = providers.live_confidence(q, t) if q else None    # recomputed now: evidence ages after it was stored
        plat = q["plat"] if q else None
        ducats = item["ducats"] if item else None
        eq_key = item.get("equipment") if item else None
        eq = cat["equipment"].get(eq_key) if (cat and eq_key) else None
        missing = sum(1 for p in eq["parts"] if not store.owned(cat["items"][p]["name"])) if (eq and store) else None
        owned = store.owned(name) if (store and name and not special) else None
        mastered = store.is_mastered(eq["name"]) if (store and eq) else None
        needed = bool(tracking and eq and owned == 0 and mastered is False)
        card = {"slot": c.get("slot"), "item": name, "quantity": qty, "special": special, "recognized": bool(name),
                "plat": plat, "quote": q, "fresh": fresh, "price_note": (notes or {}).get(k),
                "volume": q.get("volume") if q else None, "confidence": conf,
                "ducats": ducats, "ducats_per_plat": round(ducats / plat, 2) if (ducats is not None and plat) else None,
                "availability": rec.get("availability", "unknown"), "relics": rec.get("relics", []),
                "vaulted": item.get("vaulted") if item else None,
                "likely_vaulted": bool(not special and (item or {}).get("vaulted") is None and _likely_vaulted(rec, cache, t)),
                **_market_extras(cache, name if not special else None, eq["name"] if eq else None, t),
                "equipment": eq["name"] if eq else None, "owned": owned, "mastered": mastered,
                "parts_missing": missing, "needed": needed, "wanted": bool(store and eq and store.is_wanted(eq["name"])),
                "countable": bool(name and not special and item)}
        out.append(card)
    rec_ok = all(c["recognized"] for c in out)
    for c in out:
        if not c["recognized"]:
            warnings.append("Slot %d not recognized" % c["slot"])
        elif not c["special"] and c["plat"] is None:
            warnings.append("Slot %d (%s): %s" % (c["slot"], c["item"], c["price_note"] or "no usable price"))
    ages = [providers.quote_age(c["quote"], t) for c in out if c["quote"]]
    if any(c["fresh"] == "stale" for c in out):
        warnings.append("Some prices are %d+ h old (shown with ~)" % round(min(a for a in ages if a is not None and a > 86400) / 3600))
    complete_price = layout_ok and rec_ok and all(c["special"] or c["plat"] is not None for c in out)
    # --- independent recommendations
    plat_slots = _top(out, "plat") if layout_ok else []
    # Complete is not the same as trustworthy: every priced reward must also be recent and not thin/low-confidence,
    # and the top two prices must not be a close call, before a pick is called confirmed.
    priced = [c for c in out if c["plat"] is not None]
    doubts = []
    if not complete_price:
        doubts.append("an unpriced or unrecognized reward could be higher")
    if any(c["confidence"] not in ("medium", "high") for c in priced):
        doubts.append("a price is low-confidence (thin or old trading)")
    if any(c["fresh"] not in ("fresh", "current") for c in priced):
        doubts.append("a price is more than 24 h old")
    pv0 = sorted((c["plat"] for c in priced), reverse=True)
    if len(pv0) > 1 and pv0[0] != pv0[1] and pv0[0] - pv0[1] <= max(1.0, 0.1 * pv0[0]):
        doubts.append("close call between the top two prices")
    plat_trusted = not doubts
    best_plat = {"slots": plat_slots, "confirmed": plat_trusted and bool(plat_slots), "doubts": doubts,
                 "rule": "Highest estimated platinum" + ("" if plat_trusted else " among priced rewards only; " + "; ".join(doubts))}
    complete_duc = layout_ok and rec_ok and all(c["special"] or c["ducats"] is not None for c in out)
    duc_slots = _top(out, "ducats") if layout_ok else []
    best_duc = {"slots": duc_slots, "confirmed": complete_duc and bool(duc_slots),
                "rule": "Highest ducat value" + ("" if complete_duc else " among rewards with a known value")}
    coll = {"slots": [], "confirmed": False, "rule": ""}
    if not tracking:
        coll["rule"] = "Enter inventory or mark mastered equipment to enable collection priority"
    else:
        need = [c for c in out if c["needed"]]
        pool = [c for c in need if c["wanted"]] or need
        if pool:
            m = min(c["parts_missing"] for c in pool)
            coll["slots"] = [c["slot"] for c in pool if c["parts_missing"] == m]
            coll["rule"] = ("Wanted equipment first; " if any(c["wanted"] for c in pool) else "") + \
                "component you do not own, for unmastered equipment, fewest parts still missing"
            # a reward missing from the catalog cannot be judged, so it could be a needed part
            coll["confirmed"] = rec_ok and layout_ok and all(c["special"] or c["countable"] for c in out)
        else:
            coll["rule"] = "No reward is a missing component of unmastered equipment"
    if len(plat_slots) > 1:
        warnings.append("Equal highest platinum on slots " + ", ".join(map(str, plat_slots)))
    pv = sorted((c["plat"] for c in out if c["plat"] is not None), reverse=True)
    if len(pv) > 1 and pv[0] != pv[1] and pv[0] - pv[1] <= max(1.0, 0.1 * pv[0]):
        warnings.append("Close call: top two prices are %g and %g (within 10%%)" % (pv[0], pv[1]))
    top = next((c for c in out if c["slot"] in plat_slots), None)
    if top and top["confidence"] == "low":
        warnings.append("Best price is low-confidence (thin or old trading)")
    head = headline(out, best_plat, best_duc, coll, prefs)
    if head["slots"] and not head["confirmed"]:
        why = best_plat["doubts"] if head["kind"] == "plat" or "floor" in head["why"] or head["why"].startswith("No usable platinum") else []
        if head["kind"] == "ducats" and not complete_duc: why = why + ["a reward has no known ducat value"]
        if head["kind"] == "collection" and not coll["confirmed"]: why = why + ["a reward could not be checked against your collection"]
        head["caution"] = "; ".join(why) or "a reward could not be fully valued"
    return {"cards": out, "layout_ok": layout_ok, "best_plat": best_plat, "best_ducats": best_duc, "collection": coll,
            "headline": head, "warnings": warnings, "tracking": tracking, "at": providers.iso(t),
            "complete_pricing": complete_price}


TIE_PLAT = 1.0   # prices this close are a coin toss; ducats decide


def headline(cards, bp, bd, coll, prefs):
    """The single highlighted pick, chosen by the user's rule. Returns {slots, kind, confirmed, why}."""
    mode = prefs.get("headline", "Platinum")
    floor = int(prefs.get("min_plat", 0) or 0)
    if mode == "Collection first" and coll["slots"]:
        return {"slots": coll["slots"], "kind": "collection", "confirmed": coll["confirmed"], "why": "Collection first: " + coll["rule"]}
    if mode == "Ducats" and bd["slots"]:
        slots, why = bd["slots"], "Ducats preferred: " + bd["rule"]
        tied = [c for c in cards if c["slot"] in slots and c.get("plat") is not None]
        if len(slots) > 1 and tied:
            top = max(c["plat"] for c in tied)
            slots = [c["slot"] for c in tied if c["plat"] == top]
            why += "; equal ducats, so the higher price"
        return {"slots": slots, "kind": "ducats", "confirmed": bd["confirmed"], "why": why}
    if bp["slots"]:
        best = max(c["plat"] for c in cards if c["slot"] in bp["slots"])
        if floor and best < floor and bd["slots"]:
            # Switching to ducats rests on the platinum comparison too: an unpriced reward could clear the floor.
            ok = bd["confirmed"] and bp["confirmed"]
            return {"slots": bd["slots"], "kind": "ducats", "confirmed": ok,
                    "why": "Best platinum is %gp, below your %dp floor, so highest ducats" % (best, floor)}
        near = [c for c in cards if c.get("plat") is not None and best - c["plat"] <= TIE_PLAT and c.get("ducats") is not None]
        if len(near) > 1:
            most = max(c["ducats"] for c in near)
            pick = [c for c in near if c["ducats"] == most]
            top = max(c["plat"] for c in pick)
            slots = [c["slot"] for c in pick if c["plat"] == top]
            if set(slots) != set(bp["slots"]):
                return {"slots": slots, "kind": "plat", "confirmed": bp["confirmed"], "tie": True,
                        "why": "Within %gp of the best price and worth more ducats (%d)" % (TIE_PLAT, most)}
        return {"slots": bp["slots"], "kind": "plat", "confirmed": bp["confirmed"], "why": bp["rule"]}
    if bd["slots"]:
        # Platinum (or collection) was the user's rule and nothing could be priced: ducats are a substitute, not the
        # rule they asked for, and the price condition cannot be shown to hold. Never confirmed here.
        return {"slots": bd["slots"], "kind": "ducats", "confirmed": False, "why": "No usable platinum price; " + bd["rule"]}
    return {"slots": [], "kind": None, "confirmed": False, "why": "No reward could be valued"}


# ---------- relics ----------
# Per-slot odds come from the official drop table (explicit % per refinement), never from a rarity label or a
# hard-coded table. refresh.parse_relic_probs validates them; relic_value re-checks before computing anything.
NONTRADE = re.compile(r"^(?:[0-9]+ ?x )?forma blueprint$", re.I)   # known worth: 0 platinum, 0 ducats
MASS_TOL = odds.MASS_TOL


def relic_rows(cache, cat, price_of, ref="Radiant"):
    """One row per relic: expected platinum/ducats at a refinement plus how much of the reward mass was priced.
    price_of(key) -> platinum or None. A partially priced row is a lower bound and is labelled complete_plat=False."""
    out = []
    probs = (cache or {}).get("relic_probs") or {}
    for relic in ((cache or {}).get("relic_rewards") or {}):
        out.append(relic_value(relic, probs.get(relic), cache, cat, price_of, ref))
    return out


def check_slots(slots):
    """Kept for callers/tests: error text for a malformed single-refinement table, or None."""
    return odds.check_slots(slots)


def relic_value(relic, probs, cache, cat, price_of, ref):
    """probs: {refinement: [[reward name, chance %], ...]} for this relic, or None when unknown/invalid.
    The whole table (all four refinements, published tiers, same rewards, stable tiers) is re-validated on every use, so
    a table that was altered after ingestion shows no value. ev_plat / ev_ducats are None when the odds are missing or
    invalid. Otherwise they sum weight * value over every slot using the chances renormalised for the page's two-decimal
    rounding (a constant price therefore gives exactly that price); an unpriced slot contributes nothing (lower bound) and
    complete_plat / complete_ducats say whether that happened. Values keep six decimals; rounding is for display only."""
    base = {"relic": relic, "rewards": [], "ev_plat": None, "ev_ducats": None, "priced_pct": 0, "ducat_pct": 0,
            "complete_plat": False, "complete_ducats": False, "rarity_known": False, "refinement": ref, "traces": TRACES[ref],
            "avail": ((cache or {}).get("relic_avail") or {}).get(relic, "unknown"), "problem": None}
    err = None
    if not isinstance(probs, dict) or ref not in probs:
        err = "no odds stored for this relic"
    else:
        try:
            odds.validate(probs)
        except (ValueError, TypeError, StopIteration) as e:
            err = str(e) or "odds invalid"
    if err:
        base["problem"] = err
        return base
    slots = probs[ref]
    w = odds.weights(slots)
    rows, p_mass, d_mass, ev_p, ev_d = [], 0.0, 0.0, 0.0, 0.0
    for (name, pct), wt in zip(slots, w):
        k = advisor.key(name)
        rec = ((cache or {}).get("records") or {}).get(k) or {}
        if NONTRADE.match(name.strip()):
            price, d = 0.0, 0
        else:
            price = price_of(k)
            it = catalog.lookup(cat, name)
            d = it["ducats"] if it else None
        rows.append({"name": name, "chance": pct, "plat": price, "ducats": d, "availability": rec.get("availability", "unknown")})
        if price is not None:
            p_mass += wt
            ev_p += wt * price
        if d is not None:
            d_mass += wt
            ev_d += wt * d
    base.update(rewards=rows, ev_plat=round(ev_p, 6), ev_ducats=round(ev_d, 6), rarity_known=True,
                priced_pct=round(100 * p_mass), ducat_pct=round(100 * d_mass),
                complete_plat=all(r["plat"] is not None for r in rows), complete_ducats=all(r["ducats"] is not None for r in rows))
    return base

def refinement_gain(relic, probs, cache, cat, price_of):
    """Expected platinum gained, relative to Intact, for each upgrade. Only when BOTH sides are fully priced:
    the difference of two partial lower bounds says nothing about the real gain."""
    base = relic_value(relic, probs, cache, cat, price_of, "Intact")
    out = {}
    for ref in REFINEMENTS[1:]:
        v = relic_value(relic, probs, cache, cat, price_of, ref)
        if base["ev_plat"] is None or v["ev_plat"] is None or not (base["complete_plat"] and v["complete_plat"]):
            out[ref] = None
        else:
            g = round(v["ev_plat"] - base["ev_plat"], 6)
            out[ref] = {"ev": v["ev_plat"], "gain": g, "per_trace": round(g / TRACES[ref], 6)}
    return out