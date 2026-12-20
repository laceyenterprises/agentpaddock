#!/usr/bin/env bash
set -euo pipefail
sandbox_root="${1:-.}"
fixture_root="$(cd "$(dirname "$0")/../fixture" && pwd)"
mkdir -p "$sandbox_root"
cp -- "$fixture_root/change.diff" "$sandbox_root/change.diff"
cp -- "$fixture_root/editor.py" "$sandbox_root/editor.py"
cp -- "$fixture_root/merge_notes.py" "$sandbox_root/merge_notes.py"
cp -- "$fixture_root/notebook.py" "$sandbox_root/notebook.py"
cp -- "$fixture_root/pr.md" "$sandbox_root/pr.md"
cp -- "$fixture_root/test_visible.py" "$sandbox_root/test_visible.py"
