"""Exercise the real inventory boundary without infrastructure secrets or hardware."""

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("inventory", ROOT / "scripts/infrastructure-inventory.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
TASMOTA_HOSTS = ("tasmota01", "tasmota02", "tasmota03", "tasmota04")
TASMOTA_LOCATIONS = ("bulb-one", "bulb-two", "bulb-three", "bulb-four")


def source(tmp_path):
    path = tmp_path / "hosts.yml"
    path.write_text(
        yaml.safe_dump(
            {
                "all": {
                    "hosts": {
                        name: {"ip": f"10.0.0.{index}"}
                        for index, name in enumerate(("pi02", "shelly01", "shelly02", "shelly03", *TASMOTA_HOSTS), 10)
                    }
                }
            }
        )
    )
    return path


def test_addresses_follow_infrastructure_and_preserve_device_ids(tmp_path):
    path = source(tmp_path)
    mapping = ROOT / "tests/inventory/example-map.yml"
    first = module.inventory(path, mapping)
    assert first["shelly"]["hosts"] == ["shelly-lighting", "shelly-audio-rack", "shelly-speakers"]
    assert first["tasmota"]["hosts"] == list(TASMOTA_LOCATIONS)
    path.write_text(path.read_text().replace("10.0.0.10", "10.0.0.99"))
    assert module.inventory(path, mapping)["_meta"]["hostvars"]["pi-stagebox"] == {"ansible_host": "10.0.0.99"}


@pytest.mark.parametrize("bad", ["{}", "all: {hosts: {pi02: {ip: invalid}}}"])
def test_missing_or_invalid_source_fails(tmp_path, bad):
    path = tmp_path / "hosts.yml"
    path.write_text(bad)
    mapping_dir = tmp_path / "inventory"
    mapping_dir.mkdir()
    (mapping_dir / "infrastructure-map.yml").write_text("stagebox: {demo-pi: pi02}\n")
    result = subprocess.run(
        [str(ROOT / ".venv/bin/python"), str(ROOT / "scripts/infrastructure-inventory.py"), "--list"],
        env={**os.environ, "STAGEBOX_INFRASTRUCTURE_INVENTORY": str(path), "STAGEBOX_SITE_DIR": str(tmp_path)},
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert result.stdout == ""


def test_ansible_loads_local_variables_without_infrastructure_vault(tmp_path):
    path = source(tmp_path)
    mapping_dir = tmp_path / "inventory"
    mapping_dir.mkdir()
    (mapping_dir / "infrastructure-map.yml").write_bytes((ROOT / "tests/inventory/example-map.yml").read_bytes())
    # Any accidental loading of the infrastructure Vault must break this test.
    vault = tmp_path / "group_vars/all/vault.yml"
    vault.parent.mkdir(parents=True)
    vault.write_text("$ANSIBLE_VAULT;1.1;AES256\nnot-decryptable\n")
    local = tmp_path / "local"
    (local / "group_vars/stagebox").mkdir(parents=True)
    (local / "group_vars/stagebox/vars.yml").write_text("ansible_user: synthetic-user\n")
    result = subprocess.run(
        [
            str(ROOT / ".venv/bin/ansible-inventory"),
            "-i",
            str(ROOT / "inventory/infrastructure.sh"),
            "--playbook-dir",
            str(local),
            "--list",
        ],
        cwd=tmp_path,
        env={
            **os.environ,
            "ANSIBLE_CONFIG": str(ROOT / "ansible.cfg"),
            "STAGEBOX_INFRASTRUCTURE_INVENTORY": str(path),
            "STAGEBOX_SITE_DIR": str(tmp_path),
            "ANSIBLE_LOCAL_TEMP": str(tmp_path / "ansible"),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    hosts = json.loads(result.stdout)["_meta"]["hostvars"]
    assert hosts["pi-stagebox"]["ansible_user"] == "synthetic-user"
    assert hosts["pi-stagebox"]["ansible_host"] == "10.0.0.10"
    assert set(hosts) == {"pi-stagebox", "shelly-lighting", "shelly-audio-rack", "shelly-speakers", *TASMOTA_LOCATIONS}


def test_external_deployment_uses_its_own_device_mapping_and_variables(tmp_path):
    path = source(tmp_path)
    site = tmp_path / "deployment"
    inventory = site / "inventory"
    group = inventory / "group_vars/stagebox"
    group.mkdir(parents=True)
    (group / "vars.yml").write_text("ansible_user: external-user\n")
    (inventory / "infrastructure-map.yml").write_text("stagebox: {external-pi: pi02}\n")
    inventory_script = inventory / "infrastructure.sh"
    inventory_script.write_text(f'#!/bin/sh\nexec "{ROOT / "inventory/infrastructure.sh"}" "$@"\n')
    inventory_script.chmod(0o755)
    result = subprocess.run(
        [str(ROOT / ".venv/bin/ansible-inventory"), "-i", str(inventory_script), "--list"],
        cwd=tmp_path,
        env={
            **os.environ,
            "ANSIBLE_CONFIG": str(ROOT / "ansible.cfg"),
            "STAGEBOX_SITE_DIR": str(site),
            "STAGEBOX_INFRASTRUCTURE_INVENTORY": str(path),
            "ANSIBLE_LOCAL_TEMP": str(tmp_path / "ansible"),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    hosts = json.loads(result.stdout)["_meta"]["hostvars"]
    assert hosts == {"external-pi": {"ansible_host": "10.0.0.10", "ansible_user": "external-user"}}
