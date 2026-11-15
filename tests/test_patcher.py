"""Tests that use synthetic media only; no copyrighted game assets required."""

import errno
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fix_videos as patcher


class VideoFixTests(unittest.TestCase):
    def test_codec_classification(self):
        self.assertEqual(
            patcher.media_codecs(
                {
                    "streams": [
                        {"codec_type": "audio", "codec_name": "aac"},
                        {"codec_type": "video", "codec_name": "h264"},
                    ]
                }
            ),
            ("h264", "aac"),
        )
        self.assertEqual(patcher.media_codecs({"streams": []}), ("missing", "none"))

    def test_find_game_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "Boyfriend Dungeon"
            data_dir = game / patcher.LINUX_DATA
            data_dir.mkdir(parents=True)
            (data_dir / patcher.BUNDLE_NAME).touch()
            self.assertEqual(patcher.find_data_dir(game), data_dir)
            self.assertEqual(patcher.find_data_dir(data_dir), data_dir)

    def test_backup_is_preserved_and_restore_copy_works(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            original = folder / patcher.BUNDLE_NAME
            backup = folder / (patcher.BUNDLE_NAME + ".bak")
            original.write_bytes(b"ORIGINAL")
            patcher.create_backup(original, backup)
            self.assertEqual(backup.read_bytes(), b"ORIGINAL")
            original.write_bytes(b"PATCHED")
            patcher.create_backup(original, backup)
            self.assertEqual(backup.read_bytes(), b"ORIGINAL")
            patcher.replace_from_file(backup, original)
            self.assertEqual(original.read_bytes(), b"ORIGINAL")
            self.assertTrue(backup.exists())

    def test_backup_falls_back_when_hardlinks_are_unsupported(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            original = folder / patcher.BUNDLE_NAME
            backup = folder / (patcher.BUNDLE_NAME + ".bak")
            original.write_bytes(b"ORIGINAL")

            def no_hardlinks(*args, **kwargs):
                raise OSError(errno.EOPNOTSUPP, "hard links unsupported")

            with mock.patch.object(patcher.os, "link", no_hardlinks):
                patcher.create_backup(original, backup)

            self.assertEqual(backup.read_bytes(), b"ORIGINAL")
            self.assertEqual(
                backup.stat().st_mode & 0o777, original.stat().st_mode & 0o777
            )

    def test_validate_backup_requires_target_clips(self):
        class FakeObject:
            class type:
                name = "VideoClip"

            def __init__(self, name):
                self._name = name

            def parse_as_object(self):
                return type("FakeClip", (), {"m_Name": self._name})()

        class FakeUnityPy:
            names = (patcher.REFERENCE,)

            @classmethod
            def load(cls, path):
                env = type("FakeEnv", (), {})()
                env.objects = [FakeObject(name) for name in cls.names]
                return env

        with mock.patch.object(
            patcher, "unity_tools", lambda: (FakeUnityPy, None, None)
        ):
            with self.assertRaises(patcher.PatchError):
                patcher.validate_backup(Path("backup.bundle"))
            FakeUnityPy.names = patcher.TARGETS
            patcher.validate_backup(Path("backup.bundle"))

    def test_write_clip_metadata(self):
        class Resource:
            m_Source = "old.resource"
            m_Offset = 123
            m_Size = 987

        class Clip:
            m_Name = "Video_DaggerTransformation"
            m_Format = 1
            m_OriginalPath = "old.mp4"
            m_ExternalResources = Resource()

        class Obj:
            patched = None

            def patch(self, value):
                self.patched = value

        obj, clip = Obj(), Clip()
        patcher.update_clip(obj, clip, 4, "archive:/CAB-Custom/video.resource", 100)
        self.assertIs(obj.patched, clip)
        self.assertEqual(clip.m_Format, 4)
        self.assertTrue(clip.m_OriginalPath.endswith("Video_DaggerTransformation.webm"))
        self.assertEqual(clip.m_ExternalResources.m_Size, 100)
        self.assertEqual(clip.m_ExternalResources.m_Offset, 0)

    def test_resource_registration_with_slotted_identifier(self):
        class FakeIdentifier:
            __slots__ = ("guid", "path", "temp_empty", "type")

        class FakeWriter:
            def write_bytes(self, payload):
                self.content = payload

        class Parent:
            def __init__(self):
                self.files = {}

            def get_writeable_cab(self, name):
                writer = FakeWriter()
                self.files[name] = writer
                return writer

        class Assets:
            name = "CAB-original"

            def __init__(self):
                self.parent = Parent()
                self.externals = []

        assets = Assets()
        path = patcher.add_resource(assets, "new.resource", b"TEST", FakeIdentifier)
        self.assertEqual(path, "archive:/CAB-original/new.resource")
        self.assertEqual(assets.parent.files["new.resource"].content, b"TEST")
        self.assertEqual(assets.externals[0].path, path)
        self.assertEqual(len(assets.externals[0].guid), 16)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable"
    )
    def test_ffmpeg_conversion_from_synthetic_h264_aac(self):
        if (
            "libx264"
            not in subprocess.run(
                ["ffmpeg", "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        ):
            self.skipTest("Synthetic input generation needs libx264")

        with tempfile.TemporaryDirectory() as temp:
            src = Path(temp) / "synthetic.mp4"
            dst = Path(temp) / "synthetic.webm"
            # fmt: off
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=size=128x72:rate=12",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                "-t", "1", "-c:v", "libx264", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                str(src),
            ], check=True, capture_output=True)
            # fmt: on
            info = patcher.probe(src)
            self.assertEqual(patcher.media_codecs(info), ("h264", "aac"))
            result = patcher.transcode(src, dst, info)
            self.assertTrue(result.startswith(patcher.WEBM_MAGIC))
            self.assertEqual(
                patcher.media_codecs(patcher.probe(dst)), ("vp8", "vorbis")
            )
            self.assertEqual(patcher.stream(patcher.probe(dst), "video")["width"], 128)


if __name__ == "__main__":
    unittest.main()
