// 금융 ② 안 '자동 구성' (v24 옛 ⑦ 포트폴리오 구성기 → v25 부터 내 포트폴리오의 바구니 실험실 아래, 병철 요청 2026-10-11) — 서버 optimizer.py.
// v25: 조건(성향·막대·스위치)을 바꾸면 0.9초 뒤 알아서 다시 계산 — 전에는 [구성하기]를 다시 눌러야 해서 '반영이 안 되는' 것처럼 보였음.
// 성향 3단계(안정·중간·공격)로 시작하고 막대로 직접 조절 → [구성하기] → 결과(카드·효율적 투자선·비중표) → [백테스트]로 검증.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const api = (p, o) => window.finUI.api(p, o);
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* 그대로 */ } },
  };
  const charts = {};
  function mk(key, id, cfg) {
    charts[key]?.destroy();
    if (!window.Chart || !$(id)) return;
    Chart.defaults.color = css("--muted"); Chart.defaults.borderColor = css("--line");
    Chart.defaults.font.family = css("--sans") || "sans-serif"; Chart.defaults.font.size = 11;
    charts[key] = new Chart($(id), cfg);
  }
  const pct = (v, d = 1) => v == null ? "–" : `${Number(v).toFixed(d)}%`;
  const sgn = (v, d = 1) => v == null ? "–" : `${v > 0 ? "+" : ""}${Number(v).toFixed(d)}%p`;

  // 막대: [키, 이름, 최소, 최대, 칸, 화면 배수(값 × k 로 보임), 단위, 설명]
  const SLIDERS = [
    ["down", "하방 한도", 0.5, 1.5, 0.05, 1, "배", "가장 나쁜 5% 날들의 평균 손실(CVaR)이 S&P 500 의 몇 배까지 — 1.00 = S&P 500 보다 더 빠지지 않게"],
    ["excess", "상단 목표", -2, 8, 0.5, 1, "%p", "기대 수익률이 S&P 500 기대 수익률보다 연 몇 %p 더"],
    ["max_w", "한 종목 최대", 0.02, 0.2, 0.01, 100, "%", "주식 한 종목에 넣을 수 있는 최대 비중 (SPY·국채 ETF 는 따로 60%)"],
    ["sector_max", "한 섹터 최대", 0.15, 0.6, 0.05, 100, "%", "같은 GICS 섹터(예: 정보기술) 합의 최대 — 한 업종 몰림 막기"],
    ["min_bond", "국채 최소", 0, 0.5, 0.05, 100, "%", "국채 ETF 를 적어도 이만큼 (0 이면 필요할 때만)"],
    ["trust", "과거 성과 믿는 정도", 0, 1, 0.05, 100, "%", "과거에 시장보다 더 번 몫(α)을 기대 수익에 얼마나 넣을까 — 0% = 시장 모형만, 100% = 과거 그대로"],
    ["erp", "시장 위험 프리미엄", 2, 8, 0.5, 1, "%p", "주식이 무위험 수익보다 장기적으로 더 버는 몫의 가정 — S&P 500 기대 수익 = 무위험 + 이 값"],
    ["per_sector", "섹터당 후보", 3, 10, 1, 1, "개", "섹터마다 몇 종목까지 후보로 남길까 (많을수록 느림)"],
  ];
  let autoT = null;
  function autoRun() {   // 조건을 바꾸면 잠깐 기다렸다가 다시 계산 (막대를 끄는 동안 여러 번 돌지 않게)
    clearTimeout(autoT);
    $("op-runinfo").textContent = "조건이 바뀌었습니다 — 곧 다시 계산…";
    autoT = setTimeout(() => { if (st && !st.job.running && !st.data.universe_empty && st.data.full > 0) run(); else $("op-runinfo").textContent = "조건이 바뀌었습니다 — [구성하기]"; }, 900);
  }
  let st = null, params = store.get("opt:params", null), preset = store.get("opt:preset", "중간"), poll = null, bound = false;

  function fmtVal(s, v) { const [, , , , stp, k, u] = s; const x = v * k; return `${stp * k < 1 ? x.toFixed(stp * k < 0.1 ? 2 : 1) : Math.round(x)}${u}`; }

  function drawSliders() {
    const p = params;
    $("op-presets").innerHTML = Object.keys(st.presets).map(k => `<button type="button" data-preset="${esc(k)}" aria-pressed="${k === preset}">${esc(k)}</button>`).join("")
      + `<button type="button" data-preset="직접" aria-pressed="${preset === "직접"}" disabled>직접</button>`;
    $("op-presetnote").textContent = preset === "직접" ? "막대를 바꿔 '직접' 상태" : `${preset} 성향의 값`;
    // v24.1 목표 = 지수보다 덜 빠지고 더 벌기. 지수 펀드를 후보에 넣을지 · 낙폭도 볼지 · 무엇을 우선할지
    $("op-switches").innerHTML = `
      <label class="opchk" title="SPY(S&P 500 지수 펀드)를 바구니 후보에 넣을지 — 비교 기준은 어느 쪽이든 S&P 500"><input type="checkbox" id="op-index" ${p.include_index ? "checked" : ""}>
        <span><b>지수 펀드(SPY) 포함</b><span class="tiny">${p.include_index ? "SPY 도 담을 수 있음 — 지수를 바탕에 깔고 보태기" : "개별 종목 + 국채만으로 지수 이기기"}</span></span></label>
      <label class="opchk"><input type="checkbox" id="op-mdd" ${p.mdd_check ? "checked" : ""}>
        <span><b>최대 낙폭도 S&P 500 이하</b><span class="tiny">하방 한도를 CVaR(나쁜 날 평균 손실)에 더해 '고점 대비 가장 깊이 빠진 정도'에도 걸기</span></span></label>
      <span class="opchk"><span><b>조건을 넘는 것 중</b>
        <span class="seg pseg" id="op-pick" role="group" aria-label="고르는 방식">
          <button type="button" data-pick="safe" aria-pressed="${p.pick !== "max"}">덜 흔들리게</button><button type="button" data-pick="max" aria-pressed="${p.pick === "max"}">더 많이 벌게</button></span>
        <span class="tiny">${p.pick === "max" ? "하방 한도 안에서 기대 수익이 가장 큰 것" : "상단 목표를 넘는 것 중 변동성이 가장 작은 것"}</span></span></span>`;
    $("op-sliders").innerHTML = SLIDERS.map(s => `
      <label class="opsl"><span class="opsl-h"><b>${esc(s[1])}</b><output id="op-v-${s[0]}">${fmtVal(s, p[s[0]])}</output></span>
        <input type="range" data-k="${s[0]}" min="${s[2]}" max="${s[3]}" step="${s[4]}" value="${p[s[0]]}">
        <span class="tiny">${esc(s[7])}</span></label>`).join("")
      + `<label class="opsl"><span class="opsl-h"><b>변동성 상한</b><output id="op-v-vol">${p.vol_cap == null ? "없음" : p.vol_cap + "%"}</output></span>
          <span class="row"><input type="checkbox" id="op-volon" ${p.vol_cap == null ? "" : "checked"}><input type="range" id="op-vol" min="5" max="40" step="1" value="${p.vol_cap ?? 15}" ${p.vol_cap == null ? "disabled" : ""} style="flex:1"></span>
          <span class="tiny">바구니의 과거 연 변동성 상한 (끄면 하방 한도만 봄). S&P 500 은 보통 15~20%</span></label>
        <label class="opsl"><span class="opsl-h"><b>계산 기간</b></span>
          <select id="op-lookback"><option value="1y">최근 1년</option><option value="3y">최근 3년</option><option value="5y">최근 5년</option></select>
          <span class="tiny">짧을수록 최근 흐름에 민감, 길수록 여러 장(상승·하락)을 겪은 값</span></label>`;
    $("op-lookback").value = p.lookback;
  }

  function setPreset(k) {
    preset = k;
    params = { ...st.defaults, ...st.presets[k], lookback: params?.lookback ?? st.defaults.lookback, per_sector: params?.per_sector ?? st.defaults.per_sector, erp: params?.erp ?? st.defaults.erp, vol_cap: null,
               include_index: params?.include_index ?? st.defaults.include_index, mdd_check: params?.mdd_check ?? st.defaults.mdd_check, pick: params?.pick ?? st.defaults.pick };
    store.set("opt:preset", preset); store.set("opt:params", params);
    drawSliders();
    autoRun();
  }

  function drawData() {
    const d = st.data, j = st.job;
    const running = j.running === "data";
    $("op-getdata").disabled = !!j.running || d.universe_empty;
    $("op-getdata").textContent = d.full >= d.total * 0.9 ? "후보 일봉 다시 받기" : "후보 일봉 받기";
    $("op-databar").style.width = `${Math.round((running ? j.done / Math.max(j.total, 1) : d.full / Math.max(d.total, 1)) * 100)}%`;
    $("op-data").innerHTML = d.universe_empty ? `<span class="error">S&P 500 편입 목록이 아직 없습니다 — 위의 [지금 새로 받기]를 먼저 눌러 주세요.</span>`
      : running ? `받는 중 ${j.done} / ${j.total} (처음은 15~25분 — 창을 닫아도 서버가 계속 받음)`
      : `S&P 500 ${d.stocks}종목 + SPY·국채 ETF ${d.total - d.stocks}개 · 5년치 받은 것 ${d.full} / ${d.total}`
        + (d.last?.at ? ` · 마지막 ${esc(d.last.at.slice(5, 16))}${d.last.n_errors ? ` · 못 받음 ${d.last.n_errors}` : ""} · 그다음은 매일 새벽 자동` : " · 아직 받은 적 없음");
    if (j.note) $("op-data").innerHTML += ` <span class="error">${esc(j.note)}</span>`;
  }

  function drawResult(r) {
    if (!r) { $("op-cards").innerHTML = `<p class="tiny">아직 계산한 적이 없습니다. 후보 일봉을 받은 뒤 [구성하기]를 눌러 주세요.</p>`; return; }
    const v = r.verdict, cls = v === "목표 달성" ? "ok" : v === "상단 목표 미달" ? "mix" : "bad";
    $("op-verdict").className = `badge ${cls}`; $("op-verdict").textContent = v;
    $("op-why").textContent = `${r.why} · ${r.window.start} ~ ${r.window.end} (${r.window.days}거래일) · 후보 ${r.universe.candidates} / ${r.universe.n}${r.universe.stocks != null ? ` (일봉 있는 주식 ${r.universe.stocks}/${r.universe.stocks_total})` : ""} · ${r.rf_note}`;
    const R = r.result, S = r.spy, T = r.target;
    $("op-warn").hidden = !r.warning; $("op-warn").textContent = r.warning ?? "";
    const G = r.goal;
    const chip = (ok, yes, no, note) => `<span class="opchip ${ok ? "ok" : "no"}" title="${esc(note)}">${ok ? "✓" : "✗"} ${esc(ok ? yes : no)}</span>`;
    $("op-goal").innerHTML = !G ? "" : `<b>목표 — 지수보다 덜 빠지고 더 벌기</b>`
      + chip(G.less_drop, "덜 빠짐", "덜 빠지지 못함", `CVaR ${pct(R.cvar, 2)} vs S&P 500 ${pct(S.cvar, 2)} · 최대 낙폭 ${pct(R.mdd)} vs ${pct(S.mdd)} (계산 기간)`)
      + chip(G.more_earn, `더 범 (기대 +${(R.exp_ret - S.exp_ret).toFixed(1)}%p)`, `더 벌지 못함 (기대 ${sgn(R.exp_ret - S.exp_ret)})`, `기대 수익 ${pct(R.exp_ret)} vs S&P 500 ${pct(S.exp_ret)} + 목표 ${r.params.excess}%p`)
      + chip(G.beat_index_hist, "계산 기간 실제로도 더 벎", "계산 기간 실제로는 덜 벎", `계산 기간 연 수익 ${pct(R.hist_ret)} vs ${pct(S.hist_ret)} — 과거에 맞춘 값`)
      + `<span class="tiny">지수 펀드 ${r.universe.index_fund === false ? "미포함" : "포함"} · ${r.params.pick === "max" ? "더 많이 벌게" : "덜 흔들리게"} · 판단은 아래 백테스트로</span>`;
    const card = (name, a, b, note, good) => `<div class="opcard${good === true ? " good" : good === false ? " badc" : ""}"><div class="tiny">${name}</div>
      <div class="opv">${a}</div><div class="tiny">S&P 500 ${b}</div>${note ? `<div class="tiny">${note}</div>` : ""}</div>`;
    $("op-cards").innerHTML =
      card("기대 수익률 (추정)", pct(R.exp_ret), pct(S.exp_ret), `목표 ${pct(T.ret)} (S&P 500 + ${r.params.excess}%p)`, R.exp_ret >= T.ret - 1e-9)
      + card("변동성 (연, 과거)", pct(R.vol), pct(S.vol), r.target.vol ? `상한 ${r.target.vol}%` : "", r.target.vol ? R.vol <= r.target.vol : null)
      + card("CVaR 95% (하루)", pct(R.cvar, 2), pct(S.cvar, 2), `한도 ${pct(T.cvar, 2)} (S&P 500 × ${r.params.down})`, R.cvar <= T.cvar + 1e-9)
      + card("최대 낙폭", pct(R.mdd), pct(S.mdd), (T.mdd != null ? `한도 ${pct(T.mdd)} · ` : "") + (R.mdd <= S.mdd ? "S&P 500 보다 덜 빠짐" : "S&P 500 보다 더 빠짐"), R.mdd <= (T.mdd ?? S.mdd) + 1e-9)
      + card("하락 포착률", pct(R.down_cap, 0), "100%", "S&P 500 이 빠진 날 그 몇 %만큼 빠졌나 (작을수록 좋음)")
      + card("상승 포착률", pct(R.up_cap, 0), "100%", "S&P 500 이 오른 날 그 몇 %만큼 올랐나")
      + card("계산 기간 실제 연 수익", pct(R.hist_ret), pct(S.hist_ret), "이 비중으로 그 기간을 들고 있었다면 — 과거에 맞춘 값");
    // 효율적 투자선
    const F = r.frontier;
    mk("front", "op-front", {
      type: "scatter",
      data: { datasets: [
        { label: "하방 한도 안", data: F.filter(x => x.ok).map(x => ({ x: x.exp_vol, y: x.exp_ret, c: x.cvar })), backgroundColor: css("--pine"), pointRadius: 4 },
        { label: "하방 한도 넘음", data: F.filter(x => !x.ok).map(x => ({ x: x.exp_vol, y: x.exp_ret, c: x.cvar })), backgroundColor: css("--muted"), pointRadius: 3 },
        { label: "고른 비중", data: [{ x: R.exp_vol, y: R.exp_ret, c: R.cvar }], backgroundColor: css("--clay"), pointStyle: "rectRot", pointRadius: 8 },
        { label: "S&P 500", data: [{ x: S.exp_vol, y: S.exp_ret, c: S.cvar }], backgroundColor: css("--indigo"), pointStyle: "rect", pointRadius: 7 },
        { label: "상단 목표", type: "line", data: [{ x: Math.min(...F.map(x => x.exp_vol), S.exp_vol) * 0.9, y: T.ret }, { x: Math.max(...F.map(x => x.exp_vol), S.exp_vol) * 1.05, y: T.ret }],
          borderColor: css("--gold"), borderDash: [5, 4], borderWidth: 1.2, pointRadius: 0 },
      ] },
      options: { animation: false, maintainAspectRatio: false,
        scales: { x: { title: { display: true, text: "변동성 (연, 추정 %)" } }, y: { title: { display: true, text: "기대 수익률 (연 %)" } } },
        plugins: { legend: { labels: { boxWidth: 10 } }, tooltip: { callbacks: { label: (c) => `${c.dataset.label}: 변동성 ${c.raw.x?.toFixed?.(1)}% · 기대 ${c.raw.y?.toFixed?.(1)}%${c.raw.c != null ? ` · CVaR ${c.raw.c.toFixed(2)}%` : ""}` } } } },
    });
    mk("curve", "op-curve", {
      type: "line",
      data: { labels: r.curve.dates, datasets: [
        { label: "고른 비중", data: r.curve.port, borderColor: css("--clay"), pointRadius: 0, borderWidth: 1.6 },
        { label: "S&P 500 (SPY)", data: r.curve.spy, borderColor: css("--indigo"), pointRadius: 0, borderWidth: 1.3 }] },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { ticks: { maxTicksLimit: 6, maxRotation: 0 } } }, plugins: { legend: { labels: { boxWidth: 10 } } } },
    });
    // 섹터 띠
    const COL = ["--pine", "--indigo", "--gold", "--clay", "--ma20", "--ma120", "--ma10", "--ma60", "--ma5", "--muted", "--ink", "--up", "--down"];
    $("op-sectors").innerHTML = `<div class="opstack">${Object.entries(r.sectors).map(([k, v], i) => `<i style="width:${v}%;background:var(${COL[i % COL.length]})" title="${esc(k)} ${v}%"></i>`).join("")}</div>`
      + `<div class="oplegend">${Object.entries(r.sectors).map(([k, v], i) => `<span><i style="background:var(${COL[i % COL.length]})"></i>${esc(k)} ${v.toFixed(1)}%</span>`).join("")}</div>`;
    $("op-table").innerHTML = `<thead><tr><th>종목</th><th>섹터</th><th class="num">비중</th><th class="num">기대 수익</th><th class="num">과거 연 수익</th><th class="num">α</th><th class="num">β</th><th class="num">변동성</th><th class="num">위험 기여</th></tr></thead><tbody>`
      + r.holdings.map(h => `<tr><td><b>${esc(h.name)}</b> <span class="tiny">${esc(h.ticker)}</span></td><td>${esc(h.kind === "주식" ? h.sector_ko : h.kind)}</td>
          <td class="num"><b>${h.w.toFixed(1)}%</b></td><td class="num">${pct(h.mu)}</td><td class="num">${pct(h.hist)}</td><td class="num">${sgn(h.alpha)}</td>
          <td class="num">${h.beta.toFixed(2)}</td><td class="num">${pct(h.vol)}</td>
          <td class="num"><span class="rcbar" style="--w:${Math.max(0, Math.min(h.rc ?? 0, 100))}%"></span>${pct(h.rc)}</td></tr>`).join("") + "</tbody>";
    $("op-advice").textContent = r.not_advice;
    $("op-runinfo").textContent = `${r.at.slice(5, 16)} 계산${r.took_s ? ` · ${r.took_s}초` : ""} · ${r.n_holdings}종목`;
  }

  function drawBacktest(b) {
    const j = st.job;
    $("op-bt").disabled = !!j.running;
    if (j.running === "backtest") { $("op-btinfo").textContent = `백테스트 중 ${j.done} / ${j.total || "?"} 번째 다시 정하기…`; return; }
    if (!b) { $("op-btinfo").textContent = "아직 없음"; return; }
    if (b.error) { $("op-btinfo").innerHTML = `<span class="error">${esc(b.error)}</span>`; return; }
    $("op-btinfo").textContent = `${b.at.slice(5, 16)} · ${b.years}년 · ${b.rebalances}번 다시 정함 · 성향 ${b.params.preset ?? ""} · 계산 기간 ${b.params.lookback}`;
    const P = b.port, S = b.spy, G = b.goal;
    const chip = (ok, yes, no, note) => `<span class="opchip ${ok ? "ok" : "no"}" title="${esc(note)}">${ok ? "✓" : "✗"} ${esc(ok ? yes : no)}</span>`;
    $("op-btgoal").innerHTML = !G ? "" : `<b>목표 검증 — 그때 자료로만 정했을 때</b>`
      + chip(G.less_drop, "덜 빠짐", "덜 빠지지 못함", `최대 낙폭 ${pct(P.mdd)} vs ${pct(S.mdd)} · CVaR ${pct(P.cvar, 2)} vs ${pct(S.cvar, 2)}`)
      + chip(G.more_earn, `더 범 (누적 ${sgn(P.total - S.total)})`, `덜 벎 (누적 ${sgn(P.total - S.total)})`, `누적 ${pct(P.total)} vs ${pct(S.total)}`)
      + `<span class="tiny">${b.steps.length}구간 중 수익이 지수보다 높았던 구간 <b>${G.win_ret}%</b> · 덜 빠진 구간 <b>${G.win_drop}%</b>`
      + (G.win_down_months != null ? ` · 지수가 내린 구간에서 지수보다 나았던 비율 <b>${G.win_down_months}%</b>` : "") + `</span>`
      + `<span class="tiny">지수 펀드 ${b.params.include_index === false ? "미포함" : "포함"}</span>`;
    const c =(n, a, s, good) => `<div class="opcard${good === true ? " good" : good === false ? " badc" : ""}"><div class="tiny">${n}</div><div class="opv">${a}</div><div class="tiny">S&P 500 ${s}</div></div>`;
    $("op-btcards").innerHTML = c("누적 수익", pct(P.total), pct(S.total), P.total >= S.total) + c("연 수익", pct(P.hist_ret), pct(S.hist_ret), P.hist_ret >= S.hist_ret)
      + c("변동성", pct(P.vol), pct(S.vol), P.vol <= S.vol) + c("CVaR 95%", pct(P.cvar, 2), pct(S.cvar, 2), P.cvar <= S.cvar)
      + c("최대 낙폭", pct(P.mdd), pct(S.mdd), P.mdd <= S.mdd) + c("하락 포착률", pct(P.down_cap, 0), "100%", P.down_cap <= 100) + c("상승 포착률", pct(P.up_cap, 0), "100%");
    mk("bt", "op-btchart", {
      type: "line",
      data: { labels: b.curve.dates, datasets: [
        { label: "구성기 (그때 자료로만 정함)", data: b.curve.port, borderColor: css("--clay"), pointRadius: 0, borderWidth: 1.6 },
        { label: "S&P 500 (SPY)", data: b.curve.spy, borderColor: css("--indigo"), pointRadius: 0, borderWidth: 1.3 }] },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { ticks: { maxTicksLimit: 8, maxRotation: 0 } } }, plugins: { legend: { labels: { boxWidth: 10 } } } },
    });
    const cl = (v, ok) => v == null ? "" : ok ? "opg" : "opb";   // 지수보다 나음 = 초록, 못함 = 흙색 (오름·내림 빨강/파랑과 헷갈리지 않게)
    $("op-btsteps").innerHTML = `<thead><tr><th>다시 정한 날</th><th>판정</th><th class="num">종목 수</th><th class="num">국채</th><th class="num">기대 수익</th>`
      + `<th class="num">그 뒤 3개월</th><th class="num">S&P 500</th><th class="num">낙폭</th><th class="num">S&P 500 낙폭</th><th>큰 비중 다섯</th></tr></thead><tbody>`
      + b.steps.map(s => `<tr><td>${esc(s.date)}</td><td>${esc(s.verdict)}</td><td class="num">${s.n}</td><td class="num">${pct(s.bond, 0)}</td><td class="num">${pct(s.exp_ret)}</td>`
        + `<td class="num ${s.seg_ret == null ? "" : cl(1, s.seg_ret >= s.seg_spy)}">${pct(s.seg_ret)}</td><td class="num">${pct(s.seg_spy)}</td>`
        + `<td class="num ${s.seg_mdd == null ? "" : cl(1, s.seg_mdd <= s.seg_mdd_spy)}">${pct(s.seg_mdd)}</td><td class="num">${pct(s.seg_mdd_spy)}</td>`
        + `<td class="tiny">${esc(s.top.join(" · "))}</td></tr>`).join("") + "</tbody>";
  }

  async function load() {
    try { st = await api("/optimizer"); } catch (e) { $("op-data").innerHTML = `<span class="error">${esc(e.message)}</span>`; return; }
    if (!params) params = { ...st.defaults, ...st.presets[preset] ?? {} };
    params = { ...st.defaults, ...params };
    if (!$("op-sliders").children.length) drawSliders();
    drawData();
    if (st.last && !$("op-cards").dataset.drawn) { drawResult(st.last); $("op-cards").dataset.drawn = "1"; }
    if (!st.last) drawResult(null);
    drawBacktest(st.backtest);
    clearTimeout(poll);
    if (st.job.running) poll = setTimeout(async () => {
      const was = st.job.running; await load();
      if (was === "backtest" && !st.job.running) drawBacktest(st.backtest);
    }, 3000);
  }

  async function run() {
    clearTimeout(autoT);
    $("op-run").disabled = true; $("op-runinfo").textContent = "계산 중… (5~20초)";
    const body = { ...params, preset: preset === "직접" ? null : preset };
    try { const r = await api("/optimizer/run", { method: "POST", body }); st.last = r; drawResult(r); }
    catch (e) { $("op-runinfo").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
    finally { $("op-run").disabled = false; }
  }

  async function saveBasket(name) {
    const r = st?.last; if (!r) return;
    const top = r.holdings.slice(0, 20);
    let pool;
    try { pool = await api("/corr/pool"); } catch (e) { $("op-saveinfo").textContent = e.message; return; }
    const list = (pool.baskets ?? []).filter(b => b.name !== name);
    list.unshift({ name, symbols: top.map(h => h.symbol), weights: Object.fromEntries(top.map(h => [h.symbol, h.w])) });
    try { await api("/corr/baskets", { method: "PUT", body: { baskets: list } }); }
    catch (e) { $("op-saveinfo").textContent = e.message; return; }
    $("op-saveinfo").textContent = `저장했습니다 — 위 바구니 실험실 왼쪽 '저장한 바구니'에서 불러오면 비중까지 들어갑니다${r.holdings.length > 20 ? " (큰 비중 20종목만)" : ""}.`;
  }

  function bind() {
    bound = true;
    $("op-presets").addEventListener("click", (e) => { const b = e.target.closest("button[data-preset]"); if (b && !b.disabled) setPreset(b.dataset.preset); });
    $("op-sliders").addEventListener("input", (e) => {
      const k = e.target.dataset?.k;
      if (k) {
        params[k] = +e.target.value;
        const s = SLIDERS.find(x => x[0] === k); $(`op-v-${k}`).textContent = fmtVal(s, params[k]);
      } else if (e.target.id === "op-vol") { params.vol_cap = +e.target.value; $("op-v-vol").textContent = `${params.vol_cap}%`; }
      else return;
      if (preset !== "직접") { preset = "직접"; for (const b of document.querySelectorAll("#op-presets button")) b.setAttribute("aria-pressed", b.dataset.preset === "직접"); $("op-presetnote").textContent = "막대를 바꿔 '직접' 상태"; }
      store.set("opt:params", params); store.set("opt:preset", preset);
      autoRun();
    });
    $("op-sliders").addEventListener("change", (e) => {
      if (e.target.id === "op-volon") { params.vol_cap = e.target.checked ? +$("op-vol").value : null; $("op-vol").disabled = !e.target.checked; $("op-v-vol").textContent = params.vol_cap == null ? "없음" : `${params.vol_cap}%`; store.set("opt:params", params); }
      if (e.target.id === "op-lookback") { params.lookback = e.target.value; store.set("opt:params", params); }
      if (e.target.id === "op-volon" || e.target.id === "op-lookback") autoRun();
    });
    $("op-switches").addEventListener("change", (e) => {
      if (e.target.id === "op-index") params.include_index = e.target.checked;
      else if (e.target.id === "op-mdd") params.mdd_check = e.target.checked;
      else return;
      store.set("opt:params", params); drawSliders(); autoRun();
    });
    $("op-switches").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-pick]"); if (!b) return;
      params.pick = b.dataset.pick; store.set("opt:params", params); drawSliders(); autoRun();
    });
    $("op-run").addEventListener("click", run);
    $("op-getdata").addEventListener("click", async () => {
      try { await api(`/optimizer/data`, { method: "POST" }); } catch (e) { $("op-data").innerHTML += ` <span class="error">${esc(e.message)}</span>`; }
      load();
    });
    $("op-bt").addEventListener("click", async () => {
      try { await api("/optimizer/backtest", { method: "POST", body: { params: { ...params, preset: preset === "직접" ? null : preset }, years: +$("op-btyears").value } }); }
      catch (e) { $("op-btinfo").innerHTML = `<span class="error">${esc(e.message)}</span>`; return; }
      load();
    });
    $("op-tobasket").addEventListener("click", () => {   // v25: 결과 비중 그대로 위 바구니 실험실로 (큰 비중 20종목)
      const r = st?.last; if (!r || !window.finLab) return;
      const top = r.holdings.slice(0, 20);
      window.finLab.load(top.map(h => h.symbol), Object.fromEntries(top.map(h => [h.symbol, h.w])));
      $("op-saveinfo").textContent = r.holdings.length > 20 ? `큰 비중 20종목을 바구니에 담았습니다 (나머지 ${r.holdings.length - 20}종목은 빼고 다시 100%로)` : "바구니에 담았습니다 — 위에서 비중을 더 다듬어 보세요";
      document.getElementById("c-basket")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    $("op-save").addEventListener("click", () => { $("op-saveform").hidden = false; $("op-savename").focus(); });
    $("op-saveform").addEventListener("submit", (e) => { e.preventDefault(); const n = $("op-savename").value.trim(); if (n) saveBasket(n); });
  }

  document.addEventListener("finoptim", () => { if (!bound) bind(); load(); });
  document.addEventListener("click", (e) => { if (e.target.id === "theme" && st?.last) setTimeout(() => { drawResult(st.last); drawBacktest(st.backtest); }, 60); });
})();
