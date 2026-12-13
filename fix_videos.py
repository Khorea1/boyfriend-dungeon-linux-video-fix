#!/usr/bin/env python3
"""Repair two incompatible VideoClips in Boyfriend Dungeon's native Linux build.

The tool reads video bytes from the user's installed game; it distributes none.
It never patches any other VideoClip or game file.
"""

from __future__ import annotations

import argparse
import filecmp
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

VERSION = "0.1.0"
BUNDLE_NAME = "video-transformations_assets_all.bundle"
LINUX_DATA = Path("BoyfriendDungeon_Data/StreamingAssets/aa/StandaloneLinux64")
TARGETS = ("Video_TalwarTransformation", "Video_DaggerTransformation")
REFERENCE = "Video_EstocTransformation"  # Verified VP8/Vorbis in the tested build.
WEBM_MAGIC = b"\x1a\x45\xdf\xa3"


class PatchError(Exception):
    """A recoverable patching, validation, or installation error."""


def unity_tools():
    try:
        import UnityPy
        from UnityPy.files.SerializedFile import FileIdentifier
        from UnityPy.helpers.ResourceReader import get_resource_data
    except ImportError as exc:
        raise PatchError(
            "UnityPy is not installed. Create a venv and run: "
            "python -m pip install -r requirements.txt"
        ) from exc
    return UnityPy, FileIdentifier, get_resource_data


def find_data_dir(game_dir: Path) -> Path:
    root = game_dir.expanduser().resolve()
    candidates = [root / LINUX_DATA, root]
    for candidate in candidates:
        if (candidate / BUNDLE_NAME).is_file():
            return candidate
    raise PatchError(
        f"Cannot find {BUNDLE_NAME} under {root}. Pass --game-dir the "
        "folder containing BoyfriendDungeon.x86_64, or the StandaloneLinux64 folder."
    )


def require_executables(names: tuple[str, ...]) -> None:
    for name in names:
        if shutil.which(name) is None:
            raise PatchError(f"Required program '{name}' not found in PATH.")


def run_command(cmd: list[str]) -> str:
    try:
        proc = subprocess.run(cmd, text=True, capture_output=True, check=True)
        return proc.stdout
    except subprocess.CalledProcessError as exc:
        err = (exc.stderr or "").strip()
        raise PatchError(
            f"Command failed ({exc.returncode}): {cmd[0]} on {cmd[-1]}\n{err[-2500:]}"
        ) from exc


def probe(path: Path) -> dict:
    # fmt: off
    result = run_command([
        "ffprobe", "-v", "error", "-show_entries",
        (
            "format=format_name,duration:stream=codec_name,codec_type,width,height,"
            "avg_frame_rate,sample_rate,channels"
        ),
        "-of", "json", str(path),
    ])
    # fmt: on
    try:
        return json.loads(result)
    except json.JSONDecodeError as exc:
        raise PatchError(f"ffprobe returned invalid JSON for {path}") from exc


def stream(info: dict, kind: str) -> dict | None:
    return next(
        (s for s in info.get("streams", []) if s.get("codec_type") == kind),
        None,
    )


def media_codecs(info: dict) -> tuple[str, str]:
    video, audio = stream(info, "video"), stream(info, "audio")
    return (
        video.get("codec_name", "unknown") if video else "missing",
        audio.get("codec_name", "unknown") if audio else "none",
    )


def identify_media(payload: bytes, folder: Path, name: str) -> tuple[dict, Path]:
    extension = ".webm" if payload.startswith(WEBM_MAGIC) else ".mp4"
    path = folder / (name + extension)
    path.write_bytes(payload)
    return probe(path), path


def clip_data(obj, clip, get_resource_data) -> bytes:
    resource = clip.m_ExternalResources
    return get_resource_data(
        resource.m_Source,
        obj.assets_file,
        resource.m_Offset,
        resource.m_Size,
    )


