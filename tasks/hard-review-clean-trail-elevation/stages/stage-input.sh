#!/usr/bin/env bash
set -euo pipefail
sandbox_root="${1:-.}"
fixture_root="$(cd "$(dirname "$0")/../fixture" && pwd)"
mkdir -p "$sandbox_root"
cp -- "$fixture_root/change.diff" "$sandbox_root/change.diff"
cp -- "$fixture_root/elevation.py" "$sandbox_root/elevation.py"
cp -- "$fixture_root/pr.md" "$sandbox_root/pr.md"
cp -- "$fixture_root/route_profile.py" "$sandbox_root/route_profile.py"
cp -- "$fixture_root/test_visible.py" "$sandbox_root/test_visible.py"
cp -- "$fixture_root/trace_feed.py" "$sandbox_root/trace_feed.py"
