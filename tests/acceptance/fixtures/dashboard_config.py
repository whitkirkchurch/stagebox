"""Expose the canonical public dashboard defaults to the screenshot renderer."""

import json
import sys
from pathlib import Path

import yaml

from stagebox.config import DashboardConfig

ROOT = Path(__file__).resolve().parents[3]


def demo_dashboard():
    config = yaml.safe_load((ROOT / "roles/app/defaults/main.yml").read_text())["app_dashboard_config"]
    return {**config, "helpUrl": "https://example.org/stagebox-help"}


if __name__ == "__main__":
    config = json.loads(sys.stdin.read()) if "--functions" in sys.argv else demo_dashboard()
    print(
        json.dumps(
            [f.name for f in DashboardConfig.model_validate(config).functions] if "--functions" in sys.argv else config
        )
    )
