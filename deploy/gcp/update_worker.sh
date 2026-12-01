#!/usr/bin/env bash
# 노트북에서 코드를 고치고 커밋한 뒤 — 워커에 새 코드 보내고 다시 켜기.
#   bash deploy/gcp/update_worker.sh <버킷 이름>
set -euo pipefail
BUCKET="${1:?버킷 이름}"
ZONE="${CLOUD_ZONE:-us-central1-a}"
VM="${CLOUD_VM:-orchestra-worker}"
HERE="$(cd "$(dirname "$0")" && pwd)"
bash "$HERE/push_code.sh" "$BUCKET"
gcloud compute scp "$HERE/setup_vm.sh" "$HERE/orchestra-worker.service" "$VM:/tmp/" --zone="$ZONE"
gcloud compute ssh "$VM" --zone="$ZONE" --command="sudo bash /tmp/setup_vm.sh $BUCKET"
