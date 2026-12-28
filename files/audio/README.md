# Stagebox audio test assets

The maintenance panel offers **Left**, **Right**, **Centre** and **Both** checks
using deterministic 10-second stereo white-noise WAVs. Regenerate these assets
with `scripts/generate-audio-test-noise.py`.

For the optional **Music** check, set `app_audio_music_source` to an absolute
path to a local MP3 you have permission to use. Stagebox installs it at
`app_audio_music_path` and plays it through the same commissioned audio path.
An existing installation can supply a file directly at that destination.
