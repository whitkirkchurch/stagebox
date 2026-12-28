"""Render production templates; relocate install paths into the disposable test root."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import yaml
from stagebox_render import REPO, first_host, host_variables, render, render_string

root = Path(sys.argv[1])
variables = host_variables(first_host("stagebox"))
variables.update(json.loads(sys.argv[2]))
variables["common_kiosk_uid"] = str(os.getuid())
variables["stagebox_kiosk_home"] = str(root / "home")
variables["stagebox_updown_ping_url"] = variables.get("stagebox_updown_ping_url", "")
# Model common's provisioned lock without opening or creating files on the host.
lock = root / Path(render_string(variables["stagebox_qlc_mode_lock"], variables)).relative_to("/")
lock.parent.mkdir(parents=True, exist_ok=True)
lock.touch(mode=0o644)
lock.chmod(0o644)
variables["stagebox_qlc_mode_lock"] = str(lock)
paths = {
    "lib": "roles/common/templates/stagebox-lib.sh.j2",
    "blank": "roles/display_power/templates/display-blank-wayland.sh.j2",
    "screen": "roles/kiosk/templates/stagebox-screen-apply.sh.j2",
    "watch": "roles/kiosk/templates/stagebox-kiosk-watch.sh.j2",
    "mode": "roles/kiosk/templates/stagebox-mode.sh.j2",
    "health": "roles/kiosk/templates/stagebox-stack-health.sh.j2",
    "guard": "roles/kiosk/templates/stagebox-boot-guard.sh.j2",
    "watchdog": "roles/watchdog/templates/stagebox-updown-watchdog.sh.j2",
    "stack": "roles/kiosk/templates/stagebox-screen-stack.conf.j2",
    "kiosk-unit": "roles/kiosk/templates/stagebox-kiosk.service.j2",
}


def relocate(source):
    return (
        source.replace("/usr/local/", str(root / "usr/local") + "/")
        .replace("/run/user/", str(root / "run/user") + "/")
        .replace("/run/stagebox-watchdog", str(root / "run/stagebox-watchdog"))
        .replace("/usr/bin/swayidle", str(root / "fake/swayidle"))
    )


names = {
    "lib": "stagebox-lib.sh",
    "blank": "display-blank.sh",
    "screen": "stagebox-screen-apply.sh",
    "watch": "stagebox-kiosk-watch.sh",
    "mode": "stagebox-mode.sh",
    "health": "stagebox-stack-health.sh",
    "guard": "stagebox-boot-guard.sh",
    "watchdog": "stagebox-updown-watchdog.sh",
}
# Installed file names come from the role variables, not assumptions about a particular site.
names["blank"] = Path(render_string(variables["stagebox_display_blank_script"], variables)).name
for key, template in paths.items():
    rendered = relocate(render(REPO / template, variables))
    if key in names:
        target = root / "usr/local/bin" / names[key]
    else:
        target = root / ("usr/local/etc/stagebox/screen-stack.conf" if key == "stack" else "kiosk.service")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(rendered)
    target.chmod(0o755)
    paths[key] = str(target)
handler = yaml.safe_load((REPO / "roles/qlcplus/handlers/main.yml").read_text())[0]
target = root / "deployment.sh"
target.write_text(relocate(render_string(handler["ansible.builtin.shell"], variables)))
paths["deployment"] = str(target)
(root / "variables.json").write_text(
    json.dumps(
        {
            k: render_string(v, variables) if isinstance(v, str) else v
            for k, v in variables.items()
            if k.startswith(("kiosk_", "stagebox_"))
        }
    )
)
print(json.dumps(paths))
