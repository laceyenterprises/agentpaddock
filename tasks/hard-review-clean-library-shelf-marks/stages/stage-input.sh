#!/usr/bin/env bash
set -euo pipefail
sandbox_root="${1:-.}"
fixture_root="$(cd "$(dirname "$0")/../fixture" && pwd)"
mkdir -p "$sandbox_root"
cp -- "$fixture_root/change.diff" "$sandbox_root/change.diff"
cp -- "$fixture_root/holding_feed.py" "$sandbox_root/holding_feed.py"
cp -- "$fixture_root/pr.md" "$sandbox_root/pr.md"
cp -- "$fixture_root/shelf_signs.py" "$sandbox_root/shelf_signs.py"
cp -- "$fixture_root/shelving.py" "$sandbox_root/shelving.py"
cp -- "$fixture_root/test_visible.py" "$sandbox_root/test_visible.py"
