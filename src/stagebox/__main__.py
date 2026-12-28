"""Service entry point; configuration locations are explicit deployment inputs."""

import argparse
import logging
from pathlib import Path

import uvicorn

from stagebox.web import configured_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Stagebox dashboard")
    parser.add_argument("--dashboard-config", type=Path, required=True)
    parser.add_argument("--site-config", type=Path, required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    uvicorn.run(configured_app(args.dashboard_config, args.site_config), host=args.host, port=args.port, workers=1)


if __name__ == "__main__":
    main()
