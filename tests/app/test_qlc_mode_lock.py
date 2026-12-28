"""QLC mode changes share the helper's protected, non-inherited kernel lock."""

import fcntl
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from test_dmx_recovery_helper import helper_module

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from stagebox_render import REPO, first_host, host_variables, render, render_string


def ensure_flock(tmp_path):
    # macOS has no util-linux flock. Exercise the same inherited-descriptor BSD
    # locking contract there; Linux runs the real flock executable unmodified.
    if not shutil.which("flock"):
        flock = tmp_path / "flock"
        flock.write_text(
            f"#!{sys.executable}\n"
            "import fcntl, sys\n"
            "assert sys.argv[1:] == ['--exclusive', '9']\n"
            "fcntl.flock(9, fcntl.LOCK_EX)\n"
        )
        flock.chmod(0o755)


def test_common_provisions_stable_protected_lock_for_tagged_deploys():
    tasks = yaml.safe_load((REPO / "roles/common/tasks/main.yml").read_text())
    directory = next(task for task in tasks if task["name"] == "Ensure protected QLC mode lock directory exists")
    lock = next(task for task in tasks if task["name"] == "Ensure shared QLC mode lock exists")
    assert directory["ansible.builtin.file"] == {
        "path": "{{ stagebox_qlc_mode_lock | dirname }}",
        "state": "directory",
        "owner": "root",
        "group": "root",
        "mode": "0755",
    }
    assert lock["ansible.builtin.file"] == {
        "path": "{{ stagebox_qlc_mode_lock }}",
        "state": "touch",
        "owner": "root",
        "group": "root",
        "mode": "0644",
        "access_time": "preserve",
        "modification_time": "preserve",
    }
    assert directory["tags"] == lock["tags"] == ["always"]
    module = helper_module()
    assert module.LOCK == Path("/var/lib/stagebox-qlc/mode.lock")


@pytest.mark.parametrize("mode", ["program", "run"])
def test_mode_service_actions_hold_shared_lock_without_leaking_descriptor(tmp_path, mode):
    lock = tmp_path / "mode.lock"
    lock.touch(mode=0o644)
    probe = tmp_path / "probe"
    probe.write_text(
        f"#!{sys.executable}\n"
        "import fcntl, os, sys\n"
        "try:\n"
        "    os.fstat(9)\n"
        "except OSError:\n"
        "    pass\n"
        "else:\n"
        "    sys.exit('mode command leaked its lock descriptor to a child')\n"
        f"with open({str(lock)!r}, 'rb') as stream:\n"
        "    try:\n"
        "        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "    except BlockingIOError:\n"
        "        print(' '.join(sys.argv[1:]))\n"
        "    else:\n"
        "        sys.exit('service action ran without the shared lock')\n"
    )
    probe.chmod(0o755)
    ensure_flock(tmp_path)
    library = tmp_path / "library.sh"
    library.write_text(
        f"STAGEBOX_KIOSK_HOME={tmp_path}\n"
        "STAGEBOX_SCREEN_APPLY=/nonexistent\n"
        "stagebox_session_available() { return 0; }\n"
        "stagebox_as_kiosk() { return 0; }\n"
        "stagebox_user_unit_exists() { return 0; }\n"
        f"stagebox_user_systemctl() {{ '{probe}' \"$@\"; }}\n"
        "sleep() { :; }\n"
    )
    variables = host_variables(first_host("stagebox"))
    variables.update(stagebox_lib_script=str(library), stagebox_qlc_mode_lock=str(lock))
    source = render(REPO / "roles/kiosk/templates/stagebox-mode.sh.j2", variables)
    result = subprocess.run(
        ["bash", "-c", source, "stagebox-mode", "qlc", mode],
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    if mode == "program":
        assert "stop qlcplus5.service\nstart stagebox-vnc-virtual.service\n" in result.stdout
    else:
        assert "stop stagebox-vnc-virtual.service\nstart qlcplus5.service\n" in result.stdout
    with lock.open("rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_helper_refuses_restart_when_lock_is_missing(tmp_path):
    module = helper_module()
    module.LOCK = tmp_path / "missing.lock"

    def forbidden(*args):
        raise AssertionError("must not query or restart without the provisioned lock")

    module.user_systemctl = forbidden
    with pytest.raises(FileNotFoundError):
        module.restart()
    assert not module.LOCK.exists()


@pytest.mark.parametrize("programming", [False, True])
def test_deploy_restart_holds_mode_lock_and_preserves_programming(tmp_path, programming):
    lock = tmp_path / "mode.lock"
    lock.touch()
    ensure_flock(tmp_path)
    systemctl = tmp_path / "systemctl"
    systemctl.write_text(
        f"#!{sys.executable}\n"
        "import fcntl, os, sys\n"
        "try:\n"
        "    os.fstat(9)\n"
        "except OSError:\n"
        "    pass\n"
        "else:\n"
        "    sys.exit('lock descriptor leaked to systemctl')\n"
        f"with open({str(lock)!r}, 'rb') as stream:\n"
        "    try:\n"
        "        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "    except BlockingIOError:\n"
        "        print(' '.join(sys.argv[1:]))\n"
        "    else:\n"
        "        sys.exit('restart ran without the mode lock')\n"
        f"sys.exit({0 if programming else 3} if 'is-active' in sys.argv else 0)\n"
    )
    systemctl.chmod(0o755)
    handlers = yaml.safe_load((REPO / "roles/qlcplus/handlers/main.yml").read_text())
    handler = next(item for item in handlers if item["name"] == "Restart qlcplus")
    variables = host_variables(first_host("stagebox"))
    variables["stagebox_qlc_mode_lock"] = str(lock)
    source = render_string(handler["ansible.builtin.shell"], variables)
    result = subprocess.run(
        ["bash", "-c", source],
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "--user is-active --quiet stagebox-vnc-virtual.service" in result.stdout
    assert ("--user restart qlcplus5" in result.stdout) == (not programming)
    with lock.open("rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    tasks = yaml.safe_load((REPO / "roles/qlcplus/tasks/install_systemd.yml").read_text())
    launcher = next(item for item in tasks if item["name"] == "Deploy QLC+ show-mode launcher (touchscreen :0)")
    assert launcher["notify"] == "Restart qlcplus"
