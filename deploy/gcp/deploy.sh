#!/usr/bin/env bash
# orchestra 클라우드 워커 배포 (v62) — 노트북의 Git Bash 에서, Google Cloud SDK(gcloud) 로그인 뒤 한 번.
#
#   bash deploy/gcp/deploy.sh <GCP 프로젝트 ID> <버킷 이름>
#
# 만드는 것 (모두 GCP '영구 무료(Always Free)' 규격 안):
#   - 버킷  : us-central1 · Standard · 버전 보관 끔 (무료 5GB — DB 스냅숏 하나 ≈ 수십 MB)
#   - 서비스 계정 orchestra-worker : 이 버킷만 읽고 쓰기 (키 파일 만들지 않음 — VM 안에서 메타데이터로 열쇠를 받음)
#   - VM    : e2-micro · us-central1-a · 표준 영구 디스크 30GB · Debian 12 (무료 1대)
# 비밀값: 이 스크립트는 .env 를 읽지 않는다. 워커가 쓸 키는 병철이 따로 만든 파일
#   (기본 $HOME/.orchestra/worker.env — 양식 deploy/gcp/worker.env.example) 을 VM 의 /etc/orchestra/worker.env (권한 600) 로 복사만 한다.
set -euo pipefail

PROJECT="${1:?GCP 프로젝트 ID 를 주세요}"
BUCKET="${2:?버킷 이름을 주세요 (전 세계에서 하나뿐인 이름)}"
REGION="${CLOUD_REGION:-us-central1}"      # 무료 규격: us-west1 · us-central1 · us-east1 만
ZONE="${CLOUD_ZONE:-${REGION}-a}"
VM="${CLOUD_VM:-orchestra-worker}"
SA_NAME="orchestra-worker"
ENV_FILE="${WORKER_ENV_FILE:-$HOME/.orchestra/worker.env}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

case "$REGION" in us-west1|us-central1|us-east1) ;; *) echo "무료 규격 리전이 아님: $REGION (us-west1·us-central1·us-east1)"; exit 1;; esac

gcloud config set project "$PROJECT" >/dev/null
gcloud services enable compute.googleapis.com storage.googleapis.com

echo "== 1) 버킷 gs://$BUCKET ($REGION)"
if ! gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --default-storage-class=STANDARD --uniform-bucket-level-access
fi
gcloud storage buckets update "gs://$BUCKET" --no-versioning >/dev/null

echo "== 2) 서비스 계정 $SA_NAME (이 버킷만)"
SA="$SA_NAME@$PROJECT.iam.gserviceaccount.com"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NAME" --display-name="orchestra cloud worker"
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SA" --role="roles/storage.objectAdmin" >/dev/null

echo "== 3) 코드 묶음 올리기 (git 에 올라간 것만 — .env·data 는 안 감)"
bash "$HERE/push_code.sh" "$BUCKET"

echo "== 4) VM $VM (e2-micro, $ZONE)"
if ! gcloud compute instances describe "$VM" --zone="$ZONE" >/dev/null 2>&1; then
  gcloud compute instances create "$VM" --zone="$ZONE" --machine-type=e2-micro \
    --boot-disk-size=30GB --boot-disk-type=pd-standard \
    --image-family=debian-12 --image-project=debian-cloud \
    --service-account="$SA" --scopes=https://www.googleapis.com/auth/devstorage.read_write \
    --metadata="orchestra-bucket=$BUCKET"
  echo "   VM 이 뜨기를 40초 기다림"; sleep 40
fi

echo "== 5) 워커 비밀값 파일 복사 ($ENV_FILE → /etc/orchestra/worker.env)"
if [ -f "$ENV_FILE" ]; then
  gcloud compute scp "$ENV_FILE" "$VM:/tmp/worker.env" --zone="$ZONE"
  gcloud compute ssh "$VM" --zone="$ZONE" --command="sudo mkdir -p /etc/orchestra && sudo mv /tmp/worker.env /etc/orchestra/worker.env && sudo chmod 600 /etc/orchestra/worker.env"
else
  echo "   !! $ENV_FILE 이 없음 — deploy/gcp/worker.env.example 을 복사해 채운 뒤 다시 돌리거나, VM 에서 직접 /etc/orchestra/worker.env 를 만드세요"
fi

echo "== 6) VM 설치 (파이썬 · 가상환경 · systemd 서비스)"
gcloud compute scp "$HERE/setup_vm.sh" "$HERE/orchestra-worker.service" "$VM:/tmp/" --zone="$ZONE"
gcloud compute ssh "$VM" --zone="$ZONE" --command="sudo bash /tmp/setup_vm.sh $BUCKET"

echo "끝. 상태: gcloud compute ssh $VM --zone=$ZONE --command='sudo journalctl -u orchestra-worker -n 50'"
echo "노트북 쪽: .env 에 ORCHESTRA_CLOUD_ROLE=bridge · CLOUD_BUCKET=$BUCKET 를 넣고 서버를 다시 켜면 교대가 시작됩니다 (docs/modules/cloud.md)."
