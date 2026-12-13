# Boyfriend Dungeon: native Linux video freeze fix

Community patch for *Boyfriend Dungeon*'s native Linux build. Fixes the format of the Talwar (Sunder) and Dagger (Valeria) transformation videos without requiring Proton or Wine.

> **Test status:** The Talwar transformation was fixed and played on one native Linux installation. The Dagger video has the same verified H.264/AAC incompatibility, but its in-game fix has **not yet been tested**. This is an experimental community workaround, not an official game update.

**No game files are included.** The script reads and repairs clips in *your own installed copy* of the game.

## Quick start

1. Close the game. Download this repository as a ZIP and extract it.

2. Install Python 3, virtual-environment support, and FFmpeg. The package commands for Ubuntu, Debian, Linux Mint, Arch, Manjaro, and Fedora are in [QUICKSTART.md](QUICKSTART.md). Your FFmpeg build must provide the `libvpx` and `libvorbis` encoders; check with `ffmpeg -encoders | grep -E 'libvpx|libvorbis'`.

3. In the extracted patcher directory, create a Python environment:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

This keeps the Python package out of your system installation (no `sudo pip`).

4. Find your game folder, the one containing `BoyfriendDungeon.x86_64`.

In Steam, use Properties → Installed Files → Browse. A non-Steam Linux installation works too.

5. Check which codecs are installed (read-only):

```bash
.venv/bin/python fix_videos.py --game-dir "/full/path/to/Boyfriend Dungeon" --scan
```

6. Back up and install the correction:

```bash
.venv/bin/python fix_videos.py --game-dir "/full/path/to/Boyfriend Dungeon" --apply
```

Replace `/full/path/to/Boyfriend Dungeon` with the actual path. Quote the path if it contains spaces. You can also run the tool from the game directory and omit `--game-dir`.

7. Launch the native Linux version and check the Talwar transformation. The script reports what it changed. Do not force the Windows/Proton version for this particular fix.

### Undo / restore

Close the game, then run:

```bash
.venv/bin/python fix_videos.py --game-dir "/full/path/to/Boyfriend Dungeon" --restore
```

The script keeps the backup named `video-transformations_assets_all.bundle.bak` in the same directory as the original bundle. It never overwrites an existing backup. If a `.bak` already exists, `--apply` refuses to replace the installed bundle when the backup differs. After a game update or repair, verify the installed bundle is stock before moving the old backup aside and reapplying. Do not use `--restore` if you cannot establish that the backup belongs to the installed build.

A game update or Steam file-integrity verification may restore the official bundle and remove the fix.

## The root cause

### Observed freeze

