#!/bin/bash
# Weekly upstream check for a machine that can reach the CDC open-data hosts (i.e. in Taiwan).
# Runs tools/check_upstream.py and, when something needs attention, opens or updates a GitHub
# issue labelled upstream-change. Meant to be started by launchd/cron; see README.
#
# Needs: python3, and the GitHub CLI (gh) logged in with permission to open issues.

set -u
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
REPO="drhao/tcdc-openchan"
LOG_DIR="$HOME/Library/Logs"
[ -d "$LOG_DIR" ] || LOG_DIR="${TMPDIR:-/tmp}"
LOG="$LOG_DIR/tcdc-upstream-check.log"
REPORT="$(mktemp -t tcdc-upstream-report)"
trap 'rm -f "$REPORT"' EXIT

cd "$REPO_DIR" || exit 2
{
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') upstream check"
  # Use the published baseline when the working tree is clean; never touch local edits.
  if [ -z "$(git status --porcelain 2>/dev/null)" ]; then
    git pull --ff-only --quiet 2>&1 || echo "git pull skipped"
  fi

  code=2
  for attempt in 1 2 3; do
    python3 tools/check_upstream.py --quiet > "$REPORT" 2>&1
    code=$?
    [ "$code" != "2" ] && break
    sleep 300
  done
  echo "exit code: $code"
  head -40 "$REPORT"

  if [ "$code" = "1" ]; then
    gh label create upstream-change --repo "$REPO" --color BFD4BB \
      --description "The CDC open-data site changed; the skill may need an update" >/dev/null 2>&1 || true
    existing="$(gh issue list --repo "$REPO" --state open --label upstream-change --json number --jq '.[0].number // empty' 2>/dev/null)"
    if [ -n "$existing" ]; then
      gh issue comment "$existing" --repo "$REPO" --body-file "$REPORT" && echo "commented on issue #$existing"
    else
      gh issue create --repo "$REPO" --label upstream-change \
        --title "疾管署開放資料有變動，請檢視 skill 是否需要更新" --body-file "$REPORT" && echo "issue opened"
    fi
  fi
} >> "$LOG" 2>&1
exit "$code"