def transcode(source: Path, output: Path, original_info: dict) -> bytes:
    """Use the same FFmpeg VP8/Vorbis settings as the successful Talwar fix."""
    if media_codecs(original_info) != ("h264", "aac"):
        raise PatchError(
            f"Unexpected source codecs: {media_codecs(original_info)}. "
            "Refusing to change unrecognized video data."
        )

    # fmt: off
    run_command([
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "libvpx", "-b:v", "3M", "-crf", "15",
        "-deadline", "good", "-cpu-used", "4", "-pix_fmt", "yuv420p",
        "-c:a", "libvorbis", "-q:a", "5",
        str(output),
    ])
    # fmt: on
    converted_info = probe(output)
    if media_codecs(converted_info) != ("vp8", "vorbis"):
        raise PatchError(
            f"Conversion produced {media_codecs(converted_info)}, expected VP8/Vorbis."
        )

    before, after = stream(original_info, "video"), stream(converted_info, "video")
    if (before["width"], before["height"]) != (after["width"], after["height"]):
        raise PatchError("Video dimensions changed during transcoding.")

    # Unity keeps its own frame metadata; a changed rate would contradict it.
    def rate(value: str) -> float:
        from fractions import Fraction

        return float(Fraction(value)) if value not in ("", "0/0", None) else 0.0

    old_fps = rate(before.get("avg_frame_rate"))
    new_fps = rate(after.get("avg_frame_rate"))
    if old_fps and new_fps and abs(old_fps - new_fps) > 0.05:
        raise PatchError(f"Frame rate changed: {old_fps:g} -> {new_fps:g} fps")

    result = output.read_bytes()
    if not result.startswith(WEBM_MAGIC):
        raise PatchError("Generated video is not a WebM file.")
    return result


def add_resource(assets, name: str, payload: bytes, identifier_type) -> str:
    """Avoid a known UnityPy get_writeable_cab() __class__ error on Python 3.14."""
    if any(name in path for path in assets.parent.files):
        raise PatchError(f"Resource name collision: {name}")
    cab = assets.parent.get_writeable_cab(name)
    cab.path = f"archive:/{assets.name}/{name}"
    cab.write_bytes(payload)

    # FileIdentifier has attrs slots; UnityPy's class-reassignment helper can
    # raise TypeError. Instantiate an actual FileIdentifier object instead.
    external = identifier_type.__new__(identifier_type)
    external.temp_empty = ""
    external.guid = uuid4().bytes
    external.type = 0
    external.path = cab.path
    assets.externals.append(external)
    return cab.path


def update_clip(obj, clip, vp8_format: int, resource_path: str, size: int) -> None:
    clip.m_Format = vp8_format
    clip.m_OriginalPath = f"Assets/General/Video/{clip.m_Name}.webm"
    clip.m_ExternalResources.m_Source = resource_path
    clip.m_ExternalResources.m_Offset = 0
    clip.m_ExternalResources.m_Size = size
    obj.patch(clip)


def list_clips(env) -> dict:
    result = {}
    for obj in env.objects:
        if obj.type.name == "VideoClip":
            clip = obj.parse_as_object()
            if clip.m_Name in result:
                raise PatchError(f"Duplicate VideoClip: {clip.m_Name}")
            result[clip.m_Name] = (obj, clip)
    return result


def checksum(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def validate_bundle(
    path: Path, expected: dict[str, tuple[str, int]], get_resource_data
) -> None:
    UnityPy, _, _ = unity_tools()
    output_env = UnityPy.load(str(path))
    actual = list_clips(output_env)
    if actual.keys() != expected.keys():
        raise PatchError("The rewritten bundle has a different set of VideoClips.")
    for name, (want_hash, want_format) in expected.items():
        obj, clip = actual[name]
        if clip.m_Format != want_format:
            raise PatchError(f"{name}: Unity format field did not survive saving.")
        if checksum(clip_data(obj, clip, get_resource_data)) != want_hash:
            raise PatchError(f"{name}: video resource bytes changed during saving.")
    print(f"Validated {len(expected)} VideoClips in the output bundle.")


def require_matching_backup(src: Path, backup: Path) -> None:
    if not backup.is_file() or not backup.stat().st_size:
        raise PatchError(f"Existing backup is invalid: {backup}")
    if not filecmp.cmp(src, backup, shallow=False):
        raise PatchError(
            f"Existing backup differs from the bundle about to be patched: {backup}. "
            "Verify the installed bundle is stock, then move the old backup aside "
            "before reapplying. No bundle was replaced."
        )


def create_backup(src: Path, backup: Path) -> None:
    if backup.exists():
        require_matching_backup(src, backup)
        print(f"Existing backup preserved (not overwritten): {backup.name}")
        return
    # A hard link publishes the backup without overwriting one that another
    # process may have created.
    fd, temp_name = tempfile.mkstemp(prefix=backup.name + ".", dir=src.parent)
    os.close(fd)
    staging = Path(temp_name)
    try:
        shutil.copy2(src, staging)
        if checksum(src.read_bytes()) != checksum(staging.read_bytes()):
            raise PatchError("Backup copy failed SHA-256 verification.")
        try:
            os.link(staging, backup)
        except FileExistsError:
            require_matching_backup(staging, backup)
            print(f"Matching backup appeared during operation; preserving: {backup.name}")
        except OSError:
            # exFAT/FAT and some FUSE or network mounts reject hard links.
            # Publish the verified copy with an exclusive create instead.
            try:
                with backup.open("xb") as handle:
                    handle.write(staging.read_bytes())
                shutil.copymode(staging, backup)
            except FileExistsError:
                require_matching_backup(staging, backup)
                print(f"Matching backup appeared during operation; preserving: {backup.name}")
            except OSError:
                backup.unlink(missing_ok=True)
                raise
            else:
                print(f"Backup created: {backup}")
        else:
            print(f"Backup created: {backup}")
    finally:
        staging.unlink(missing_ok=True)


def replace_from_file(src: Path, target: Path) -> None:
    fd, temp_name = tempfile.mkstemp(prefix=target.name + ".", dir=target.parent)
    os.close(fd)
    staging = Path(temp_name)
    try:
        shutil.copy2(src, staging)
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)


