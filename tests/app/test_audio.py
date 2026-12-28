import asyncio
import wave
from pathlib import Path

from test_web import application

from stagebox.audio import MUSIC_PLAYBACK_TIMEOUT, AudioPlayer
from stagebox.config import AudioConfig

AUDIO_ASSETS = Path(__file__).resolve().parents[2] / "files" / "audio"


def unlock(client):
    client.post("/api/actions", json={"action": "openPin"})
    for digit in "1234":
        client.post("/api/actions", json={"action": "pinDigit", "digit": digit})
    client.post("/api/actions", json={"action": "pinSubmit"})


def test_checked_in_white_noise_clips_have_channel_specific_output():
    for expected in ("left", "right", "centre", "both"):
        path = AUDIO_ASSETS / f"audio-test-{expected}.wav"
        with wave.open(str(path)) as reference:
            assert (reference.getnchannels(), reference.getsampwidth(), reference.getframerate()) == (2, 2, 48000)
            assert reference.getnframes() == 10 * 48000
        with wave.open(str(path), "rb") as reference:
            frames = list(reference.readframes(reference.getnframes()))

        assert len(frames) == 10 * 48000 * 4
        left_values = [int.from_bytes(frames[i : i + 2], "little", signed=True) for i in range(0, len(frames), 4)]
        right_values = [int.from_bytes(frames[i + 2 : i + 4], "little", signed=True) for i in range(0, len(frames), 4)]

        if expected == "left":
            assert all(value == 0 for value in right_values)
            assert any(value != 0 for value in left_values)
        elif expected == "right":
            assert all(value == 0 for value in left_values)
            assert any(value != 0 for value in right_values)
        elif expected == "centre":
            assert left_values == right_values
        else:
            assert any(value != 0 for value in left_values)
            assert any(value != 0 for value in right_values)

        peak = max(max(map(abs, left_values)), max(map(abs, right_values)))
        assert peak > 2000
        assert peak < 6000


def test_audio_actions_require_pin_configuration_and_allow_restarts():
    controller, client, _, _ = application()
    commands = []
    controller.audio_action = commands.append
    assert not client.post("/api/actions", json={"action": "audioTest"}).json()["accepted"]
    unlock(client)
    assert not client.post("/api/actions", json={"action": "audioTest"}).json()["accepted"]
    controller.config.site.audio = AudioConfig(runtime_dir="/run/stagebox-audio", sink="limited")
    assert client.post("/api/actions", json={"action": "audioTestLeft"}).json()["accepted"]
    assert client.post("/api/actions", json={"action": "audioTestLeft"}).json()["accepted"]
    assert client.post("/api/actions", json={"action": "audioTestCentre"}).json()["accepted"]
    assert client.post("/api/actions", json={"action": "audioTestRight"}).json()["accepted"]
    assert client.post("/api/actions", json={"action": "audioTestBoth"}).json()["accepted"]
    assert client.post("/api/actions", json={"action": "audioTestMusic"}).json()["accepted"]
    assert client.post("/api/actions", json={"action": "audioStop"}).json()["accepted"]
    assert commands == [
        "audioTestLeft",
        "audioTestLeft",
        "audioTestCentre",
        "audioTestRight",
        "audioTestBoth",
        "audioTestMusic",
        "audioStop",
    ]
    client.post("/api/actions", json={"action": "home"})
    assert not client.post("/api/actions", json={"action": "audioTest"}).json()["accepted"]
    assert not client.post("/api/actions", json={"action": "audioStop"}).json()["accepted"]


def test_playback_targets_only_the_private_limited_sink_and_reports_failure(monkeypatch):
    monkeypatch.setattr("stagebox.audio.verify_output", lambda audio: None)
    controller, _, _, _ = application()
    controller.config.site.audio = AudioConfig(
        runtime_dir="/run/test-audio", sink="limited", noise_dir=str(AUDIO_ASSETS)
    )
    calls = []

    class Process:
        returncode = 1

        async def wait(self):
            return self.returncode

    async def spawn(*args, **kwargs):
        calls.append((args, kwargs))
        with wave.open(args[-1]) as reference:
            assert reference.getnframes() == 10 * 48000
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        player = AudioPlayer(controller)
        controller.audio_playing = True
        player.action("audioTest")
        await player.task
        args, options = calls[0]
        assert args[:4] == ("pw-play", "--remote=pipewire-0", "--target=limited", "--volume=0.4")
        assert "node.dont-fallback=true" in args[4]
        assert "node.dont-reconnect=true" in args[4]
        assert options["env"]["PIPEWIRE_RUNTIME_DIR"] == "/run/test-audio"
        assert not controller.audio_playing
        assert "unavailable" in controller.audio_message

    asyncio.run(exercise())


