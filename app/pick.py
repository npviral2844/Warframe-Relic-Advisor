"""One rule: the reward worth the most platinum. Quotes are accepted exactly as strictly as before."""
import advisor, providers


def price_cards(cards, quotes, t=None):
    """cards: OCR cards [{slot,item,quantity}], quotes: {key: quote|None} -> [{slot,item,special,plat,stale}]."""
    t = t or providers.now()
    out = []
    for c in cards:
        name, qty = c.get('item'), c.get('quantity')
        special = name == 'Forma Blueprint' and qty in (1, 2)          # not tradeable: never priced
        q = quotes.get(advisor.key(name or '')) if (name and not special and qty == 1) else None
        if q is not None and not providers.valid_quote(q):
            q = None                                                    # malformed evidence is never ranked
        fresh = providers.freshness(q, t) if q else None
        if fresh in ('expired', 'clock'):
            q = None
        out.append({'slot': c.get('slot'), 'item': name, 'special': special,
                    'plat': q['plat'] if q else None, 'stale': bool(q) and fresh == 'stale'})
    return out


def best(cards):
    """Slots to frame. Nothing when a tradeable reward has no price (it could be the best one). Equal prices: all framed."""
    if any(not c['special'] and c['plat'] is None for c in cards):
        return []
    priced = [c['plat'] for c in cards if c['plat'] is not None]
    if not priced:
        return []
    top = max(priced)
    return [c['slot'] for c in cards if c['plat'] == top]
