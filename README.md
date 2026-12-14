# Relic Advisor — v0.1.0

A free, lightweight Windows companion for Warframe Void Fissure reward selection. Automatically reads visible reward cards and highlights the highest estimated Platinum value. Nothing is selected for you.

![Compact overlay on an original reward-screen fixture](docs/overlay-preview.jpg)

*Actual renderer output composited onto a saved reward-screen fixture. The compact design has also been tested in live 1440p borderless gameplay.*

## Why we made this

We wanted one simple thing: to see which reward has the highest estimated Platinum value without leaving the reward screen. Existing community tools, particularly WFInfo, inspired the idea. Rather than build another comprehensive inventory tracker, we focused on this single feature.

This is a noncommercial community contribution: free to download, open source, with no advertising, accounts, donations required or paid features.

## How it was made

A player defined the requirements, tested the application in Warframe and approved the final design. ChatGPT (GPT) led design, implementation and verification; Codex contributed engineering and independent review. Desktop Commander enabled authorized local Windows file operations, builds and tests. The project was developed with AI assistance, and its claims are based on the tests performed, not on AI-generated assurances.

The app uses a C#/.NET tray launcher, Python's standard library and Tkinter, and the English Windows OCR engine. Ordinary Windows screen capture reads a small visible region; a visual title signature detects the reward screen, then OCR reads the reward names. The names are matched against data fetched from the public services listed below. A passive, click-through overlay displays prices and marks the highest known estimate. We studied WFInfo's public source as a technical reference; no WFInfo executable or copied source files are included.

## Quick start

Download the Windows x64 ZIP from the repository Releases page. Before using or redistributing it, read and accept [RUNTIME-TERMS.md](RUNTIME-TERMS.md). Extract the complete ZIP into its own folder and start Relic Advisor.exe. No separate Python or ShareX is needed. The Microsoft Visual C++ v14 x64 runtime must already be installed; if it is missing or outdated, obtain the current x64 runtime directly from [Microsoft](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). It is not included or installed automatically. An unsigned Windows download may display security warnings; verify the release checksum and provenance before running. Do not disable your security protections.

**First run needs internet access.** Wait for the tray status to show Ready. Use English, the original gold UI theme, normal UI scale, and borderless or fully visible windowed mode. Enter a Void Fissure reward screen and choose the reward yourself.

Gold outlines and prices indicate the highest estimated Platinum value among the detected rewards; ties are highlighted together. A dash means Forma, a question mark means an unknown price. The custom silver-blue crystal represents Platinum. If recognition or pricing is incomplete in the detected layout, there is no winner recommendation. Always compare the detected slots with all visible rewards.

Ctrl + Alt + R is the default fallback shortcut. Right-click the tray icon for Settings, Last result, Pause/Resume or Exit. The overlay clears on timeout, focus loss or reward-screen loss. Availability details are in Last result, not a second gameplay ranking.

## Requirements and known limits

- Windows x64, .NET Framework 4.8, installed English Windows OCR, and the current Microsoft Visual C++ v14 x64 runtime.
- Supported physical client sizes: 1920 × 1080, 2560 × 1440, 3840 × 2160. Live testing has covered 1440p borderless. The other sizes and smaller squad layouts have been tested using saved/scaled or synthetic frames, not independently validated live.
- Normal English gold UI only. Other themes, UI scaling and mixed-DPI/multi-monitor setups are not established. Exclusive fullscreen may hide the overlay. Occlusion, animation and missing labels can cause misses or incorrect recognition. Entirely invisible outer cards can resemble a smaller squad.
- No inventory tracking. Owned/Crafted information belongs to the game; an absent label is not reliably established as an unowned item.

## Data

Estimated Platinum values use the public WFInfo community price feed, not guaranteed sale prices. Availability uses positive evidence from published official drop tables and unexpired Prime Resurgence offers. Unknown is not proof of vaulting. Price alone determines the gold recommendation.

No market or relic snapshots ship with the application. Data is fetched on first run and refreshed on launch or capture when six hours old. If refresh fails, still-usable values are preserved. Values older than 24 hours are withheld. After an unsuccessful refresh, retry with another capture after the five-minute cooldown or relaunch. A slow initial fetch may require a manual retry on the same reward screen.

## Privacy and game interaction

The app reads visible pixels and foreground window geometry/title, with an ordinary registered shortcut and passive click-through Windows indicators. It does not read or modify game memory, game files or logs, inject code, hook game input, automate play or access your game account. No Overwolf, telemetry or uploads. Public data requests do not contain game screenshots or inventory.

Settings, price caches and temporary OCR bands are stored under %LOCALAPPDATA%/Relic Advisor. Exit the advisor before removing that folder. Temporary OCR input is deleted after recognition during normal operation; an interrupted process can leave temporary files.

This independent utility is not endorsed by Digital Extremes. Use of external software is at the player's own risk under the [official third-party software guidance](https://forums.warframe.com/topic/1383123-third-party-software-usage/). No guarantee of account safety is made.

## Verification

Version 0.1.0 was checked against six original reward screenshots (24/24 labels and 6/6 historical price winners), with synthetic/scaled layouts at the three supported resolutions. The original owner tested the compact UI during normal 1440p borderless gameplay. Clean first-run data fetching, offline failure, cache expiry, malformed-cache recovery, and a relocated tray launch/exit were also tested. This is an initial release, not a guarantee of accuracy or broad hardware compatibility.

## Source and credits

Original project code and graphics are MIT-licensed; see LICENSE. Use of a bundled runtime is subject to the upstream terms in NOTICES.md and runtime/LICENSE.txt. See BUILD.md for building and NOTICES.md for third-party terms and credits. WFInfo and the Warframe Community Developers provided valuable reference techniques and public data. Warframe and its game content belong to Digital Extremes. The demonstration screenshot contains in-game imagery used noncommercially under [Warframe's content policy](https://www.warframe.com/en/contentpolicy); that game imagery is not MIT-licensed.
