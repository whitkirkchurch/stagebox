# Agent instructions (stagebox)

Conventions for humans and coding agents working in this repo. Maintainer documentation is under **`docs/`** (index in [README.md](README.md#documentation)).

## Project summary

Ansible configures a **Raspberry Pi OS Desktop** lighting box: **QLC+ 5**, **FastAPI** + a native dashboard, **Chromium** kiosk, optional **VNC** programming desktop, **display blanking**, optional **updown.io** watchdog. Target display stack: **labwc/Wayland** on `:0`.

## Design principles

- Treat Stagebox as an unattended appliance: tolerate outages, recover automatically when dependencies return, and give clear feedback while degraded. Apply the [appliance reliability requirements](docs/architecture.md#appliance-reliability) to every feature, including acceptance coverage for failure and recovery.
- Follow existing naming, structure and patterns consistently.
- Reuse existing components; keep shared behaviour and validation in one place.
- Prefer configuration over hard-coded choices for settings that vary between deployments.
- Write the minimum code needed to meet the requirements. Add abstractions only when they reduce duplication or simplify the design.

## Ansible

- Run Ansible only via the project venv: `.venv/bin/ansible-playbook`, `.venv/bin/ansible-galaxy`. Do not call bare `ansible` / `ansible-playbook` on PATH.
- Host addresses come from the local inventory or an external inventory adapter. Keep production inventory and private device overrides outside this public repository.
- Site settings and secret references live in `inventory/group_vars/stagebox/vars.yml`. Secret values live in encrypted `inventory/secrets/stagebox.vault`. Keep the Vault password, plaintext credentials, and private inventory out of Git.
- External deployments supply those paths relative to `STAGEBOX_SITE_DIR` and select their inventory with `ANSIBLE_INVENTORY`. See [external deployment checkout](docs/ansible.md#external-deployment-checkout).
- Playbook: `playbooks/site.yml`. Role tags include **`display`** for `display_power` (not `display_power`).
- SSH bootstrap: `scripts/bootstrap-ssh-key.sh` or `playbooks/bootstrap-ssh-key.yml`; see [docs/ansible.md](docs/ansible.md).
- Variable ownership: a setting read by more than one role (ports, shared script and unit names, VNC switches) is defined once in **`roles/common/defaults/main.yml`** with the **`stagebox_*`** prefix; a setting read by a single role lives in that role's defaults. Never repeat a default in another role or as `| default(literal)`. Facts other roles need (like `common_kiosk_uid`) are set by `common` with `tags: [always]` so `--tags <role>` runs still get them. `scripts/check-role-variables.py` enforces this (ansible-lint skips `var-naming[no-role-prefix]` for the `stagebox_*` names).
- Prefer **rebase** onto `main` and **`git push --force-with-lease`** when updating branches; do not merge `main` into feature branches to fix conflicts.

## Python application and dashboard

- Production Python lives in `src/stagebox`, with a native dashboard under `static/`.
- Keep routes thin, classes focused, and hardware connections owned by the runtime.
- Configuration models own application defaults; shared device defaults live in `defaults.json`.
- Shared starter scene changes belong in `app_dashboard_config` in `roles/app/defaults/main.yml`. An external deployment can override that setting alongside its QLC+ workspace. Ansible deploys the selected configuration to `/etc/stagebox/dashboard.json` on every run.
- Keep `specs/features` and `tests/acceptance/contracts.json` unchanged unless the maintainer approves requirement changes.
- Test adapters may translate boundaries and selectors while preserving every assertion's meaning.
- Run strict `.venv/bin/mypy`, `.venv/bin/pytest` and the complete acceptance suite.

## Runtime on the Pi

- **`stagebox-mode`**: independent **`qlc run|program`** and **`screen dashboard|desktop`**. Normal show: `qlc run` then `screen dashboard`. See [docs/operation-modes.md](docs/operation-modes.md).
- A site workspace (`files/qlcplus/wcc.qxw`) and custom fixtures are deployed by the `qlcplus` role, which keeps a timestamped backup of a replaced workspace. The public `demo.qxw` and its synthetic fixture are for examples and tests. Record changes made on the Pi with `scripts/propose-qlc-workspace.sh` (opens a PR) before the next playbook run; never hand-edit the XML.

## Tooling

- Always run `.venv/bin/pre-commit run --all-files` after changes and before pushing. Fix any failures and rerun it until it passes. CI runs the same checks.
- **Dependencies:** `pyproject.toml` owns runtime dependencies and the `ansible`, `test`, `lint`, and combined `dev` groups; `uv.lock` records the resolution. Use `uv sync --locked --group dev` on the control machine (Python 3.13). Deployment uses the runtime alone on Python 3.13. `.python-version` pins the control-machine interpreter; `requires-python` limits application compatibility to `>=3.13,<3.14`. Keep published hook tool pins aligned with the corresponding pyproject dependencies. Renovate groups `mypy` and `pre-commit/mirrors-mypy` updates together in `renovate.json`. The `renovate-config-validator` pre-commit hook validates `renovate.json` in strict repository mode.
- **Python updates:** Renovate requires Dependency Dashboard approval before creating Python major, minor (for example, 3.13 to 3.14), or pin update PRs; these also require manual merging. Python patch updates retain the inherited automation. Preserve the `requires-python` range instead of applying the inherited dependency pin strategy to it. Configure this policy in `renovate.json`.
- **Unit tests** run in independent CI jobs: `.venv/bin/pytest`, `node --test tests/shelly/*.test.mjs` and `.venv/bin/pytest -n 2 --dist=worksteal tests/power`. Provisioning tests need the `ansible` group and collections from `requirements.yml`; firmware tests use Node.js 24.
- **Generated docs:** the tags table in `docs/ansible.md`, the installed-files table in `docs/architecture.md`, the tables in `docs/variables.md` and the screenshot list in `docs/screenshots.md` are generated by `scripts/generate-docs.py` between `BEGIN/END GENERATED` markers. Change the source (a `#` comment above a variable in role defaults, a role's `meta/main.yml` description, `playbooks/site.yml`, a task, or `tests/acceptance/screenshots/cases.json`) and rerun pre-commit; never edit inside the markers. Give every new role variable a one-line comment directly above it, since that comment becomes its documentation. The same hook fails on broken relative links and anchors between Markdown files.

## Git and PRs

- Keep the commit history **clean and readable**: each commit should be a **logically self-contained** unit of work that tells a clear story on its own. Squash follow-up fixes into the commit they belong to rather than leaving “fix review” commits on the branch.
- Commit messages: imperative, short **`feat:`** / **`fix:`** / **`chore:`** style; describe why when it helps.
- **Documentation:** when behaviour, ops, or configuration change, update the **relevant** docs (`README.md`, `docs/`, `AGENTS.md`, `*.example` vars, etc.). Do not document drive-by details or pad with context the reader does not need.
- PR bodies: lead with a plain explanation of what changed and why. No **`## Summary`** or **`## Test plan`** sections or testing checklists in the PR description.
- Do not commit unless asked. Do not push unless asked.
- AI involvement: see [AI_DISCLOSURE.md](AI_DISCLOSURE.md).

## Deploying to hardware

Example partial deploy:

```bash
.venv/bin/ansible-playbook playbooks/site.yml -e @inventory/secrets/stagebox.vault -l pi-stagebox --tags app
```

Verify a deploy with `scripts/verify-pi.sh` (read-only by default). `--exercise` also switches QLC+ and screen modes and drives the plug through the real dashboard buttons (lights go on and off, Stagebox is stopped briefly, ~15 minutes; `--quick` skips the heartbeat and fail-safe waits; needs `npm ci` at the repository root). Without `--exercise`, keep it non-disruptive: never publish MQTT power commands. Add a check for each new behaviour you ship.

After dashboard changes on a kiosk, hard-refresh Chromium. Shell/ansible against the Pi may need full permissions for SSH and `~/.ansible`.
