"""v61 포트폴리오 비중 조절 — 날짜 읽기·표본 오차·비중 풀이 (네트워크 없이)."""
from datetime import date

from app.modules.finance import rebalance as R


def test_dates_reads_day_month_korean():
    ds = R._dates("2026-12-11 임시예산 만료 · 2027-01 말 이사회 · 2027-01·03 해지 · 2027년 6월 판결")
    assert date(2026, 12, 11) in ds
    assert date(2027, 1, 31) in ds          # 'YYYY-MM' = 그 달 마지막 날
    assert date(2027, 6, 30) in ds
    assert date(2026, 12, 1) not in ds       # 일 붙은 날짜를 달로 또 읽지 않음


def test_se_shrinks_with_strong_corr():
    assert R._se(0.0, 0.0) > R._se(0.8, 0.8)
    assert abs(R._se(0.0, 0.0) - (1 / 252 + 1 / 63) ** 0.5) < 1e-9


def test_solver_respects_caps_and_prefers_return():
    S = [[0.04, 0.0, 0.0], [0.0, 0.04, 0.0], [0.0, 0.0, 0.04]]
    mu = [0.05, 0.10, 0.20]
    caps = [1.0, 1.0, 0.5]
    w = R._solve(mu, S, caps, 2.0, [1 / 3] * 3)
    assert abs(sum(w) - 1) < 1e-6
    assert w[2] <= 0.5 + 1e-6
    assert w[2] >= w[1] - 1e-9 and w[1] >= w[0] - 1e-9
    wmin = R._solve([0.0] * 3, S, [1.0] * 3, 1.0, [0.6, 0.2, 0.2])
    assert all(abs(x - 1 / 3) < 0.02 for x in wmin)   # 같은 위험이면 최소 분산 = 같은 비중
