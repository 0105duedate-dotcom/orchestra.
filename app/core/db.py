"""SQLite 연결과 스키마.

스키마 버전은 PRAGMA user_version 에 기록한다.
스키마를 바꿀 때는 SCHEMA_VERSION 을 올리고 MIGRATIONS 에 함수를 추가한다.
"""
import os
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"
# 테스트할 때 ORCHESTRA_DB 환경변수로 다른 DB 파일을 쓸 수 있다.
DB_PATH = Path(os.environ.get("ORCHESTRA_DB") or DATA_DIR / "orchestra.db")
BACKUP_DIR = DB_PATH.parent / "backups"

WHO_VALUES = ("byeong", "claude", "meta")
KIND_VALUES = ("질문", "제안", "결정", "반박", "메모", "결론", "수집")

SCHEMA_VERSION = 22

# 문제 정의 모듈(5단계)
PROBLEM_STATUS = ("후보", "보류", "채택", "기각")
GRADE_VALUES = ("○", "△", "✕")
# 보험가능성 다섯 요건: (키, 화면 이름)
INSURABILITY_CRITERIA = (
    ("homogeneous", "다수의 동질적 위험"),
    ("fortuitous", "우연성"),
    ("measurable", "측정 가능성"),
    ("non_catastrophic", "비파국성"),
    ("affordable", "보험료 감당 가능성"),
)


def _in_list(values: tuple) -> str:
    return ", ".join(f"'{v}'" for v in values)


def notes_ddl(table: str = "notes") -> str:
    return f"""
CREATE TABLE {table} (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    who         TEXT NOT NULL CHECK (who IN ({_in_list(WHO_VALUES)})),
    kind        TEXT NOT NULL CHECK (kind IN ({_in_list(KIND_VALUES)})),
    stage       TEXT,
    body        TEXT NOT NULL CHECK (length(trim(body)) > 0),
    basis       TEXT,
    replies_to  INTEGER REFERENCES notes(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""


def get_conn(db_path: Path | None = None) -> sqlite3.Connection:
    db_path = db_path or DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# ---------------------------------------------------------------- migrations

def _migrate_to_2(conn: sqlite3.Connection) -> None:
    """kind 에 '결론', '수집' 추가. SQLite 는 CHECK 를 수정할 수 없어 테이블을 다시 만든다."""
    cols = "id, who, kind, stage, body, basis, replies_to, created_at"
    conn.execute(notes_ddl("notes_new"))
    conn.execute(f"INSERT INTO notes_new ({cols}) SELECT {cols} FROM notes")
    # AUTOINCREMENT 카운터를 그대로 이어받아 삭제된 id 가 재사용되지 않게 한다.
    seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'notes'").fetchone()
    conn.execute("DROP TABLE notes")
    conn.execute("ALTER TABLE notes_new RENAME TO notes")
    if seq is not None:
        conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'notes'", (seq[0],))


def _migrate_to_3(conn: sqlite3.Connection) -> None:
    """5단계 문제 정의 모듈: problems, insurability 테이블 추가. 기존 notes 는 건드리지 않는다."""
    conn.execute(f"""
CREATE TABLE IF NOT EXISTS problems (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT NOT NULL CHECK (length(trim(title)) > 0),
    victim          TEXT,   -- 누가 피해를 입나
    loss            TEXT,   -- 무엇을 잃나
    freq_severity   TEXT,   -- 빈도·심도 메모
    cost_bearer     TEXT,   -- 지금 누가 비용을 부담하나
    why_unsolved    TEXT,   -- 왜 시장이 안 풀었나
    sources         TEXT NOT NULL DEFAULT '[]',  -- 출처 링크 목록 (JSON 배열)
    status          TEXT NOT NULL DEFAULT '후보' CHECK (status IN ({_in_list(PROBLEM_STATUS)})),
    created_by      TEXT NOT NULL CHECK (created_by IN ({_in_list(WHO_VALUES)})),
    decision_note_id INTEGER REFERENCES notes(id),  -- 마지막 결정 기록
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)""")
    keys = _in_list(tuple(k for k, _ in INSURABILITY_CRITERIA))
    conn.execute(f"""
CREATE TABLE IF NOT EXISTS insurability (
    problem_id  INTEGER NOT NULL REFERENCES problems(id),
    criterion   TEXT NOT NULL CHECK (criterion IN ({keys})),
    grade       TEXT NOT NULL CHECK (grade IN ({_in_list(GRADE_VALUES)})),
    memo        TEXT,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (problem_id, criterion)
)""")


# 레퍼런스 모듈 주제. Meta 엑셀이 이 넷으로 나눠 온다 (다른 값도 저장은 된다).
REF_TOPICS = ("영화", "철학", "음악", "책")

# 레퍼런스 모듈 기본 분류축: (이름, 적는 법 힌트). 화면에서 바꾸고 더할 수 있다.
DEFAULT_REF_AXES = (
    ("여백 비중", "넓음 / 보통 / 좁음 — 화면에서 비어 있는 면적"),
    ("정보 밀도", "낮음 / 보통 / 높음 — 글자·요소가 얼마나 빽빽한지"),
    ("서체 성격", "명조 / 고딕 / 손글씨 / 세리프 영문 등, 굵기와 크기 대비"),
    ("색 대비", "약함 / 보통 / 강함, 주조색과 강조색"),
    ("색감", "따뜻함·차가움·무채색·필름톤 등"),
    ("구획 방식", "단 나눔, 격자, 여백으로 나눔, 사진 위 글자 등"),
    ("위계 처리", "제목·본문·보조 정보를 어떻게 구분하는지"),
    ("정서", "고요함, 그리움, 따뜻함 등 받는 느낌"),
)


def _migrate_to_4(conn: sqlite3.Connection) -> None:
    """레퍼런스 모듈: 게시물 이미지(사본) + 설명 + 주제를 한 줄로 묶어 저장. 기존 테이블은 건드리지 않는다."""
    conn.execute("""
CREATE TABLE IF NOT EXISTS ref_axes (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    label   TEXT NOT NULL UNIQUE CHECK (length(trim(label)) > 0),
    hint    TEXT,
    sort    INTEGER NOT NULL DEFAULT 0,
    active  INTEGER NOT NULL DEFAULT 1   -- 지운 축은 숨기기만 한다 (예전 값 보존)
)""")
    conn.execute(f"""
CREATE TABLE IF NOT EXISTS refs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    topic           TEXT,                   -- 영화 / 철학 / 음악 / 책 (그 밖의 값도 허용)
    title           TEXT,                   -- 작품·사상가·곡·책 이름 (있으면)
    image_file      TEXT,                   -- data/references/ 안의 파일 이름 (이미지가 없으면 NULL)
    image_sha256    TEXT UNIQUE,            -- 같은 이미지 중복 방지
    image_mime      TEXT,
    permalink       TEXT,                   -- 인스타그램 원본 링크
    author          TEXT,                   -- 게시자 ID
    caption         TEXT,                   -- 게시물 원문 캡션(선택)
    note            TEXT,                   -- 병철 메모: 왜 좋았나
    description     TEXT,                   -- 이미지·게시물 설명(자연어). 검색은 이 글로 한다
    axes            TEXT NOT NULL DEFAULT '{{}}',  -- {{축 id: 값}} JSON
    described_by    TEXT CHECK (described_by IN ({_in_list(WHO_VALUES)})),
    described_at    TEXT,
    source          TEXT NOT NULL DEFAULT 'upload' CHECK (source IN ('upload', 'excel')),
    source_file     TEXT,                   -- 엑셀에서 왔으면 파일 이름
    created_by      TEXT NOT NULL CHECK (created_by IN ({_in_list(WHO_VALUES)})),
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)""")
    conn.execute("CREATE INDEX IF NOT EXISTS refs_topic ON refs(topic)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS refs_permalink ON refs(permalink) WHERE permalink IS NOT NULL")
    if conn.execute("SELECT COUNT(*) FROM ref_axes").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO ref_axes (label, hint, sort) VALUES (?, ?, ?)",
            [(label, hint, i) for i, (label, hint) in enumerate(DEFAULT_REF_AXES)],
        )


def _migrate_to_5(conn: sqlite3.Connection) -> None:
    """레퍼런스 출처(source)에 'json' 추가. CHECK 는 고칠 수 없어 refs 를 다시 만든다(데이터·id 그대로)."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'refs'").fetchone()[0]
    old = "CHECK (source IN ('upload', 'excel'))"
    if old not in sql:
        return  # 이미 바뀐 모양
    new_sql = sql.replace(old, "CHECK (source IN ('upload', 'excel', 'json'))")
    new_sql = re.sub(r"CREATE TABLE (IF NOT EXISTS )?refs", "CREATE TABLE refs_new", new_sql, count=1)
    cols = ", ".join(r[1] for r in conn.execute("PRAGMA table_info(refs)"))
    seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'refs'").fetchone()
    conn.execute(new_sql)
    conn.execute(f"INSERT INTO refs_new ({cols}) SELECT {cols} FROM refs")
    conn.execute("DROP TABLE refs")
    conn.execute("ALTER TABLE refs_new RENAME TO refs")
    if seq is not None:
        conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'refs'", (seq[0],))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS refs_permalink ON refs(permalink) WHERE permalink IS NOT NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS refs_topic ON refs(topic)")