def scan(data_dir: Path) -> None:
    UnityPy, _, get_resource_data = unity_tools()
    require_executables(("ffprobe",))
    candidates = sorted(data_dir.glob("video-*_assets_all.bundle"))
    if not candidates:
        raise PatchError(f"No video bundles found in {data_dir}")
    total = suspect = 0
    with tempfile.TemporaryDirectory(prefix="bd-video-scan-") as tmp:
        workdir = Path(tmp)
        for bundle in candidates:
            print(f"\n{bundle.name}")
            env = UnityPy.load(str(bundle))
            for name, (obj, clip) in sorted(list_clips(env).items()):
                total += 1
                try:
                    info, file_path = identify_media(
                        clip_data(obj, clip, get_resource_data),
                        workdir,
                        "scan_" + uuid4().hex,
                    )
                    file_path.unlink(missing_ok=True)
                    video, audio = media_codecs(info)
                    if video == "vp8" and audio in ("vorbis", "none"):
                        status = "OK"
                    elif video in ("h264", "hevc") or audio == "aac":
                        status = "SUSPECT"
                        suspect += 1
                    else:
                        status = "CHECK"
                    print(
                        f"  [{status:7}] {name}: {video}/{audio} (Unity {clip.m_Format})"
                    )
                except (PatchError, OSError, ValueError) as exc:
                    print(f"  [ERROR  ] {name}: {exc}")
            del env
    print(f"\nScanned {total} clips; {suspect} potential codec incompatibilities.")
    print("Codec compatibility does not rule out other playback problems.")


