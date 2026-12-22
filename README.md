# Relic Advisor Lite

Shows the platinum price on each Warframe relic reward and frames the best one. Nothing else.

## [⬇ Download for Windows](https://github.com/npviral2844/Warframe-Relic-Advisor/releases/latest/download/Relic.Advisor.zip)

1. **Extract** the whole zip into its own folder.
2. **Run** `Relic Advisor.exe`.
3. **Play.** The prices appear on the reward screen by themselves.

![The best reward framed, with a platinum price on each card](docs/overlay-preview.jpg)

The diamond icon in the tray has **Settings** (display time, colours) and **Exit**. Windows may warn about an unknown app; if you got the zip from this page, choose **More info → Run anyway**.

## Reading the tags

- `—` not tradeable (Forma).
- `n/a` no price available. No card is framed then, because it could be the best one.
- `~` the price is more than a day old.

Prices come from completed warframe.market trades, with the WFInfo community table as fallback.

## Requirements and limits

Windows x64, .NET Framework 4.8, English Windows OCR, Visual C++ v14 x64 runtime. English game client, gold UI theme, normal UI scale, borderless or windowed, 16:9. Live-tested at 2560x1440 with four rewards; 1080p, 2160p and 1-3 reward screens are not verified in game. If your mouse is already on a card when the reward screen opens, that screen may not be read.

## Safety

The app reads screen pixels and draws click-through labels. It does not read or change game memory, files or logs, and sends no input. Not affiliated with or endorsed by Digital Extremes; use of third-party software is at your own risk.

## Credits

MIT licensed ([LICENSE](LICENSE)); third-party terms in [NOTICES.md](NOTICES.md) and [RUNTIME-TERMS.md](RUNTIME-TERMS.md). [WFInfo](https://github.com/WFCD/WFinfo) is the inspiration and provides the public price feed; none of its code is included.