def _migrate_to_6(conn: sqlite3.Connection) -> None:
    """레퍼런스를 '디자인'과 '내용' 두 겹으로 나눠 저장하고, 게시물끼리의 연결(ref_links)을 둔다.

    기존 열은 그대로 두고 열만 더한다(ALTER TABLE ADD COLUMN — 기존 데이터에 영향 없음).
    """
    have = {r[1] for r in conn.execute("PRAGMA table_info(refs)")}
    for col, ddl in (
        ("design_desc", "TEXT"),                         # 디자인 설명 (구성·서체·색·여백)
        ("content_desc", "TEXT"),                        # 내용 설명 (무엇을 말하는 게시물인지)
        ("keywords", "TEXT NOT NULL DEFAULT '[]'"),      # 내용 키워드 JSON 배열
        ("rank", "INTEGER"),                             # 가장 최근 묶음에서의 인기 순위 (1이 가장 인기)
        ("popularity", "TEXT"),                          # 좋아요 수 등 인기 지표 (자유 형식)
        ("batch", "TEXT"),                               # 처음 들어온 수집 묶음 (예: 2026-09-25)
        ("last_batch", "TEXT"),                          # 가장 최근에 다시 보인 묶음
        ("seen_count", "INTEGER NOT NULL DEFAULT 1"),    # 몇 번의 묶음에 인기 게시물로 올라왔나
    ):
        if col not in have:
            conn.execute(f"ALTER TABLE refs ADD COLUMN {col} {ddl}")
    conn.execute(f"""
CREATE TABLE IF NOT EXISTS ref_links (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    a           INTEGER NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    b           INTEGER NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('design', 'content', 'insight')),
    score       REAL NOT NULL DEFAULT 0,     -- 0~1, 클수록 가깝다 (insight 는 사람이 매긴 강도)
    reason      TEXT,                        -- 왜 연결되는지 (insight 는 필수)
    created_by  TEXT NOT NULL CHECK (created_by IN ({_in_list(WHO_VALUES)})),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    CHECK (a < b),
    UNIQUE (a, b, kind)
)""")
    conn.execute("CREATE INDEX IF NOT EXISTS ref_links_b ON ref_links(b, kind)")
    conn.execute("CREATE INDEX IF NOT EXISTS refs_batch ON refs(batch)")


def _migrate_to_7(conn: sqlite3.Connection) -> None:
    """금융 모듈(6단계): 시계열·분기 실적·가이던스·기업 관계·설정. 기존 테이블은 건드리지 않는다."""
    # executescript 는 진행 중인 트랜잭션을 먼저 확정해 버리므로, 문장을 하나씩 실행한다.
    ddl = f"""
CREATE TABLE IF NOT EXISTS fin_series (
    series_id   TEXT PRIMARY KEY,           -- FRED 코드(CPIAUCSL) 또는 가격 코드(price:XLK)
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('macro', 'price')),
    unit        TEXT,
    source      TEXT NOT NULL,              -- FRED / Stooq / 파일
    updated_at  TEXT
);
CREATE TABLE IF NOT EXISTS fin_obs (
    series_id   TEXT NOT NULL REFERENCES fin_series(series_id) ON DELETE CASCADE,
    date        TEXT NOT NULL,              -- YYYY-MM-01 (월 단위)
    value       REAL NOT NULL,
    PRIMARY KEY (series_id, date)
);
CREATE TABLE IF NOT EXISTS fin_companies (
    ticker      TEXT PRIMARY KEY,
    cik         TEXT,
    name        TEXT,
    sector      TEXT,                       -- 섹터 ETF 코드 (XLK 등)
    updated_at  TEXT
);
CREATE TABLE IF NOT EXISTS fin_quarters (
    ticker      TEXT NOT NULL REFERENCES fin_companies(ticker) ON DELETE CASCADE,
    metric      TEXT NOT NULL,              -- revenue / gross_profit / op_income / net_income / capex / ocf / inventory / rnd
    period_end  TEXT NOT NULL,              -- 분기 마지막 날
    fy          INTEGER,
    fp          TEXT,                       -- Q1~Q4
    value       REAL NOT NULL,
    derived     INTEGER NOT NULL DEFAULT 0, -- 1 = 누적값·연간값에서 빼서 복원한 분기
    PRIMARY KEY (ticker, metric, period_end)
);
CREATE TABLE IF NOT EXISTS fin_guidance (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker      TEXT NOT NULL,
    period_end  TEXT,                       -- 가이던스가 가리키는 분기 마지막 날 (알면)
    period_label TEXT,                      -- 예: FY26 Q3
    metric      TEXT,                       -- revenue 등 (숫자로 비교할 때)
    low         REAL,
    high        REAL,
    text        TEXT NOT NULL,              -- 병철이 붙여 넣은 원문
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS fin_edges (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    src         TEXT NOT NULL,              -- 출발 티커
    dst         TEXT NOT NULL,              -- 도착 티커
    kind        TEXT NOT NULL CHECK (kind IN ('고객', '공급', '경쟁', '파트너', '합작')),
    source_url  TEXT,
    section     TEXT,                       -- 공시의 어느 부분인지 (예: 10-K Item 1A, 고객 집중도)
    confidence  TEXT NOT NULL CHECK (confidence IN ('공시', '추정')),
    as_of       TEXT,                       -- 기준 시점
    status      TEXT NOT NULL DEFAULT '후보' CHECK (status IN ('후보', '채택', '기각')),
    note        TEXT,
    created_by  TEXT NOT NULL CHECK (created_by IN ({_in_list(WHO_VALUES)})),
    decision_note_id INTEGER REFERENCES notes(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    CHECK (src != dst)
);
CREATE TABLE IF NOT EXISTS fin_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,              -- JSON
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""
    for stmt in ddl.split(";\n"):
        if stmt.strip():
            conn.execute(stmt)


def _migrate_to_8(conn: sqlite3.Connection) -> None:
    """레퍼런스에 '글'(웹에서 읽은 인문학·철학 글)과 내용 주제 색인, 저장한 조합을 더한다.

    - refs.medium: 게시물(인스타그램) / 글(웹 글). refs.site: 글이 실린 곳 (예: Aeon)
    - refs.source 에 'web' 추가 — CHECK 는 고칠 수 없어 refs 를 다시 만든다(데이터·id 그대로)
    - ref_themes: 내용 주제(색인 항목). parent_id 로 큰 주제 아래 작은 주제를 둘 수 있다
    - ref_theme_items: 어떤 게시물·글이 어떤 주제에 속하는지 + 이유
    - ref_combos / ref_combo_items / ref_combo_themes: 저장한 조합(종합 설명 + 구성품마다 맡은 역할)
    """
    have = {r[1] for r in conn.execute("PRAGMA table_info(refs)")}
    if "medium" not in have:
        conn.execute("ALTER TABLE refs ADD COLUMN medium TEXT NOT NULL DEFAULT '게시물' CHECK (medium IN ('게시물', '글'))")
    if "site" not in have:
        conn.execute("ALTER TABLE refs ADD COLUMN site TEXT")
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'refs'").fetchone()[0]
    old = "CHECK (source IN ('upload', 'excel', 'json'))"
    if old in sql:
        new_sql = sql.replace(old, "CHECK (source IN ('upload', 'excel', 'json', 'web'))")
        new_sql = re.sub(r"CREATE TABLE (IF NOT EXISTS )?\"?refs\"?", "CREATE TABLE refs_new", new_sql, count=1)
        cols = ", ".join(r[1] for r in conn.execute("PRAGMA table_info(refs)"))
        seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'refs'").fetchone()
        conn.execute(new_sql)
        conn.execute(f"INSERT INTO refs_new ({cols}) SELECT {cols} FROM refs")
        conn.execute("DROP TABLE refs")
        conn.execute("ALTER TABLE refs_new RENAME TO refs")
        if seq is not None:
            conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'refs'", (seq[0],))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS refs_permalink ON refs(permalink) WHERE permalink IS NOT NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS refs_topic ON refs(topic)")
    conn.execute("CREATE INDEX IF NOT EXISTS refs_batch ON refs(batch)")
    who = _in_list(WHO_VALUES)
    ddl = f"""