def apply(data_dir: Path) -> None:
    UnityPy, FileIdentifier, get_resource_data = unity_tools()
    require_executables(("ffmpeg", "ffprobe"))
    original = data_dir / BUNDLE_NAME
    backup = original.with_name(original.name + ".bak")
    print(f"Reading: {original}")
    env = UnityPy.load(str(original))
    clips = list_clips(env)
    missing = {*TARGETS, REFERENCE} - set(clips)
    if missing:
        raise PatchError(f"Expected clips missing: {', '.join(sorted(missing))}")

    expected: dict[str, tuple[str, int]] = {}
    with tempfile.TemporaryDirectory(prefix="bd-video-fix-") as tmp:
        workdir = Path(tmp)
        ref_obj, ref_clip = clips[REFERENCE]
        reference_info, ref_path = identify_media(
            clip_data(ref_obj, ref_clip, get_resource_data), workdir, "reference"
        )
        ref_path.unlink(missing_ok=True)
        if media_codecs(reference_info) != ("vp8", "vorbis"):
            raise PatchError("The Estoc reference video is not VP8/Vorbis; aborting.")
        vp8_format = ref_clip.m_Format
        print(f"VP8 Unity format: {vp8_format} (from Estoc)")

        # Record every clip, not just patched ones, so the output verification
        # detects unexpected changes to any other transformation video.
        for name, (obj, clip) in clips.items():
            expected[name] = (
                checksum(clip_data(obj, clip, get_resource_data)),
                clip.m_Format,
            )

        changed = []
        for name in TARGETS:
            obj, clip = clips[name]
            info, input_path = identify_media(
                clip_data(obj, clip, get_resource_data), workdir, name
            )
            video, audio = media_codecs(info)
            if (video, audio) == ("vp8", "vorbis"):
                print(f"{name}: already VP8/Vorbis; leaving unchanged.")
                input_path.unlink(missing_ok=True)
                continue
            if (video, audio) != ("h264", "aac"):
                raise PatchError(
                    f"{name}: unexpected codecs {video}/{audio}; refusing to patch."
                )
            print(f"{name}: H.264/AAC detected; converting to VP8/Vorbis...")
            print("  Transcoding now. Large clips take longer.")
            output_path = workdir / f"{name}.webm"
            converted = transcode(input_path, output_path, info)
            resource_name = f"CAB-LinuxVideoFix-{uuid4().hex}.resource"
            resource_path = add_resource(
                obj.assets_file, resource_name, converted, FileIdentifier
            )
            update_clip(obj, clip, vp8_format, resource_path, len(converted))
            expected[name] = (checksum(converted), vp8_format)
            changed.append(name)
            print(
                f"  Converted {len(input_path.read_bytes()):,} -> {len(converted):,} bytes"
            )
            input_path.unlink(missing_ok=True)
            output_path.unlink(missing_ok=True)

        if not changed:
            print("No changes needed. Talwar and Dagger are already VP8/Vorbis.")
            return

        # Write beside the game so final replacement is atomic on Linux.
        fd, temp_name = tempfile.mkstemp(
            prefix=BUNDLE_NAME + ".patched.", suffix=".tmp", dir=data_dir
        )
        os.close(fd)
        staging = Path(temp_name)
        try:
            print("Writing patched bundle (original untouched)...")
            staging.write_bytes(env.file.save(packer="lz4"))
            validate_bundle(staging, expected, get_resource_data)
            create_backup(original, backup)
            # mkstemp created the staging file as 0600; keep the installed
            # bundle's mode so the game stays readable to its normal users.
            shutil.copymode(original, staging)
            os.replace(staging, original)
        finally:
            staging.unlink(missing_ok=True)

    print("\nPatch installed successfully. Close and reopen the native Linux game.")
    print(f"Updated clips: {', '.join(changed)}")
    print(f'To undo: python fix_videos.py --game-dir "{data_dir}" --restore')
    print(
        "Talwar playback was tested on one Linux installation; Dagger remains untested in-game."
    )


def validate_backup(backup: Path) -> None:
    """Reject a backup that cannot be read or lacks the target clips."""
    UnityPy, _, _ = unity_tools()
    try:
        env = UnityPy.load(str(backup))
        clips = list_clips(env)
    except PatchError:
        raise
    except Exception as exc:
        # UnityPy raises various parser errors for truncated or foreign files.
        raise PatchError(f"Backup is not a readable Unity bundle: {backup}") from exc
    missing = set(TARGETS) - set(clips)
    if missing:
        raise PatchError(
            f"Backup is missing expected clips: {', '.join(sorted(missing))}"
        )


def restore(data_dir: Path) -> None:
    original = data_dir / BUNDLE_NAME
    backup = original.with_name(original.name + ".bak")
    if not backup.is_file():
        raise PatchError(f"No backup to restore: {backup}")
    if not backup.stat().st_size:
        raise PatchError("Backup is empty; aborting.")
    validate_backup(backup)
    replace_from_file(backup, original)
    print(f"Restored {original.name} from {backup.name}; backup retained.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Diagnose and fix Talwar/Dagger H.264 video freezes in native Linux Boyfriend Dungeon."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    parser.add_argument(
        "--game-dir",
        type=Path,
        default=Path.cwd(),
        help="Game root (containing BoyfriendDungeon.x86_64), or StandaloneLinux64 (default: cwd)",
    )
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument(
        "--scan",
        action="store_true",
        help="Read-only codec inventory of video bundles (default)",
    )
    actions.add_argument(
        "--apply", action="store_true", help="Back up and patch only Talwar/Dagger"
    )
    actions.add_argument(
        "--restore", action="store_true", help="Restore original bundle from .bak"
    )
    args = parser.parse_args(argv)

    if sys.platform != "linux":
        raise PatchError("This tool only supports the native Linux game build.")
    data_dir = find_data_dir(args.game_dir)
    if args.apply:
        apply(data_dir)
    elif args.restore:
        restore(data_dir)
    else:
        scan(data_dir)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (PatchError, OSError, ValueError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
