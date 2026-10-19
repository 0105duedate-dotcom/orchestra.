"""유튜브 장표 → 투자 연결 (v35, 병철 요청 2026-10-19 '경제 유튜브에서 나오는 장표들이나 그래프들을 확인해서 투자에 연결할 수 있도록 —
특정 영상의 특정 그래프에 대한 설명을, 그 이미지와 내용까지. 거시 변수면 거시경제로, 개별 종목·섹터면 그 섹터 안 기업 심층분석에 덧붙이는 식으로').

흐름 (한 장표 = yt_charts 한 줄)
 1. 어디에 장표가 있나: 영상을 요약할 때 Gemini 가 화면에 띄운 그래프·표·수치 슬라이드의 시각(charts: t·end·title·said)도 함께 적는다
    (같은 한 번 보기라 영상 한도를 더 쓰지 않음). 이 기능 전에 요약한 금융 영상은 '장표 찾기'(scan)로 따로 한 번 더 봄 —
    그 분량은 그날 금융·보험 몫에 더해 센다(store.share_used). 병철이 시각을 직접 넣을 수도 있다(add_manual).
 2. 그림 받기: 그 시각 앞 1초 ~ 뒤 10초 남짓만 yt-dlp 로 1080p 이하 영상만 받아(reels.py 와 같은 방식, deno·ffmpeg)
    ffmpeg 로 고르게 4장 뽑음 → 장표가 가장 온전하게 보이는 1장을 Gemini 가 고름 → data/yt_charts/ 에 JPG 로 남김. 받은 영상 조각은 지움.
 3. 읽기: Gemini 에 그 4장 + 영상 정리의 그 무렵 내용을 주고 '보이는 것(what·reading)' / '영상에서 한 말(said)' / '투자로 잇는 해석(invest)'을
    칸을 나눠 쓰게 함. 범위(scope) 거시·섹터·종목·기타, 주제(theme), 거시 변수 → orchestra 가 가진 지표 id(M:시장 지표 · S:FRED 월별),
    GICS 섹터(한국어), 티커. 사라·팔라는 말은 쓰지 않음 — '이 장표가 맞다면 무엇을 뜻하나'.
 4. 잇기 (읽을 때 계산 — 심층 분석 회사가 늘면 저절로 이어짐):
    거시 → 금융 '⑧ 거시경제 · 유튜브 장표' 화면(주제별), 같은 지표의 orchestra 최신 값과 영상 날 값(그 뒤 얼마나 움직였나)을 나란히.
    섹터·종목 → 그 티커의 심층 분석(직접), 또는 같은 GICS 섹터의 심층 분석 회사(같은 섹터) — ⑤ 화면 '유튜브 장표' 칸과 dossier_facts(MCP).
 장표는 남의 저작물이다 — 개인 공부용으로 이 노트북에만 두고, 화면에 출처(영상·시각) 링크를 늘 붙인다.
"""
from __future__ import annotations

import base64
import io
import json
import re
import shutil
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from app.core.db import DATA_DIR
from app.modules.youtube import store as S

CHART_DIR = Path(DATA_DIR) / "yt_charts"
SCOPES = ("거시", "섹터", "종목", "기타")
THEMES = ("금리·통화정책", "물가", "고용·소비", "성장·경기", "환율·달러", "원자재·에너지", "유동성·신용", "주식시장 전체", "정책·지정학", "업황·수요", "실적·밸류에이션", "기타")
MAX_PER_VIDEO = 15
FIN_MIN = 0.35            # 금융 관련도가 이만큼 넘는 영상만 장표를 봄 (렌즈 LENS_MIN 과 같음)
SCAN_DAYS = 3             # 서버를 켤 때, 이 기능 전에 요약한 최근 며칠의 금융 영상만 저절로 '장표 찾기'
BACKFILL_MAX, BACKFILL_MIN = 4, 180   # 그중 최대 몇 편 · 몇 분까지 (영상을 한 번 더 보므로)
SPAN_S = 10               # 장표 시각 뒤로 받을 초 (장표가 내려가는 시각을 알면 그 안에서)
N_FRAMES = 4
IMG_W = 1600              # 남기는 그림 최대 가로

SCHEMA = """
CREATE TABLE IF NOT EXISTS yt_charts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id     INTEGER NOT NULL,
    video_id    TEXT NOT NULL,
    t           INTEGER NOT NULL,            -- 장표가 뜬 시각(초)
    t_end       INTEGER,
    hint_title  TEXT, hint_said TEXT,        -- 영상 정리(또는 병철)가 적어 둔 제목·말
    added_by    TEXT NOT NULL DEFAULT 'auto',-- auto | byeong | claude
    state       TEXT NOT NULL DEFAULT '대기', -- 대기 · 도는 중 · 완료 · 아님(장표가 아니었음) · 실패
    tries       INTEGER NOT NULL DEFAULT 0, next_try TEXT, error TEXT,
    image       TEXT, frame_t REAL,           -- data/yt_charts/ 안 파일 이름 · 그 그림의 영상 시각
    title TEXT, chart_type TEXT, scope TEXT, theme TEXT,
    what TEXT, reading TEXT, said TEXT,
    invest      TEXT,                         -- JSON {meaning, chain, up, down, check, counter, links}
    numbers TEXT, macro TEXT, sectors TEXT, tickers TEXT,   -- JSON
    as_of TEXT, source TEXT, model TEXT,
    edited      TEXT,                         -- 병철이 고친 칸 JSON (다시 읽어도 그대로 둠)
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT, done_at TEXT,
    UNIQUE (note_id, t)
);
CREATE INDEX IF NOT EXISTS yt_charts_scope ON yt_charts(scope, state);
CREATE TABLE IF NOT EXISTS yt_chart_scans (
    note_id   INTEGER PRIMARY KEY,
    state     TEXT NOT NULL,                  -- 대기 · 도는 중 · 완료 · 건너뜀 · 실패
    how       TEXT,                           -- summary(요약 때 함께) · scan(따로 한 번 더 봄) · skip
    minutes   REAL NOT NULL DEFAULT 0,        -- 따로 본 영상 분 (금융·보험 몫에 셈)
    found     INTEGER NOT NULL DEFAULT 0,
    tries     INTEGER NOT NULL DEFAULT 0, next_try TEXT, error TEXT, model TEXT,
    at        TEXT
);
"""

