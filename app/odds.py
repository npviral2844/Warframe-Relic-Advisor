"""Relic reward odds: one validator shared by ingestion (refresh.parse_relic_probs) and use (intel.relic_value).

Pure functions, no I/O. The published chance of each of a relic's six reward slots depends only on the refinement and on
the slot's tier (3 common-tier slots, 2 uncommon-tier, 1 rare). The page's own Common/Uncommon/Rare labels are NOT trusted:
a table is valid only when its numbers match these tiers, every refinement lists the same six rewards in the same order,
and each slot keeps its tier across refinements. The published figures are rounded to two decimals, so the six chances of
one refinement add up to 99.99-100.01; `weights` renormalises that rounding away so a constant price gives exactly that
price (rounding is applied only when a value is displayed)."""

TIERS = {"Intact": {25.33: 0, 11.0: 1, 2.0: 2}, "Exceptional": {23.33: 0, 13.0: 1, 4.0: 2},
         "Flawless": {20.0: 0, 17.0: 1, 6.0: 2}, "Radiant": {16.67: 0, 20.0: 1, 10.0: 2}}
TIER_COUNT = (3, 2, 1)
REFINEMENT_NAMES = tuple(TIERS)
SLOTS = 6
MASS_TOL = 0.1      # percentage points: covers the published two-decimal rounding (at most 0.02) with margin


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def check_slots(slots, ref=None):
    """Plain reason text when `slots` is not a well-formed 100% six-slot table, else None. With `ref`, also requires every
    chance to be one of that refinement's published values."""
    if not isinstance(slots, (list, tuple)) or len(slots) != SLOTS:
        return "expected %d reward slots" % SLOTS
    total = 0.0
    for s in slots:
        if not (isinstance(s, (list, tuple)) and len(s) == 2 and isinstance(s[0], str) and s[0] and _num(s[1]) and 0 < s[1] < 100):
            return "malformed slot"
        total += s[1]
        if ref is not None and not any(abs(k - s[1]) < 0.005 for k in TIERS[ref]):
            return "unknown chance %s%% for %s" % (s[1], ref)
    if abs(total - 100.0) > MASS_TOL:
        return "odds sum to %.2f%%, not 100%%" % total
    return None


def validate(by):
    """by: {refinement: [[reward name, chance %], ...]}. Raises ValueError (plain reason) unless it is a complete, internally
    consistent table. Returns the per-slot tiers (0 = common-tier ... 2 = rare)."""
    if not isinstance(by, dict) or set(by) != set(TIERS):
        raise ValueError("missing refinement")
    names = None
    tiers = None
    for ref in REFINEMENT_NAMES:
        slots = by[ref]
        err = check_slots(slots, ref)
        if err:
            raise ValueError(err)
        n = [s[0] for s in slots]
        if names is None:
            names = n
        elif n != names:
            raise ValueError("slot list differs")
        t = [next(v for k, v in TIERS[ref].items() if abs(k - s[1]) < 0.005) for s in slots]
        if tuple(t.count(i) for i in range(3)) != TIER_COUNT:
            raise ValueError("chance tiers not 3/2/1")
        if tiers is None:
            tiers = t
        elif t != tiers:
            raise ValueError("slot changes tier between refinements")
    return tiers


def weights(slots):
    """Chances renormalised to sum to exactly 1 (valid tables are within MASS_TOL of 100 only through page rounding)."""
    total = sum(s[1] for s in slots)
    return [s[1] / total for s in slots]
