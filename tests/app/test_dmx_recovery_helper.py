"""The rendered privileged helper scans only the current QLC run and guards restarts."""

import asyncio
import fcntl
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from stagebox_render import REPO, first_host, host_variables, render


def helper_module(**overrides):
    template = REPO / "roles/app/templates/stagebox-qlc-dmx-recovery.py.j2"
    source = render(template, {**host_variables(first_host("stagebox")), **overrides})
    compile(source, str(template), "exec")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "helper.py"
        path.write_text(source)
        spec = importlib.util.spec_from_file_location("dmx_recovery_helper", path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.pwd = SimpleNamespace(getpwnam=lambda user: SimpleNamespace(pw_uid=1234))
        return module


def launch_show(log, *, rotate=False):
    """Run the real launch-record writer, stopping before QLC is executed."""
    source = render(
        REPO / "roles/qlcplus/templates/stagebox-qlcplus-show.sh.j2", host_variables(first_host("stagebox"))
    ).split('WORKSPACE="', 1)[0]
    source = re.sub(r"^LOG=.*$", lambda _: "LOG=" + shlex.quote(str(log)), source, count=1, flags=re.MULTILINE)
    if rotate:
        source = source.replace('exec >>"${LOG}" 2>&1', 'exec >>"${LOG}" 2>&1\nmv "${LOG}" "${LOG}.old"\n: >"${LOG}"')
    result = subprocess.run(["bash", "-c", source], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr


def test_helper_uses_qlc_account_uid_for_both_bus_variables(monkeypatch):
    module = helper_module(stagebox_qlc_service_user="qlc", common_kiosk_uid="1000")
    lookups, commands = [], []

    def account(user):
        lookups.append(user)
        return SimpleNamespace(pw_uid=2345)

    def systemctl(args):
        commands.append(args)
        return subprocess.CompletedProcess(args, 0, "LoadState=loaded\nActiveState=active\n", "")

    monkeypatch.setattr(module.pwd, "getpwnam", account)
    monkeypatch.setattr(module, "run_command", systemctl)
    assert module.user_systemctl(module.RUN_UNIT, "is-active")
    assert lookups == ["qlc"]
    assert commands[0][2] == "qlc"
    assert "XDG_RUNTIME_DIR=/run/user/2345" in commands[0]
    assert "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/2345/bus" in commands[0]
    assert all("/run/user/1000" not in argument for argument in commands[0])


@pytest.mark.parametrize("signature", [b"usb bulk write failed", b"will not accept DMX data"])
def test_helper_finds_latest_launch_and_ignores_preceding_run_error(capsys, signature):
    module = helper_module()
    with TemporaryDirectory() as directory:
        module.LOG = Path(directory) / "show.log"
        module.LOG.write_bytes(b"=== old starting QLC+ show (offscreen=True) ===\nusb bulk write failed\n")
        launch_show(module.LOG)
        module.user_systemctl = lambda unit, action: action == "is-active" and unit == module.RUN_UNIT
        module.scan()
        first = json.loads(capsys.readouterr().out)
        assert first["mode"] == "run" and first["marker"] and not first["error"]
        with module.LOG.open("ab") as log:
            log.write(b"virtual bool LibFTDIInterface::write " + signature + b"\n")
        module.scan()
        assert '"error": true' in capsys.readouterr().out
        launch_show(module.LOG)
        module.scan()
        recovered = json.loads(capsys.readouterr().out)
        assert recovered["marker"] != first["marker"] and not recovered["error"]


def test_helper_does_not_scan_or_restart_in_programming_mode(capsys, tmp_path):
    module = helper_module()
    module.LOCK = tmp_path / "mode.lock"
    module.LOCK.touch()
    actions = []
    module.user_systemctl = lambda unit, action: (
        actions.append((unit, action)) or (action == "is-active" and unit == module.PROGRAM_UNIT)
    )
    module.scan()
    assert capsys.readouterr().out.strip() == '{"mode": "inactive", "marker": null, "error": false}'
    try:
        module.restart()
    except SystemExit as exc:
        assert "Refusing to restart QLC while programming mode is active" in str(exc)
    else:
        raise AssertionError("programming mode must block automatic restart")
    assert not any(action in {"restart", "try-restart"} for _, action in actions)


@pytest.mark.parametrize("unit", ["run", "program"])
@pytest.mark.parametrize("action", ["scan", "restart"])
def test_helper_fails_closed_when_user_bus_query_fails(monkeypatch, capsys, tmp_path, unit, action):
    module = helper_module()
    module.LOCK = tmp_path / "mode.lock"
    module.LOCK.touch()
    failed_unit = module.RUN_UNIT if unit == "run" else module.PROGRAM_UNIT
    calls = []

    def systemctl(args, **kwargs):
        calls.append(args)
        if args[-1] == failed_unit:
            return subprocess.CompletedProcess(args, 1, "", "Failed to connect to bus: No medium found")
        state = "active" if args[-1] == module.RUN_UNIT else "inactive"
        return subprocess.CompletedProcess(args, 0, f"LoadState=loaded\nActiveState={state}\n", "")

    monkeypatch.setattr(module, "run_command", systemctl)
    with pytest.raises(SystemExit, match="query failed"):
        getattr(module, action)()
    assert not capsys.readouterr().out
    assert not any("try-restart" in args or "restart" in args for args in calls)


@pytest.mark.parametrize(
    ("properties", "expected"),
    [
        ("LoadState=loaded\nActiveState=active\n", True),
        ("LoadState=loaded\nActiveState=reloading\n", True),
        ("LoadState=loaded\nActiveState=inactive\n", False),
        ("LoadState=loaded\nActiveState=failed\n", False),
        ("LoadState=not-found\nActiveState=inactive\n", False),
    ],
)
def test_helper_distinguishes_unit_states_from_query_errors(monkeypatch, properties, expected):
    module = helper_module()

    def systemctl(args, **kwargs):
        assert "show" in args
        assert "--property=LoadState,ActiveState" in args
        return subprocess.CompletedProcess(args, 0, properties, "")

    monkeypatch.setattr(module, "run_command", systemctl)
    assert module.user_systemctl(module.RUN_UNIT, "is-active") is expected


@pytest.mark.parametrize("properties", ["", "ActiveState=inactive\n", "LoadState=loaded\nActiveState=activating\n"])
def test_helper_rejects_incomplete_or_transitional_unit_state(monkeypatch, properties):
    module = helper_module()
    monkeypatch.setattr(
        module, "run_command", lambda args, **kwargs: subprocess.CompletedProcess(args, 0, properties, "")
    )
    with pytest.raises(SystemExit, match="unit state"):
        module.user_systemctl(module.RUN_UNIT, "is-active")


def test_helper_holds_lock_for_both_checks_and_only_try_restarts(tmp_path):
    module = helper_module()
    module.LOCK = tmp_path / "mode.lock"
    module.LOCK.touch(mode=0o644)
    calls = []

    def systemctl(unit, action):
        with module.LOCK.open("rb") as contender:
            with pytest.raises(BlockingIOError):
                fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)
        calls.append((unit, action))
        return unit == module.RUN_UNIT

    module.user_systemctl = systemctl
    module.restart()
    assert calls == [
        (module.PROGRAM_UNIT, "is-active"),
        (module.RUN_UNIT, "is-active"),
        (module.RUN_UNIT, "try-restart"),
    ]
    # Kernel locking, not a removable sentinel: exits release the same inode.
    with module.LOCK.open("rb") as contender:
        fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_helper_never_starts_an_inactive_run_unit(tmp_path):
    module = helper_module()
    module.LOCK = tmp_path / "mode.lock"
    module.LOCK.touch()
    calls = []
    module.user_systemctl = lambda unit, action: calls.append((unit, action)) or False
    with pytest.raises(SystemExit, match="outside live run mode"):
        module.restart()
    assert calls == [(module.PROGRAM_UNIT, "is-active"), (module.RUN_UNIT, "is-active")]


def test_probe_reads_stay_bounded_as_the_current_run_log_grows(monkeypatch, tmp_path, capsys):
    module = helper_module()
    module.LOG = tmp_path / "show.log"
    module.mode = lambda: True
    launch_show(module.LOG)
    original_open = Path.open
    reads = []

    class BoundedReader:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def read(self, size=-1):
            assert 0 <= size <= module.TAIL_BYTES
            data = self.stream.read(size)
            reads.append(len(data))
            assert sum(reads) <= module.TAIL_BYTES + 8192
            return data

    def bounded_open(path, *args, **kwargs):
        stream = original_open(path, *args, **kwargs)
        return BoundedReader(stream) if args and args[0] == "rb" else stream

    markers = []
    for size in (10 * module.TAIL_BYTES, 100 * module.TAIL_BYTES):
        with module.LOG.open("r+b") as stream:
            stream.truncate(size)
        reads.clear()
        with monkeypatch.context() as patch:
            patch.setattr(Path, "open", bounded_open)
            module.scan()
        result = json.loads(capsys.readouterr().out)
        assert result["marker"] and not result["error"]
        markers.append(result["marker"])
    assert markers[0] == markers[1]
    with module.LOG.open("ab") as stream:
        stream.write(b"usb bulk write failed\n")
    reads.clear()
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", bounded_open)
        module.scan()
    assert json.loads(capsys.readouterr().out)["error"] is True


def test_launch_record_identifies_the_descriptor_inherited_by_qlc_during_rotation(tmp_path, capsys):
    module = helper_module()
    module.LOG = tmp_path / "show.log"
    module.mode = lambda: True
    launch_show(module.LOG, rotate=True)
    module.scan()
    assert json.loads(capsys.readouterr().out)["marker"] is None
    launch_show(module.LOG)
    module.scan()
    assert json.loads(capsys.readouterr().out)["marker"]


@pytest.mark.parametrize(
    "change", ["replace", "truncate", "regrow", "missing-record", "invalid-record", "invalid-offset"]
)
def test_log_changes_invalidate_launch_evidence_until_a_new_launch(tmp_path, capsys, change):
    module = helper_module()
    module.LOG = tmp_path / "show.log"
    module.mode = lambda: True
    launch_show(module.LOG)
    module.scan()
    initial = json.loads(capsys.readouterr().out)
    record = Path(str(module.LOG) + ".launch")
    if change == "replace":
        replacement = tmp_path / "replacement"
        replacement.write_bytes(module.LOG.read_bytes())
        replacement.replace(module.LOG)
    elif change == "truncate":
        module.LOG.write_bytes(b"")
    elif change == "regrow":
        module.LOG.write_bytes(b"x" * (module.LOG.stat().st_size + 4096))
    elif change == "missing-record":
        record.unlink()
    elif change == "invalid-record":
        record.write_text("not json")
    else:
        data = json.loads(record.read_text())
        data["offset"] = -1
        record.write_text(json.dumps(data))
    module.scan()
    unavailable = json.loads(capsys.readouterr().out)
    assert unavailable["marker"] is None and unavailable["detail"]
    launch_show(module.LOG)
    module.scan()
    recovered = json.loads(capsys.readouterr().out)
    assert recovered["marker"] and recovered["marker"] != initial["marker"]
    assert not recovered["error"]


@pytest.mark.parametrize("waiting", ["lock", "child"])
def test_cancelled_invocation_reaps_helper_and_children_before_return(monkeypatch, tmp_path, waiting):
    from test_health import healthy_controller

    from stagebox.dmx import DmxOutputRecovery

    source = render(
        REPO / "roles/app/templates/stagebox-qlc-dmx-recovery.py.j2", host_variables(first_host("stagebox"))
    ).split('if __name__ == "__main__":')[0]
    lock = tmp_path / "mode.lock"
    lock.touch()
    ready = tmp_path / "ready"
    restarted = tmp_path / "restarted"
    child = f"import os,time; open({str(ready)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    script = tmp_path / "helper.py"
    script.write_text(
        source
        + f"\nLOCK = Path({str(lock)!r})\n"
        + "def user_systemctl(unit, action):\n"
        + (f"    run_command([sys.executable, '-c', {child!r}])\n" if waiting == "child" else "")
        + f"    Path({str(restarted)!r}).touch()\n"
        + "    return unit == RUN_UNIT\n"
        + (f"Path({str(ready)!r}).touch()\n" if waiting == "lock" else "")
        + "main()\n"
    )

    async def exercise():
        controller, _ = healthy_controller()
        controller.config.site.qlc_dmx_recovery_script = str(script)
        spawn = asyncio.create_subprocess_exec
        spawned = []

        async def local_helper(*args, **kwargs):
            # Replace only the sudo boundary; run the rendered helper unchanged.
            process = await spawn(sys.executable, str(script), "restart", **kwargs)
            spawned.append(process)
            return process

        monkeypatch.setattr("stagebox.dmx.asyncio.create_subprocess_exec", local_helper)
        with lock.open("rb") as held:
            if waiting == "lock":
                fcntl.flock(held, fcntl.LOCK_EX)
            task = asyncio.create_task(DmxOutputRecovery(controller)._invoke("restart"))
            try:
                async with asyncio.timeout(5):
                    while not ready.exists():
                        await asyncio.sleep(0.01)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert spawned[0].returncode is not None
                if waiting == "child":
                    with pytest.raises(ProcessLookupError):
                        os.kill(int(ready.read_text()), 0)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        assert not restarted.exists()

    asyncio.run(exercise())
