#!/bin/bash
# Snapshot the current SepsisDB version: commit the source and tag vX.Y.Z.
# The DuckDB warehouse is not stored in git. Its size and checksum are.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if ! git rev-parse --git-dir >/dev/null 2>&1; then
  git init
fi

VER="$(head -n 1 VERSION | tr -d '[:space:]')"
if [[ ! "$VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "VERSION must be x.y.z, got: ${VER}" >&2
  exit 1
fi

TAG="v${VER}"
if git rev-parse -q --verify "refs/tags/${TAG}" >/dev/null; then
  echo "${TAG} already exists. Change VERSION before the next backup." >&2
  exit 1
fi

DB="sepsis_expr_offline.duckdb"
{
  echo "version ${VER}"
  echo "date $(date +%Y-%m-%d)"
  if [[ -f "$DB" ]]; then
    echo "warehouse ${DB}"
    echo "bytes $(stat -f%z "$DB")"
    echo "sha256 $(shasum -a 256 "$DB" | awk '{print $1}')"
  else
    echo "warehouse missing"
  fi
} > warehouse.manifest.txt

git add -A
if git diff --cached --quiet; then
  echo "Nothing new to back up." >&2
  exit 1
fi

git commit -m "$(cat <<EOF
chore(release): snapshot Sepsis Atlas ${TAG}

Keep this version of the site and analysis code, and record the warehouse checksum.
EOF
)"
git tag -a "$TAG" -m "Sepsis Atlas ${TAG}"
echo "Backed up ${TAG}"
git status -sb
git log -1 --oneline