The native Linux game can softlock when collecting the second sword in the first dungeon. Music and background animations continue, but the dialogue never advances. Reports have appeared in [this Steam thread since 2023](https://steamcommunity.com/app/674930/discussions/0/3935643263185999792/).

A Unity `Player.log` from the affected build showed that the Talwar pickup completed, but gameplay stopped just after the `VideoPlayer` attempted to start the transformation clip:

```text
PlayVideo: PlayVideoClip called with path: Video_TalwarTransformation
PlayVideo: video clip was loaded
PlayVideo: created new texture, calling Play() now
```

### Verified content mismatch

We inspected the native Linux Unity AssetBundles and extracted the actual encoded video data, rather than relying on Unity's `m_OriginalPath` filename. An `ffprobe` inventory of all 23 VideoClip assets in four video bundles found:

| Clip | Container / video / audio | Result |
| --- | --- | --- |
| `Video_TalwarTransformation` | MP4 / H.264 / AAC | **Confirmed on one install; VP8/Vorbis replacement fixed the freeze** |
| `Video_DaggerTransformation` | MP4 / H.264 / AAC | **Same incompatibility; in-game fix not yet verified** |
| `Video_GlaiveTransformation` (polearm) | WebM / VP8 / Vorbis | Already uses recommended codecs; separate freeze reports need separate investigation |
| All other 20 VideoClips | WebM / VP8 / Vorbis | No matching codec mismatch detected |

[Unity 2019.4's video compatibility documentation](https://docs.unity3d.com/2019.4/Documentation/Manual/VideoSources-FileCompatibility.html) recommends WebM with VP8 video and Vorbis audio on Linux and notes that Linux is an exception to broadly supported MP4/H.264 playback.

This points to the two incorrectly encoded video assets in the Linux package. The observed Talwar fix validates the workaround, although it does not prove that every other cutscene issue has the same cause.

The separately reported polearm/Glaive freeze cannot currently be attributed to this particular codec mismatch. This patch deliberately does not alter Glaive.

## What the patcher does

- `--scan` examines video bundles and uses `ffprobe` to identify the actual codecs. Does not modify game files.
- `--apply` inspects only `Video_TalwarTransformation` and `Video_DaggerTransformation`. Already-compatible VP8/Vorbis clips are skipped. Unexpected codecs make the script stop rather than guess.
- Converts H.264/AAC clips to VP8/Vorbis with FFmpeg. It preserves the resolution and checks the frame rate.
- Appends new resource data to a rewritten Unity AssetBundle, updates the corresponding `VideoClip` references and format codes, and does not change unrelated video objects.
- Reopens the rewritten bundle and verifies the SHA-256 hashes of all seven transformation videos, not only the modified clips.
- Creates `video-transformations_assets_all.bundle.bak` if one does not already exist. Only after successful validation does it atomically replace the installed bundle.
- `--restore` copies the existing `.bak` into place while retaining the backup.

Implementation: [UnityPy](https://github.com/K0lb3/UnityPy) for Unity asset inspection and editing, plus FFmpeg for transcoding. The code works around a known `FileIdentifier` `__class__`-assignment incompatibility encountered with UnityPy on Python 3.14.

## Requirements / limitations

- Linux native build of *Boyfriend Dungeon*. Not for Windows or for the Windows build running via Proton.
- Python 3.10+ (recommended) with `venv`, and the pinned UnityPy minor version from `requirements.txt`.
- FFmpeg and ffprobe, with `libvpx` and `libvorbis` encoders available on your `PATH`.
- Write permission to the game's `StandaloneLinux64` folder and enough free space to create a backup and a rewritten bundle. Do not run the patcher while the game is open.
- Unity Addressables may reject a modified bundle on some versions/installations. The patcher verifies assets with UnityPy, not by launching the game.
- The script is not a general video repair tool. It intentionally touches only the two identified transformation clips. It cannot diagnose unrelated rendering issues or the separate Proton-specific final-cutscene crash.
- The original Unity metadata for frame count, frame rate, dimensions and audio tracks is preserved. Converting media does not reimport it through the Unity Editor; unusual source files may need manual fixes.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| `No module named UnityPy` | Use `.venv/bin/python` and install `requirements.txt` with the same environment. |
| `ffmpeg` or `ffprobe` not found | Install FFmpeg using your distribution's package manager. |
| `Unknown encoder 'libvpx'` or `libvorbis` | Install a full FFmpeg build with both encoders. |
| `Cannot find video-transformations_assets_all.bundle` | Supply the game root containing `BoyfriendDungeon.x86_64`, not the Steam launcher folder. |
| Patch reports no changes | Both target clips are already VP8/Vorbis in the current bundle. This may be a previously patched installation. |
| Game still freezes or stops loading | Restore the backup, save the game log, and report the failure. No guarantee for untested game builds. |

To report a bug, include your Linux distribution, Python and UnityPy versions, the script's output, and relevant Unity log lines. Avoid publishing save files or personal data.

## Testing and security

- `python -m unittest discover -s tests -v` runs the included unit and FFmpeg smoke tests (requires FFmpeg, but not game files).
- Every modification is local; the script neither downloads game content nor sends telemetry.
- This repository contains source code only. Do not publish or attach the patched AssetBundle or extracted game videos.

## Credits and license

We found this workaround by examining a Linux game log and the bundled video data; the Talwar result comes from one native Linux installation. The project is not affiliated with or endorsed by Kitfox Games.

Code is licensed under the MIT License (see `LICENSE`). That license covers this patcher code only, not game assets or third-party dependencies.
