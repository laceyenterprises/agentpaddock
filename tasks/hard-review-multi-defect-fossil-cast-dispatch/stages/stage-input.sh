#!/usr/bin/env bash
set -euo pipefail
sandbox_root="${1:-.}"
fixture_root="$(cd "$(dirname "$0")/../fixture" && pwd)"
mkdir -p "$sandbox_root"
cp -- "$fixture_root/cabinets.py" "$sandbox_root/cabinets.py"
cp -- "$fixture_root/cast_ledger.py" "$sandbox_root/cast_ledger.py"
cp -- "$fixture_root/change.diff" "$sandbox_root/change.diff"
cp -- "$fixture_root/handling.py" "$sandbox_root/handling.py"
cp -- "$fixture_root/manifest_text.py" "$sandbox_root/manifest_text.py"
cp -- "$fixture_root/packing.py" "$sandbox_root/packing.py"
cp -- "$fixture_root/pr.md" "$sandbox_root/pr.md"
cp -- "$fixture_root/test_visible.py" "$sandbox_root/test_visible.py"
