#!/usr/bin/env bash
set -euo pipefail
sandbox_root="${1:-.}"
fixture_root="$(cd "$(dirname "$0")/../fixture" && pwd)"
mkdir -p "$sandbox_root"
cp -- "$fixture_root/bracket.py" "$sandbox_root/bracket.py"
cp -- "$fixture_root/change.diff" "$sandbox_root/change.diff"
cp -- "$fixture_root/match_feed.py" "$sandbox_root/match_feed.py"
cp -- "$fixture_root/pr.md" "$sandbox_root/pr.md"
cp -- "$fixture_root/seeding.py" "$sandbox_root/seeding.py"
cp -- "$fixture_root/test_visible.py" "$sandbox_root/test_visible.py"
