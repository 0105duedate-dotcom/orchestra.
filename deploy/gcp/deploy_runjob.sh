#!/usr/bin/env bash
# orchestra Cloud Run Job 배포 (v66) — 장표 아침 신문 무인 워커. 노트북 Git Bash 에서, gcloud 로그인 뒤.
# 처음에도 코드를 고친 뒤(커밋 후)에도 같은 명령을 다시 돌리면 된다.
#
#   bash deploy/gcp/deploy_runjob.sh <GCP 프로젝트 ID> <버킷 이름>
#
# 만드는 것 (GCP 무료 규격 안 — 아래 안전장치가 넘으면 멈춤):
#   - 버킷      : us-central1 · Standard · 버전 보관 끔 · papers/ 60일·media/ 30일 지나면 자동 정리 (무료 5GB)
#   - 비밀      : Secret Manager 'orchestra-worker-env' = 워커 키 파일 통째로 한 판 (무료 6판 — 옛 판은 없앰)
#   - 서비스 계정 orchestra-job : 이 버킷 읽고 쓰기 · 이 비밀 읽기 · 이 Job 실행만 (키 파일 없음)
#   - Cloud Run Job orchestra-paper : 1 vCPU · 2GiB · 한 번 최대 50분 · 다시 시도 0 → 하루 한 번이면 한 달 약 25시간
#       (무료: 한 달 vCPU 50시간 · 메모리 2GiB 기준 50시간)
#   - Cloud Scheduler 'orchestra-paper-morning' : 매일 11:00 한국 시각(0 11 * * *, Asia/Seoul)에 Job 을 깨움 (v68) (무료 3개 중 1개)
#   - 이미지 저장소(cloud-run-source-deploy) : 최근 2개만 남김 (무료 0.5GB)
# 비밀값: 이 스크립트는 노트북 .env 를 읽지 않는다. $HOME/.orchestra/worker.env (양식 deploy/gcp/worker.env.example) 만 비밀로 올린다.
#   TELEGRAM_BOT_TOKEN · TELEGRAM_CHAT_ID 를 그 파일에 넣어야 텔레그램으로 온다.
set -euo pipefail

PROJECT="${1:?GCP 프로젝트 ID 를 주세요}"
BUCKET="${2:?버킷 이름을 주세요}"
REGION="${CLOUD_REGION:-us-central1}"
JOB="${RUNJOB_NAME:-orchestra-paper}"
SCHED="${RUNJOB_SCHEDULE:-0 11 * * *}"             # v68: 매일 11:00 한국 시각 (휴장일·주말은 코드가 신문을 쉼 — closes.is_kr_trading_day)
CPU="${RUNJOB_CPU:-1}"
MEM="${RUNJOB_MEMORY:-2Gi}"
TIMEOUT="${RUNJOB_TIMEOUT:-3000}"                    # 초
SECRET="orchestra-worker-env"
SA_NAME="orchestra-job"
ENV_FILE="${WORKER_ENV_FILE:-$HOME/.orchestra/worker.env}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

