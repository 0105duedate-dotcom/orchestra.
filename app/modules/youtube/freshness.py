"""신선도 게이트 (v59 Step 2, 우선 채널 영상만).

우선 채널(위폴·김단테·모건스탠리·골드만삭스)에서 들어온 영상을 돈 드는 길(Vertex·유료 키)로 보기 전에 두 가지를 거른다.
  1) 너무 오래된 영상 — 올린 지 24시간이 넘으면 건너뜀. 월요일에는 72시간(금·토·일 주말 영상까지).
  2) 이미 요약한 영상 — 같은 video_id 가 다른 줄에서 이미 '완료'면 건너뜀.
건너뛴 까닭은 근거 카드의 헬스 로그(health_log, level 'discard')에 남는다.
올린 때를 모르면(영상 페이지를 못 읽음) 막지 않는다 — 놓치는 쪽보다 한 번 더 보는 쪽이 낫다.
올린 날만 있고 시각이 없으면(예: '2026-11-30') 그날 23:59:59 로 본다(넉넉하게 — 미국 날짜와 한국 날짜가 하루 어긋날 수 있음).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

SOURCE = "youtube.freshness"
WEEKDAY_H = 24
MONDAY_H = 72


def window_hours(now: Optional[datetime] = None) -> int:
    now = now or datetime.now()
    return MONDAY_H if now.weekday() == 0 else WEEKDAY_H


def parse_published(s) -> Optional[datetime]:
    """'2026-11-30' · '2026-11-30T05:12:00-08:00' · '2026-11-30 05:12:00' → 이 컴퓨터 시각(시간대 없는 datetime). 못 읽으면 None."""
    if not s:
        return None
    if isinstance(s, datetime):
        dt = s
    else:
        txt = str(s).strip().replace("Z", "+00:00")
        if len(txt) == 10:
            try:
                return datetime.strptime(txt, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
            except ValueError:
                return None
        try:
            dt = datetime.fromisoformat(txt)
        except ValueError:
            return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def age_hours(published, now: Optional[datetime] = None) -> Optional[float]:
    dt = parse_published(published)
    if dt is None:
        return None
    return round(((now or datetime.now()) - dt).total_seconds() / 3600, 1)


def already_done(video_id: str, note_id: Optional[int] = None) -> Optional[int]:
    """같은 영상이 다른 줄에서 이미 요약 '완료'면 그 번호."""
    from app.modules.youtube import store as S
    rows = S._q("SELECT id FROM yt_notes WHERE video_id = ? AND state = '완료' AND id != ? ORDER BY id LIMIT 1",
                (video_id, int(note_id or -1)))
    return rows[0]["id"] if rows else None


def check(video_id: str, published=None, note_id: Optional[int] = None, now: Optional[datetime] = None,
          channel: Optional[str] = None, log: bool = True) -> tuple[bool, str]:
    """→ (봐도 됨, 건너뛰는 까닭). 건너뛰면 health_log 에 discard 로 남김."""
    now = now or datetime.now()
    reason = ""
    try:
        dup = already_done(video_id, note_id)
    except Exception:   # noqa: BLE001 — 표를 못 읽으면 중복 검사만 건너뜀
        dup = None
    if dup:
        reason = f"이미 처리한 영상 (#{dup}) — 건너뜀"
    else:
        age, win = age_hours(published, now), window_hours(now)
        if age is not None and age > win:
            reason = (f"신선도 게이트: 올린 지 {age:g}시간 — {win}시간 넘은 영상은 건너뜀"
                      + (" (월요일은 주말 영상까지 72시간)" if win == MONDAY_H else ""))
    if not reason:
        return True, ""
    if log:
        from app.modules.evidence import store as E
        E.log_health(SOURCE, "discard", reason, {"video_id": video_id, "note_id": note_id, "published": str(published or ""),
                                                 "channel": channel})
    return False, reason
