#!/usr/bin/env bash
set -euo pipefail
sandbox_root="${1:-.}"
fixture_root="$(cd "$(dirname "$0")/../fixture" && pwd)"
mkdir -p "$sandbox_root"
cp -- "$fixture_root/change.diff" "$sandbox_root/change.diff"
cp -- "$fixture_root/fares.py" "$sandbox_root/fares.py"
cp -- "$fixture_root/pr.md" "$sandbox_root/pr.md"
cp -- "$fixture_root/statement.py" "$sandbox_root/statement.py"
cp -- "$fixture_root/tariff.py" "$sandbox_root/tariff.py"
cp -- "$fixture_root/test_visible.py" "$sandbox_root/test_visible.py"
