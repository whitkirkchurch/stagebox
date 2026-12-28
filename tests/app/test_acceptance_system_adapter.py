"""Acceptance shell boundaries retain real locks inside a disposable install tree."""

import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "acceptance/fixtures"


@pytest.mark.parametrize("options", [[], ["--exclusive"]])
def test_flock_adapter_locks_inherited_descriptor_until_parent_closes(tmp_path, options):
    (tmp_path / "control.json").write_text("{}")
    (tmp_path / "units.json").write_text("{}")
    command = tmp_path / "flock"
    command.symlink_to(FIXTURES / "command.py")
    lock = tmp_path / "mode.lock"
    lock.touch()
    with lock.open("rb") as inherited, lock.open("rb") as contender:
        result = subprocess.run(
            [sys.executable, str(command), *options, str(inherited.fileno())],
            env={**os.environ, "STAGEBOX_TEST_ROOT": str(tmp_path)},
            pass_fds=(inherited.fileno(),),
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0, result.stderr
        # The shim has exited, but the invoking shell's descriptor must still hold the lock.
        with pytest.raises(BlockingIOError):
            fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with lock.open("rb") as contender:
        fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_render_provisions_and_relocates_configured_qlc_lock(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            str(FIXTURES / "render.py"),
            str(tmp_path),
            json.dumps({"stagebox_qlc_mode_lock": "/var/lib/custom-qlc/shared.lock"}),
        ],
        env={**os.environ, "ANSIBLE_LOCAL_TEMP": str(tmp_path / "ansible")},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    variables = json.loads((tmp_path / "variables.json").read_text())
    lock = Path(variables["stagebox_qlc_mode_lock"])
    assert lock == tmp_path / "var/lib/custom-qlc/shared.lock"
    assert lock.is_file()
    assert lock.stat().st_mode & 0o777 == 0o644
    paths = json.loads(result.stdout)
    assert f'9<"{lock}"' in Path(paths["mode"]).read_text()
    assert f"state_dir={tmp_path}/run/stagebox-watchdog" in Path(paths["watchdog"]).read_text()


@pytest.mark.parametrize("args", [["--shared", "9"], ["--nonblock", "9"], ["/host/mode.lock"], []])
def test_flock_adapter_rejects_unsupported_invocations(tmp_path, args):
    (tmp_path / "control.json").write_text("{}")
    (tmp_path / "units.json").write_text("{}")
    command = tmp_path / "flock"
    command.symlink_to(FIXTURES / "command.py")
    result = subprocess.run(
        [sys.executable, str(command), *args],
        env={**os.environ, "STAGEBOX_TEST_ROOT": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert "Unsupported flock invocation" in result.stderr
