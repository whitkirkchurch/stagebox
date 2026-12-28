"""Execute watchdog provisioning conditions with the service/template boundaries recorded."""

import os
import subprocess
import sys
from pathlib import Path

import yaml

repo = Path(__file__).resolve().parents[3]
root = Path(sys.argv[1])
tasks = yaml.safe_load((repo / "roles/watchdog/tasks/main.yml").read_text())
registers = {
    "Deploy updown watchdog script": "script",
    "Deploy updown watchdog systemd units": "units",
    "Disable updown watchdog when URL not configured": "disable",
}
for task in tasks:
    action = next(key for key in task if key.startswith("ansible.builtin."))
    task["ansible.builtin.debug"] = {"msg": {"boundary": action, "arguments": task.pop(action)}}
    task["register"] = f"boundary_{registers.get(task['name'], 'other')}"
    task.pop("notify", None)
result = root / "monitoring-result.json"
tasks.append(
    {
        "ansible.builtin.copy": {
            "dest": str(result),
            "mode": "0600",
            "content": "{{ {'scriptSkipped': boundary_script.skipped | default(false), "
            "'unitsSkipped': boundary_units.skipped | default(false), "
            "'requests': boundary_disable.results | default([]) | map(attribute='msg') | list} | to_json }}",
        }
    }
)
playbook = root / "monitoring.yml"
playbook.write_text(
    yaml.safe_dump(
        [
            {
                "hosts": "localhost",
                "connection": "local",
                "gather_facts": False,
                "become": False,
                "vars": {"stagebox_updown_ping_url": ""},
                "tasks": tasks,
            }
        ]
    )
)
execution = subprocess.run(
    [
        str(repo / ".venv/bin/ansible-playbook"),
        "-i",
        "localhost,",
        str(playbook),
    ],
    cwd=repo,
    env={
        **os.environ,
        "ANSIBLE_HOME": str(root / "ansible-home"),
        "ANSIBLE_LOCAL_TEMP": str(root / "ansible-local"),
        "ANSIBLE_REMOTE_TEMP": str(root / "ansible-remote"),
    },
    check=False,
    capture_output=True,
    text=True,
    timeout=20,
)
if execution.returncode:
    raise RuntimeError(execution.stdout + execution.stderr)
print(result.read_text())
