#!/usr/bin/env bash
# 지금 커밋(HEAD)의 코드만 묶어 gs://<버킷>/orchestra/code/orchestra.tgz 로 올린다 (git archive — .env·data·.venv 는 git 밖이라 안 감).
#   bash deploy/gcp/push_code.sh <버킷 이름>
set -euo pipefail
BUCKET="${1:?버킷 이름}"
PREFIX="${CLOUD_PREFIX:-orchestra/}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
git -C "$ROOT" --no-optional-locks archive --format=tar.gz -o "$TMP/orchestra.tgz" HEAD
if tar -tzf "$TMP/orchestra.tgz" | grep -qE '(^|/)\.env$'; then echo "!! 묶음에 .env 가 들어 있음 — 멈춤"; exit 1; fi
gcloud storage cp "$TMP/orchestra.tgz" "gs://$BUCKET/${PREFIX}code/orchestra.tgz"
rm -rf "$TMP"
echo "코드 올림: gs://$BUCKET/${PREFIX}code/orchestra.tgz ($(git -C "$ROOT" --no-optional-locks rev-parse --short HEAD))"
