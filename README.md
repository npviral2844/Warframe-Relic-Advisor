# Warframe Relic Advisor

A free, lightweight Windows overlay that automatically reads Void Fissure rewards, shows their estimated Platinum prices and highlights the most valuable option.

**[Download for Windows (v0.1.0, ZIP — 11.8 MB)](https://github.com/npviral2844/Warframe-Relic-Advisor/releases/download/v0.1.0/Relic-Advisor-v0.1.0-windows-x64.zip)**

[All releases](https://github.com/npviral2844/Warframe-Relic-Advisor/releases) · [SHA-256 checksums](https://github.com/npviral2844/Warframe-Relic-Advisor/releases/download/v0.1.0/SHA256SUMS.txt)

![Relic Advisor reward overlay preview](docs/overlay-preview.jpg)

## Getting started

1. Read the [runtime terms](RUNTIME-TERMS.md), then download and extract the entire ZIP.
2. Run `Relic Advisor.exe` and wait for **Ready** in the system tray. Internet access is needed for the initial price fetch.
3. Play Warframe in borderless fullscreen using the English gold UI theme and normal UI scale.
4. Open a Void Fissure reward screen. Prices appear automatically. Choose your reward yourself.

**Gold** = highest estimated Platinum value among detected rewards. **–** = Forma. **?** = unknown price. Ties are highlighted together; incomplete recognition or pricing can prevent a recommendation.

Use **Ctrl + Alt + R** for manual capture. Right-click the tray icon for settings, last result, pause or exit.

## Requirements

- Windows x64, .NET Framework 4.8 and English Windows OCR.
- Supported game client sizes: 1920 × 1080, 2560 × 1440 and 3840 × 2160.
- Current [Microsoft Visual C++ x64 runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist), if not already installed.

Python is bundled. No Overwolf, ShareX or separate Python installation is needed. The executable is unsigned; verify the download checksum and keep Windows security protections enabled.

## How it works

The app reads visible screen pixels using Windows OCR and matches reward names with public community pricing data from [WFInfo](https://github.com/WFCD/WFinfo). A passive, click-through overlay displays the results. Official drop tables and active Prime Resurgence offers provide availability details in **Last result**.

Prices refresh when needed after six hours; data older than 24 hours is withheld. If refresh fails, retry after five minutes or relaunch. Prices are estimates, not guaranteed sales, and unknown availability does not mean vaulted.

Live gameplay testing covered 1440p borderless mode. Other supported sizes and squad layouts were tested offline. Exclusive fullscreen, unsupported themes, UI scaling and obscured labels may cause misses. Always check every visible reward. There is no inventory tracking.

## Privacy and fair play

No game memory, game files or logs are accessed. No injection, automated clicks, account access, telemetry or screenshot uploads. Settings, cached data and temporary OCR files stay under `%LOCALAPPDATA%/Relic Advisor`.

This is an independent fan project, not endorsed by Digital Extremes. External software use is at your own risk; see the [official third-party software guidance](https://forums.warframe.com/topic/1383123-third-party-software-usage/).

## About the project

Built by a Warframe player for the community, with one goal: make choosing relic rewards easier. Development was AI-assisted: ChatGPT led design and verification, Codex contributed implementation and review, and Desktop Commander enabled local Windows builds and tests.

Inspired by WFInfo and built using Python, C#/.NET, native Windows OCR and public community data. Free, noncommercial and open source.

The original code is [MIT-licensed](LICENSE). Third-party software, runtime conditions and game imagery have separate terms; see [NOTICES](NOTICES.md), [RUNTIME-TERMS](RUNTIME-TERMS.md) and [BUILD](BUILD.md). Warframe belongs to Digital Extremes. The preview is a noncommercial demonstration using in-game imagery.