_LOCK = threading.Lock()


class ChartError(S.YtError):
    pass


def _conn():
    c = S._conn()
    c.executescript(SCHEMA)
    return c


def _q(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _x(sql: str, params=()) -> int:
    c = _conn()
    try:
        with c:
            return c.execute(sql, params).lastrowid
    finally:
        c.close()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _j(v: Any, default):
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- 어느 영상을 보나

def fin_score(note: dict) -> float:
    d = note.get("data") if isinstance(note.get("data"), dict) else _j(note.get("data"), {})
    sc = float(((d.get("areas") or {}).get("금융") or {}).get("score") or 0)
    return max(sc, 1.0 if note.get("area") == "금융" else 0.0)


def _looks_charty(d: dict) -> bool:
    """예전 요약에 장표 시각이 없을 때 '따로 한 번 더 볼 만한가' — 숫자가 여럿이거나 그래프·차트·표를 말함."""
    blob = json.dumps({k: d.get(k) for k in ("sections", "numbers", "claims")}, ensure_ascii=False)
    return len(d.get("numbers") or []) >= 3 or bool(re.search(r"그래프|차트|장표|도표|표를|지표|추이", blob))


def _insert(nid: int, vid: str, items: list, added_by: str = "auto") -> int:
    """장표 시각 목록을 대기열에. 6초 안에 이미 있는 것은 건너뜀."""
    have = [r["t"] for r in _q("SELECT t FROM yt_charts WHERE note_id = ?", (nid,))]
    n = 0
    for it in items[:MAX_PER_VIDEO]:
        if not isinstance(it, dict):
            continue
        t = S._secs_of(it.get("t"))
        if t is None or any(abs(t - h) <= 6 for h in have):
            continue
        end = S._secs_of(it.get("end"))
        _x("INSERT OR IGNORE INTO yt_charts (note_id, video_id, t, t_end, hint_title, hint_said, added_by) VALUES (?,?,?,?,?,?,?)",
           (nid, vid, t, end if end and end > t else None, str(it.get("title") or "")[:300] or None, str(it.get("said") or "")[:800] or None, added_by))
        have.append(t)
        n += 1
    return n


def enqueue_from_summary(nid: int) -> dict:
    """store.process 가 요약을 저장한 뒤 부름: 금융 영상이면 요약이 적은 장표 시각을 대기열에."""
    r = _q("SELECT * FROM yt_notes WHERE id = ?", (nid,))
    if not r:
        return {}
    r = r[0]
    d = _j(r.get("data"), {})
    if fin_score({**r, "data": d}) < FIN_MIN:
        _x("INSERT OR REPLACE INTO yt_chart_scans (note_id, state, how, at) VALUES (?, '건너뜀', 'skip', ?)", (nid, _now()))
        return {"skipped": "금융 영상이 아님"}
    if "charts" not in d:      # 장표 칸이 없는 예전 모양 — 따로 찾기는 backfill/버튼이 정함
        return {}
    n = _insert(nid, r["video_id"], d.get("charts") or [])
    _x("INSERT OR REPLACE INTO yt_chart_scans (note_id, state, how, found, at) VALUES (?, '완료', 'summary', ?, ?)",
       (nid, len(d.get("charts") or []), _now()))
    return {"queued": n}


def request_scan(nid: int) -> dict:
    """[장표 찾기] — 영상을 한 번 더 보고 장표 시각만 뽑음 (그날 금융·보험 몫을 씀)."""
    r = S.get(nid, full=False)
    if r["state"] != "완료":
        raise ChartError("요약이 끝난 영상만 장표를 찾을 수 있습니다")
    _x("INSERT OR REPLACE INTO yt_chart_scans (note_id, state, how, tries, at) VALUES (?, '대기', 'scan', 0, ?)", (nid, _now()))
    return scan_state(nid)


def backfill_recent(days: int = SCAN_DAYS) -> int:
    """서버를 켤 때: 이 기능 전에 요약한 최근 금융 영상 중 장표가 있을 법한 것만 '장표 찾기' 대기.
    영상을 한 번 더 보는 일이라(금융·보험 몫) 주 분야가 금융 · 금융 관련도 0.9 이상 · 숫자가 많은(6개+) · 2시간 이하 영상만,
    최근 것부터 BACKFILL_MAX 편 · BACKFILL_MIN 분까지. 인터뷰 번역처럼 장표가 거의 없는 영상은 이 문턱에서 대부분 빠진다.
    나머지는 영상 카드의 [장표 찾기]로."""
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d 00:00:00")
    n, mins = 0, 0.0
    for r in _q("SELECT id, area, data, duration_min FROM yt_notes WHERE state = '완료' AND done_at >= ? "
                "AND id NOT IN (SELECT note_id FROM yt_chart_scans) ORDER BY done_at DESC", (since,)):
        d = _j(r.get("data"), {})
        if "charts" in d:
            enqueue_from_summary(r["id"])
            continue
        m = float(r.get("duration_min") or 0)
        sc = float(((d.get("areas") or {}).get("금융") or {}).get("score") or 0)
        if (r["area"] != "금융" or sc < 0.9 or len(d.get("numbers") or []) < 6 or not 0 < m <= 120
                or n >= BACKFILL_MAX or mins + m > BACKFILL_MIN):
            continue
        _x("INSERT OR IGNORE INTO yt_chart_scans (note_id, state, how, at) VALUES (?, '대기', 'scan', ?)", (r["id"], _now()))
        n += 1
        mins += m
    return n


def scan_minutes_today() -> float:
    try:
        r = _q("SELECT COALESCE(SUM(minutes), 0) AS m FROM yt_chart_scans WHERE how = 'scan' AND state = '완료' AND at >= ?",
               (datetime.now().strftime("%Y-%m-%d 00:00:00"),))
        return float(r[0]["m"] or 0)
    except Exception:   # noqa: BLE001
        return 0.0


def scan_state(nid: int) -> Optional[dict]:
    r = _q("SELECT * FROM yt_chart_scans WHERE note_id = ?", (nid,))
    return r[0] if r else None


SCAN_PROMPT = """이 경제·투자 유튜브 영상{part}에서 화면에 띄운 장표(그래프·표·수치가 든 슬라이드·차트 캡처)가 나오는 때만 뽑으세요.
사람 얼굴만 나오는 장면·썸네일·광고·구독 안내는 빼고, 같은 장표가 다시 나오면 처음 한 번만, 최대 {maxn}개(중요한 것부터).
제목: {title} / 채널: {channel}
JSON 하나로만: {{"charts": [{{"t": "mm:ss" 또는 "h:mm:ss" (영상 전체 기준, 장표가 화면에 다 뜬 시각), "end": 내려간 시각, "title": 장표 제목(화면 글자 그대로), "said": 그때 한 말 한두 문장}}]}}"""


def claim_scan() -> Optional[dict]:
    with _LOCK:
        rows = _q("SELECT s.*, n.area FROM yt_chart_scans s JOIN yt_notes n ON n.id = s.note_id WHERE s.state = '대기' "
                  "AND (s.next_try IS NULL OR s.next_try <= ?) ORDER BY s.at LIMIT 5", (_now(),))
        r = next((x for x in rows if S._share_ok(x.get("area"), set())), None)
        if not r:
            return None
        _x("UPDATE yt_chart_scans SET state = '도는 중', tries = tries + 1 WHERE note_id = ?", (r["note_id"],))
        return r


def process_scan(sc: dict) -> dict:
    nid = sc["note_id"]
    try:
        note = S.get(nid, full=True)
        d = note.get("data") or {}
        secs = int((note.get("duration_min") or 0) * 60) or int(S.video_info(note["video_id"]).get("secs") or 0)
        meta = {"title": note.get("title") or "?", "channel": note.get("channel") or "?"}
        found, model = [], None
        chunks = [(None, None)] if secs <= S.LONG_S else [(a, min(a + S.CHUNK_S, secs + 60)) for a in range(0, secs, S.CHUNK_S)][:S.MAX_CHUNKS]
        for a, b in chunks:
            part = f"의 {S._hms(a)}~{S._hms(min(b, secs))} 구간" if a is not None else ""
            out, use = S.gemini([S._video_part(note["video_id"], a, b), {"text": SCAN_PROMPT.format(part=part, maxn=MAX_PER_VIDEO, **meta)}],
                                max_tokens=6000)
            model = use.get("model")
            found += [x for x in (out.get("charts") if isinstance(out, dict) else []) or [] if isinstance(x, dict)]
        n = _insert(nid, note["video_id"], found)
        d["charts"] = found[:MAX_PER_VIDEO * 2]
        _x("UPDATE yt_notes SET data = ? WHERE id = ?", (json.dumps(d, ensure_ascii=False), nid))
        _x("UPDATE yt_chart_scans SET state = '완료', minutes = ?, found = ?, error = NULL, next_try = NULL, model = ?, at = ? WHERE note_id = ?",
           (round(secs / 60, 1), len(found), model, _now(), nid))
        return {"note_id": nid, "found": len(found), "queued": n}
    except Exception as e:   # noqa: BLE001
        msg = str(e) if isinstance(e, S.YtError) else f"{type(e).__name__}: {e}"
        state, tries, wait, msg = S.retry_plan(msg, int(sc.get("tries") or 0))
        _x("UPDATE yt_chart_scans SET state = ?, tries = ?, error = ?, next_try = ? WHERE note_id = ?",
           (state, tries, msg[:500], (datetime.now() + timedelta(seconds=wait)).strftime("%Y-%m-%d %H:%M:%S") if state == "대기" else None, nid))
        return {"note_id": nid, "error": msg}


# ---------------------------------------------------------------- 그림 받기

def _ffmpeg() -> str:
    from app.modules.reference import reels
    try:
        return reels._ffmpeg()
    except reels.ReelError as e:
        raise ChartError(str(e)) from None


def grab_frames(vid: str, t: int, t_end: Optional[int], work: Path, n: int = N_FRAMES) -> list[Path]:
    """t 앞 1초 ~ 뒤 SPAN_S 초(내려간 시각을 알면 그 안)를 1080p 이하로 받아 고르게 n 장."""
    try:
        import yt_dlp
        from yt_dlp.utils import download_range_func
    except ImportError:
        raise ChartError("yt-dlp 가 없습니다 — [업데이트 적용]을 한 번 눌러 패키지를 깔아 주세요") from None
    span = SPAN_S if not t_end else max(4, min(SPAN_S + 4, t_end - t))
    lo, hi = max(0, t - 1), t + span
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    ff = _ffmpeg()
    opts = {"outtmpl": str(work / "src.%(ext)s"), "download_ranges": download_range_func(None, [(lo, hi)]),
            "force_keyframes_at_cuts": True, "ffmpeg_location": ff, "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True}
    try:
        import deno
        opts["js_runtimes"] = {"deno": {"path": deno.find_deno_bin()}}
    except Exception:   # noqa: BLE001
        pass
    fmts = ["bv*[height<=1080][height>=480]/bv*[height<=1080]", "b[height<=1080]/18"]
    clients = [{}, {"extractor_args": {"youtube": {"player_client": ["tv", "web_safari"]}}},
               {"extractor_args": {"youtube": {"player_client": ["android_vr"]}}}]
    src, errs = None, []
    for extra in clients:
        for fmt in fmts:
            try:
                with yt_dlp.YoutubeDL({**opts, **extra, "format": fmt}) as y:
                    y.download([S.watch_url(vid)])
                src = next((f for f in sorted(work.glob("src*"), key=lambda p: p.stat().st_size, reverse=True)
                            if f.suffix.lower() not in (".part", ".ytdl") and f.stat().st_size > 10_000), None)
                if src:
                    break
            except Exception as e:   # noqa: BLE001
                errs.append(re.sub(r"^ERROR:\s*", "", str(e))[:140])
            for f in work.glob("src*"):
                f.unlink(missing_ok=True)
        if src:
            break
    if not src:
        raise ChartError("유튜브에서 장표 구간을 받지 못했습니다 — " + " / ".join(dict.fromkeys(errs))[:300])
    cmd = [ff, "-nostdin", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
           "-vf", f"fps={n}/{hi - lo},scale='min({IMG_W},iw)':-2", "-frames:v", str(n), "-q:v", "2", str(work / "f_%d.jpg")]
    pr = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=120)
    frames = sorted(work.glob("f_*.jpg"), key=lambda p: int(re.findall(r"\d+", p.stem)[0]))
    if not frames:
        raise ChartError("받은 구간에서 그림을 뽑지 못했습니다 — " + (pr.stderr or "")[-200:])
    return frames


def _b64(path: Path, w: int = 1280) -> str:
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if im.width > w:
        im = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    return base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------- orchestra 가 가진 것 (Gemini 가 고를 목록)

def catalog() -> dict:
    out = {"macro": [], "sectors": [], "dossiers": []}
    try:
        from app.modules.finance import markets
        out["macro"] += [{"id": f"M:{m['id']}", "name": m["name"], "unit": m.get("unit"), "freq": "일별"} for m in markets.items()]
    except Exception:   # noqa: BLE001
        pass
    try:
        from app.modules.finance import store as F
        out["macro"] += [{"id": f"S:{r['series_id']}", "name": r["name"], "unit": r.get("unit"), "freq": "월별"} for r in F.list_series("macro")]
        out["sectors"] = list(F.SECTOR_KO.values())
        uni = F.universe()
        tks = [r["ticker"] for r in _q("SELECT ticker FROM fin_dossiers ORDER BY ticker")]
        names = F.company_names(tks) if tks else {}
        out["dossiers"] = [{"ticker": t, "name": names.get(t, t), "sector": (uni.get(t) or {}).get("sector_ko")} for t in tks]
    except Exception:   # noqa: BLE001
        pass
    return out


CHART_PROMPT = """당신은 병철(응용통계학과, 보험 계리·상품개발 지망, 투자 공부 중 — 개념을 먼저 풀고 논리 순서대로 큰 그림으로 설명하는 것을 좋아함)을 위해
경제·투자 유튜브 영상 화면에 띄운 장표(그래프·표·수치 슬라이드)를 읽습니다.
아래 그림 {n}장은 영상 「{title}」({channel}, 올린 날 {published})의 {hms} 부근에서 몇 초 간격으로 뽑은 화면입니다(0번부터).
영상 정리가 이 시각에 적어 둔 것 — 제목: {hint_title} / 말한 것: {hint_said}
그 무렵 영상 내용: {context}
{user_note}
지킬 것
- 그림에서 '보이는 것'(what·reading), 영상에서 '말한 것'(said), '투자로 잇는 해석'(invest)을 섞지 말고 나눠 쓰세요. 그림에 안 보이는 숫자는 지어내지 마세요(흐려서 안 읽히면 그렇다고).
- 사라·팔라는 말은 쓰지 않습니다. 해석은 '이 장표가 맞다면 무엇을 뜻하나, 무엇으로 확인하나'로.
- scope: 거시 = 경제 전체(금리·물가·고용·성장·환율·원자재·유동성·신용·정책, 주식시장 전체 지수) / 섹터 = 업종 전체(반도체 업황, AI 설비투자 합계, 은행 대출, 유가와 정유 마진 등) /
  종목 = 특정 회사(실적·주가·밸류에이션·점유율) / 기타 = 투자와 관계없음.
- theme 은 이 중 하나: {themes}
- macro[].series 는 orchestra 가 가진 지표 목록에서 같은 것의 id(없으면 null): {macro}
- sectors 는 이 GICS 섹터 이름으로만: {sectors}. tickers = 장표에 나오거나 직접 닿는 회사(미국 영문 티커, 한국 6자리).
- orchestra 가 심층 분석 중인 회사: {dossiers} — 이 장표가 이 회사들에 닿으면 invest.links 에 티커와 왜(한두 문장).
JSON 하나로만 (한국어, 쉬운 말):
{{"best": 장표가 가장 온전하고 선명한 그림 번호, "is_chart": 그래프·표·수치 슬라이드가 실제로 보이나(true/false),
 "title": 장표 제목(화면 글자 그대로 옮겨도 됨), "chart_type": "선 그래프|막대|표|산점도|지도|슬라이드 글|기타",
 "scope": "거시|섹터|종목|기타", "theme": 위 목록 중 하나,
 "what": 무엇을 보여주나 — 가로축·세로축·단위·기간·계열(선·막대마다 무엇)·출처 표기,
 "reading": 그림에서 직접 읽히는 것 — 최근 값·고점/저점·추세·꺾인 곳·두 계열의 차이 (숫자는 그림에 보이는 만큼),
 "said": 영상에서 이 장표를 두고 한 말 2~4문장(주장과 근거),
 "invest": {{"meaning": 투자 관점에서 무엇을 뜻하나 3~5문장(낯선 개념은 먼저 풀고), "chain": ["A → B", "B → C"] 논리 사슬,
            "up": [{{"who": 티커·섹터·자산, "why": 왜}}] 맞다면 유리한 쪽, "down": [{{"who", "why"}}] 불리한 쪽,
            "check": [앞으로 확인할 지표·사건 — 무엇이 어떻게 되면 맞고 틀린가], "counter": 반대 논리·이 장표의 함정(기간 고르기·축 자르기·명목/실질·표본 등),
            "links": [{{"ticker": 심층 분석 회사 티커, "why": 왜}}]}},
 "numbers": [{{"what": 무엇, "value": 값과 단위, "when": 시점}}],
 "macro": [{{"name": 거시 변수 이름, "series": 목록 id 또는 null}}],
 "sectors": [...], "tickers": [...], "as_of": 장표 자료의 마지막 시점(보이면), "source": 장표에 적힌 자료 출처(보이면)}}"""


def _context(note: dict, t: int) -> str:
    secs = []
    for s in (note.get("data") or {}).get("sections") or []:
        st = S._secs_of((s or {}).get("t"))
        if st is not None:
            secs.append((st, s))
    secs.sort(key=lambda x: x[0])
    near = [s for st, s in secs if st <= t + 30][-2:]
    return " / ".join(f"[{s.get('t')}] {s.get('heading') or ''}: {s.get('detail') or ''}" for s in near)[:2500] or "(정리 없음)"


def _clean_read(d: Any, n: int) -> dict:
    if not isinstance(d, dict):
        raise ChartError("Gemini 답이 예상한 모양이 아닙니다")
    lst = lambda k: [x for x in (d.get(k) or []) if x] if isinstance(d.get(k), list) else []   # noqa: E731
    try:
        best = min(max(int(d.get("best") or 0), 0), n - 1)
    except (TypeError, ValueError):
        best = 0
    scope = str(d.get("scope") or "기타").strip()
    scope = scope if scope in SCOPES else "기타"
    theme = str(d.get("theme") or "기타").strip()
    inv = d.get("invest") if isinstance(d.get("invest"), dict) else {}
    inv = {"meaning": str(inv.get("meaning") or ""), "chain": [str(x) for x in inv.get("chain") or [] if x][:8],
           "up": [x for x in inv.get("up") or [] if isinstance(x, dict)][:8], "down": [x for x in inv.get("down") or [] if isinstance(x, dict)][:8],
           "check": [str(x) for x in inv.get("check") or [] if x][:8], "counter": str(inv.get("counter") or ""),
           "links": [{"ticker": str(x.get("ticker") or "").upper().strip(), "why": str(x.get("why") or "")} for x in inv.get("links") or []
                     if isinstance(x, dict) and x.get("ticker")][:8]}
    return {"best": best, "is_chart": d.get("is_chart") is not False, "title": str(d.get("title") or "").strip()[:300],
            "chart_type": str(d.get("chart_type") or "")[:40], "scope": scope, "theme": theme if theme in THEMES else "기타",
            "what": str(d.get("what") or ""), "reading": str(d.get("reading") or ""), "said": str(d.get("said") or ""), "invest": inv,
            "numbers": [x for x in lst("numbers") if isinstance(x, dict)][:20],
            "macro": [{"name": str(x.get("name") or ""), "series": (str(x.get("series")).strip() or None) if x.get("series") else None}
                      for x in lst("macro") if isinstance(x, dict)][:8],
            "sectors": [str(x).strip() for x in lst("sectors")][:6],
            "tickers": sorted({str(x).strip().upper() for x in lst("tickers") if str(x).strip()})[:15],
            "as_of": str(d.get("as_of") or "")[:40] or None, "source": str(d.get("source") or "")[:200] or None}


def claim_chart(manual_only: bool = False) -> Optional[dict]:
    """manual_only = 병철·Claude 가 직접 넣은 장표만 (일꾼이 장표 찾기보다 먼저 봄)."""
    with _LOCK:
        rows = _q("SELECT * FROM yt_charts WHERE state = '대기' AND (next_try IS NULL OR next_try <= ?) "
                  + ("AND added_by != 'auto' " if manual_only else "")
                  + "ORDER BY (added_by = 'auto'), id LIMIT 1", (_now(),))   # 병철이 직접 넣은 것 먼저
        if not rows:
            return None
        _x("UPDATE yt_charts SET state = '도는 중', tries = tries + 1, updated_at = ? WHERE id = ?", (_now(), rows[0]["id"]))
        return rows[0]


def process_chart(c: dict) -> dict:
    cid, vid, t = c["id"], c["video_id"], int(c["t"])
    work = CHART_DIR / "_work" / f"{vid}_{t}"
    try:
        note = S.get(c["note_id"], full=True)
        frames = grab_frames(vid, t, c.get("t_end"), work)
        cat = catalog()
        d = note.get("data") or {}
        prompt = CHART_PROMPT.format(
            n=len(frames), title=note.get("title_ko") or note.get("title") or "?", channel=note.get("channel") or "?",
            published=(d.get("published") or "?")[:10], hms=S._hms(t), hint_title=c.get("hint_title") or "(없음)",
            hint_said=c.get("hint_said") or "(없음)", context=_context(note, t),
            user_note=(f"병철 메모: {note['note']}" if note.get("note") else ""), themes=" · ".join(THEMES),
            macro=json.dumps([[m["id"], m["name"]] for m in cat["macro"]], ensure_ascii=False),
            sectors=", ".join(cat["sectors"]) or "정보기술, 커뮤니케이션, 경기소비재, 필수소비재, 에너지, 금융, 헬스케어, 산업재, 소재, 부동산, 유틸리티",
            dossiers=json.dumps([[x["ticker"], x.get("name"), x.get("sector")] for x in cat["dossiers"]], ensure_ascii=False) or "없음")
        parts = [{"inline_data": {"mime_type": "image/jpeg", "data": _b64(f)}} for f in frames] + [{"text": prompt}]
        raw, use = S.gemini(parts, low_res=False, max_tokens=12000, timeout=300)
        r = _clean_read(raw, len(frames))
        span = SPAN_S if not c.get("t_end") else max(4, min(SPAN_S + 4, int(c["t_end"]) - t))
        frame_t = max(0, t - 1) + (span + 1) * (r["best"] + 0.5) / len(frames)
        img = None
        if r["is_chart"]:
            CHART_DIR.mkdir(parents=True, exist_ok=True)
            img = f"{vid}_{t}_{cid}.jpg"
            from PIL import Image
            im = Image.open(frames[r["best"]]).convert("RGB")
            if im.width > IMG_W:
                im = im.resize((IMG_W, round(im.height * IMG_W / im.width)), Image.LANCZOS)
            im.save(CHART_DIR / img, "JPEG", quality=88)
        edited = _j(c.get("edited"), {})
        vals = {k: r[k] for k in ("title", "chart_type", "scope", "theme", "what", "reading", "said", "as_of", "source")}
        vals.update(invest=json.dumps(r["invest"], ensure_ascii=False), numbers=json.dumps(r["numbers"], ensure_ascii=False),
                    macro=json.dumps(r["macro"], ensure_ascii=False), sectors=json.dumps(r["sectors"], ensure_ascii=False),
                    tickers=json.dumps(r["tickers"], ensure_ascii=False))
        for k in edited:            # 병철이 고친 칸은 다시 읽어도 그대로
            vals.pop(k, None)
        sets = ", ".join(f"{k} = ?" for k in vals)
        _x(f"UPDATE yt_charts SET {sets}, state = ?, image = ?, frame_t = ?, model = ?, error = NULL, next_try = NULL, updated_at = ?, done_at = ? WHERE id = ?",
           (*vals.values(), "완료" if r["is_chart"] else "아님", img, round(frame_t, 1), use.get("model"), _now(), _now(), cid))
        return get(cid)
    except Exception as e:   # noqa: BLE001 — 한 장표가 망가져도 일꾼은 계속
        msg = str(e) if isinstance(e, S.YtError) else f"{type(e).__name__}: {e}"
        state, tries, wait, msg = S.retry_plan(msg, int(c.get("tries") or 0))
        _x("UPDATE yt_charts SET state = ?, tries = ?, error = ?, next_try = ?, updated_at = ? WHERE id = ?",
           (state, tries, msg[:500], (datetime.now() + timedelta(seconds=wait)).strftime("%Y-%m-%d %H:%M:%S") if state == "대기" else None, _now(), cid))
        return {"id": cid, "error": msg}
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- 잇기: 거시 지표 값 · 심층 분석

def series_value(sid: str, at: Optional[str] = None) -> Optional[dict]:
    """orchestra 지표의 최신 값과 at(영상 날) 무렵 값 — 네트워크 없이 DB 만."""
    try:
        if sid.startswith("M:"):
            from app.modules.finance import markets
            from app.modules.finance.portfolio import ohlc_rows
            m = markets._item(sid[2:])
            rows = []
            for kind, sym in m["src"]:
                rows = ohlc_rows(sym.upper() if kind == "etf" else markets._key(kind, sym))
                if rows:
                    break
            pts = [(r[0], r[4]) for r in rows]
            name, unit, rate = m["name"], m.get("unit"), bool(m.get("rate"))
        elif sid.startswith("S:"):
            sym = sid[2:]
            meta = _q("SELECT name, unit FROM fin_series WHERE series_id = ?", (sym,))
            pts = [(r["date"], r["value"]) for r in _q("SELECT date, value FROM fin_obs WHERE series_id = ? ORDER BY date", (sym,))]
            name, unit, rate = (meta[0]["name"] if meta else sym), (meta[0]["unit"] if meta else None), (meta[0]["unit"] in ("%", "%p") if meta else False)
        else:
            return None
    except Exception:   # noqa: BLE001
        return None
    if not pts:
        return {"id": sid, "name": name, "unit": unit, "last": None}
    last = {"date": pts[-1][0], "value": pts[-1][1]}
    then = None
    if at:
        prior = [p for p in pts if p[0] <= at[:10]]
        if prior:
            then = {"date": prior[-1][0], "value": prior[-1][1]}
    ch = None
    if then and then["value"] not in (None, 0):
        ch = {"diff": round(last["value"] - then["value"], 4), "pct": None if rate else round((last["value"] / then["value"] - 1) * 100, 2), "rate": rate}
    return {"id": sid, "name": name, "unit": unit, "last": last, "at_video": then, "since_video": ch, "spark": [p[1] for p in pts[-60:]]}


def _dossier_map() -> dict:
    try:
        from app.modules.finance import store as F
        uni = F.universe()
        out = {}
        for r in _q("SELECT ticker FROM fin_dossiers"):
            t = r["ticker"]
            out[t] = {"ticker": t, "sector": (uni.get(t) or {}).get("sector_ko")}
        return out
    except Exception:   # noqa: BLE001
        return {}


def _row(r: dict, dz: Optional[dict] = None, values: bool = False) -> dict:
    for k, dflt in (("invest", {}), ("numbers", []), ("macro", []), ("sectors", []), ("tickers", []), ("edited", {})):
        r[k] = _j(r.get(k), dflt)
    r["image_url"] = f"/api/youtube/charts/{r['id']}/image" if r.get("image") else None
    sec = int(r.get("frame_t") or r["t"])
    r["watch_at"] = f"https://www.youtube.com/watch?v={r['video_id']}&t={sec}s"
    r["hms"] = S._hms(int(r["t"]))
    dz = _dossier_map() if dz is None else dz
    links, seen = [], set()
    from app.modules.finance.store import norm_ticker
    for x in (r["invest"].get("links") or []) + [{"ticker": t, "why": ""} for t in r["tickers"]]:
        t = norm_ticker(x.get("ticker") or "")
        if t in dz and t not in seen:
            links.append({"ticker": t, "how": "직접", "why": x.get("why") or "장표에 나오는 회사"}); seen.add(t)
    if r.get("scope") in ("섹터", "종목"):
        for t, v in dz.items():
            if t not in seen and v.get("sector") and v["sector"] in r["sectors"]:
                links.append({"ticker": t, "how": "같은 섹터", "why": f"{v['sector']} 섹터 장표"}); seen.add(t)
    r["dossiers"] = links
    if values and r.get("macro"):
        pub = r.get("published")
        r["values"] = [v for v in (series_value(m["series"], pub) for m in r["macro"] if m.get("series")) if v]
    return r


_COLS = "c.*, n.title AS video_title, n.title_ko AS video_title_ko, n.channel, n.thumb_url, json_extract(n.data, '$.published') AS published"


def get(cid: int) -> dict:
    r = _q(f"SELECT {_COLS} FROM yt_charts c JOIN yt_notes n ON n.id = c.note_id WHERE c.id = ?", (cid,))
    if not r:
        raise S.YtNotFound(f"장표 #{cid} 가 없습니다")
    return _row(r[0], values=True)


def listing(scope: Optional[str] = None, ticker: Optional[str] = None, sector: Optional[str] = None, q: Optional[str] = None,
            note_id: Optional[int] = None, theme: Optional[str] = None, include_not: bool = False, limit: int = 80, values: bool = False) -> dict:
    where, params = [], []
    if not include_not:
        where.append("c.state IN ('완료', '대기', '도는 중', '실패')" if note_id else "c.state = '완료'")
    if scope:
        where.append("c.scope = ?"); params.append(scope)
    if theme:
        where.append("c.theme = ?"); params.append(theme)
    if note_id:
        where.append("c.note_id = ?"); params.append(note_id)
    if q:
        where.append("(c.title LIKE ? OR c.what LIKE ? OR c.reading LIKE ? OR c.said LIKE ? OR c.invest LIKE ? OR n.title LIKE ?)"); params += [f"%{q}%"] * 6
    sql = f"SELECT {_COLS} FROM yt_charts c JOIN yt_notes n ON n.id = c.note_id" + (" WHERE " + " AND ".join(where) if where else "")
    sql += " ORDER BY " + ("c.t" if note_id else "COALESCE(json_extract(n.data, '$.published'), c.done_at) DESC, c.note_id DESC, c.t") + " LIMIT ?"
    dz = _dossier_map()
    items = [_row(r, dz, values) for r in _q(sql, (*params, 2000 if (ticker or sector) else limit))]
    if ticker:
        from app.modules.finance.store import norm_ticker
        tk = norm_ticker(ticker)
        items = [x for x in items if tk in x["tickers"] or any(l["ticker"] == tk for l in x["dossiers"])]
    if sector:
        items = [x for x in items if sector in x["sectors"]]
    items = items[:limit]
    counts = {r["scope"] or "?": r["n"] for r in _q("SELECT scope, COUNT(*) AS n FROM yt_charts WHERE state = '완료' GROUP BY scope")}
    waiting = _q("SELECT COUNT(*) AS n FROM yt_charts WHERE state IN ('대기', '도는 중')")[0]["n"]
    scans = _q("SELECT COUNT(*) AS n FROM yt_chart_scans WHERE state IN ('대기', '도는 중')")[0]["n"]
    return {"items": items, "counts": counts, "waiting": waiting, "scans_waiting": scans, "themes": THEMES, "scopes": SCOPES}


def for_dossier(ticker: str, limit: int = 30) -> dict:
    """⑤ 심층 분석 칸: 이 회사가 나오는 장표(직접) + 같은 섹터 장표. 거시 장표 중 이 회사에 닿는다고 Gemini 가 이은 것도 직접에."""
    from app.modules.finance.store import norm_ticker
    tk = norm_ticker(ticker)
    dz = _dossier_map()
    sector = (dz.get(tk) or {}).get("sector")
    rows = [_row(r, dz) for r in _q(f"SELECT {_COLS} FROM yt_charts c JOIN yt_notes n ON n.id = c.note_id WHERE c.state = '완료' "
                                    "ORDER BY COALESCE(json_extract(n.data, '$.published'), c.done_at) DESC LIMIT 1500")]
    direct = [x for x in rows if any(l["ticker"] == tk and l["how"] == "직접" for l in x["dossiers"]) or tk in x["tickers"]]
    same = [x for x in rows if x not in direct and x.get("scope") in ("섹터", "종목") and sector and sector in x["sectors"]]
    return {"ticker": tk, "sector": sector, "direct": direct[:limit], "sector_charts": same[:limit]}


def brief(c: dict) -> dict:
    """MCP·dossier_facts 용 짧은 모양."""
    inv = c.get("invest") or {}
    return {"id": c["id"], "video": c.get("video_title_ko") or c.get("video_title"), "channel": c.get("channel"), "published": c.get("published"),
            "at": c.get("hms"), "url": c.get("watch_at"), "title": c.get("title"), "scope": c.get("scope"), "theme": c.get("theme"),
            "what": c.get("what"), "reading": c.get("reading"), "said": c.get("said"), "meaning": inv.get("meaning"), "chain": inv.get("chain"),
            "check": inv.get("check"), "counter": inv.get("counter"), "tickers": c.get("tickers"), "sectors": c.get("sectors"),
            "macro": c.get("macro"), "as_of": c.get("as_of"), "source": c.get("source"),
            "dossiers": [f"{l['ticker']}({l['how']})" for l in c.get("dossiers") or []]}


def note_charts(nid: int) -> dict:
    r = listing(note_id=nid, include_not=True, limit=60)
    return {"items": r["items"], "scan": scan_state(nid)}


# ---------------------------------------------------------------- 병철이 고치기 · 넣기 · 지우기

def add_manual(nid: int, t: Any, note: Optional[str] = None, by: str = "byeong") -> dict:
    """'이 시각의 장표도 읽어 줘' — 영상 시각(mm:ss·초)."""
    r = S.get(nid, full=False)
    sec = S._secs_of(t)
    if sec is None or sec < 0:
        raise ChartError("시각은 12:34 · 1:02:03 · 초(숫자) 모양으로")
    if r.get("duration_min") and sec > r["duration_min"] * 60 + 5:
        raise ChartError(f"영상 길이({round(r['duration_min'])}분)보다 뒤입니다")
    old = _q("SELECT id FROM yt_charts WHERE note_id = ? AND ABS(t - ?) <= 2", (nid, sec))
    if old:
        return redo(old[0]["id"])
    cid = _x("INSERT INTO yt_charts (note_id, video_id, t, hint_said, added_by) VALUES (?,?,?,?,?)", (nid, r["video_id"], sec, (note or "")[:800] or None, by))
    return get(cid)


EDITABLE = ("title", "scope", "theme", "sectors", "tickers", "what", "reading")


def patch(cid: int, fields: dict) -> dict:
    c = get(cid)
    edited = c.get("edited") or {}
    sets, vals = [], []
    for k, v in fields.items():
        if k not in EDITABLE or v is None:
            continue
        if k == "scope" and v not in SCOPES:
            raise ChartError(f"범위는 {SCOPES} 중 하나")
        if k == "theme" and v not in THEMES:
            raise ChartError(f"주제는 {THEMES} 중 하나")
        if k in ("sectors", "tickers"):
            v = [str(x).strip().upper() if k == "tickers" else str(x).strip() for x in (v if isinstance(v, list) else str(v).split(",")) if str(x).strip()]
            v = json.dumps(v, ensure_ascii=False)
        sets.append(f"{k} = ?"); vals.append(v)
        edited[k] = _now()
    if sets:
        _x(f"UPDATE yt_charts SET {', '.join(sets)}, edited = ?, updated_at = ? WHERE id = ?", (*vals, json.dumps(edited), _now(), cid))
    return get(cid)


def redo(cid: int) -> dict:
    _x("UPDATE yt_charts SET state = '대기', tries = 0, next_try = NULL, error = NULL, updated_at = ? WHERE id = ?", (_now(), cid))
    return get(cid)


def delete(cid: int) -> None:
    c = get(cid)
    if c.get("image"):
        (CHART_DIR / c["image"]).unlink(missing_ok=True)
    _x("DELETE FROM yt_charts WHERE id = ?", (cid,))


def image_path(cid: int) -> Path:
    r = _q("SELECT image FROM yt_charts WHERE id = ?", (cid,))
    if not r or not r[0]["image"]:
        raise S.YtNotFound("그림이 없습니다")
    p = CHART_DIR / r[0]["image"]
    if not p.exists():
        raise S.YtNotFound("그림 파일이 없습니다")
    return p


def delete_note(nid: int) -> None:
    """영상 요약을 지울 때 함께."""
    for r in _q("SELECT image FROM yt_charts WHERE note_id = ?", (nid,)):
        if r["image"]:
            (CHART_DIR / r["image"]).unlink(missing_ok=True)
    _x("DELETE FROM yt_charts WHERE note_id = ?", (nid,))
    _x("DELETE FROM yt_chart_scans WHERE note_id = ?", (nid,))


def reset_running() -> None:
    _x("UPDATE yt_charts SET state = '대기' WHERE state = '도는 중'")
    _x("UPDATE yt_chart_scans SET state = '대기' WHERE state = '도는 중'")
