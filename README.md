# Relic Advisor 2.1

A free Windows companion for cracking Warframe relics. When the reward screen appears it reads the visible cards and shows, on each one, what it is worth - and marks the one to pick.

## [⬇ Download for Windows](https://github.com/npviral2844/Warframe-Relic-Advisor/releases/latest/download/Relic.Advisor.zip)

1. **Download** `Relic.Advisor.zip` with the link above.
2. **Extract** the whole zip into its own folder.
3. **Run** `Relic Advisor.exe`, then look for the diamond icon in the tray.

Windows may warn about an unknown app. If you got the zip from this page, choose **More info → Run anyway**.

![Overlay](docs/overlay-preview.jpg)


## On the reward screen

- **Platinum and ducats** on every card.
- **BEST** frame and label on the recommended reward. You choose the rule: platinum, ducats or collection first. When two prices are within 1p, the one worth more ducats wins (BEST PICK).
- **VAULTED** tag under the game's Owned/Crafted label.
- **NEW** for parts you do not own, for gear you have not marked mastered (once you record your inventory).
- A **?** only when a reward has no value yet, so the pick could be wrong.
- Optional: set price and two-day sold volume (off by default).

## Quick start

1. Get `Relic Advisor.zip` (a release, or build it yourself - see [BUILD.md](BUILD.md)) and read [RUNTIME-TERMS.md](RUNTIME-TERMS.md).
2. Extract it into its own folder and start `Relic Advisor.exe`. Python is bundled.
3. Play. The diamond icon in the tray opens Settings, Last result, Capture, Pause and Exit. `Ctrl + Alt + R` captures manually.

## Requirements and limits

- Windows x64, .NET Framework 4.8, English Windows OCR, Microsoft Visual C++ v14 x64 runtime.
- English game client, gold UI theme, normal UI scale, borderless or windowed mode.
- Live-tested at 2560x1440 with four players. 1920x1080 and 3840x2160 are supported by design but not verified in game.
- Owned counts and mastery are what you enter; there is no inventory scanning, market listing or log reading.

## Where the numbers come from

Platinum is based on completed trades, not on current listings. A live warframe.market quote covers the last 48 hours (7 or 30 days when trading is thin); the WFInfo community table is the bulk fallback and is re-checked hourly. `~` marks a price more than a day old. Vaulted flags, set prices and sold volume come from WFInfo's public data.

## Safety and privacy

The app reads screen pixels and the foreground window's title and position, registers one ordinary shortcut and draws click-through labels. It does not read or modify game memory, files or logs, inject code, send input or access your account. No telemetry; requests contain item names only. Data is stored in `%LOCALAPPDATA%\Relic Advisor`.

Not affiliated with or endorsed by Digital Extremes. Use of third-party software is at your own risk - see [Warframe's guidance](https://forums.warframe.com/topic/1383123-third-party-software-usage/).

## Development

With CPython 3.13 and `LOCALAPPDATA` pointed at a scratch folder:

    py -3.13 -I -B -m unittest discover -s tests

## Credits

MIT licensed (LICENSE). Third-party terms in [NOTICES.md](NOTICES.md). [WFInfo](https://github.com/WFCD/WFinfo) is the inspiration and provides the public price feed; none of its code is included. Warframe and its content belong to Digital Extremes.
