# Stem Splitter

A Windows app that splits songs into separate instrument tracks (vocals, drums, bass, guitar, keys, other) and lets you practice with them.

**[Download the latest Setup.exe](https://github.com/msaligumba-hub/stemsplitter/releases/latest)**

## Features
- AI stem separation on your NVIDIA GPU (BS-RoFormer and Demucs models)
- Split files, or paste YouTube and Spotify links (songs or playlists)
- Practice mixer: mute, solo, volume per instrument, seek, A-B loop
- Speed change without changing pitch, and key change (transpose)
- Automatic chord, key and BPM detection with a scrolling chord lane
- Floating video window that follows the stems, can go fullscreen on a second screen
- Export your own practice mix (e.g. "no guitar") as MP3 or WAV
- Updates itself automatically

## Install
1. Download `StemSplitter-Setup-x.x.exe` from [Releases](https://github.com/msaligumba-hub/stemsplitter/releases/latest).
2. Run it. If Windows shows "Windows protected your PC", click **More info → Run anyway** (the installer isn't code-signed).
3. The installer sets up Python and the AI engine (about 3.5 GB download, 10–30 minutes).

Requires Windows 10/11 (64-bit). An NVIDIA GPU is strongly recommended.

## Notes
- The RoFormer models are licensed for non-commercial use.
- Downloading from YouTube may be against YouTube's terms; use it for songs you're allowed to use.
