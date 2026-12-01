#!/usr/bin/env bash
# VM 안에서 (deploy.sh 가 sudo 로 부름). 다시 돌려도 안전 — 코드만 새로 받고 서비스를 다시 켠다.
#   sudo bash setup_vm.sh <버킷 이름>
set -euo pipefail
BUCKET="${1:?버킷 이름}"
PREFIX="${CLOUD_PREFIX:-orchestra/}"
APP=/opt/orchestra

# e2-micro 는 메모리 1GB — 파이썬 설치·유튜브 처리 때 모자라지 않게 2GB 스왑
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# 아침 신문 시각(9시)·'localtime' 날짜가 노트북과 같도록 한국 시각
timedatectl set-timezone Asia/Seoul || true

apt-get update -y
apt-get install -y python3 python3-venv python3-pip ffmpeg ca-certificates

id orchestra >/dev/null 2>&1 || useradd --system --create-home --home-dir /home/orchestra orchestra
mkdir -p "$APP" /etc/orchestra
[ -f /etc/orchestra/worker.env ] || { echo "ORCHESTRA_CLOUD_ROLE=worker" > /etc/orchestra/worker.env; echo "CLOUD_BUCKET=$BUCKET" >> /etc/orchestra/worker.env; }
grep -q '^CLOUD_BUCKET=' /etc/orchestra/worker.env || echo "CLOUD_BUCKET=$BUCKET" >> /etc/orchestra/worker.env
grep -q '^ORCHESTRA_CLOUD_ROLE=' /etc/orchestra/worker.env || echo "ORCHESTRA_CLOUD_ROLE=worker" >> /etc/orchestra/worker.env
chmod 600 /etc/orchestra/worker.env

echo "코드 받기"
TMP="$(mktemp -d)"
gcloud storage cp "gs://$BUCKET/${PREFIX}code/orchestra.tgz" "$TMP/orchestra.tgz"
tar -xzf "$TMP/orchestra.tgz" -C "$APP"
rm -rf "$TMP"
mkdir -p "$APP/data" "$APP/logs"
chown -R orchestra:orchestra "$APP"

echo "가상환경"
sudo -u orchestra python3 -m venv "$APP/.venv"
sudo -u orchestra "$APP/.venv/bin/pip" install --quiet --upgrade pip
sudo -u orchestra "$APP/.venv/bin/pip" install --quiet -r "$APP/requirements.txt"

install -m 644 /tmp/orchestra-worker.service /etc/systemd/system/orchestra-worker.service 2>/dev/null || true
systemctl daemon-reload
systemctl enable orchestra-worker
systemctl restart orchestra-worker
sleep 3
systemctl --no-pager status orchestra-worker | head -n 12 || true
