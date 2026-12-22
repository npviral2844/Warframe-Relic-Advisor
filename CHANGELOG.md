# Changelog

## 2.1.0 - 2026-12-22
- Fixed automatic detection in game when item names wrap onto two lines.
- Overlay appears with saved prices first, then updates with live quotes.
- BEST frame and label; within 1p the higher-ducat reward wins; "?" only when a value is missing.
- VAULTED tag (official WFInfo flag) centred under Owned/Crafted; larger platinum and ducat badges.
- Optional set price and sold volume; settings for the new items. Overlay defaults to 10 seconds.
- Fixed: the price feed's text volumes were read as zero.
- Confirmed in live play at 2560x1440 with four-player squads.

## 2.0.1-candidate, revision 3 - 2026-12-22 (final audit repair, not deployed)
Write-target safety (paths.py), per-slot screen identity from the OCR capture, locked provider-state merges for catalog/bulk/market cooldowns, one lookup per duplicate reward, real-catalog OCR tests, canonical executables and identical ZIP hashes with separate source and binary distributions, closed sockets, stricter passive audit.

## 2.0.1-candidate, revision 2 - 2026-12-22 (second audit repair, not deployed)
Fixes: OCR four-record contract (1-3 card screens work), screen identity and fail-closed incomplete reads, validated export/recovery, no stale evidence shown as confirmed, lock-merged quote cache, shared odds validator and exact arithmetic, one deadline for the whole read, strict quantities, unbounded relic list. Native sources recovered; reproducible build (build.py --verify-twice); passive-operation tests and audit. 201 offline tests (241 after the final repair).

## 2.0.1-candidate - 2026-12-21 (audit repair, not deployed)
Relic odds from explicit drop-table percentages; bulk-price age never overwritten by item quotes; exact per-relic availability; confirmation requires complete, recent, non-thin prices; capture ids and one deadline for the overlay; transactional, reversible inventory with strict validation; validators stored with their provider's rows; warframe.market backoff and Retry-After dates. 129 offline tests.

## 2.0.0 - 2026-12-20 (professional upgrade)
- **Pricing** - per-reward live quotes from warframe.market (with trade volume, window, newest trade and confidence), WFInfo primary feed, WFInfo's own backup feed, per-provider ETag/Last-Modified validation, exponential backoff with jitter and Retry-After, manual refresh. A reward that cannot be priced no longer discards the fresh prices of the others (the old all-or-nothing `with_prices` is gone). Root cause of the 46-hour-old prices: the primary feed's certificate failed verification and nothing else replaced it.
- **Intelligence** - ducats, ducats per platinum, volume, confidence, owned count, equipment and mastery per reward; independent best-platinum / best-ducats / collection-priority picks; configurable headline rule (Platinum, Ducats, Collection first, platinum floor) with the rule printed.
- **Collection** - persistent inventory, mastered/wanted flags, reward history, export/import/merge, rolling backup, corruption recovery.
- **Relics** - browser with search, filters, expected platinum/ducats per refinement and per Void Trace, partial-pricing disclosure.
- **Interface** - new tabbed window (Rewards, Relics, Collection, History, Data, Settings), DPI-aware, loading/offline/error/empty states, no blocking network calls on the UI thread. New overlay badges (platinum, ducats, NEW) with size, offset, colour and clipboard options.
- v0.1.1 caches and settings migrate automatically; the tray launcher is unchanged.
- Removed: the old fixed-size canvas window and modal settings dialog.
- Tests: 64 offline tests, live provider check, UI and overlay renderers.

## 0.1.1 - 2026-12-20 (data-layer repair)
- api.warframestat.us presents a self-signed certificate; verification stays ON. Sources fetched, stored and aged independently; warframe.market fallback; stale/expired price states; refresh.log; `refresh.py diagnose`.