def test_checked_in_noise_asset_is_available_until_playback_finishes(monkeypatch):
    monkeypatch.setattr("stagebox.audio.verify_output", lambda audio: None)
    controller, _, _, _ = application()
    controller.config.site.audio = AudioConfig(
        runtime_dir="/run/test-audio", sink="limited", noise_dir=str(AUDIO_ASSETS)
    )
    paths = []

    class Process:
        returncode = 0

        async def wait(self):
            assert paths and paths[0].is_file()
            return self.returncode

    async def spawn(*args, **kwargs):
        paths.append(Path(args[-1]))
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        player = AudioPlayer(controller)
        player.action("audioTestLeft")
        await player.task
        assert paths == [AUDIO_ASSETS / "audio-test-left.wav"]
        assert paths[0].is_file()

    asyncio.run(exercise())


def test_music_playback_timeout_allows_the_full_reference_track(monkeypatch, tmp_path):
    sample = tmp_path / "reference.mp3"
    sample.touch()
    monkeypatch.setattr("stagebox.audio.verify_output", lambda audio: None)
    controller, _, _, _ = application()
    controller.config.site.audio = AudioConfig(runtime_dir="/run/test-audio", sink="limited", music=str(sample))
    calls = []

    async def play(path, audio, environment, timeout):
        calls.append((path, timeout))

    monkeypatch.setattr("stagebox.audio.play_file", play)

    async def exercise():
        player = AudioPlayer(controller)
        player.action("audioTestMusic")
        await player.task
        assert calls == [(sample, MUSIC_PLAYBACK_TIMEOUT)]
        assert MUSIC_PLAYBACK_TIMEOUT >= 220
        assert controller.audio_message == "Audio test complete."

    asyncio.run(exercise())


def test_stale_cancelled_playback_cannot_clear_replacement_state():
    controller, _, _, _ = application()

    async def exercise():
        player = AudioPlayer(controller)
        release_replacement = asyncio.Event()

        async def wait_for_replacement(action):
            await release_replacement.wait()

        player._play = wait_for_replacement
        player.action("audioTestLeft")
        stale_task = player.task
        player.action("audioTestRight")
        replacement_task = player.task
        assert stale_task is not replacement_task
        controller.audio_playing = True
        controller.audio_message = "Playing right channel"

        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert controller.audio_playing
        assert controller.audio_message == "Playing right channel"

        release_replacement.set()
        await replacement_task
        assert not controller.audio_playing

    asyncio.run(exercise())


def test_stop_and_shutdown_reap_the_playback_process(monkeypatch):
    monkeypatch.setattr("stagebox.audio.verify_output", lambda audio: None)
    controller, _, _, _ = application()
    controller.config.site.audio = AudioConfig(
        runtime_dir="/run/test-audio", sink="limited", noise_dir=str(AUDIO_ASSETS)
    )
    processes = []

    class Process:
        def __init__(self):
            self.returncode = None
            self.exited = asyncio.Event()
            self.reaped = False

        async def wait(self):
            await self.exited.wait()
            self.reaped = True
            return self.returncode

        def kill(self):
            self.returncode = -9
            self.exited.set()

    async def spawn(*args, **kwargs):
        process = Process()
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        player = AudioPlayer(controller)
        player.action("audioTest")
        while not processes:
            await asyncio.sleep(0)
        player.action("audioStop")
        await player.stop()
        assert processes[0].reaped and processes[0].returncode == -9
        assert not controller.audio_playing
        assert controller.audio_message == "Audio test stopped."
        player.action("audioTest")
        while len(processes) < 2:
            await asyncio.sleep(0)
        await player.stop()
        assert processes[1].reaped
        player.action("audioTest")
        controller.audio_playing = True
        await player.stop()  # Cancel before _play has even started.
        assert not controller.audio_playing
        assert len(processes) == 2

    asyncio.run(exercise())


def test_missing_processing_fails_before_starting_any_playback(monkeypatch):
    controller, _, _, _ = application()
    controller.config.site.audio = AudioConfig(runtime_dir="/run/test-audio", sink="limited")

    def missing(audio):
        raise ValueError("Limited sink absent")

    async def unexpected_spawn(*args, **kwargs):
        raise AssertionError("Playback must not start without the verified limited path")

    monkeypatch.setattr("stagebox.audio.verify_output", missing)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", unexpected_spawn)

    async def exercise():
        player = AudioPlayer(controller)
        controller.audio_playing = True
        player.action("audioTest")
        await player.task
        assert not controller.audio_playing
        assert "unavailable" in controller.audio_message

    asyncio.run(exercise())