CREATE TABLE IF NOT EXISTS ref_themes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0),   -- 예: 기억과 시간, 고독의 쓸모
    description TEXT,                                                  -- 이 주제가 무엇을 묻는지 한두 문장
    parent_id   INTEGER REFERENCES ref_themes(id) ON DELETE SET NULL,  -- 큰 주제 (없으면 맨 위)
    created_by  TEXT NOT NULL CHECK (created_by IN ({who})),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS ref_theme_items (
    theme_id    INTEGER NOT NULL REFERENCES ref_themes(id) ON DELETE CASCADE,
    ref_id      INTEGER NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    reason      TEXT,                          -- 왜 이 주제에 속하는지
    weight      REAL NOT NULL DEFAULT 1,       -- 1 = 중심 주제, 0.5 = 곁가지
    created_by  TEXT NOT NULL CHECK (created_by IN ({who})),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (theme_id, ref_id)
);
CREATE INDEX IF NOT EXISTS ref_theme_items_ref ON ref_theme_items(ref_id);
CREATE TABLE IF NOT EXISTS ref_combos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL CHECK (length(trim(title)) > 0),
    synthesis   TEXT,                          -- 종합 설명: 이것들을 엮으면 무슨 이야기가 되나
    angle       TEXT,                          -- 글쓰기 방향 (첫 문장·구성 제안)
    status      TEXT NOT NULL DEFAULT '후보' CHECK (status IN ('후보', '채택', '보관')),
    created_by  TEXT NOT NULL CHECK (created_by IN ({who})),
    decision_note_id INTEGER REFERENCES notes(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS ref_combo_items (
    combo_id    INTEGER NOT NULL REFERENCES ref_combos(id) ON DELETE CASCADE,
    ref_id      INTEGER NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    role        TEXT,                          -- 구성품 설명: 이 조합에서 이것이 맡는 역할
    sort        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (combo_id, ref_id)
);
CREATE TABLE IF NOT EXISTS ref_combo_themes (
    combo_id    INTEGER NOT NULL REFERENCES ref_combos(id) ON DELETE CASCADE,
    theme_id    INTEGER NOT NULL REFERENCES ref_themes(id) ON DELETE CASCADE,
    PRIMARY KEY (combo_id, theme_id)
);
"""
    for stmt in ddl.split(";\n"):
        if stmt.strip():
            conn.execute(stmt)


def _migrate_to_9(conn: sqlite3.Connection) -> None:
    """금융: 애널리스트·기관 견해(fin_views). Claude 가 커넥터·웹 검색으로 읽고 요약해 넣는다."""
    conn.execute(f"""
CREATE TABLE IF NOT EXISTS fin_views (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    scope       TEXT NOT NULL CHECK (scope IN ('거시', '섹터', '기업')),
    target      TEXT NOT NULL,              -- 거시: 주제(물가·금리·미국 경기 등) / 섹터: XLK / 기업: NVDA
    house       TEXT,                       -- 기관 (예: IMF, 연준, Goldman Sachs, 삼성증권)
    analyst     TEXT,                       -- 사람 이름 (있으면)
    stance      TEXT CHECK (stance IN ('긍정', '중립', '부정', '혼합')),
    horizon     TEXT,                       -- 기간 (예: 12개월, 2027년)
    summary     TEXT NOT NULL CHECK (length(trim(summary)) > 0),  -- Claude 가 쓴 요약
    key_numbers TEXT,                       -- 목표가·전망치 등 숫자 한 줄
    source      TEXT,                       -- 어디서 봤나 (Bigdata.com, Pinegap, 웹 검색 등)
    url         TEXT,
    as_of       TEXT,                       -- 견해가 나온 날 YYYY-MM-DD
    created_by  TEXT NOT NULL CHECK (created_by IN ({_in_list(WHO_VALUES)})),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)""")
    conn.execute("CREATE INDEX IF NOT EXISTS fin_views_target ON fin_views(scope, target)")


def _migrate_to_10(conn: sqlite3.Connection) -> None:
    """금융: 실적 발표 단위(회계연도·분기) 표 fin_reports + Alpha Vantage 응답 보관 fin_av_cache.

    한 줄 = 회사가 한 번 발표한 분기 실적. 발표 수치(SEC 원본)와 컨센서스(Alpha Vantage)를 따로 둔다.
    """
    conn.execute("""
CREATE TABLE IF NOT EXISTS fin_reports (
    ticker        TEXT NOT NULL,
    fy            INTEGER NOT NULL,             -- 회사가 쓰는 회계연도 (NVDA FY2027 = 2026-02 ~ 2027-01)
    fq            INTEGER NOT NULL CHECK (fq BETWEEN 1 AND 4),
    status        TEXT NOT NULL DEFAULT '발표' CHECK (status IN ('발표', '예정')),
    period_start  TEXT,
    period_end    TEXT,                         -- 분기 마지막 날 (예정 분기는 대략)
    announce_date TEXT,                         -- 실적발표일 (미국 동부 시각 기준 날짜)
    announce_time TEXT,                         -- 장전 / 장중 / 장후
    announce_src  TEXT,                         -- SEC 8-K 2.02 / Alpha Vantage / 10-Q 제출일
    form          TEXT,                         -- 10-Q / 10-K
    accn          TEXT,                         -- SEC 접수번호 (원본 서류)
    filed         TEXT,                         -- 10-Q·10-K 제출일
    revenue       REAL, gross_profit REAL, op_income REAL, net_income REAL,
    eps_gaap      REAL,                         -- 희석 주당순이익 (회계기준, 발표 당시 주식 수)
    diluted_shares REAL,
    split_factor  REAL NOT NULL DEFAULT 1,      -- 뒤에 있었던 주식분할 배수 (eps_gaap / split_factor = 지금 주식 수 기준)
    derived       TEXT,                         -- 연간−9개월로 만든 값들 (쉼표)
    rev_tag       TEXT,                         -- 매출에 쓴 US-GAAP 태그
    notes         TEXT,                         -- 계산 메모 (회계연도 표기 보정·주식분할·10-Q 대기 등)
    eps_adj       REAL,                         -- 조정 EPS (회사 발표·컨센서스와 같은 기준, Alpha Vantage)
    eps_est       REAL, eps_est_n INTEGER,      -- EPS 컨센서스 (평균, 애널리스트 수)
    rev_est       REAL, rev_est_n INTEGER,      -- 매출 컨센서스
    checks        TEXT,                         -- 검증 결과 JSON
    verdict       TEXT,                         -- 두 출처 일치 / 정의 차이 / 확인 필요 / 대조 전
    updated_at    TEXT,
    PRIMARY KEY (ticker, fy, fq)
)""")
    conn.execute("CREATE INDEX IF NOT EXISTS fin_reports_end ON fin_reports(ticker, period_end)")
    conn.execute("""
CREATE TABLE IF NOT EXISTS fin_av_cache (
    ticker      TEXT NOT NULL,                  -- 달력처럼 여러 회사를 한 번에 받는 것은 '*'
    fn          TEXT NOT NULL,                  -- EARNINGS / EARNINGS_ESTIMATES / INCOME_STATEMENT / EARNINGS_CALENDAR
    fetched_at  TEXT NOT NULL,
    body        TEXT NOT NULL,
    PRIMARY KEY (ticker, fn)
)""")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(fin_companies)")}
    for col in ("fye", "indexes", "reports_at"):
        if col not in cols:
            conn.execute(f"ALTER TABLE fin_companies ADD COLUMN {col} TEXT")


def _migrate_to_11(conn: sqlite3.Connection) -> None:
    """금융 실적 표: 매출 태그 후보들(rev_alts) · SEC 원본이 없을 때 임시로 보여 줄 Alpha Vantage 값(prov)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(fin_reports)")}
    for col in ("rev_alts", "prov"):
        if col not in cols:
            conn.execute(f"ALTER TABLE fin_reports ADD COLUMN {col} TEXT")


def _migrate_to_12(conn: sqlite3.Connection) -> None:
    """금융: 앞으로의 컨센서스(fin_estimates — 지난 분기 컨센서스는 두지 않는다) · 기업 관계 탐구 기록(fin_edge_research)."""
    conn.execute("""
CREATE TABLE IF NOT EXISTS fin_estimates (
    ticker      TEXT NOT NULL,
    horizon     TEXT NOT NULL CHECK (horizon IN ('분기', '연간')),
    period_end  TEXT NOT NULL,                  -- 추정 대상 기간의 끝 (Alpha Vantage 기준, 월말로 맞춘 날짜)
    fy          INTEGER,                        -- 회사 회계연도
    fq          INTEGER,                        -- 분기 추정이면 1~4
    stage       TEXT,                           -- 다음 분기 / 이번 회계연도(진행 중) / 다음 회계연도
    eps_avg REAL, eps_high REAL, eps_low REAL, eps_n INTEGER,
    eps_avg_30d REAL, eps_avg_90d REAL,         -- 30일·90일 전 평균 (추정이 올라가는지 내려가는지)
    eps_up_30d INTEGER, eps_down_30d INTEGER,   -- 최근 30일 올린·내린 애널리스트 수
    rev_avg REAL, rev_high REAL, rev_low REAL, rev_n INTEGER,
    announce_date TEXT, announce_time TEXT,     -- 분기 추정이면 발표 예정일
    as_of       TEXT NOT NULL,                  -- 받은 때
    PRIMARY KEY (ticker, horizon, period_end)
)""")
    conn.execute(f"""
CREATE TABLE IF NOT EXISTS fin_edge_research (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker      TEXT NOT NULL,                  -- 조사한 회사
    found       INTEGER NOT NULL DEFAULT 0,     -- 새로 올린 관계 후보 수
    summary     TEXT NOT NULL,                  -- 무엇을 찾아봤고 무엇이 나왔나
    sources     TEXT,                           -- 본 곳 (커넥터·검색어·문서)
    created_by  TEXT NOT NULL CHECK (created_by IN ({_in_list(WHO_VALUES)})),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)""")
    conn.execute("CREATE INDEX IF NOT EXISTS fin_edge_research_t ON fin_edge_research(ticker, created_at)")
    conn.execute("DELETE FROM fin_reports WHERE status = '예정'")  # 앞으로의 추정은 fin_estimates 로 옮김
    conn.execute("UPDATE fin_reports SET eps_adj = NULL, eps_est = NULL, eps_est_n = NULL, rev_est = NULL, rev_est_n = NULL")


EDGE_KINDS_V13 = ("공급", "경쟁", "파트너", "합작", "투자")


def _migrate_to_13(conn: sqlite3.Connection) -> None:
    """기업 관계를 선명하게: 화살표 = 물건·돈이 흐르는 쪽, '무엇을'(item) 칸, 회사 이름 표(fin_names).

    옛 규칙은 'src 에게 dst 가 무엇인가'였다 (NVDA→MU 공급 = MU 가 NVDA 에 공급, NVDA→MSFT 고객 = MSFT 가 NVDA 의 고객).
    새 규칙: 공급 = src 가 dst 에 item 을 판다 (MU→NVDA 공급, item='HBM 메모리'). 옛 '고객'은 방향 그대로 '공급'이 되고,
    옛 '공급'은 두 끝을 바꾼다. 경쟁·파트너·합작은 방향이 없는 관계, 투자 = src 가 dst 의 주식을 산다(워런트 포함).
    """
    conn.execute(f"""
CREATE TABLE fin_edges_v13 (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    src         TEXT NOT NULL,              -- 공급·투자: 파는 쪽·돈 내는 쪽 / 경쟁·파트너·합작: 방향 없음
    dst         TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ({_in_list(EDGE_KINDS_V13)})),
    item        TEXT,                       -- 무엇을: 공급 제품·서비스 / 경쟁 분야 / 제휴 내용 / 투자 규모
    source_url  TEXT,
    section     TEXT,                       -- 공시의 어느 부분인지 (예: 10-K Item 1, 고객 집중도)
    confidence  TEXT NOT NULL CHECK (confidence IN ('공시', '추정')),
    as_of       TEXT,                       -- 기준 시점
    status      TEXT NOT NULL DEFAULT '후보' CHECK (status IN ('후보', '채택', '기각')),
    note        TEXT,
    created_by  TEXT NOT NULL CHECK (created_by IN ({_in_list(WHO_VALUES)})),
    decision_note_id INTEGER REFERENCES notes(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    CHECK (src != dst)
)""")
    conn.execute("""
INSERT INTO fin_edges_v13 (id, src, dst, kind, item, source_url, section, confidence, as_of, status, note,
                           created_by, decision_note_id, created_at, updated_at)
SELECT id,
       CASE kind WHEN '공급' THEN dst ELSE src END,
       CASE kind WHEN '공급' THEN src ELSE dst END,
       CASE kind WHEN '고객' THEN '공급' ELSE kind END,
       NULL, source_url, section, confidence, as_of, status, note, created_by, decision_note_id, created_at, updated_at
FROM fin_edges""")
    seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'fin_edges'").fetchone()
    conn.execute("DROP TABLE fin_edges")
    conn.execute("ALTER TABLE fin_edges_v13 RENAME TO fin_edges")
    if seq is not None:  # 지운 관계의 id 가 다시 쓰이지 않게
        conn.execute("UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = 'fin_edges'", (seq[0],))
    conn.execute("""
CREATE TABLE IF NOT EXISTS fin_names (
    ticker      TEXT PRIMARY KEY,           -- 관계에 나오는 회사 (관심 기업 밖 포함, 예: TSM, 005930.KS)
    name        TEXT NOT NULL,              -- 화면에 쓰는 한국어 이름
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)""")


def _migrate_to_14(conn: sqlite3.Connection) -> None:
    """관계를 입체적으로: 관계마다 '왜'(why), 두 회사 관계 요약(fin_pairs). 미국 주요 지수 일별 종가(fin_daily)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(fin_edges)")}
    if "why" not in cols:
        conn.execute("ALTER TABLE fin_edges ADD COLUMN why TEXT")   # 왜 이 관계인가 — 쉬운 말 한두 문장
    conn.execute(f"""
CREATE TABLE IF NOT EXISTS fin_pairs (
    a           TEXT NOT NULL,              -- 두 회사 (티커, a < b 로 정렬해서 한 줄)
    b           TEXT NOT NULL,
    summary     TEXT NOT NULL,              -- 두 회사가 어떻게 얽혀 있나 (예: 고객이면서 자체 칩으로 경쟁)
    created_by  TEXT NOT NULL CHECK (created_by IN ({_in_list(WHO_VALUES)})),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (a, b),
    CHECK (a < b)
)""")
    conn.execute("""
CREATE TABLE IF NOT EXISTS fin_daily (
    series_id   TEXT NOT NULL,              -- NASDAQCOM, SP500, DJIA, RUSSELL2000(IWM)
    date        TEXT NOT NULL,              -- 거래일 YYYY-MM-DD (미국 날짜)
    value       REAL NOT NULL,              -- 종가
    PRIMARY KEY (series_id, date)
)""")


PIECE_FORMS = ("에세이", "인스타")
PIECE_STATUS = ("요청", "초고", "고치는 중", "다 고침", "보관")


def _migrate_to_15(conn: sqlite3.Connection) -> None:
    """관계도 범위(S&P 500·나스닥 100 목록)와, 레퍼런스로 쓰는 초고·병철이 고친 판·문체 장부.

    - fin_universe: 관계도에 담을 회사 목록(위키백과 S&P 500 표 + 나스닥 100 ETF 보유 종목). 이름·GICS 섹터·세부 업종
    - ref_pieces: 글 한 편(에세이 / 인스타). 인스타 판은 parent_id 로 원래 에세이를 가리킨다
    - ref_piece_versions: 판마다 쓴 사람(claude / byeong)과 본문. 병철이 고친 판은 Claude 가 새 판을 쓸 때까지 한 줄을 고쳐 씀
    - ref_piece_comments: 병철이 고를 부분(quote)에 단 메모 — 무엇을 어떻게 바꾸고 싶은지
    - ref_style_rules: 문체 장부. 고친 글·메모에서 찾은 병철의 문체 규칙과 예시, 근거 수
    """
    who = _in_list(WHO_VALUES)
    ddl = f"""
CREATE TABLE IF NOT EXISTS fin_universe (
    ticker        TEXT PRIMARY KEY,         -- 미국 티커 (BRK-B 처럼 점 대신 -)
    name          TEXT,                     -- 영어 회사 이름 (위키백과·ETF 보유 종목)
    sector        TEXT,                     -- GICS 섹터 (영어). 나스닥 100 에만 있는 회사는 비어 있을 수 있음
    sub_industry  TEXT,                     -- GICS 세부 업종 (영어)
    cik           TEXT,
    indexes       TEXT NOT NULL,            -- 'S&P500', 'NDX100', 'S&P500,NDX100'
    updated_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS ref_pieces (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    combo_id          INTEGER REFERENCES ref_combos(id) ON DELETE SET NULL,   -- 어떤 조합(글감)으로 썼나
    parent_id         INTEGER REFERENCES ref_pieces(id) ON DELETE CASCADE,   -- 인스타 판이면 원래 에세이
    form              TEXT NOT NULL CHECK (form IN ({_in_list(PIECE_FORMS)})),
    title             TEXT NOT NULL CHECK (length(trim(title)) > 0),
    status            TEXT NOT NULL DEFAULT '초고' CHECK (status IN ({_in_list(PIECE_STATUS)})),
    rewrite_requested INTEGER NOT NULL DEFAULT 0,  -- 병철이 '메모대로 다시 써 줘'를 누름
    request_note      TEXT,                        -- 초고를 부탁할 때 병철이 적은 말
    created_by        TEXT NOT NULL CHECK (created_by IN ({who})),
    created_at        TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at        TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS ref_pieces_combo ON ref_pieces(combo_id);
CREATE TABLE IF NOT EXISTS ref_piece_versions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    piece_id     INTEGER NOT NULL REFERENCES ref_pieces(id) ON DELETE CASCADE,
    n            INTEGER NOT NULL,          -- 1, 2, 3 … (Claude 판과 병철 판이 번갈아)
    author       TEXT NOT NULL CHECK (author IN ('claude', 'byeong')),
    body         TEXT NOT NULL CHECK (length(trim(body)) > 0),
    note         TEXT,                      -- Claude: 무엇을 참고해 썼나 / 병철: 고친 뜻(선택)
    reviewed_at  TEXT,                      -- 병철 판: Claude 가 문체 장부로 정리한 때
    review_note  TEXT,                      -- 그때 Claude 가 적은 요약
    created_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (piece_id, n)
);
CREATE TABLE IF NOT EXISTS ref_piece_comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    piece_id    INTEGER NOT NULL REFERENCES ref_pieces(id) ON DELETE CASCADE,
    version_id  INTEGER REFERENCES ref_piece_versions(id) ON DELETE SET NULL,  -- 어느 판을 보고 단 메모인가
    quote       TEXT,                       -- 고칠 부분 (고른 글자). 없으면 글 전체에 대한 메모
    comment     TEXT NOT NULL CHECK (length(trim(comment)) > 0),
    status      TEXT NOT NULL DEFAULT '열림' CHECK (status IN ('열림', '반영', '닫힘')),
    created_by  TEXT NOT NULL CHECK (created_by IN ({who})),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS ref_style_rules (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    form            TEXT CHECK (form IS NULL OR form IN ({_in_list(PIECE_FORMS)})),  -- 비면 두 형태 공통
    category        TEXT NOT NULL,          -- 어휘 · 문장 길이 · 끝맺음 · 접속 · 구성 · 태도 · 형식 …
    rule            TEXT NOT NULL CHECK (length(trim(rule)) > 0),
    examples        TEXT NOT NULL DEFAULT '[]',   -- [{{"before": Claude 문장, "after": 병철 문장, "piece_id": n}}]
    evidence        INTEGER NOT NULL DEFAULT 1,   -- 이 규칙을 뒷받침하는 고침·메모 수
    source          TEXT NOT NULL DEFAULT '고친 글' CHECK (source IN ('고친 글', '메모', '병철이 직접')),
    status          TEXT NOT NULL DEFAULT '켜짐' CHECK (status IN ('켜짐', '꺼짐')),
    created_by      TEXT NOT NULL CHECK (created_by IN ({who})),
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""
    for stmt in ddl.split(";\n"):
        if stmt.strip():
            conn.execute(stmt)


DOSSIER_TRIGGERS = ("요청", "실적", "다시", "영상")   # v22: 영상 = 새 유튜브 영상 → 유튜브 종합 보고서 칸만


def _migrate_to_16(conn: sqlite3.Connection) -> None:
    """기업 심층 분석(병철 요청 2026-09): 병철이 채팅에서 요청한 회사를 Claude 가 철저히 분석한 보고서.

    - fin_dossiers: 분석 중인 회사 (멈춤이면 실적 뒤 자동 갱신 안 함), 비교할 동종 회사
    - fin_dossier_versions: 판 — 요청/실적/다시(v22 부터 영상도). 작성 중 → 완성. 기준 분기, 한눈에 요약, 지난 판과 달라진 것, 숫자 스냅숏(facts JSON)
    - fin_dossier_sections: 판마다 10개 칸(사업 구조·재무 흐름·업종·해자·관계·경영진·애널리스트·리스크·밸류에이션 등)
    """
    who = _in_list(WHO_VALUES)
    ddl = f"""
CREATE TABLE IF NOT EXISTS fin_dossiers (
    ticker      TEXT PRIMARY KEY,
    status      TEXT NOT NULL DEFAULT '분석 중' CHECK (status IN ('분석 중', '멈춤')),
    note        TEXT,                        -- 병철이 요청할 때 한 말 (궁금한 점)
    peers       TEXT NOT NULL DEFAULT '[]',  -- 밸류에이션·경쟁 비교에 쓸 동종 회사 티커 JSON
    created_by  TEXT NOT NULL CHECK (created_by IN ({who})),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS fin_dossier_versions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker        TEXT NOT NULL REFERENCES fin_dossiers(ticker) ON DELETE CASCADE,
    n             INTEGER NOT NULL,
    trigger       TEXT NOT NULL CHECK (trigger IN ({_in_list(DOSSIER_TRIGGERS)})),
    state         TEXT NOT NULL DEFAULT '작성 중' CHECK (state IN ('작성 중', '완성')),
    as_of_period  TEXT,                      -- 기준 분기 (예: FY2027 Q2)
    as_of_end     TEXT,                      -- 기준 분기 마지막 날
    summary       TEXT,                      -- 한눈에 (5~8문장)
    changes       TEXT,                      -- 지난 판과 달라진 것
    facts         TEXT,                      -- 이 판을 쓸 때의 숫자 (재무 흐름·밸류에이션) JSON
    created_by    TEXT NOT NULL CHECK (created_by IN ({who})),
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    finished_at   TEXT,
    UNIQUE (ticker, n)
);
CREATE TABLE IF NOT EXISTS fin_dossier_sections (
    version_id  INTEGER NOT NULL REFERENCES fin_dossier_versions(id) ON DELETE CASCADE,
    key         TEXT NOT NULL,               -- business / financials / industry / moat / relations / management / analysts / risks / valuation
    body        TEXT NOT NULL,
    delta       TEXT,                        -- 지난 판과 달라진 점
    sources     TEXT NOT NULL DEFAULT '[]',  -- [{{"title", "url", "date"}}]
    carried     INTEGER NOT NULL DEFAULT 0,  -- 1 = 지난 판에서 그대로 가져옴 (이번에 다시 쓰지 않음)
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (version_id, key)
);
"""
    for stmt in ddl.split(";\n"):
        if stmt.strip():
            conn.execute(stmt)


CHAT_ROLES = ("user", "assistant", "tool", "error", "cowork", "system")
CHAT_RUN_STATES = ("도는 중", "끝", "실패", "멈춤")
CHAT_APPROVAL_STATES = ("대기", "허락", "거절", "시간 초과")
MAILBOX_STATES = ("대기", "처리 중", "답함", "취소")


def _migrate_to_17(conn: sqlite3.Connection) -> None:
    """오케스트라 안의 Claude 대화창(병철 요청 2026-09-26).

    - chat_threads: 대화 하나 (session_id = 노트북 Claude Code(Agent SDK) 대화 id — 이어 말하기)
    - chat_messages: 병철 말 · Claude 답 · 도구 사용 줄 · 오류 · Cowork 가 우편함으로 단 답
    - chat_runs: Claude 가 한 번 답하는 동안 (도는 중 → 끝/실패/멈춤)
    - chat_approvals: 파일 수정·명령 실행 전에 병철의 허락을 기다리는 것
    - chat_mailbox: 오래 걸리는 조사를 Cowork 정기 작업에 넘긴 것 (답은 같은 대화에 cowork 로 달림)
    """
    who = _in_list(WHO_VALUES)
    ddl = f"""
CREATE TABLE IF NOT EXISTS chat_threads (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL DEFAULT '새 대화',
    session_id  TEXT,
    model       TEXT,
    archived    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS chat_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id    INTEGER NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
    state        TEXT NOT NULL DEFAULT '도는 중' CHECK (state IN ({_in_list(CHAT_RUN_STATES)})),
    error        TEXT,
    result       TEXT,
    started_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    finished_at  TEXT
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id   INTEGER NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
    run_id      INTEGER REFERENCES chat_runs(id) ON DELETE SET NULL,
    role        TEXT NOT NULL CHECK (role IN ({_in_list(CHAT_ROLES)})),
    body        TEXT NOT NULL DEFAULT '',
    meta        TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS chat_messages_thread ON chat_messages(thread_id, id);
CREATE TABLE IF NOT EXISTS chat_approvals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER REFERENCES chat_runs(id) ON DELETE CASCADE,
    thread_id   INTEGER NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
    tool        TEXT NOT NULL,
    input       TEXT,
    summary     TEXT,
    state       TEXT NOT NULL DEFAULT '대기' CHECK (state IN ({_in_list(CHAT_APPROVAL_STATES)})),
    reason      TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    decided_at  TEXT
);
CREATE TABLE IF NOT EXISTS chat_mailbox (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id    INTEGER REFERENCES chat_threads(id) ON DELETE SET NULL,
    request      TEXT NOT NULL,
    state        TEXT NOT NULL DEFAULT '대기' CHECK (state IN ({_in_list(MAILBOX_STATES)})),
    answer       TEXT,
    sources      TEXT NOT NULL DEFAULT '[]',
    created_by   TEXT NOT NULL CHECK (created_by IN ({who})),
    created_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    answered_at  TEXT
);
"""
    for stmt in ddl.split(";\n"):
        if stmt.strip():
            conn.execute(stmt)


JD_DOMAINS = ("금융", "레퍼런스", "문제 정의")
JD_TYPES = ("관계", "견해", "조합", "글", "연결", "문제")
JD_ACTIONS = ("제안", "다시 판단", "확정", "채택", "기각", "수정", "보류", "다시 생각", "메모")


def _migrate_to_18(conn: sqlite3.Connection) -> None:
    """판단 사슬(병철 요청 2026-09-27): Claude 의 판단(이유 단계·권고·확신) ↔ 병철의 결정·근거가 번갈아 이어지는 기록 + 판단 장부.

    - jd_rounds: 한 대상(관계 쌍·조합·문제·글·견해·연결)에 대한 판 하나. n = 사슬 안 순서. who claude/byeong.
    - jd_rules: 병철의 결정·근거에서 Claude 가 뽑은 판단 규칙 (다음 판단 전에 읽음).
    예전 기록(조합·문제·채택된 관계)은 legacy 판으로 옮겨 시간 축에 보이게 한다.
    """
    who = _in_list(WHO_VALUES)
    ddl = f"""
CREATE TABLE IF NOT EXISTS jd_rounds (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    domain          TEXT NOT NULL CHECK (domain IN ({_in_list(JD_DOMAINS)})),
    subject_type    TEXT NOT NULL CHECK (subject_type IN ({_in_list(JD_TYPES)})),
    subject_key     TEXT NOT NULL,
    subject_label   TEXT,
    n               INTEGER NOT NULL,
    who             TEXT NOT NULL CHECK (who IN ('claude', 'byeong')),
    action          TEXT NOT NULL CHECK (action IN ({_in_list(JD_ACTIONS)})),
    recommendation  TEXT,
    confidence      TEXT,
    summary         TEXT,
    steps           TEXT NOT NULL DEFAULT '[]',
    body            TEXT,
    basis           TEXT,
    agree           REAL,
    lesson          TEXT,
    reviewed_at     TEXT,
    legacy          INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (subject_type, subject_key, n)
);
CREATE INDEX IF NOT EXISTS jd_rounds_domain ON jd_rounds(domain, created_at);
CREATE TABLE IF NOT EXISTS jd_rules (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    domain        TEXT NOT NULL CHECK (domain IN ({_in_list(JD_DOMAINS)})),
    subject_type  TEXT,
    category      TEXT NOT NULL,
    rule          TEXT NOT NULL,
    examples      TEXT NOT NULL DEFAULT '[]',
    strength      INTEGER NOT NULL DEFAULT 1,
    source        TEXT,
    state         TEXT NOT NULL DEFAULT '켜짐' CHECK (state IN ('켜짐', '꺼짐')),
    created_by    TEXT NOT NULL CHECK (created_by IN ({who})),
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""
    for stmt in ddl.split(";\n"):
        if stmt.strip():
            conn.execute(stmt)

    def tables():
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

    def note(nid):
        if not nid:
            return None
        r = conn.execute("SELECT basis, created_at, body FROM notes WHERE id = ?", (nid,)).fetchone()
        return r

    def add(domain, typ, key, label, n, who_, action, summary, created_at, basis=None, body=None):
        conn.execute("INSERT OR IGNORE INTO jd_rounds (domain, subject_type, subject_key, subject_label, n, who, action, summary, basis, body, "
                     "legacy, reviewed_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                     (domain, typ, key, label, n, who_, action, summary, basis, body, created_at, created_at))

    have = tables()
    if "ref_combos" in have:
        for cid, title, synth, status, dn, created in conn.execute(
                "SELECT id, title, synthesis, status, decision_note_id, created_at FROM ref_combos").fetchall():
            add("레퍼런스", "조합", str(cid), title, 1, "claude", "제안", (synth or title or "")[:300], created)
            nt = note(dn)
            if nt and status in ("채택", "보관"):
                add("레퍼런스", "조합", str(cid), title, 2, "byeong", "채택" if status == "채택" else "기각", nt[2][:300], nt[1], nt[0])
    if "problems" in have:
        for pid, title, status, dn, created, by in conn.execute(
                "SELECT id, title, status, decision_note_id, created_at, created_by FROM problems").fetchall():
            if by == "claude":
                add("문제 정의", "문제", str(pid), title, 1, "claude", "제안", title, created)
            nt = note(dn)
            if nt and status in ("채택", "보류", "기각"):
                add("문제 정의", "문제", str(pid), title, 2 if by == "claude" else 1, "byeong", status, nt[2][:300], nt[1], nt[0])
    if "fin_edges" in have:
        pairs = {}
        for eid, src, dst, kind, item, status, dn, created in conn.execute(
                "SELECT id, src, dst, kind, item, status, decision_note_id, created_at FROM fin_edges WHERE status IN ('채택', '기각') "
                "ORDER BY created_at").fetchall():
            a, b = sorted((src, dst))
            pairs.setdefault(f"{a}|{b}", []).append((eid, src, dst, kind, item, status, dn, created))
        for key, es in pairs.items():
            add("금융", "관계", key, key.replace("|", " ↔ "), 1, "claude", "제안",
                "; ".join(f"{e[1]}→{e[2]} {e[3]}: {e[4] or ''}" for e in es)[:300], es[0][7])
            n = 2
            for e in es:
                nt = note(e[6])
                if nt:
                    add("금융", "관계", key, key.replace("|", " ↔ "), n, "byeong", e[5], nt[2][:300], nt[1], nt[0],
                        '{"edge": %d}' % e[0])
                    n += 1



WHO_CHECK_RE = re.compile(r"CHECK \((\w+) IN \(('byeong', 'claude', 'meta'|'claude', 'byeong')\)\)")


def _loosen_who_checks(conn: sqlite3.Connection) -> list[str]:
    """who·created_by·author CHECK 에 'ai:…'(다른 회사 모델 이름표)를 더한다.
    SQLite 는 CHECK 를 고칠 수 없지만, CHECK 를 '넓히는' 것은 저장된 자료를 건드리지 않으므로 SQLite 문서의
    writable_schema 방법(스키마 글만 바꾸고 schema_version 을 올림)으로 한다 — 테이블을 다시 만들지 않아 id·참조·색인이 그대로."""
    changes = []
    for name, sql in conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND sql IS NOT NULL").fetchall():
        new = WHO_CHECK_RE.sub(lambda m: f"CHECK ({m.group(1)} IN ({m.group(2)}) OR {m.group(1)} GLOB 'ai:*')", sql)
        if new != sql:
            changes.append((name, new))
    if not changes:
        return []
    conn.execute("PRAGMA writable_schema = ON")
    try:
        for name, new in changes:
            conn.execute("UPDATE sqlite_master SET sql = ? WHERE type = 'table' AND name = ?", (new, name))
        v = conn.execute("PRAGMA schema_version").fetchone()[0]
        conn.execute(f"PRAGMA schema_version = {v + 1}")
    finally:
        conn.execute("PRAGMA writable_schema = OFF")
    return [n for n, _ in changes]


def _migrate_to_19(conn: sqlite3.Connection) -> None:
    """v19: 여러 회사 모델과 대화 (병철 요청 2026-10-10).
    - 이름표: who·created_by 에 'ai:<회사>/<모델>' 허용 (app/core/authors.py)
    - chat_runs: engine(claude/openrouter…)·model·turn_id(이 답을 부른 병철 말) — 한 말에 여러 모델이 동시에 답함
    - chat_threads.participants: 이 대화에서 고른 모델들 (JSON)
    - ai_models: 병철이 고른 다른 회사 모델 목록 (이름·회사·가격·켜짐)
    - ai_writes: 다른 모델이 도구로 DB 에 쓴 기록 (누가·무엇을·결과) — 감사용
    - chat_picks: 여럿에게 물었을 때 병철이 '이 답이 낫다'고 고른 것
    """
    _loosen_who_checks(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(chat_runs)")}
    if "engine" not in cols:
        conn.execute("ALTER TABLE chat_runs ADD COLUMN engine TEXT NOT NULL DEFAULT 'claude'")
    if "model" not in cols:
        conn.execute("ALTER TABLE chat_runs ADD COLUMN model TEXT")
    if "turn_id" not in cols:
        conn.execute("ALTER TABLE chat_runs ADD COLUMN turn_id INTEGER")
    if "participants" not in {r[1] for r in conn.execute("PRAGMA table_info(chat_threads)")}:
        conn.execute("ALTER TABLE chat_threads ADD COLUMN participants TEXT")
    ddl = """
CREATE INDEX IF NOT EXISTS chat_runs_thread ON chat_runs(thread_id, id);
CREATE TABLE IF NOT EXISTS ai_models (
    key            TEXT PRIMARY KEY,                 -- openrouter:openai/gpt-6.1-sol
    provider       TEXT NOT NULL,                    -- config/ai_providers.json 의 이름
    model_id       TEXT NOT NULL,                    -- openai/gpt-6.1-sol
    label          TEXT,
    company        TEXT,
    enabled        INTEGER NOT NULL DEFAULT 1,
    sort           INTEGER NOT NULL DEFAULT 100,
    context_length INTEGER,
    price_in       REAL,                             -- 달러 / 100만 토큰
    price_out      REAL,
    tools          INTEGER NOT NULL DEFAULT 1,       -- 도구 부르기(DB 읽기·쓰기)를 지원하나
    note           TEXT,
    added_at       TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS ai_writes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id   INTEGER REFERENCES chat_threads(id) ON DELETE SET NULL,
    run_id      INTEGER REFERENCES chat_runs(id) ON DELETE SET NULL,
    who         TEXT NOT NULL,
    tool        TEXT NOT NULL,
    args        TEXT,
    result      TEXT,
    ok          INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS ai_writes_who ON ai_writes(who, id);
CREATE TABLE IF NOT EXISTS chat_picks (
    turn_id     INTEGER PRIMARY KEY REFERENCES chat_messages(id) ON DELETE CASCADE,
    run_id      INTEGER REFERENCES chat_runs(id) ON DELETE CASCADE,
    model       TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)"""
    for stmt in ddl.split(";\n"):
        if stmt.strip():
            conn.execute(stmt)

def _migrate_to_20(conn: sqlite3.Connection) -> None:
    """v20: 지수·종목 캔들과 내 계좌 (병철 요청 2026-10-10).
    - fin_ohlc: 일봉 시가·고가·저가·종가·거래량 (토스증권 수정주가). 지수 캔들(ETF 로 대신)·종목 캔들·상관계수 계산에 씀
    - fin_portfolio_days: 내 계좌 보유 종목을 하루 한 줄로 (토스증권 보유 종목 API 또는 직접 입력). 계좌 수익률 추이용
    """
    ddl = """
CREATE TABLE IF NOT EXISTS fin_ohlc (
    symbol      TEXT NOT NULL,              -- 티커(미국) 또는 6자리 종목코드(국내)
    date        TEXT NOT NULL,              -- 거래일 YYYY-MM-DD
    open        REAL NOT NULL,
    high        REAL NOT NULL,
    low         REAL NOT NULL,
    close       REAL NOT NULL,
    volume      REAL,
    PRIMARY KEY (symbol, date)
);
CREATE TABLE IF NOT EXISTS fin_portfolio_days (
    day         TEXT PRIMARY KEY,           -- YYYY-MM-DD (한국 날짜) — 하루 마지막으로 받은 것만 남김
    taken_at    TEXT NOT NULL,
    source      TEXT NOT NULL,              -- toss | manual
    summary     TEXT NOT NULL,              -- JSON: 원금·평가·손익·수익률·오늘 손익 (원화 환산)
    items       TEXT NOT NULL               -- JSON: 종목마다 수량·평균가·현재가·평가·손익률·오늘 손익률
)"""
    for stmt in ddl.split(";\n"):
        if stmt.strip():
            conn.execute(stmt)


def _migrate_to_21(conn: sqlite3.Connection) -> None:
    """v21 영어 에세이 공장 (병철 요청 2026-10-10):
    - essays: 웹에서 모은 영어 에세이 '링크 + Jev 분류표'(원문·요약은 저장하지 않음). 분류가 끝나면 refs(글) 한 줄과 이어짐(ref_id)
    - essay_writers: 초고를 쓰는 무료 모델 목록(돌아가며)
    - essay_runs: 모으기·분류·조합·초고 작업 기록
    """
    ddl = """
CREATE TABLE IF NOT EXISTS essays (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    url         TEXT NOT NULL UNIQUE,
    title       TEXT NOT NULL,
    site        TEXT,
    author      TEXT,
    published   TEXT,
    source      TEXT,                       -- config/essay_pipeline.json 의 사이트 이름
    status      TEXT NOT NULL DEFAULT '새로' CHECK (status IN ('새로', '분류됨', '건너뜀', '끊김', '오류')),
    words       INTEGER,
    medium      TEXT,                       -- 영화 / 철학 / 음악 / 책 / 기타 (Jev)
    medium_p    REAL,
    keep_p      REAL,                       -- 글감으로 담을 만한가 (Jev 확률)
    depth       REAL,                       -- 0 가벼움 ~ 2 깊음 (Jev score)
    fit         REAL,                       -- 서로 다른 매체를 잇는 에세이 글감으로 맞나 0~2
    themes      TEXT NOT NULL DEFAULT '[]', -- [{"id", "name", "p"}]
    jev         TEXT,                       -- Jev 답 원본(줄임)
    cost_usd    REAL NOT NULL DEFAULT 0,
    ref_id      INTEGER REFERENCES refs(id) ON DELETE SET NULL,
    error       TEXT,
    found_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    indexed_at  TEXT,
    checked_at  TEXT
);
CREATE INDEX IF NOT EXISTS essays_status ON essays(status, id);
CREATE TABLE IF NOT EXISTS essay_writers (
    key         TEXT PRIMARY KEY,           -- openrouter:qwen/…:free
    label       TEXT,
    enabled     INTEGER NOT NULL DEFAULT 1,
    sort        INTEGER NOT NULL DEFAULT 0,
    context_length INTEGER,
    drafts      INTEGER NOT NULL DEFAULT 0,
    fails       INTEGER NOT NULL DEFAULT 0,
    last_at     TEXT,
    last_error  TEXT,
    added_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS essay_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,              -- 모으기 / 분류 / 조합 / 초고 / 하루
    ok          INTEGER NOT NULL DEFAULT 1,
    detail      TEXT,
    started_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    finished_at TEXT
);
"""
    for stmt in ddl.split(";"):      # executescript 는 열린 트랜잭션을 끝내므로 한 문장씩
        if stmt.strip():
            conn.execute(stmt)


def _migrate_to_22(conn: sqlite3.Connection) -> None:
    """v22 (병철 요청 2026-10-25 '영상 요약을 심층분석서에 녹여지도록'): 심층 분석 판 종류에 '영상'(새 유튜브 영상 → 유튜브 종합 보고서 칸만 새로)을 더한다.
    SQLite 는 CHECK 를 바꿀 수 없어 fin_dossier_versions 를 새로 만들어 옮긴다 — 행·id·칸(fin_dossier_sections)은 그대로."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'fin_dossier_versions'").fetchone()
    if not row:
        return
    sql = row[0]
    if "'영상'" in sql:
        return
    new = sql.replace("CREATE TABLE fin_dossier_versions", "CREATE TABLE fin_dossier_versions_v22", 1) \
             .replace("CHECK (trigger IN ('요청', '실적', '다시'))", f"CHECK (trigger IN ({_in_list(DOSSIER_TRIGGERS)}))", 1)
    if "fin_dossier_versions_v22" not in new or "'영상'" not in new:
        raise RuntimeError("fin_dossier_versions 모양이 예상과 달라 v22 마이그레이션을 멈춥니다")
    conn.execute(new)
    conn.execute("INSERT INTO fin_dossier_versions_v22 SELECT * FROM fin_dossier_versions")
    seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'fin_dossier_versions'").fetchone()
    n_old = conn.execute("SELECT COUNT(*) FROM fin_dossier_versions").fetchone()[0]
    conn.execute("DROP TABLE fin_dossier_versions")
    conn.execute("ALTER TABLE fin_dossier_versions_v22 RENAME TO fin_dossier_versions")
    if seq is not None:   # 지운 판의 id 가 다시 쓰이지 않게
        conn.execute("UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = 'fin_dossier_versions'", (seq[0],))
    if conn.execute("SELECT COUNT(*) FROM fin_dossier_versions").fetchone()[0] != n_old:
        raise RuntimeError("v22: 옮긴 판 수가 다릅니다")


MIGRATIONS = {2: _migrate_to_2, 3: _migrate_to_3, 4: _migrate_to_4, 5: _migrate_to_5, 6: _migrate_to_6,
              7: _migrate_to_7, 8: _migrate_to_8, 9: _migrate_to_9, 10: _migrate_to_10, 11: _migrate_to_11,
              12: _migrate_to_12, 13: _migrate_to_13, 14: _migrate_to_14,
              15: _migrate_to_15, 16: _migrate_to_16, 17: _migrate_to_17,
              18: _migrate_to_18, 19: _migrate_to_19, 20: _migrate_to_20, 21: _migrate_to_21,
              22: _migrate_to_22}


def _backup(db_path: Path, from_version: int) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_DIR / f"{db_path.stem}-v{from_version}-{stamp}.db"
    shutil.copy2(db_path, dest)
    return dest


def init_db(db_path: Path | None = None) -> None:
    """DB를 최신 스키마로 맞춘다.

    웹 서버와 MCP 서버가 거의 동시에 켜질 수 있으므로, 쓰기 잠금(BEGIN IMMEDIATE)을 잡은 뒤
    버전을 다시 읽어 이미 다른 쪽이 올려 놓았으면 아무것도 하지 않는다.
    """
    db_path = db_path or DB_PATH
    fresh = not db_path.exists()
    conn = get_conn(db_path)
    conn.isolation_level = None  # 트랜잭션을 직접 연다
    try:
        if conn.execute("PRAGMA user_version").fetchone()[0] >= SCHEMA_VERSION:
            return
        # 테이블을 다시 만드는 동안 외래키 검사를 끄고, 끝난 뒤 깨진 참조가 없는지 확인한다.
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        try:
            has_notes = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'notes'"
            ).fetchone()
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if not has_notes:
                conn.execute(notes_ddl())
                version = 2  # notes_ddl 은 v2 모양이다
            else:
                # 버전 기록 이전에 만들어진 DB 는 v1 로 본다.
                version = version or 1
            if version >= SCHEMA_VERSION:
                conn.execute("COMMIT")
                return
            if has_notes and not fresh:
                _backup(db_path, version)
            for v in range(version + 1, SCHEMA_VERSION + 1):
                MIGRATIONS[v](conn)
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise RuntimeError(f"마이그레이션 후 외래키 오류: {[tuple(r) for r in broken]}")
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
    finally:
        conn.close()
