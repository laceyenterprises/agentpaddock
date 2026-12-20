#!/usr/bin/env bash
set -euo pipefail
sandbox_root="${1:-.}"
fixture_root="$(cd "$(dirname "$0")/../fixture" && pwd)"
mkdir -p "$sandbox_root"
cp -- "$fixture_root/calendar_book.py" "$sandbox_root/calendar_book.py"
cp -- "$fixture_root/change.diff" "$sandbox_root/change.diff"
cp -- "$fixture_root/pr.md" "$sandbox_root/pr.md"
cp -- "$fixture_root/series.py" "$sandbox_root/series.py"
cp -- "$fixture_root/test_visible.py" "$sandbox_root/test_visible.py"
cp -- "$fixture_root/venue.py" "$sandbox_root/venue.py"
