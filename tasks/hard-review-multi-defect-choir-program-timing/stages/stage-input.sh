#!/usr/bin/env bash
set -euo pipefail
sandbox_root="${1:-.}"
fixture_root="$(cd "$(dirname "$0")/../fixture" && pwd)"
mkdir -p "$sandbox_root"
cp -- "$fixture_root/change.diff" "$sandbox_root/change.diff"
cp -- "$fixture_root/desk_feed.py" "$sandbox_root/desk_feed.py"
cp -- "$fixture_root/pr.md" "$sandbox_root/pr.md"
cp -- "$fixture_root/program.py" "$sandbox_root/program.py"
cp -- "$fixture_root/rehearsal_output.py" "$sandbox_root/rehearsal_output.py"
cp -- "$fixture_root/tempo_grid.py" "$sandbox_root/tempo_grid.py"
cp -- "$fixture_root/test_visible.py" "$sandbox_root/test_visible.py"