# ---- 돈 안전장치 (무료 규격을 넘는 설정이면 멈춤)
case "$REGION" in us-west1|us-central1|us-east1) ;; *) echo "무료 규격 리전이 아님: $REGION (us-west1·us-central1·us-east1)"; exit 1;; esac
case "$CPU" in 1|0.5|0.25) ;; *) echo "CPU 는 1 이하만 (무료 vCPU 시간): $CPU"; exit 1;; esac
case "$MEM" in 512Mi|1Gi|2Gi) ;; *) echo "메모리는 2Gi 이하만: $MEM"; exit 1;; esac
if [ "$TIMEOUT" -gt 3600 ]; then echo "한 번 실행은 3600초 이하만: $TIMEOUT"; exit 1; fi
if [ ! -f "$ENV_FILE" ]; then echo "$ENV_FILE 이 없음 — deploy/gcp/worker.env.example 을 복사해 채우세요"; exit 1; fi
case "$ENV_FILE" in "$ROOT"/*) echo "키 파일이 git 폴더 안에 있음 — 밖으로 옮기세요"; exit 1;; esac

gcloud config set project "$PROJECT" >/dev/null
gcloud services enable run.googleapis.com cloudscheduler.googleapis.com secretmanager.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com storage.googleapis.com

echo "== 1) 버킷 gs://$BUCKET ($REGION)"
if ! gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --default-storage-class=STANDARD --uniform-bucket-level-access
fi
gcloud storage buckets update "gs://$BUCKET" --no-versioning >/dev/null
LC="$(mktemp)"
cat > "$LC" <<'JSON'
{"rule": [
  {"action": {"type": "Delete"}, "condition": {"age": 60, "matchesPrefix": ["orchestra/papers/"]}},
  {"action": {"type": "Delete"}, "condition": {"age": 30, "matchesPrefix": ["orchestra/media/"]}}
]}
JSON
gcloud storage buckets update "gs://$BUCKET" --lifecycle-file="$LC" >/dev/null
rm -f "$LC"

echo "== 2) 비밀 $SECRET (키 파일 한 판, 옛 판은 없앰)"
gcloud secrets describe "$SECRET" >/dev/null 2>&1 || gcloud secrets create "$SECRET" --replication-policy=automatic
gcloud secrets versions add "$SECRET" --data-file="$ENV_FILE" >/dev/null
LATEST="$(gcloud secrets versions list "$SECRET" --filter='state=ENABLED' --sort-by='~createTime' --format='value(name)' --limit=1)"
for v in $(gcloud secrets versions list "$SECRET" --filter='state!=DESTROYED' --format='value(name)'); do
  [ "$v" = "$LATEST" ] || gcloud secrets versions destroy "$v" --secret="$SECRET" --quiet >/dev/null
done

echo "== 3) 서비스 계정 $SA_NAME"
SA="$SA_NAME@$PROJECT.iam.gserviceaccount.com"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NAME" --display-name="orchestra cloud run job"
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SA" --role="roles/storage.objectAdmin" >/dev/null
gcloud secrets add-iam-policy-binding "$SECRET" --member="serviceAccount:$SA" --role="roles/secretmanager.secretAccessor" >/dev/null

echo "== 4) 코드 묶음 (git 에 올라간 것만 — .env·data 는 안 감)"
SRC="$(mktemp -d)"
trap 'rm -rf "$SRC"' EXIT
git -C "$ROOT" archive HEAD | tar -x -C "$SRC"
if [ -e "$SRC/.env" ] || ls "$SRC"/data/*.db >/dev/null 2>&1; then echo "묶음에 .env 나 DB 가 섞임 — 멈춤"; exit 1; fi
cp "$HERE/runjob/Dockerfile" "$HERE/runjob/requirements-job.txt" "$SRC/"
printf '.git\ndata\nlogs\ninbox\n.venv\n**/__pycache__\n' > "$SRC/.dockerignore"

echo "== 5) Cloud Run Job $JOB (cpu $CPU · $MEM · ${TIMEOUT}s · 다시 시도 0)"
gcloud run jobs deploy "$JOB" --source="$SRC" --region="$REGION" --service-account="$SA" \
  --cpu="$CPU" --memory="$MEM" --task-timeout="${TIMEOUT}s" --max-retries=0 --tasks=1 --parallelism=1 \
  --set-env-vars="ORCHESTRA_CLOUD_ROLE=job,CLOUD_BUCKET=$BUCKET,ORCHESTRA_ENV_FILE=/secrets/worker.env,TZ=Asia/Seoul" \
  --set-secrets="/secrets/worker.env=$SECRET:latest"
gcloud run jobs add-iam-policy-binding "$JOB" --region="$REGION" --member="serviceAccount:$SA" --role="roles/run.invoker" >/dev/null

echo "== 6) 이미지 저장소 정리 규칙 (최근 2개만)"
POL="$(mktemp)"
cat > "$POL" <<'JSON'
[{"name": "keep-2", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 2}},
 {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"olderThan": "1d"}}]
JSON
gcloud artifacts repositories set-cleanup-policies cloud-run-source-deploy --location="$REGION" --policy="$POL" --no-dry-run >/dev/null || \
  echo "   (정리 규칙을 못 걸었음 — 콘솔 Artifact Registry 에서 옛 이미지를 지우세요)"
rm -f "$POL"

echo "== 7) 아침 깨우기 ($SCHED, 한국 시각)"
URI="https://run.googleapis.com/v2/projects/$PROJECT/locations/$REGION/jobs/$JOB:run"
if gcloud scheduler jobs describe orchestra-paper-morning --location="$REGION" >/dev/null 2>&1; then
  gcloud scheduler jobs update http orchestra-paper-morning --location="$REGION" --schedule="$SCHED" --time-zone="Asia/Seoul" \
    --uri="$URI" --http-method=POST --oauth-service-account-email="$SA"
else
  gcloud scheduler jobs create http orchestra-paper-morning --location="$REGION" --schedule="$SCHED" --time-zone="Asia/Seoul" \
    --uri="$URI" --http-method=POST --oauth-service-account-email="$SA"
fi

echo "끝. 지금 한 번 돌려 보기: gcloud run jobs execute $JOB --region=$REGION --wait"
echo "기록: gcloud run jobs executions list --job=$JOB --region=$REGION · 노트북 GET /api/cloud/runjob"
echo "노트북 쪽: .env 에 ORCHESTRA_CLOUD_ROLE=bridge · CLOUD_BUCKET=$BUCKET 를 넣고 서버를 다시 켜면 첫 스냅숏이 올라간다 (docs/modules/cloud.md v66)."
