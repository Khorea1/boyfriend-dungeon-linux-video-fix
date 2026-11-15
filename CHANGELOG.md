# Changelog

## 0.1.0 (2026-11-15)

- Initial experimental public release.
- Read-only codec scanner for the native Linux video AssetBundles.
- Selective Talwar and Dagger H.264/AAC -> VP8/Vorbis conversion.
- UnityPy AssetBundle rewrite with per-clip SHA-256 verification.
- SHA-256-verified backup, atomic install, and restore command.
- Documentation, installation instructions, and synthetic-media tests.

**Validation:** Talwar's manually applied equivalent patch was confirmed working in the native Linux game; Dagger was identified as incompatible but has not been tested in-game. The automated patcher was run against copies of the original bundle: both clips converted to VP8/Vorbis, all seven VideoClips passed SHA-256 verification, and `--restore` reproduced the original bytes. Dagger playback still awaits an in-game test.
