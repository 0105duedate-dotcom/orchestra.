# orchestra Cloud Run Job (v66) — 장표 아침 신문 무인 워커.
# deploy_runjob.sh 가 `git archive HEAD` 로 푼 코드 폴더에 이 파일을 넣고 Cloud Build 로 굽는다 (.env·data 는 들어가지 않음).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Seoul \
    ORCHESTRA_CLOUD_ROLE=job \
    ORCHESTRA_KEEP_AWAKE=0 \
    ORCHESTRA_AUTO_IMPORT=0

RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-job.txt /tmp/requirements-job.txt
RUN pip install -r /tmp/requirements-job.txt
COPY . /app
RUN test ! -e /app/.env

CMD ["python", "-m", "app.modules.cloud.runjob"]
