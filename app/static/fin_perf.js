// 금융 ② 기간 성과 (v42, 병철 요청 2026-11-04 '10.15 매입금액 기준으로 포트폴리오를 어떻게 수정했는지, 실현손익, 내 기간 수익률 vs 지수').
// GET /api/finance/portfolio/perf?base=YYYY-MM-DD → 요약 카드 · 처음=100 그래프(내 계좌 시간가중 · 그대로 뒀다면 · SPY · QQQ) · 종목 변화 표 · 매매 목록.
// <details id="pf-perf"> 를 열 때 불러옴. localStorage pf:perf = {base, open}. 추정 체결가는 칸에 직접 적으면 PUT /portfolio/perf/price.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const api = (p, o) => window.finUI.api(p, o);
  const num = (v, d = 2) => v == null ? "–" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const usd = (v) => v == null ? "–" : `${v < 0 ? "−" : v > 0 ? "+" : ""}$${num(Math.abs(v))}`;
  const usdP = (v) => v == null ? "–" : `$${num(v)}`;
  const won = (v, sign = true) => v == null ? "–" : `${sign && v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(Math.round(v)).toLocaleString("ko-KR")}원`;
  const pct = (v) => v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(2)}%`;
  const updn = (v) => v == null ? "" : v > 0 ? "ixup" : v < 0 ? "ixdown" : "";   // 한국식: 오름 빨강
  const qty = (v) => v == null ? "–" : (Math.abs(v - Math.round(v)) < 1e-9 ? String(Math.round(v)) : (+v).toFixed(4));
  let st = { base: "2026-10-15", open: false }, chart = null, inited = false, busy = false;
  try { Object.assign(st, JSON.parse(localStorage.getItem("pf:perf") || "{}")); } catch (e) { /* 없어도 됨 */ }
  const save = () => { try { localStorage.setItem("pf:perf", JSON.stringify(st)); } catch (e) { /* 막혀도 됨 */ } };

  function card(title, big, cls, sub) {
    return `<div class="pfcard"><div class="tiny">${title}</div><div class="pfbig ${cls || ""}">${big}</div>${sub ? `<div class="tiny">${sub}</div>` : ""}</div>`;
  }

  function draw(d) {
    const R = d.returns, M = d.money, B = d.base, E = d.end;
    // 기준일 고르기 — 기록이 있는 날
    $("pp-base").innerHTML = d.days.map(x => `<option value="${x}"${x === B.day ? " selected" : ""}>${x}</option>`).join("");
    const ex = R.twr_usd != null && R.SPY != null ? R.twr_usd - R.SPY : null;
    const exq = R.twr_usd != null && R.QQQ != null ? R.twr_usd - R.QQQ : null;
    $("pp-head").innerHTML = `기준 <b>${esc(B.day)}</b> 계좌 (미국 ${esc(B.session.slice(5))} 종가로 평가) → <b>${esc(E.session)}</b> 종가까지 ·
      기준 매입금액 <b>${won(B.cost_krw, false)}</b> ($${num(B.cost_usd)}) · 기준 평가 ${won(B.value_krw, false)} · ${B.n}종목 → 지금 ${E.n}종목`;
    $("pp-cards").innerHTML = [
      card("내 기간 수익률 <span class='tiny'>(시간가중 · 달러)</span>", pct(R.twr_usd), updn(R.twr_usd), `원화 기준 ${pct(R.twr_krw)} · 최대 낙폭 ${pct(R.mdd_twr)}`),
      card("S&amp;P 500 (SPY)", pct(R.SPY), updn(R.SPY), `내 계좌 − 지수 ${ex == null ? "–" : `<b class="${updn(ex)}">${ex >= 0 ? "+" : "−"}${Math.abs(ex).toFixed(2)}%p</b>`} · 낙폭 ${pct(R.mdd_SPY)}`),
      card("나스닥 100 (QQQ)", pct(R.QQQ), updn(R.QQQ), `내 계좌 − 지수 ${exq == null ? "–" : `<b class="${updn(exq)}">${exq >= 0 ? "+" : "−"}${Math.abs(exq).toFixed(2)}%p</b>`} · 낙폭 ${pct(R.mdd_QQQ)}`),
      card("기준일 그대로 뒀다면", pct(R.hold_usd), updn(R.hold_usd), R.hold_usd != null && R.twr_usd != null ? `바꾼 효과 ${R.twr_usd - R.hold_usd >= 0 ? "+" : "−"}${Math.abs(R.twr_usd - R.hold_usd).toFixed(2)}%p` : ""),
      card("실현손익 <span class='tiny'>(판 것)</span>", usd(M.realized_usd), updn(M.realized_usd), `${won(M.realized_krw)} (판 날 환율)`),
      card("기간 손익 금액", usd(M.profit_usd), updn(M.profit_usd), `= 실현 ${usd(M.realized_usd)} + 평가손익 변화 ${usd(M.unrealized_change_usd)}${M.buy_fees_usd ? ` − 살 때 수수료 $${num(M.buy_fees_usd)}` : ""}`),
      card("순매수 <span class='tiny'>(산 것 − 판 것)</span>", usd(M.net_in_usd), "", `산 것 ${usdP(M.bought_usd)} · 판 것 ${usdP(M.sold_usd)}`),
    ].join("");
    $("pp-ex").innerHTML = ex == null ? "" : ex >= 0
      ? `이 기간 내 계좌는 S&amp;P 500 보다 <b class="ixup">${ex.toFixed(2)}%p</b> 더 벌었습니다(덜 잃었습니다).`
      : `이 기간 내 계좌는 S&amp;P 500 보다 <b class="ixdown">${(-ex).toFixed(2)}%p</b> 뒤졌습니다.${R.hold_usd != null && R.twr_usd != null ? ` 기준일 종목을 그대로 들고 있었다면 ${pct(R.hold_usd)} — 사고판 것이 ${R.twr_usd - R.hold_usd >= 0 ? "도움이 됐습니다" : "손해였습니다"}(${(R.twr_usd - R.hold_usd).toFixed(2)}%p).` : ""}`;

    // 그래프
    const s = d.series;
    if (window.Chart) {
      chart?.destroy();
      Chart.defaults.color = css("--muted"); Chart.defaults.borderColor = css("--line");
      const line = (label, key, color, dash, w = 1.6) => ({ label, data: s.map(x => x[key]), borderColor: css(color) || color, backgroundColor: css(color) || color,
        borderDash: dash || [], pointRadius: 0, borderWidth: w, tension: 0, spanGaps: true });
      chart = new Chart($("pp-chart"), {
        type: "line",
        data: { labels: s.map(x => x.d.slice(5)), datasets: [
          line("내 계좌 (시간가중)", "twr", "--pine", null, 2.4), line("그대로 뒀다면", "hold", "--muted", [4, 3]),
          line("S&P 500 (SPY)", "SPY", "--clay"), line("나스닥 100 (QQQ)", "QQQ", "--ma60", [2, 2])] },
        options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
          plugins: { legend: { labels: { boxWidth: 12 } }, tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.parsed.y == null ? "–" : (c.parsed.y - 100).toFixed(2) + "%"}` } } },
          scales: { y: { ticks: { callback: (v) => `${(v - 100).toFixed(0)}%` } } } },
      });
    }

    // 종목 변화
    $("pp-hold").innerHTML = `<caption class="tiny" style="text-align:left">기준일 → 지금, 종목마다 무엇을 바꿨나 (비중 = 그날 종가로 평가한 몫)</caption>
      <thead><tr><th>종목</th><th>바꾼 것</th><th>수량</th><th>비중</th><th>평균 매입가</th><th>실현손익</th><th>지금 평가손익</th></tr></thead><tbody>`
      + d.holdings.map(h => `<tr><td>${esc(h.name)} <span class="tiny">${esc(h.symbol)}</span></td><td><b>${esc(h.change)}</b>${h.trades ? ` <span class="tiny">${h.trades}번</span>` : ""}</td>
        <td>${qty(h.qty_base)} → <b>${qty(h.qty_now)}</b></td><td>${h.weight_base.toFixed(1)}% → <b>${h.weight_now.toFixed(1)}%</b></td>
        <td>${h.avg_base ? usdP(h.avg_base) : "–"} → ${h.avg_now ? usdP(h.avg_now) : "–"}</td>
        <td class="${updn(h.realized_usd)}">${h.realized_usd == null ? "" : `${usd(h.realized_usd)} <span class="tiny">${won(h.realized_krw)}</span>`}</td>
        <td class="${updn(h.unrealized_usd)}">${h.unrealized_usd == null ? "" : usd(h.unrealized_usd)}</td></tr>`).join("") + "</tbody>";

    // 매매 목록
    const editable = (t) => t.price_from === "직접 적음" || t.price_from.includes("추정");
    $("pp-trades").innerHTML = `<caption class="tiny" style="text-align:left">기준일 뒤 사고판 것 (계좌 기록끼리 수량이 바뀐 것 — 같은 날 사고팔아 수량이 그대로면 안 보임)</caption>
      <thead><tr><th>거래일</th><th>종목</th><th></th><th>수량</th><th>체결가</th><th>금액</th><th>실현손익</th><th>값을 어디서</th></tr></thead><tbody>`
      + (d.trades.length ? d.trades.map(t => `<tr${t.check ? ' class="cdbig"' : ""}><td>${esc(t.session.slice(5))}</td><td>${esc(t.name)} <span class="tiny">${esc(t.symbol)}</span></td>
        <td class="${t.side === "BUY" ? "ixup" : "ixdown"}">${t.side === "BUY" ? "삼" : "팜"}</td><td>${qty(t.qty)} <span class="tiny">(${qty(t.qty_before)}→${qty(t.qty_after)})</span></td>
        <td>${editable(t) ? `<input type="number" class="pp-px" data-key="${esc(t.key)}" step="0.01" min="0" style="width:88px" value="${t.price}" title="실제 체결가(1주, 달러)를 적고 Enter — 비우면 추정으로 돌아감">` : usdP(t.price)}
          ${t.range && editable(t) ? `<div class="tiny">${t.check ? "⚠ " : ""}추정 범위 $${num(t.range[0])}~$${num(t.range[1])}</div>` : ""}</td>
        <td>${usdP(t.amount)}</td>
        <td class="${updn(t.realized)}">${t.realized == null ? "" : `${usd(t.realized)} <span class="tiny">${pct(t.realized_rate)} · ${won(t.realized_krw)}</span>`}</td>
        <td class="tiny">${esc(t.price_from)}${t.fee ? ` · 수수료 $${num(t.fee)}` : ""}</td></tr>`).join("")
        : `<tr><td colspan="8" class="tiny">기준일 뒤 바뀐 것이 없습니다</td></tr>`) + "</tbody>";

    const O = d.orders || {};
    $("pp-info").innerHTML = [
      O.fills ? `토스 체결 내역 ${O.fills}건을 받아 체결가로 씀` : `토스 체결 내역을 못 받아(${esc(O.error || "없음")}) 판 값은 추정`,
      d.estimated_trades ? `추정 ${d.estimated_trades}건${d.check_trades ? ` — 그중 <b>${d.check_trades}건은 앞뒤 가격 차이가 커서(⚠) 실제 체결가를 적어 주면 정확해집니다</b>` : ""}` : "",
      esc(d.note)].filter(Boolean).join(" · ");
  }

  async function load(refreshOrders = false) {
    if (busy) return; busy = true;
    $("pp-info").textContent = "계산하는 중… (처음엔 종목 일봉을 받느라 몇 초 걸릴 수 있음)";
    try { draw(await api(`/portfolio/perf?base=${encodeURIComponent(st.base)}${refreshOrders ? "&refresh_orders=true" : ""}`)); }
    catch (e) { $("pp-info").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
    finally { busy = false; }
  }

  async function init() {
    if (inited) return; inited = true;
    try { await window.finUI?.loadScript("Chart"); } catch (e) { /* 그래프 없이도 표는 */ }
    $("pp-base").addEventListener("change", () => { st.base = $("pp-base").value; save(); load(); });
    $("pp-orders").addEventListener("click", () => load(true));
    $("pp-trades").addEventListener("change", async (e) => {
      const el = e.target.closest(".pp-px");
      if (!el) return;
      const v = el.value.trim() === "" ? null : +el.value;
      try { await api("/portfolio/perf/price", { method: "PUT", body: { key: el.dataset.key, price: v } }); load(); }
      catch (err) { $("pp-info").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    const box = $("pf-perf");
    if (!box) return;
    box.addEventListener("toggle", async () => { st.open = box.open; save(); if (box.open) { await init(); load(); } });
    if (st.open) box.open = true;   // 지난번에 열어 둔 채였으면 (toggle 이 불러옴)
  });
})();
