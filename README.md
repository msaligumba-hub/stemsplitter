# Stem Splitter

A Windows app that splits songs into separate instrument tracks (vocals, drums, bass, guitar, keys, other) and lets you practice with them.

**[Download the latest Setup.exe](https://github.com/msaligumba-hub/stemsplitter/releases/latest)**  ·  **[Try it in your browser](https://msaligumba-hub.github.io/stemsplitter/)**

## Features
- AI stem separation on your NVIDIA GPU (BS-RoFormer and Demucs models)
- Split files, or paste YouTube and Spotify links (songs or playlists)
- Practice mixer: mute, solo, volume per instrument, seek, A-B loop
- Speed change without changing pitch, and key change (transpose)
- Automatic chord, key and BPM detection with a scrolling chord lane
- Lyrics: timed lyrics from LRCLIB, or written by AI (Whisper) from the vocal stem; shown videoke-style with words lighting up as they're sung
- Tabs: bass lines and guitar solos turned into tab (Basic Pitch), synced to playback; export MIDI or text tab
- Floating video window that follows the stems, can go fullscreen on a second screen
- Export your own practice mix (e.g. "no guitar") as MP3 or WAV
- Phones and tablets on the same Wi-Fi can follow the lyrics, chords and tab, or work as a remote
- Updates itself automatically

## Install on Windows
1. Download `StemSplitter-Setup-x.x.exe` from [Releases](https://github.com/msaligumba-hub/stemsplitter/releases/latest).
2. Run it. If Windows shows "Windows protected your PC", click **More info → Run anyway** (the installer isn't code-signed).
3. The installer sets up Python and the AI engine (10–30 minutes).

Windows 10/11, 64-bit. With an NVIDIA graphics card splitting takes seconds; without one it runs on the
processor (a few minutes per song with "Fast").

## Install on Mac (Apple Silicon: M1 or newer)
Open **Terminal** (Applications → Utilities), paste this line and press Return:

```
curl -fsSL https://raw.githubusercontent.com/msaligumba-hub/stemsplitter/main/install_mac.sh | bash
```

It takes a few minutes, then opens the app. Afterwards, find **Stem Splitter** in the Applications folder
inside your home folder (drag it to the Dock to keep it handy). Updates install from inside the app.
Intel Macs aren't supported.

## Browser version
The `docs/` folder is a version that runs entirely in the browser (no install, nothing uploaded):
splitting into 6 stems (Demucs, on the graphics card via WebGPU or on the processor), the mixer with
meters, loop, chords and key, timed lyrics, and downloads of the mix or the stems. YouTube/Spotify
links, the best-quality model, speed and key change, AI lyrics, tabs and Wi-Fi sharing are desktop-only.

## Notes
- The RoFormer models are licensed for non-commercial use.
- Downloading from YouTube may be against YouTube's terms; use it for songs you're allowed to use.
