#!/usr/bin/env bash
set -euo pipefail
sandbox_root="${1:-.}"
fixture_root="$(cd "$(dirname "$0")/../fixture" && pwd)"
mkdir -p "$sandbox_root"
cp -- "$fixture_root/catalog_record.py" "$sandbox_root/catalog_record.py"
cp -- "$fixture_root/change.diff" "$sandbox_root/change.diff"
cp -- "$fixture_root/mosaic.py" "$sandbox_root/mosaic.py"
cp -- "$fixture_root/pr.md" "$sandbox_root/pr.md"
cp -- "$fixture_root/preview_index.py" "$sandbox_root/preview_index.py"
cp -- "$fixture_root/survey_plate.py" "$sandbox_root/survey_plate.py"
cp -- "$fixture_root/test_visible.py" "$sandbox_root/test_visible.py"
