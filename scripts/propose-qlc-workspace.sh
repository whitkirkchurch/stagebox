#!/usr/bin/env bash
# Pull the live QLC+ workspace and custom fixture definitions from the Pi and open a PR that
# records them in git.
#
# Works in a temporary worktree of origin/main, so your checkout is left alone.
# Needs the selected Ansible inventory (for the Pi address) and git, plus an authenticated gh unless --dry-run.
# Does nothing when the Pi's workspace and fixtures already match origin/main.
#
#   propose-qlc-workspace.sh             pull, commit, push and open the PR
#   propose-qlc-workspace.sh --dry-run   pull and print the PR body; publish nothing
set -euo pipefail

DRY_RUN=false
case "${1:-}" in
  "") ;;
  --dry-run) DRY_RUN=true ;;
  *)
    echo "usage: $(basename "$0") [--dry-run]" >&2
    exit 2
    ;;
esac

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SYNC="${ROOT}/scripts/sync-qlc-workspace.sh"
SITE_DIR="${STAGEBOX_SITE_DIR:-${ROOT}}"
SITE_REPO="$(git -C "${SITE_DIR}" rev-parse --show-toplevel)"
SITE_PREFIX="$(git -C "${SITE_DIR}" rev-parse --show-prefix)"
if [[ "${SITE_REPO}" == "${ROOT}" && -n "${SITE_PREFIX}" ]]; then
  echo "Set STAGEBOX_SITE_DIR to the root of Stagebox or to a deployment in its own repository." >&2
  exit 2
fi
WORKSPACE="${SITE_PREFIX}files/qlcplus/wcc.qxw"
FIXTURES="${SITE_PREFIX}files/qlcplus/fixtures"
BASE="${STAGEBOX_BASE_BRANCH:-main}"
BRANCH="chore/qlc-workspace-$(date +%Y%m%d-%H%M%S)"

for tool in git gh; do
  [[ "${tool}" == gh && "${DRY_RUN}" == true ]] && continue
  command -v "${tool}" >/dev/null || {
    echo "${tool} not found" >&2
    exit 1
  }
done

WORK="$(mktemp -d)"
TREE="${WORK}/tree"
BRANCH_CREATED=false

# The pushed remote branch is what the PR uses, so the local branch is never needed afterwards.
# Only a branch this run created is deleted.
cleanup() {
  git -C "${SITE_REPO}" worktree remove --force "${TREE}" 2>/dev/null || true
  rm -rf "${WORK}"
  if [[ "${BRANCH_CREATED}" == true ]]; then
    git -C "${SITE_REPO}" branch -D "${BRANCH}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

# "ID<TAB>Type<TAB>Name" per QLC+ function, sorted by ID. No functions is a valid (empty) result.
function_list() {
  { grep -oE '<Function ID="[0-9]+" Type="[A-Za-z]+" Name="[^"]*"' || [[ $? -eq 1 ]]; } \
    | sed -E 's/<Function ID="([0-9]+)" Type="([A-Za-z]+)" Name="([^"]*)"/\1\t\2\t\3/' \
    | sort -n
}

git -C "${SITE_REPO}" fetch -q origin "${BASE}"
git -C "${SITE_REPO}" worktree add -q -b "${BRANCH}" "${TREE}" "origin/${BASE}"
BRANCH_CREATED=true

"${SYNC}" pull "${TREE}/${WORKSPACE}"
"${SYNC}" pull-fixtures "${TREE}/${FIXTURES}"

# -f so an ignore rule on the base branch cannot hide the files; -A so removed fixtures are staged too.
# Then compare against the index.
git -C "${TREE}" add -A -f -- "${WORKSPACE}" "${FIXTURES}"
if git -C "${TREE}" diff --cached --quiet -- "${WORKSPACE}" "${FIXTURES}"; then
  echo "The Pi's workspace and fixtures already match origin/${BASE}; nothing to propose."
  exit 0
fi

# docs/architecture.md lists the installed workspace and every installed fixture, so refresh it
# whenever either changes. The generator exits 1 after rewriting a file, so that status is accepted
# only if a second run passes; any other failure stops the script before anything is published.
generate_docs() {
  (cd "${TREE}" && "${ROOT}/.venv/bin/python" scripts/generate-docs.py >/dev/null)
}
if [[ "${SITE_REPO}" == "${ROOT}" && -z "${SITE_PREFIX}" ]]; then
  generate_docs || generate_docs || {
    echo "scripts/generate-docs.py failed; not proposing a change with stale or invalid docs." >&2
    exit 1
  }
  git -C "${TREE}" add -- docs
fi

before="${WORK}/before.tsv"
after="${WORK}/after.tsv"
if git -C "${TREE}" cat-file -e "origin/${BASE}:${WORKSPACE}" 2>/dev/null; then
  git -C "${TREE}" show "origin/${BASE}:${WORKSPACE}" | function_list >"${before}"
else
  : >"${before}"
fi
function_list <"${TREE}/${WORKSPACE}" >"${after}"
function_changes="$(diff "${before}" "${after}" | grep -E '^[<>]' | sed -E 's/^< /- /; s/^> /+ /' || true)"
fixture_changes="$(git -C "${TREE}" diff --cached --name-status -- "${FIXTURES}" | sed -E 's/^A/added/; s/^M/changed/; s/^D/removed/' | awk -F'\t' '{print $1 ": " $2}' || true)"

body="${WORK}/body.md"
{
  echo "Pulled the live QLC+ workspace and custom fixture definitions from the Pi with \`scripts/propose-qlc-workspace.sh\`, so the checked-in copies match what is running."
  echo
  if git -C "${TREE}" diff --cached --quiet -- "${WORKSPACE}"; then
    echo "The workspace is unchanged."
  elif [[ -n "${function_changes}" ]]; then
    echo "Functions that changed (ID, type, name):"
    echo
    echo '```diff'
    echo "${function_changes}"
    echo '```'
  else
    echo "No functions were added, removed or renamed; the changes are to fixtures, universes or function contents."
  fi
  if [[ -n "${fixture_changes}" ]]; then
    echo
    echo "Fixture definitions (\`${FIXTURES}/\`):"
    echo
    echo '```text'
    echo "${fixture_changes}"
    echo '```'
  fi
} >"${body}"

if [[ "${DRY_RUN}" == "true" ]]; then
  git -C "${TREE}" diff --cached --stat
  echo
  echo "Would open a PR from ${BRANCH} with this description:"
  echo
  cat "${body}"
  exit 0
fi

git -C "${TREE}" commit -q -m "chore: update QLC+ workspace and fixtures from the Pi"
git -C "${TREE}" push -q -u origin "${BRANCH}"

(cd "${TREE}" && gh pr create --base "${BASE}" --head "${BRANCH}" \
  --title "chore: update QLC+ workspace and fixtures from the Pi" --body-file "${body}")
