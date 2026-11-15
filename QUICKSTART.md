# Quick start (native Linux only)

**Close Boyfriend Dungeon before running the patch.** This tool patches only the Talwar and Dagger transformation videos. No game videos are distributed.

## 1. Install dependencies

Ubuntu / Debian / Linux Mint:

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip ffmpeg
```

Arch / Manjaro:

```bash
sudo pacman -S --needed python python-pip ffmpeg
```

Fedora (with [RPM Fusion](https://rpmfusion.org/Configuration) enabled):

```bash
sudo dnf install python3 python3-pip ffmpeg
```

Check that FFmpeg includes both `libvpx` and `libvorbis`:

```bash
ffmpeg -encoders | grep -E 'libvpx|libvorbis'
```

## 2. Extract the patch ZIP and prepare Python

Run from the extracted patcher folder:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## 3. Diagnose, apply, and (if needed) undo

Find the folder containing `BoyfriendDungeon.x86_64` and replace the example path:

```bash
# Read-only scan of all video codecs
.venv/bin/python fix_videos.py --game-dir "/full/path/to/Boyfriend Dungeon" --scan

# Back up and patch the local game
.venv/bin/python fix_videos.py --game-dir "/full/path/to/Boyfriend Dungeon" --apply

# Restore the backed-up bundle
.venv/bin/python fix_videos.py --game-dir "/full/path/to/Boyfriend Dungeon" --restore
```

Only the Talwar fix has been validated in-game. Dagger has the same verified H.264/AAC mismatch but remains untested in-game. Glaive/polearm is already VP8/Vorbis and is deliberately unchanged.

For the technical explanation, troubleshooting, and security considerations, see [README.md](README.md).
