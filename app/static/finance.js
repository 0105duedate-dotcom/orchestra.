// 금융 탭 (6단계): ① 거시 선행·후행 ② 섹터 상대강도 ③ 분기 실적 궤적 ④ 기업 관계 그래프 (⑤ 심층 분석은 fin_dossier.js).
// 차트는 Chart.js, 그래프는 cytoscape.js (둘 다 CDN, 금융 탭을 처음 열 때만 불러옴).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const CDN = {
    Chart: "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.js",
    cytoscape: "https://cdn.jsdelivr.net/npm/cytoscape@3.30.2/dist/cytoscape.min.js",
  };
  const KIND_COLOR = { "공급": "--indigo", "경쟁": "--clay", "파트너": "--gold", "합작": "--muted", "투자": "--pine" };
  const ROLE_CLASS = { "고객": "r-cust", "공급사": "r-supp", "경쟁사": "r-comp", "제휴": "r-part", "합작": "r-part", "투자한 곳": "r-inv", "투자자": "r-inv" };

  let meta = null, started = false, view = "macro", poll = null;
  const charts = {};
  let cy = null;

  // ---------------------------------------------------------------- 공통
  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

  function loadScript(name) {
    if (window[name]) return Promise.resolve();
    return new Promise((ok, fail) => {
      const s = document.createElement("script");
      s.src = CDN[name]; s.onload = ok;
      s.onerror = () => fail(new Error(`${name} 를 불러오지 못했습니다 (인터넷 연결 확인)`));
      document.head.appendChild(s);
    });
  }

  async function api(path, opts = {}) {
    const res = await fetch(`/api/finance${path}`, {
      headers: opts.body ? { "Content-Type": "application/json" } : {}, ...opts,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    if (res.status === 204) return null;
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const d = data.detail;
      const LBL = { basis: "근거", text: "원문", src: "A 티커", dst: "B 티커", ticker: "티커" };
      throw new Error(typeof d === "string" ? d
        : Array.isArray(d) ? d.map(x => `${LBL[x.loc?.at(-1)] ?? x.loc?.at(-1)} 칸을 확인해 주세요`).join(" · ")
        : `오류 ${res.status}`);
    }
    return data;
  }

  const B = (v) => v == null ? "–" : (v / 1e9).toLocaleString(undefined, { maximumFractionDigits: Math.abs(v) >= 1e10 ? 1 : 2 });
  const pct = (v) => v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;

  function chart(key, canvasId, config) {
    if (charts[key]) charts[key].destroy();
    const c = $(canvasId);
    if (!c || !window.Chart) return null;
    Chart.defaults.color = css("--muted");
    Chart.defaults.borderColor = css("--line");
    Chart.defaults.font.family = css("--sans") || "sans-serif";
    Chart.defaults.font.size = 11;
    charts[key] = new Chart(c, config);
    return charts[key];
  }

  // ---------------------------------------------------------------- 애널리스트·기관 견해
  const STANCE_CLASS = { "긍정": "ok", "부정": "bad", "중립": "", "혼합": "mix" };

  async function loadViews(key, scope, target) {
    const q = new URLSearchParams({ scope, limit: 20 });
    if (target) q.set("target", target);
    let list;
    try { list = await api(`/views?${q}`); } catch (e) { $(`vw-${key}`).innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    $(`vw-${key}-info`).textContent = list.length ? `${list.length}건 (최근 것부터)` : "";
    $(`vw-${key}`).innerHTML = list.length ? list.map(v => `
      <div class="vrow">
        <div class="row">
          ${v.stance ? `<span class="badge ${STANCE_CLASS[v.stance] ?? ""}">${esc(v.stance)}</span>` : ""}
          <b>${esc(v.target)}</b>
          <span class="tiny">${esc([v.house, v.analyst].filter(Boolean).join(" · "))}${v.horizon ? ` · ${esc(v.horizon)}` : ""}${v.as_of ? ` · ${esc(v.as_of)}` : ""}</span>
          <button type="button" class="mini" data-vdel="${v.id}" style="margin-left:auto" title="이 견해 지우기">×</button>
        </div>
        <p>${esc(v.summary)}</p>
        ${v.key_numbers ? `<p class="tiny"><b>숫자</b> ${esc(v.key_numbers)}</p>` : ""}
        <p class="tiny">${esc(v.source ?? "")}${v.url ? ` · <a href="${esc(v.url)}" target="_blank" rel="noopener">원문 ↗</a>` : ""}</p>
      </div>`).join("")
      : `<p class="tiny">아직 없습니다. Claude에게 "${scope === "거시" ? "거시 전망" : scope === "섹터" ? "섹터 애널리스트 견해" : (target ?? "이 기업") + " 애널리스트 견해"} 모아줘"라고 하면 연결된 커넥터나 웹 검색으로 찾아 요약해 넣습니다.</p>`;
  }

  // ---------------------------------------------------------------- 상태·새로 받기
  // ---- 맨 위: 미국 주요 지수 (종가 기준, 서버가 3시간마다 새로 받음)
  const fmtNum = (v, d = 2) => v == null ? "–" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const pctCls = (v) => v == null ? "" : v > 0 ? "ixup" : v < 0 ? "ixdown" : "";
  const pctTxt = (v) => v == null ? "–" : `${v > 0 ? "▲" : v < 0 ? "▼" : ""}${Math.abs(v).toFixed(2)}%`;
  function spark(vals) {
    if (!vals || vals.length < 2) return "";
    const w = 120, h = 28, lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
    const pts = vals.map((v, i) => `${(i / (vals.length - 1) * w).toFixed(1)},${(h - (v - lo) / span * (h - 2) - 1).toFixed(1)}`).join(" ");
    const up = vals[vals.length - 1] >= vals[0];
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts}" class="${up ? "ixup" : "ixdown"}"/></svg>`;
  }
  async function loadIndices() {
    let d;
    try { d = await api("/indices"); } catch (e) { $("f-indices-info").textContent = e.message; return; }
    $("f-indices").innerHTML = d.indices.map(i => i.close == null
      ? `<div class="ix empty"><div class="ixn">${esc(i.name)}</div><div class="tiny">아직 없음 — [지금 새로 받기]</div></div>`
      : `<button type="button" class="ix" data-series="${esc(i.id)}" title="누르면 거시 선행·후행에서 A 로">
          <div class="ixn">${esc(i.name)}${i.proxy ? ` <span class="tiny">(${esc(i.symbol)} 로 대신)</span>` : ""}</div>
          <div class="ixv">${fmtNum(i.close)}</div>
          <div class="ixc ${pctCls(i.change_pct)}">${i.change == null ? "" : (i.change > 0 ? "+" : "") + fmtNum(i.change)} ${pctTxt(i.change_pct)}</div>
          ${spark(i.spark)}
          <div class="tiny">${esc(i.date.slice(5).replace("-", "/"))} 종가</div>
          <div class="tiny">1개월 <span class="${pctCls(i.month_pct)}">${pctTxt(i.month_pct)}</span> · 올해 <span class="${pctCls(i.ytd_pct)}">${pctTxt(i.ytd_pct)}</span></div>
        </button>`).join("");
    const proxy = d.indices.find(i => i.proxy);
    $("f-indices-info").textContent = `미국 장 마감 종가 · 받은 때 ${d.fetched_at ? d.fetched_at.slice(5, 16) : "아직"} (3시간마다 확인) · 작은 선은 최근 60거래일 (오르면 빨강, 내리면 파랑) · 출처 FRED`
      + (proxy ? ` · ${proxy.name}: ${proxy.proxy}` : "") + (d.errors?.length ? ` · 오류: ${d.errors.join(" / ")}` : "");
  }

  async function loadStatus() {
    let s;
    try { s = await api("/status"); } catch (e) { $("f-status").textContent = e.message; return; }
    const c = s.counts, lr = s.last_refresh, run = s.auto?.running;
    $("f-status").innerHTML = run
      ? `<b>받는 중… (${esc(run)})</b> 1~2분 걸립니다`
      : `거시 ${c.macro}개 · 섹터 ${c.prices}개 · 기업 ${c.companies}곳 (${c.quarters.toLocaleString()}개 분기 값)`
        + ` · 마지막 받은 때 ${esc(lr?.at ?? "아직 없음")}`
        + (c.macro_latest ? ` · 거시 최신 ${esc(c.macro_latest.slice(0, 7))}` : "")
        + (s.auto?.enabled ? " · 매일 새벽 4시 이후 자동" : "")
        + (s.sources ? `<br>출처 — 거시: ${esc(s.sources["거시"])} · 가격: ${esc(s.sources["가격"])} · 기업: ${esc(s.sources["기업"])}` : "");
    $("f-refresh").disabled = !!run;
    const errs = [...(lr?.errors ?? []), ...(s.auto?.last_error ? [s.auto.last_error] : [])];
    $("f-errors").innerHTML = errs.length
      ? `<details><summary class="error">받지 못한 것 ${errs.length}건</summary>${errs.map(e => `<div>${esc(e)}</div>`).join("")}</details>` : "";
    clearTimeout(poll);
    if (run) poll = setTimeout(async () => { await loadStatus(); if (!(await api("/status")).auto?.running) { refreshView(true); loadIndices(); } }, 3000);
    return s;
  }

  async function refreshAll() {
    try { await api("/refresh", { method: "POST", body: { part: "all" } }); }
    catch (e) { $("f-errors").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
    loadStatus();
  }

  // ---------------------------------------------------------------- ① 거시
  let macroSeries = [], lastPair = null;

  async function initMacro() {
    macroSeries = await api("/series?kind=macro");
    const opts = macroSeries.map(s => `<option value="${esc(s.series_id)}">${esc(s.name)} (${esc(s.series_id)})</option>`).join("");
    const a = $("m-a").value, b = $("m-b").value;
    $("m-a").innerHTML = opts; $("m-b").innerHTML = opts;
    $("m-a").value = a || (macroSeries.find(s => s.series_id === "PPIACO") ?? macroSeries[0])?.series_id || "";
    $("m-b").value = b || (macroSeries.find(s => s.series_id === "CPIAUCSL") ?? macroSeries[1])?.series_id || "";
    if (!macroSeries.length) {
      $("m-reading").innerHTML = "아직 받은 거시 지표가 없습니다. 위의 <b>지금 새로 받기</b>를 눌러 주세요.";
      loadViews("macro", "거시");
      return;
    }
    await Promise.all([loadPair(), loadMatrix(), loadViews("macro", "거시")]);
  }

  async function loadPair() {
    const a = $("m-a").value, b = $("m-b").value;
    if (!a || !b) return;
    if (a === b) { $("m-reading").textContent = "서로 다른 두 지표를 골라 주세요."; return; }
    const q = new URLSearchParams({ a, b, mode: $("m-mode").value, mode_b: $("m-mode-b").value });
    if ($("m-since").value) q.set("since", $("m-since").value);
    try { lastPair = await api(`/macro/pair?${q}`); }
    catch (e) { $("m-reading").textContent = e.message; return; }
    const best = lastPair.xcorr.best;
    const flipHint = best && best.significant && best.r < 0 && !$("m-flip").checked
      ? `<br><span class="tiny fliphint">반대 방향으로 움직이는 쌍입니다 — <b>B 축 뒤집기</b>를 켜면 모양을 겹쳐 볼 수 있습니다.</span>` : "";
    $("m-reading").innerHTML = `<b>A</b> ${esc(lastPair.a.name)} · <b>B</b> ${esc(lastPair.b.name)} (${esc(lastPair.mode_label)})<br>${esc(lastPair.reading)}${flipHint}`;
    drawPair();
    drawXcorr();
    drawTests();
  }

  function shiftMonth(d, k) {
    const y = +d.slice(0, 4), m = +d.slice(5, 7) - 1 + k;
    const t = y * 12 + m;
    return `${String(Math.floor(t / 12)).padStart(4, "0")}-${String((t % 12 + 12) % 12 + 1).padStart(2, "0")}-01`;
  }

  // 그래프 간격: 2010년 이전은 6개월 평균 한 점, 그 뒤는 달마다 한 점 (최근이 넓게 보이도록). 계산(상관·검정)은 월별 그대로.
  const HALF_UNTIL = "2010-01-01";
  function compressOld(points) {
    const recent = [], acc = new Map();
    for (const p of points) {
      if (p.x >= HALF_UNTIL) { recent.push(p); continue; }
      if (p.y == null) continue;
      const k = p.x.slice(0, 5) + (+p.x.slice(5, 7) <= 6 ? "01-01" : "07-01");
      if (!acc.has(k)) acc.set(k, []);
      acc.get(k).push(p.y);
    }
    const old = [...acc].map(([x, ys]) => ({ x, y: +(ys.reduce((a, b) => a + b, 0) / ys.length).toFixed(4), half: true }));
    return [...old, ...recent].sort((a, b) => (a.x < b.x ? -1 : 1));
  }
  const splitLine = {  // 2010년 경계에 점선과 안내 글씨
    id: "splitLine",
    afterDraw(c) {
      const x = c.scales.x, i = x.getLabels().indexOf(HALF_UNTIL);
      if (i <= 0) return;
      const px = x.getPixelForValue(i), { top, bottom } = c.chartArea, g = c.ctx;
      g.save(); g.strokeStyle = css("--muted"); g.setLineDash([3, 3]); g.beginPath(); g.moveTo(px, top); g.lineTo(px, bottom); g.stroke();
      g.setLineDash([]); g.fillStyle = css("--muted"); g.font = "10px " + (css("--sans") || "sans-serif");
      g.textAlign = "right"; g.fillText("← 6개월 평균", px - 4, top + 10); g.textAlign = "left"; g.fillText("월별 →", px + 4, top + 10);
      g.restore();
    },
  };

  function drawPair() {
    if (!lastPair) return;
    const lag = lastPair.chart.best_lag, align = $("m-align").checked && lag;
    const dual = $("m-axis").value !== "norm", flip = $("m-flip").checked;
    const A0 = dual ? lastPair.chart.a_raw : lastPair.chart.a, Bv = dual ? lastPair.chart.b_raw : lastPair.chart.b;
    // 겹치기: B 를 lag 개월 앞으로 당겨 그리면 A 와 봉우리가 맞는다 (당긴 다음에 6개월로 묶는다)
    const bpts = compressOld(Bv.map(([d, v]) => ({ x: align ? shiftMonth(d, -lag) : d, y: !dual && flip ? +(1 - v).toFixed(4) : v })));
    const A = compressOld(A0.map(([d, v]) => ({ x: d, y: v }))).map(p => [p.x, p.y, p.half]);
    const cA = css("--pine"), cB = css("--clay");
    const zeroGrid = { color: (c) => c.tick.value === 0 ? css("--muted") : css("--line") };
    const num = (v) => v == null ? "–" : Math.abs(v) >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 0 }) : (+v.toFixed(2)).toString();
    const unitOf = (ds) => !dual ? "" : ds === 0 ? lastPair.a.axis : lastPair.b.axis;
    chart("pair", "m-chart", {
      type: "line",
      plugins: [splitLine],
      data: { datasets: [
        { label: `A ${lastPair.a.name}`, data: A.map(([d, v, h]) => ({ x: d, y: v, half: h })), borderColor: cA, backgroundColor: cA, borderWidth: 1.5, pointRadius: 0, yAxisID: "y" },
        { label: `B ${lastPair.b.name}${align ? ` (${lag > 0 ? lag + "개월 당김" : -lag + "개월 미룸"})` : ""}${flip ? " (축 뒤집음)" : ""}`,
          data: bpts, borderColor: cB, backgroundColor: cB, borderWidth: 1.5, pointRadius: 0, yAxisID: dual ? "y2" : "y" },
      ] },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false, parsing: true,
        interaction: { mode: "nearest", axis: "x", intersect: false },
        scales: {
          x: { type: "category", labels: [...new Set([...A.map(r => r[0]), ...bpts.map(p => p.x)])].sort(),
               ticks: { callback(v) { const l = this.getLabelForValue(v); if (!l.endsWith("-01-01")) return "";
                                      const y = +l.slice(0, 4); return l < HALF_UNTIL ? (y % 10 === 0 ? String(y) : "") : String(y); },
                        autoSkip: false, maxRotation: 0 }, grid: { display: false } },
          y: dual
            ? { position: "left", title: { display: true, text: `A · ${lastPair.a.axis}`, color: cA }, ticks: { color: cA }, grid: zeroGrid }
            : { min: 0, max: 1, title: { display: true, text: "0~1 로 눌러 담은 값" } },
          ...(dual ? { y2: { position: "right", reverse: flip, title: { display: true, text: `B · ${lastPair.b.axis}${flip ? " (뒤집음)" : ""}`, color: cB },
                             ticks: { color: cB }, grid: { drawOnChartArea: false } } } : {}),
        },
        plugins: { legend: { labels: { boxWidth: 10 } },
                   tooltip: { callbacks: { title: (it) => { const r = it[0]?.raw; if (!r) return "";
                                                              return r.half ? `${r.x.slice(0, 4)}년 ${r.x.slice(5, 7) === "01" ? "상반기" : "하반기"} 평균` : r.x.slice(0, 7); },
                                           label: (c) => `${c.dataset.label}: ${num(c.raw.y)}${dual ? " " + unitOf(c.datasetIndex).split(" (")[0] : ""}` } } },
      },
    });
  }

  function drawXcorr() {
    const rows = lastPair.xcorr.lags, best = lastPair.xcorr.best;
    const thr = best ? best.threshold : 0;
    chart("xcorr", "m-xcorr", {
      type: "bar",
      data: { labels: rows.map(r => (r.lag > 0 ? "+" : "") + r.lag),
              datasets: [
                { label: "상관 r", data: rows.map(r => r.r), backgroundColor: rows.map(r => r.significant ? css("--pine") : css("--line")) },
                { label: "버릇 걷어낸 뒤 r", type: "line", data: rows.map(r => r.r_pw), borderColor: css("--clay"), backgroundColor: css("--clay"),
                  showLine: false, pointRadius: 2.5, pointStyle: "rectRot" },
                { type: "line", data: rows.map(() => thr), borderColor: css("--gold"), borderDash: [4, 3], pointRadius: 0, borderWidth: 1 },
                { type: "line", data: rows.map(() => -thr), borderColor: css("--gold"), borderDash: [4, 3], pointRadius: 0, borderWidth: 1 },
              ] },
      options: { responsive: true, maintainAspectRatio: false, animation: false,
                 scales: { y: { min: -1, max: 1 }, x: { title: { display: true, text: "시차(개월): + 면 A 가 먼저" } } },
                 plugins: { legend: { display: false },
                            tooltip: { callbacks: { label: (c) => {
                              const r = rows[c.dataIndex];
                              if (c.datasetIndex === 0) return `r=${r.r} (실제 ${r.n}개월 · 유효 표본 ${Math.round(r.n_eff)}개 · 기준 ±${r.threshold})`;
                              if (c.datasetIndex === 1) return r.r_pw == null ? "버릇 걷어낸 뒤: 계산 못 함" : `버릇 걷어낸 뒤 r=${r.r_pw} (기준 ±${r.threshold_pw})`;
                              return `기준선 ±${thr} (자기상관 보정)`; } } } } },
    });
  }

  const VERDICT_CLASS = { "뚜렷함": "ok", "약함": "", "우연일 수 있음": "bad" };

  function drawTests() {
    const p = lastPair, adf = (x, who) => x
      ? `<div><span class="badge ${x.stationary ? "ok" : "bad"}">${x.stationary ? "통과" : "미통과"}</span> ${who} 단위근 검정 t=${x.t} (기준 ${x.crit5})</div>`
      : `<div>${who}: 자료가 짧아 검정 못 함</div>`;
    const held = p.granger.held;
    const gr = (g, txt) => !g ? `<div>${txt}: 계산 못 함</div>`
      : held ? `<div><span class="badge">보류</span> ${txt} (p=${g.p})</div>`
      : `<div><span class="badge ${g.helps ? "ok" : ""}">${g.helps ? "도움 됨" : "도움 안 됨"}</span> ${txt} (p=${g.p}, 기준 ${g.alpha ?? 0.01})</div>`;
    const best = p.xcorr.best;
    $("m-tests").innerHTML = `
      ${adf(p.adf.a, "A")}${adf(p.adf.b, "B")}
      ${best ? `<div class="gates"><div><span class="badge ${VERDICT_CLASS[best.verdict]}">${esc(best.verdict)}</span>
          가장 강한 시차 ${best.lag > 0 ? "+" : ""}${best.lag}개월, r=${best.r} — 네 관문 중 ${best.passed}개 통과</div>
        <ol>${best.gates.map(g => `<li><span class="badge ${g.ok ? "ok" : "bad"}">${g.ok ? "통과" : "못 넘음"}</span> <b>${esc(g.name)}</b> <span class="tiny">${esc(g.detail)}</span></li>`).join("")}</ol></div>` : ""}
      ${gr(p.granger.a_to_b, "A 의 과거 → B 예측")}${gr(p.granger.b_to_a, "B 의 과거 → A 예측")}
      <div class="tiny">${held ? esc(p.granger.held_reason) + ". " : ""}그랜저 검정은 참고용입니다. '먼저 움직인다'가 '원인이다'는 아닙니다.</div>
      <details class="tiny"><summary>네 관문은 무엇인가</summary>
        <p>① <b>자기상관 보정</b> — 거시 지표는 이번 달 값이 지난달과 거의 같아서, 30년치(360개월)라도 서로 다른 정보는 수십 개뿐입니다. 그만큼 표본 수를 줄여 잡고(유효 표본) 기준선을 다시 긋습니다.</p>
        <p>② <b>버릇 걷어낸 뒤</b> — A 를 자기 과거로 설명하는 식(AR)을 만들어 A·B 둘 다에서 그 몫을 빼고 다시 봅니다. 둘 다 '천천히 움직이는 버릇'이 있어서 닮아 보였던 거라면 여기서 사라집니다. 그래프의 ◆ 점.</p>
        <p>③ <b>앞·뒤 기간</b> — 기간을 반으로 나눠 두 기간 모두 같은 방향이어야 합니다. 한 시기에만 있던 관계를 거릅니다.</p>
        <p>④ <b>크기</b> — |r| 가 0.3 이상. 통계적으로만 의미 있고 실제로는 약한 관계를 거릅니다.</p>
        <p>시험: 서로 관계없이 천천히 움직이는 가짜 지표 40쌍에 옛 기준을 쓰면 33쌍이 '기준 넘음'으로 나왔고, 새 기준으로는 0쌍이 '뚜렷함'이었습니다. 실제로 3개월 앞서는 가짜 지표 20쌍은 20쌍 모두 +3개월로 잡았습니다.</p>
      </details>`;
  }

  async function loadMatrix() {
    const q = new URLSearchParams({ mode: $("m-mx-mode").value });
    if ($("m-since").value) q.set("since", $("m-since").value);
    let rows;
    try { rows = await api(`/macro/matrix?${q}`); } catch (e) { $("m-mx-info").textContent = e.message; return; }
    const cnt = (v) => rows.filter(r => r.verdict === v).length;
    $("m-mx-info").textContent = `${rows.length}쌍 중 뚜렷함 ${cnt("뚜렷함")} · 약함 ${cnt("약함")} · 우연일 수 있음 ${cnt("우연일 수 있음")} · 줄을 누르면 위에서 자세히`;
    $("m-matrix").innerHTML = `<thead><tr><th>먼저 움직이는 쪽</th><th></th><th>따라오는 쪽</th><th class="num">몇 개월</th><th class="num">상관 r</th><th class="num">유효 표본</th><th>판정</th></tr></thead><tbody>`
      + rows.map(r => `<tr class="click ${r.verdict === "뚜렷함" ? "" : "dim"}" data-a="${esc(r.lead)}" data-b="${esc(r.follow)}">
          <td>${esc(r.lead_name)}</td><td>→</td><td>${esc(r.follow_name)}</td>
          <td class="num">${r.months ? r.months : "같은 달"}</td><td class="num">${r.r}</td><td class="num">${Math.round(r.n_eff)} / ${r.n}</td>
          <td><span class="badge ${VERDICT_CLASS[r.verdict]}">${esc(r.verdict)}</span>${r.failed.length && r.verdict !== "뚜렷함" ? ` <span class="tiny">못 넘음: ${esc(r.failed.join(", "))}</span>` : ""}</td></tr>`).join("") + "</tbody>";
  }

  // ---------------------------------------------------------------- ② 섹터
  async function loadSector() {
    loadViews("sector", "섹터");
    let s;
    try { s = await api(`/sectors?months=${$("s-months").value}`); }
    catch (e) { $("s-info").textContent = e.message; return; }
    $("s-warn").textContent = "⚠ " + s.warning;
    $("s-info").textContent = `가로: ${s.months}개월 동안 ${s.benchmark} 보다 더 오른 정도(%p) · 세로: 혁신 강도(관심 기업 중앙값, %)`;
    const pts = s.sectors.filter(x => x.rel_return != null && x.innovation != null);
    const noY = s.sectors.filter(x => x.rel_return != null && x.innovation == null);
    const label = { id: "labels", afterDatasetsDraw(ch) {
      const ctx = ch.ctx; ctx.save(); ctx.font = "11px sans-serif"; ctx.fillStyle = css("--ink");
      ch.data.datasets.forEach((ds, i) => ch.getDatasetMeta(i).data.forEach((el, j) => {
        ctx.fillText(ds.data[j].label, el.x + 7, el.y - 5);
      }));
      ctx.restore();
    } };
    chart("sector", "s-chart", {
      type: "scatter",
      data: { datasets: [{ data: pts.map(x => ({ x: x.rel_return, y: x.innovation, label: `${x.name} ${x.sector}` })),
                           backgroundColor: css("--pine"), pointRadius: 6 }] },
      options: { responsive: true, maintainAspectRatio: false, animation: false, layout: { padding: { right: 70, top: 10 } },
                 scales: { x: { title: { display: true, text: `SPY 대비 초과 수익 (%p, ${s.months}개월)` }, grid: { color: (c) => c.tick.value === 0 ? css("--muted") : css("--line") } },
                           y: { title: { display: true, text: "혁신 강도 (대리지표)" } } },
                 plugins: { legend: { display: false },
                            tooltip: { callbacks: { label: (c) => `${c.raw.label}: 초과 ${c.raw.x}%p, 혁신 ${c.raw.y}` } } } },
      plugins: [label],
    });
    const L = s.weight_labels;
    $("s-table").innerHTML = `<thead><tr><th>섹터</th><th class="num">초과 수익</th><th class="num">혁신 강도</th>
      ${Object.keys(L).map(k => `<th class="num">${esc(L[k])} <span class="tiny">×${s.weights[k]}</span></th>`).join("")}<th>관심 기업</th></tr></thead><tbody>`
      + s.sectors.map(x => `<tr><td>${esc(x.name)} <span class="tiny">${esc(x.sector)}</span></td>
          <td class="num ${x.rel_return > 0 ? "up" : x.rel_return < 0 ? "down" : ""}">${x.rel_return == null ? "–" : (x.rel_return > 0 ? "+" : "") + x.rel_return}</td>
          <td class="num">${x.innovation ?? "–"}</td>
          ${Object.keys(L).map(k => `<td class="num">${x.parts[k] ?? "–"}</td>`).join("")}
          <td class="tiny">${x.companies.join(", ") || "없음 — ③에서 기업을 추가하면 계산됨"}</td></tr>`).join("") + "</tbody>";
    if (noY.length) $("s-info").textContent += ` · 관심 기업이 없어 점으로 못 찍은 섹터 ${noY.length}개(표 참고)`;
    $("s-weights").innerHTML = Object.keys(L).map(k =>
      `<label class="field">${esc(L[k])} <input type="number" step="0.05" min="0" max="1" data-w="${k}" value="${s.weights[k]}" style="width:70px"></label>`).join("");
  }

  async function saveWeights() {
    const w = {};
    for (const i of document.querySelectorAll("#s-weights input")) w[i.dataset.w] = +i.value || 0;
    $("s-err").textContent = "";
    try {
      await api("/weights", { method: "PUT", body: { weights: w, basis: $("s-basis").value } });
      $("s-basis").value = "";
      $("s-err").textContent = "저장했습니다 (기억 저장소에 결정으로 남음).";
      document.dispatchEvent(new Event("notes-changed"));
      loadSector();
    } catch (e) { $("s-err").textContent = e.message; }
  }

  // ---------------------------------------------------------------- ③ 기업
  async function initCompany() {
    const list = await api("/companies");
    const cur = $("co-ticker").value;
    $("co-ticker").innerHTML = list.map(c => `<option value="${esc(c.ticker)}">${esc(c.ticker)} · ${esc(c.name ?? "")}${c.to_check ? " (확인 필요 " + c.to_check + ")" : ""}</option>`).join("");
    if (list.some(c => c.ticker === cur)) $("co-ticker").value = cur;
    if (!list.length) { $("co-info").textContent = "아직 받은 기업이 없습니다. [지금 새로 받기] 또는 오른쪽에서 추가."; return; }
    loadCompany();
  }

  const SMALLS = [
    { key: "revenue", title: "매출", bars: ["revenue"] },
    { key: "gp", title: "매출총이익 · 이익률", bars: ["gross_profit"], line: "gross_margin" },
    { key: "op", title: "영업이익 · 이익률", bars: ["op_income"], line: "op_margin" },
    { key: "ni", title: "순이익 · 이익률", bars: ["net_income"], line: "net_margin" },
    { key: "capex", title: "설비투자 · 잉여현금흐름(FCF)", bars: ["capex", "fcf"] },
    { key: "inv", title: "재고", bars: ["inventory"] },
  ];
  const BAR_COLOR = ["--pine", "--indigo"];

  // ---- 실적 발표 표 (회계연도·분기 = 회사가 발표한 단위)
  const usd = (v) => v == null ? "–" : (Math.abs(v) >= 1e9 ? (v / 1e9).toFixed(2) + "B" : (v / 1e6).toFixed(0) + "M");
  const eps = (v) => v == null ? "–" : (Math.abs(v) < 10 ? v.toFixed(2) : v.toFixed(2));
  const sur = (v) => v == null ? `<td class="num">–</td>` : `<td class="num ${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : ""}${v.toFixed(1)}%</td>`;
  const VCLS = { "두 출처 일치": "v-일치", "정의 차이": "v-정의", "확인 필요": "v-확인" };

  function verdictCell(r, i) {  // 배지를 누르면 아래 줄에 검증 내용이 펼쳐진다
    const v = r.verdict ?? "대조 전";
    return `<td class="grp"><button type="button" class="badge ${VCLS[v] ?? ""}" data-det="${i}" title="검증 내용 보기">${esc(v)} ▾</button></td>`;
  }
  function detailRow(r, i) {
    const items = [...(r.checks ?? []).map(c => `<li class="${c.ok ? "" : "no"}">${c.ok ? "✓" : "✕"} ${esc(c.name)} — ${esc(c.note)}</li>`),
                   ...(r.notes ?? []).map(n => `<li>· ${esc(n)}</li>`),
                   r.rev_tag ? `<li>· 매출에 쓴 SEC 태그: ${esc(r.rev_tag)}</li>` : "",
                   r.accn ? `<li>· 원본 서류: ${esc(r.form)} ${esc(r.accn)} (제출 ${esc(r.filed ?? "")})</li>` : ""].join("");
    return `<tr class="rpdet" data-row="${i}" hidden><td colspan="12"><ul>${items || "<li>검증 항목 없음 (Alpha Vantage 를 받으면 채워짐)</li>"}</ul></td></tr>`;
  }

  async function loadReports(t) {
    let d;
    try { d = await api(`/companies/${encodeURIComponent(t)}/reports?n=12`); }
    catch (e) { $("rp-table").innerHTML = ""; $("es-table").innerHTML = ""; $("rp-info").textContent = e.message; return null; }
    const c = d.company, nx = d.next_announce;
    $("rp-info").innerHTML = [c.fye_label ? `회계연도 끝 ${esc(c.fye_label)}` : "",
      ...(c.indexes ?? []).map(x => `<span class="badge idx">${x === "S&P500" ? "S&P 500" : "나스닥 100"}</span>`),
      (c.indexes ?? []).length ? "" : `<span class="badge">지수 밖</span>`,
      nx ? `다음 발표 <b>${esc(nx.date)}</b> ${esc(nx.time ?? "")} (${esc(nx.label)})` : ""].filter(Boolean).join(" · ");
    drawEstimates(d);
    const head = `<thead><tr><th>회계분기 <span class="tiny">(기간)</span></th><th>실적발표일</th>
      <th class="num grp">매출</th><th class="num">영업이익</th><th class="num">순이익</th>
      <th class="num">희석 EPS</th><th class="grp">검증</th></tr></thead>`;
    const star = (r, k) => (r.derived ?? []).includes(k) ? "*" : "";
    const val = (r, k) => r[k] == null && r.prov?.[k] != null
      ? `<span class="tiny" title="Alpha Vantage 임시값 (SEC 원본 대기)">${usd(r.prov[k])} (AV)</span>` : usd(r[k]) + star(r, k);
    const body = d.reports.map((r, i) => `<tr><td><b>${esc(r.label)}</b>${r.form ? "" : ` <span class="badge">10-Q 전</span>`}
      <div class="tiny">${esc((r.period_start ?? "").slice(2))} ~ ${esc((r.period_end ?? "").slice(2))}</div></td>
      <td>${esc(r.announce_date ?? "–")} <span class="tiny">${esc(r.announce_time ?? "")}</span></td>
      <td class="num grp">${val(r, "revenue")}</td><td class="num">${val(r, "op_income")}</td><td class="num">${val(r, "net_income")}</td>
      <td class="num">${eps(r.eps_gaap_now)}${star(r, "eps_gaap")}${r.split_factor && r.split_factor !== 1 ? `<div class="tiny">분할 전 ${eps(r.eps_gaap)}</div>` : ""}</td>
      ${verdictCell(r, i)}</tr>${detailRow(r, i)}`).join("");
    $("rp-table").innerHTML = head + "<tbody>" + (body || `<tr><td colspan="7" class="tiny">아직 받은 발표가 없습니다.</td></tr>`) + "</tbody>";
    $("rp-src").innerHTML = `<ul>${Object.entries(d.sources).map(([k, v]) => `<li><b>${esc(k)}</b> — ${esc(v)}</li>`).join("")}
      <li><b>검증</b> — 두 출처 일치: SEC 숫자와 Alpha Vantage 재무제표가 1% 안에서 같음 · 정의 차이: 순이익은 같고 매출만 조금(5% 안) 다름 — 자료 회사마다 매출에 넣는 항목이 다름 · 확인 필요: 숫자끼리 안 맞음 · 대조 전: 아직 Alpha Vantage 를 못 받음 (무료 키 하루 25번이라 며칠에 나눠 받음)</li>
      <li><b>희석 EPS</b> — 회계기준 그대로의 주당순이익. 주식분할이 있었으면 지금 주식 수 기준으로 나눠 보여 줍니다.</li>
      <li>* = 10-K 에 1년 값만 있어 '1년 − 9개월'로 만든 4분기 값 · (AV) = SEC 원본이 아직 없어 Alpha Vantage 값을 임시로</li></ul>`;
    return d;
  }

  // ---- 앞으로의 컨센서스 (지난 분기 것은 두지 않는다)
  function drawEstimates(d) {
    const E = d.estimates ?? [];
    const cons = d.consensus.has_key ? `Alpha Vantage 오늘 ${d.consensus.used_today}/${d.consensus.limit}번 사용`
                                     : "Alpha Vantage 키 없음 (.env ALPHAVANTAGE_API_KEY)";
    const got = d.av_fetched?.EARNINGS_ESTIMATES;
    $("es-info").textContent = [got ? `받은 때 ${got.slice(0, 16)}` : "아직 못 받음 — 예산 안에서 차례대로 받습니다", cons].join(" · ");
    if (!E.length) { $("es-table").innerHTML = `<tbody><tr><td class="tiny">아직 추정치가 없습니다.</td></tr></tbody>`; return; }
    const rng = (lo, hi, f) => lo != null && hi != null ? `<div class="tiny">${f(lo)} ~ ${f(hi)}</div>` : "";
    const chg = (v) => v == null ? "–" : `<span class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : ""}${v.toFixed(1)}%</span>`;
    const rows = E.map(e => `<tr class="${e.stage === "다음 회계연도" ? "hl" : ""}">
      <td><b>${esc(e.stage)}</b><div class="tiny">${esc(e.label)} · ~${esc(e.period_end)}</div></td>
      <td>${e.horizon === "분기" ? `${esc(e.announce_date ?? "미정")} <span class="tiny">${esc(e.announce_time ?? "")}</span>` : "–"}</td>
      <td class="num grp">${usd(e.rev_avg)}${rng(e.rev_low, e.rev_high, usd)}</td><td class="num tiny">${e.rev_n ? e.rev_n + "명" : "–"}</td>
      <td class="num grp">${eps(e.eps_avg)}${rng(e.eps_low, e.eps_high, eps)}</td><td class="num tiny">${e.eps_n ? e.eps_n + "명" : "–"}</td>
      <td class="num grp">${chg(e.eps_change_30d)}</td>
      <td class="num tiny">${e.eps_up_30d != null || e.eps_down_30d != null ? `↑${e.eps_up_30d ?? 0} ↓${e.eps_down_30d ?? 0}` : "–"}</td></tr>`).join("");
    $("es-table").innerHTML = `<thead><tr><th>기간</th><th>발표 예정</th><th class="num grp">매출 예상</th><th class="num">애널리스트</th>
      <th class="num grp">EPS 예상</th><th class="num">애널리스트</th><th class="num grp">EPS 30일 변화</th><th class="num">올림·내림</th></tr></thead><tbody>${rows}</tbody>`;
  }

  async function verifyNow() {
    const t = $("co-ticker").value;
    if (!t) return;
    $("rp-verify").disabled = true;
    $("rp-info").textContent = `${t} 다시 받아 대조하는 중… (1분 안팎)`;
    try { await api(`/companies/${encodeURIComponent(t)}/verify`, { method: "POST" }); }
    catch (e) { $("co-err").textContent = e.message; }
    $("rp-verify").disabled = false;
    loadCompany();
  }

  async function loadCompany() {
    const t = $("co-ticker").value;
    if (!t) return;
    let d;
    try { d = await api(`/companies/${encodeURIComponent(t)}/quarters?n=8`); }
    catch (e) { $("co-err").textContent = e.message; return; }
    $("co-err").textContent = "";
    await loadReports(t);
    const Q = d.quarters, co = d.company;
    $("co-info").textContent = `${co.name ?? ""} · 섹터 ${co.sector ?? "?"} · 최근 ${Q.length}분기 · 받은 때 ${co.updated_at ?? ""}`;
    $("co-charts").innerHTML = SMALLS.map(s => `<div class="panel small"><div class="tiny">${esc(s.title)}</div><div class="chartbox mini"><canvas id="cc-${s.key}"></canvas></div></div>`).join("");
    const labels = Q.map(q => q.label);
    const names = { ...d.labels, fcf: "잉여현금흐름(FCF)", gross_margin: "매출총이익률", op_margin: "영업이익률", net_margin: "순이익률" };
    for (const s of SMALLS) {
      const ds = s.bars.map((k, i) => ({ type: "bar", label: names[k], data: Q.map(q => q[k] == null ? null : q[k] / 1e9),
                                         backgroundColor: css(BAR_COLOR[i]), yAxisID: "y" }));
      if (s.line) ds.push({ type: "line", label: names[s.line], data: Q.map(q => q[s.line] ?? null), borderColor: css("--gold"),
                            pointRadius: 2, borderWidth: 1.5, yAxisID: "y2" });
      chart(`co-${s.key}`, `cc-${s.key}`, {
        data: { labels, datasets: ds },
        options: { responsive: true, maintainAspectRatio: false, animation: false,
                   scales: { y: { title: { display: true, text: "B$" } },
                             ...(s.line ? { y2: { position: "right", grid: { display: false }, ticks: { callback: v => v + "%" } } } : {}) },
                   plugins: { legend: { display: ds.length > 1, labels: { boxWidth: 8 } },
                              tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.dataset.yAxisID === "y2" ? c.raw + "%" : c.raw?.toFixed(2) + "B"}` } } } },
      });
    }
    const cols = [["revenue", "매출"], ["gross_profit", "매출총이익"], ["gross_margin", "총이익률"], ["op_income", "영업이익"], ["op_margin", "영업이익률"],
                  ["net_income", "순이익"], ["rnd", "연구개발비"], ["capex", "설비투자"], ["ocf", "영업현금흐름"], ["fcf", "FCF"], ["inventory", "재고"]];
    const cell = (q, k) => {
      const v = q[k];
      if (v == null) return "–";
      const star = (q.derived ?? []).includes(k) ? "*" : "";
      return k.endsWith("margin") ? v.toFixed(1) + "%" : B(v) + star;
    };
    $("co-table").innerHTML = `<thead><tr><th></th>${Q.map(q => `<th class="num">${esc(q.label)}<div class="tiny">${esc(q.period_end)} 끝</div>${q.announce_date ? `<div class="tiny">${esc(q.announce_date)} 발표</div>` : ""}</th>`).join("")}</tr></thead><tbody>`
      + cols.map(([k, l]) => `<tr><td>${l}</td>${Q.map(q => `<td class="num">${cell(q, k)}</td>`).join("")}</tr>`).join("") + "</tbody>";
    drawGuidance(d.guidance);
    loadViews("company", "기업", t);
  }

  function drawGuidance(list) {
    $("g-list").innerHTML = list.length ? list.map(g => `
      <div class="grow">
        <div class="row">
          <b>${esc(g.period_label ?? g.period_end ?? "")}</b>
          ${g.metric ? `<span class="tiny">${esc(meta.metrics[g.metric] ?? g.metric)} ${B(g.low)}${g.high !== g.low ? "~" + B(g.high) : ""}B</span>` : ""}
          ${g.verdict ? `<span class="badge v-${esc(g.verdict)}">${esc(g.verdict)}</span> <span class="tiny">실제 ${B(g.actual)}B (가운데 대비 ${pct(g.gap_pct)})</span>`
                      : g.metric ? `<span class="tiny">실적 발표 전</span>` : ""}
          <button type="button" class="mini" data-gdel="${g.id}" style="margin-left:auto">지우기</button>
        </div>
        <p class="gtext">${esc(g.text)}</p>
      </div>`).join("") : `<p class="tiny">아직 없습니다.</p>`;
  }

  async function addGuidance(ev) {
    ev.preventDefault();
    const num = (id) => $(id).value === "" ? null : +$(id).value * 1e9;
    $("g-err").textContent = "";
    try {
      await api(`/companies/${encodeURIComponent($("co-ticker").value)}/guidance`, { method: "POST", body: {
        text: $("g-text").value, period_label: $("g-label").value || null, period_end: $("g-end").value || null,
        metric: $("g-metric").value || null, low: num("g-low"), high: num("g-high") } });
      $("g-form").reset();
      loadCompany();
    } catch (e) { $("g-err").textContent = e.message; }
  }

  async function addCompany() {
    const t = $("co-new").value.trim().toUpperCase();
    if (!t) return;
    $("co-err").textContent = `${t} 받는 중…`;
    try {
      await api("/companies", { method: "POST", body: { ticker: t, sector: $("co-new-sector").value || null } });
      $("co-new").value = "";
      await initCompany();
      $("co-ticker").value = t;
      loadCompany();
    } catch (e) { $("co-err").textContent = e.message; }
  }

  // ---------------------------------------------------------------- ④ 관계 그래프
  function kindsSelected() {
    return [...document.querySelectorAll("#e-kinds button[aria-pressed=true]")].map(b => b.dataset.k);
  }

  async function loadGraph() {
    const q = new URLSearchParams({ hops: $("e-hops").value, candidates: $("e-cand").checked, scope: $("e-scope").value });
    if ($("e-center").value) q.set("center", $("e-center").value);
    if ($("e-sector").value) q.set("sector", $("e-sector").value);
    const ks = kindsSelected();
    if (ks.length && ks.length < meta.edge_kinds.length) q.set("kinds", ks.join(","));
    if (!sectorsLoaded) {   // 섹터 목록 (범위 목록을 받은 뒤에만 생김)
      try {
        const sd = await api("/edge-sectors");
        $("e-sector").innerHTML = `<option value="">모든 섹터</option>` + sd.sectors.map(x => `<option>${esc(x)}</option>`).join("");
        sectorsLoaded = sd.sectors.length > 0;
      } catch (e) { /* 섹터 없이 */ }
    }
    const [g, all] = await Promise.all([api(`/graph?${q}`), api("/edges")]);
    const sc = g.scope || {};
    $("e-scopeinfo").textContent = !sc.universe
      ? "범위 목록(S&P 500·나스닥 100)을 아직 못 받아 모든 관계를 보여 줍니다 — 다음 자동 받기(하루 한 번) 때 생깁니다."
      : `범위: ${sc.mode === "in" ? "S&P 500·나스닥 100 회사끼리" : "범위 밖 회사 포함"} (범위 안 ${sc.universe}곳)`
        + (sc.hidden_out_of_scope ? ` · 범위 밖 회사가 낀 관계 ${sc.hidden_out_of_scope}개는 숨김` : "")
        + (sc.sector ? ` · 섹터: ${sc.sector} (한쪽이라도 이 섹터인 관계)` : "")
        + (sc.trimmed ? ` · 회사가 많아 관계가 많은 ${sc.trimmed.shown}곳만 그림 (전체 ${sc.trimmed.total}곳) — 섹터나 중심을 고르면 더 자세히` : "");
    // 중심 선택지: 관계에 나오는 모든 회사 + 받은 회사 (이름으로 보여 줌)
    const cos = await api("/companies");
    const nm = {};
    for (const e of all) { nm[e.src] = e.src_name; nm[e.dst] = e.dst_name; }
    for (const c of cos) nm[c.ticker] = nm[c.ticker] || c.name || c.ticker;
    const ids = Object.keys(nm).sort((a, b) => (nm[a] || a).localeCompare(nm[b] || b, "ko"));
    const cur = $("e-center").value;
    $("e-center").innerHTML = `<option value="">전체</option>` + ids.map(t => `<option value="${esc(t)}">${esc(nm[t] && nm[t] !== t ? `${nm[t]} (${t})` : t)}</option>`).join("");
    $("e-center").value = ids.includes(cur) ? cur : "";
    lastLinks = g.links || [];
    drawGraph(g);
    drawCandidates(all.filter(e => e.status === "후보"), all);
    window.judgmentUI?.mount($("e-review"), "금융", { compact: true, types: ["관계"],
      onCount: (n) => { $("e-rev-info").textContent = n ? `${n}쌍이 확인을 기다림` : ""; } });
    loadResearch();
    loadExplain();
  }

  // ---- 관계 설명 (맨 아래): 두 회사씩 묶어 왜 공급하고 왜 경쟁·제휴하는지. 접기·펴기
  let lastLinks = [], sectorsLoaded = false;
  const confBadge = (c) => `<span class="badge ${c === "공시" ? "ok" : ""}">${esc(c)}</span>`;
  const kindBadge = (k) => `<span class="badge k-${esc(k)}">${esc(k === "파트너" ? "제휴" : k)}</span>`;
  const pairTitle = (p) => p.other
    ? `${esc(p.other_name)}${p.other_name !== p.other ? ` <span class="tiny">${esc(p.other)}</span>` : ""}`
    : `${esc(p.a_name)} <span class="tiny">↔</span> ${esc(p.b_name)}`;
  const facetHtml = (f, full) => `
      <li>${kindBadge(f.kind)} <b>${esc(f.sentence)}</b> ${confBadge(f.confidence)}${f.status === "후보" ? `<span class="badge">후보</span>` : f.status === "채택" ? `<span class="badge ok">채택</span>` : ""}
        ${f.why ? `<div class="why">왜? ${esc(f.why)}</div>` : `<div class="why none">왜? — 아직 설명이 없습니다 (정기 탐구가 채움)</div>`}
        ${full ? `${f.note ? `<div class="tiny gtext">근거: ${esc(f.note)}</div>` : ""}
        <div class="tiny">${esc([f.section, f.as_of].filter(Boolean).join(" · "))}
          ${f.source_url ? ` <a href="${esc(f.source_url)}" target="_blank" rel="noopener">근거 문서 ↗</a>` : ""}</div>` : ""}</li>`;

  async function loadExplain() {
    const center = $("e-center").value;
    const q = new URLSearchParams({ only_mixed: $("e-x-mixed").checked, scope: $("e-scope").value });
    if (center) q.set("center", center);
    if ($("e-sector").value) q.set("sector", $("e-sector").value);
    let d;
    try { d = await api(`/relations-explain?${q}`); } catch (e) { $("e-x").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    const cname = center ? ($("e-center").selectedOptions[0]?.textContent || center) : "";
    $("e-x-title").textContent = center ? `관계 설명 — ${cname} 와 얽힌 회사들` : "관계 설명 — 왜 공급하고, 왜 경쟁하나";
    $("e-x-info").textContent = `${d.total}쌍 · 여러 겹 ${d.mixed}쌍` + (d.missing_why ? ` · '왜'가 빈 관계 ${d.missing_why}개` : "");
    $("e-x").innerHTML = d.pairs.length ? d.pairs.map(p => `
      <details class="relx${p.mixed ? " mixed" : ""}" data-key="${esc(p.key)}">
        <summary><span class="relx-t">${pairTitle(p)}</span>
          ${(p.roles || p.kinds).map(r => p.roles ? `<span class="badge ${ROLE_CLASS[r] || ""}">${esc(r)}</span>` : kindBadge(r)).join("")}
          ${p.mixed ? `<span class="tiny mixtag">여러 겹</span>` : ""}
          <span class="tiny relx-s">${esc(p.summary)}</span></summary>
        <div class="relx-b">
          <p class="relx-sum">${esc(p.summary)}${p.summary_by ? "" : ` <span class="tiny">(관계마다의 '왜'를 이어 붙인 요약)</span>`}</p>
          <ul>${p.facets.map(f => facetHtml(f, true)).join("")}</ul>
        </div>
      </details>`).join("") : `<p class="tiny">${$("e-x-mixed").checked ? "여러 겹인 관계가 아직 없습니다." : "아직 관계가 없습니다."}</p>`;
  }

  function openExplain(key) {
    const el = $("e-x").querySelector(`details[data-key="${CSS.escape(key)}"]`);
    if (!el) return;
    const panel = el.closest(".panel");
    if (panel?.classList.contains("folded")) panel.querySelector(".foldbtn")?.click();
    el.classList.remove("rowfold");
    el.open = true;
    el.classList.add("hl");
    setTimeout(() => el.classList.remove("hl"), 2400);
    el.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function showPop(p, pos) {
    const pop = $("e-pop");
    pop.innerHTML = `
      <div class="row"><b>${esc(p.a_name)} ↔ ${esc(p.b_name)}</b>${p.kinds.map(kindBadge).join("")}
        <button type="button" class="mini" data-close style="margin-left:auto">✕</button></div>
      <p class="relx-sum">${esc(p.summary)}</p>
      <ul>${p.facets.map(f => facetHtml(f, false)).join("")}</ul>
      <a class="tiny click" data-goto="${esc(p.key)}">근거와 자세한 설명 — 맨 아래 '관계 설명' ↓</a>`;
    pop.hidden = false;
    const box = $("e-graph");
    // 좁은 화면: 그래프 바로 아래에 펼침. 넓은 화면: 누른 자리 옆에 띄우되 그래프 칸 안에 들어오게.
    const narrow = box.clientWidth < 560;
    pop.classList.toggle("below", narrow);
    if (narrow) { pop.style.cssText = ""; pop.scrollIntoView({ behavior: "smooth", block: "nearest" }); return; }
    const w = Math.min(380, box.clientWidth - 16), top0 = box.offsetTop;
    pop.style.width = w + "px";
    pop.style.maxHeight = (box.clientHeight - 16) + "px";
    pop.style.left = Math.max(8, Math.min(pos.x + 12, box.clientWidth - w - 8)) + "px";
    const h = pop.offsetHeight;
    pop.style.top = top0 + Math.max(8, Math.min(pos.y + 12, box.clientHeight - h - 8)) + "px";
  }

  // ---- 관계 탐구 기록 (Claude 가 정기적으로 조사) + 다음 차례
  async function loadResearch() {
    let d;
    try { d = await api("/edge-research?limit=40"); } catch (e) { $("e-research-info").textContent = e.message; return; }
    const p = d.plan;
    $("e-research-info").textContent = `조사 ${d.log.length}번 · 관계 ${p.edges_total}개 (후보 ${p.candidates_waiting})`
      + (p.missing_item?.length ? ` · '무엇을'이 빈 관계 ${p.missing_item.length}개` : "");
    const cv = p.coverage;
    $("e-coverage").innerHTML = cv && cv.total ? `
      <div class="row"><b>범위 안 조사 ${cv.researched} / ${cv.total}곳</b>
        <span class="covtrack"><span style="width:${(100 * cv.researched / cv.total).toFixed(1)}%"></span></span>
        <span class="tiny">하루 8곳 안팎이면 한 바퀴 약 ${Math.ceil((cv.total - cv.researched) / 8)}일 남음</span></div>
      <div class="tiny">${cv.by_sector.map(g => `${esc(g.sector)} ${g.researched}/${g.total}`).join(" · ")}</div>` : "";
    $("e-next").innerHTML = (p.cluster ? `이번 업종 묶음: <b>${esc(p.cluster.sector || "")}</b> — ${p.cluster.sub_industries.map(esc).join(", ")}<br>` : "")
      + (p.next.length ? `다음 차례: ${p.next.map(n => `<b>${esc(n.name || n.ticker)}</b>${n.last_researched ? "" : " (처음)"}`).join(" · ")}` : "");
    $("e-research").innerHTML = d.log.length ? d.log.map(r => `
      <div class="vrow"><div class="row"><b>${esc(r.ticker)}</b><span class="badge">${r.found}개 올림</span>
        <span class="tiny">${esc(r.created_at.slice(0, 16))} · ${esc(r.created_by === "claude" ? "Claude" : r.created_by)}</span></div>
        <p>${esc(r.summary)}</p>${r.sources ? `<p class="tiny">본 곳 — ${esc(r.sources)}</p>` : ""}</div>`).join("")
      : `<p class="tiny">아직 조사 기록이 없습니다. 정기 작업이 돌면 여기에 쌓입니다.</p>`;
  }

  const linkLabel = (p) => {
    if (p.mixed) return p.kinds.map(k => k === "파트너" ? "제휴" : k).join("+");
    const f = p.facets[0], it = (f.item || "").split(/[(·,—]/)[0].trim();
    const w = it.length > 14 ? it.slice(0, 13) + "…" : it;
    return f.kind === "공급" ? (w || "공급") : `${f.kind === "파트너" ? "제휴" : f.kind}${w ? " · " + w : ""}`;
  };

  function drawGraph(g) {
    const box = $("e-graph");
    $("e-pop").hidden = true;
    if (!window.cytoscape) { box.innerHTML = `<p class="tiny">그래프 도구를 불러오지 못했습니다.</p>`; return; }
    const links = g.links || [];
    if (!links.length) {
      if (cy) { cy.destroy(); cy = null; }
      box.innerHTML = `<div class="panel empty"><b>아직 관계가 없습니다</b>Claude 가 공시에서 찾아 후보로 올리거나, 아래에서 직접 올리면 여기에 그려집니다.</div>`;
      return;
    }
    box.innerHTML = "";
    if (cy) cy.destroy();
    const focused = g.nodes.some(n => n.center);
    cy = cytoscape({
      container: box,
      elements: [
        ...g.nodes.map(n => ({ data: { id: n.id, label: n.name && n.name !== n.id ? n.name : n.id, center: n.center ? 1 : 0, watched: n.watched ? 1 : 0 } })),
        ...links.map((p, i) => ({ data: {
          id: "p" + i, idx: i, source: p.flow === "ba" ? p.b : p.a, target: p.flow === "ba" ? p.a : p.b,
          label: linkLabel(p), kind: p.mixed ? "mixed" : p.kinds[0], dir: p.flow ? 1 : 0, both: p.flow === "both" ? 1 : 0,
          conf: p.confidence, status: p.status } })),
      ],
      style: [
        { selector: "node", style: { label: "data(label)", "font-size": 11, color: css("--ink"), "text-valign": "bottom", "text-margin-y": 4,
                                     "background-color": css("--muted"), width: 18, height: 18 } },
        { selector: "node[watched = 1]", style: { "background-color": css("--pine") } },
        { selector: "node[center = 1]", style: { width: 28, height: 28, "border-width": 3, "border-color": css("--gold") } },
        { selector: "edge", style: { width: 2, "curve-style": "bezier", "target-arrow-shape": "none",
                                     label: focused ? "data(label)" : "", "font-size": 9, color: css("--muted"),
                                     "text-background-color": css("--card"), "text-background-opacity": 1, "text-background-padding": 2,
                                     "text-rotation": "autorotate" } },
        { selector: "edge[dir = 1]", style: { "target-arrow-shape": "triangle", "arrow-scale": 1.1 } },
        { selector: "edge[both = 1]", style: { "source-arrow-shape": "triangle" } },
        ...Object.entries(KIND_COLOR).map(([k, v]) => ({ selector: `edge[kind = "${k}"]`, style: { "line-color": css(v), "target-arrow-color": css(v), "source-arrow-color": css(v) } })),
        { selector: 'edge[kind = "투자"]', style: { "target-arrow-shape": "diamond" } },
        { selector: 'edge[kind = "mixed"]', style: { width: 3.5, "line-color": css("--ink"), "target-arrow-color": css("--ink"), "source-arrow-color": css("--ink"),
                                                    color: css("--ink"), "font-weight": 600 } },
        { selector: 'edge[conf = "추정"]', style: { "line-style": "dashed" } },
        { selector: 'edge[status = "후보"]', style: { opacity: 0.6 } },
        { selector: "edge.hover", style: { label: "data(label)", opacity: 1, width: 4 } },
      ],
      layout: { name: focused ? "concentric" : "cose", animate: false, padding: 30,
                concentric: (n) => n.data("center") ? 2 : 1, levelWidth: () => 1, minNodeSpacing: 46 },
      wheelSensitivity: 0.3, maxZoom: 1.4,
    });
    cy.on("tap", "node", (ev) => { $("e-center").value = ev.target.id(); loadGraph(); });
    cy.on("mouseover", "edge", (ev) => {
      ev.target.addClass("hover");
      const p = lastLinks[ev.target.data("idx")];
      $("e-edgeinfo").textContent = p ? `${p.a_name} ↔ ${p.b_name} · ${p.kinds.join("+")} — 눌러서 이유 보기` : "";
    });
    cy.on("mouseout", "edge", (ev) => ev.target.removeClass("hover"));
    cy.on("tap", "edge", (ev) => { const p = lastLinks[ev.target.data("idx")]; if (p) showPop(p, ev.renderedPosition); });
    cy.on("tap", (ev) => { if (ev.target === cy) $("e-pop").hidden = true; });
  }

  function drawCandidates(cands) {
    $("e-count").textContent = `${cands.length}건`;
    $("e-cands").innerHTML = cands.length ? cands.map(e => `
      <div class="ecand" data-id="${e.id}">
        <div class="row">
          <b>${esc(e.sentence)}</b>
          <span class="badge k-${esc(e.kind)}">${esc(e.kind)}</span>
          <span class="badge ${e.confidence === "공시" ? "ok" : ""}">${esc(e.confidence)}</span>
          <span class="tiny">#${e.id} · ${esc(e.created_by === "claude" ? "Claude" : e.created_by === "byeong" ? "병철" : e.created_by)} · ${esc(e.created_at?.slice(0, 16))}</span>
        </div>
        ${e.section || e.as_of ? `<div class="tiny">${esc([e.section, e.as_of].filter(Boolean).join(" · "))}</div>` : ""}
        ${e.source_url ? `<div class="tiny"><a href="${esc(e.source_url)}" target="_blank" rel="noopener">${esc(e.source_url)}</a></div>` : ""}
        ${e.why ? `<div class="why">왜? ${esc(e.why)}</div>` : ""}
        ${e.note ? `<p class="gtext">근거: ${esc(e.note)}</p>` : ""}
        <details class="tiny eedit"><summary>무엇을·왜 고치기</summary>
          <div class="row"><input type="text" class="ei-item" value="${esc(e.item || "")}" placeholder="무엇을 (예: HBM 메모리)" style="flex:1;min-width:200px"></div>
          <div class="row"><input type="text" class="ei-why" value="${esc(e.why || "")}" placeholder="왜 이 관계인가 (쉬운 말 한두 문장)" style="flex:1;min-width:200px">
          <button type="button" class="mini" data-save="${e.id}">저장</button><span class="error"></span></div></details>
        <div class="decide">
          <textarea placeholder="판단 근거 (필수)"></textarea>
          <div class="btns">${meta.edge_decisions.map(d => `<button type="button" data-d="${d}" disabled>${d}</button>`).join("")}<span class="error"></span></div>
        </div>
      </div>`).join("") : `<p class="tiny">결정할 후보가 없습니다.</p>`;
  }

  async function saveEdgeItem(btn) {
    const box = btn.closest(".ecand"), err = btn.parentElement.querySelector(".error");
    try {
      await api(`/edges/${btn.dataset.save}`, { method: "PATCH", body: { item: box.querySelector(".ei-item").value, why: box.querySelector(".ei-why").value || null } });
      loadGraph();
    } catch (e) { err.textContent = e.message; }
  }

  async function decideEdge(btn) {
    const box = btn.closest(".ecand"), err = box.querySelector(".decide .error");
    try {
      await api(`/edges/${box.dataset.id}/decision`, { method: "POST", body: { decision: btn.dataset.d, basis: box.querySelector("textarea").value } });
      document.dispatchEvent(new Event("notes-changed"));
      loadGraph();
    } catch (e) { err.textContent = e.message; }
  }

  async function addEdge(ev) {
    ev.preventDefault();
    $("ef-err").textContent = "";
    try {
      await api("/edges", { method: "POST", body: {
        src: $("ef-src").value, dst: $("ef-dst").value, kind: $("ef-kind").value, item: $("ef-item").value, why: $("ef-why").value || null, confidence: $("ef-conf").value,
        source_url: $("ef-url").value || null, section: $("ef-section").value || null, note: $("ef-note").value || null } });
      $("e-form").reset();
      loadGraph();
    } catch (e) { $("ef-err").textContent = e.message; }
  }

  // ---------------------------------------------------------------- 화면 전환
  async function refreshView(all = false) {
    try {
      if (view === "macro" || all) await initMacro();
      if (view === "sector") await loadSector();
      if (view === "company") await initCompany();
      if (view === "graph") { await loadScript("cytoscape").catch(() => {}); await loadGraph(); }
      if (view === "dossier") document.dispatchEvent(new CustomEvent("findossier"));   // fin_dossier.js
      if (view === "judgment") window.judgmentUI?.mount($("fv-judgment"), "금융");   // judgment.js (v18)
    } catch (e) { console.error(e); }
  }

  function setView(v) {
    view = v;
    for (const b of document.querySelectorAll("#f-views button")) b.setAttribute("aria-selected", b.dataset.view === v);
    for (const s of document.querySelectorAll(".fview")) s.hidden = s.id !== `fv-${v}`;
    refreshView();
  }

  async function start() {
    started = true;
    meta = await api("/meta");
    const modeOpts = `<option value="auto">자동 (지표에 맞게)</option>`
      + Object.entries(meta.modes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
    for (const id of ["m-mode", "m-mode-b", "m-mx-mode"]) { $(id).innerHTML = modeOpts; $(id).value = "auto"; }
    $("g-metric").innerHTML += Object.entries(meta.metrics).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
    $("co-new-sector").innerHTML += Object.entries(meta.sectors).map(([k, v]) => `<option value="${k}">${esc(v)} ${k}</option>`).join("");
    $("ef-kind").innerHTML = meta.edge_kinds.map(k => `<option>${esc(k)}</option>`).join("");
    $("e-kinds").innerHTML = meta.edge_kinds.map(k => `<button type="button" data-k="${esc(k)}" aria-pressed="true">${esc(k)}</button>`).join("");

    $("f-refresh").addEventListener("click", refreshAll);
    $("f-views").addEventListener("click", (e) => { const b = e.target.closest("button[data-view]"); if (b) setView(b.dataset.view); });
    $("m-go").addEventListener("click", () => { loadPair(); loadMatrix(); });
    for (const id of ["m-a", "m-b"]) $(id).addEventListener("change", loadPair);
    for (const id of ["m-mode", "m-mode-b"]) $(id).addEventListener("change", loadPair);
    $("m-mx-mode").addEventListener("change", loadMatrix);
    $("m-since").addEventListener("change", () => { loadPair(); loadMatrix(); });
    for (const id of ["m-align", "m-axis"]) $(id).addEventListener("change", drawPair);
    $("m-flip").addEventListener("change", () => { drawPair(); $("m-reading").querySelector(".fliphint")?.remove(); });
    $("m-matrix").addEventListener("click", (e) => {
      const tr = e.target.closest("tr[data-a]");
      if (!tr) return;
      $("m-a").value = tr.dataset.a; $("m-b").value = tr.dataset.b;
      loadPair();
      $("m-reading").scrollIntoView({ behavior: "smooth", block: "center" });
    });
    $("s-months").addEventListener("change", loadSector);
    $("s-save").addEventListener("click", saveWeights);
    $("co-ticker").addEventListener("change", loadCompany);
    $("rp-verify").addEventListener("click", verifyNow);
    $("rp-table").addEventListener("click", (e) => {
      const b = e.target.closest("[data-det]");
      if (!b) return;
      const tr = $("rp-table").querySelector(`tr.rpdet[data-row="${b.dataset.det}"]`);
      if (tr) tr.hidden = !tr.hidden;
    });
    $("co-add").addEventListener("click", addCompany);
    $("co-new").addEventListener("keydown", (e) => { if (e.key === "Enter") addCompany(); });
    $("g-form").addEventListener("submit", addGuidance);
    $("g-list").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-gdel]");
      if (b) { await api(`/guidance/${b.dataset.gdel}`, { method: "DELETE" }); loadCompany(); }
    });
    for (const id of ["e-center", "e-hops", "e-cand", "e-scope", "e-sector"]) $(id).addEventListener("change", loadGraph);
    $("e-kinds").addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      b.setAttribute("aria-pressed", b.getAttribute("aria-pressed") !== "true"); loadGraph();
    });
    $("e-cands").addEventListener("input", (e) => {
      if (e.target.tagName !== "TEXTAREA") return;
      for (const b of e.target.closest(".ecand").querySelectorAll("button[data-d]")) b.disabled = !e.target.value.trim();
    });
    $("e-cands").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-d]"); if (b && !b.disabled) decideEdge(b);
      const sv = e.target.closest("button[data-save]"); if (sv) saveEdgeItem(sv);
    });
    $("e-pop").addEventListener("click", (e) => {
      if (e.target.closest("[data-close]")) { $("e-pop").hidden = true; return; }
      const g = e.target.closest("[data-goto]"); if (g) { $("e-pop").hidden = true; openExplain(g.dataset.goto); }
    });
    $("e-x-mixed").addEventListener("change", loadExplain);
    $("e-x-open").addEventListener("click", () => $("e-x").querySelectorAll("details.relx").forEach(d => { d.open = true; }));
    $("e-x-close").addEventListener("click", () => $("e-x").querySelectorAll("details.relx").forEach(d => { d.open = false; }));
    $("e-form").addEventListener("submit", addEdge);
    for (const key of ["macro", "sector", "company"]) {
      $(`vw-${key}`).addEventListener("click", async (e) => {
        const b = e.target.closest("[data-vdel]");
        if (!b) return;
        await api(`/views/${b.dataset.vdel}`, { method: "DELETE" });
        refreshView();
      });
    }

    try { await loadScript("Chart"); }
    catch (e) { $("f-errors").innerHTML = `<span class="error">${esc(e.message)} — 표와 숫자는 그대로 보입니다.</span>`; }
    await loadStatus();
    loadIndices();
    $("f-indices").addEventListener("click", (e) => {
      const b = e.target.closest("[data-series]"); if (!b) return;
      if (![...$("m-a").options].some(o => o.value === b.dataset.series)) return;
      setView("macro"); $("m-a").value = b.dataset.series; loadPair();
      $("m-reading").scrollIntoView({ behavior: "smooth", block: "center" });
    });
    refreshView();
  }

  // fin_dossier.js 가 쓰는 것: 화면 전환, 관계 그래프를 특정 회사 중심으로 열기
  window.finUI = {
    setView: (v) => setView(v),
    loadScript: (n) => loadScript(n),
    showGraph: (center) => {
      $("e-scope").value = "all"; $("e-hops").value = "1";
      const sel = $("e-center");
      if (![...sel.options].some(o => o.value === center)) sel.add(new Option(center, center));
      sel.value = center;
      setView("graph");   // loadGraph 가 고른 중심을 그대로 쓴다
      setTimeout(() => $("e-graph").scrollIntoView({ behavior: "smooth", block: "center" }), 300);
    },
  };

  // 관계 검토를 확정하면 그래프·후보 목록도 새로
  document.addEventListener("judgment-changed", (e) => { if (e.detail === "금융" && view === "graph") loadGraph(); });

  document.addEventListener("tabshown", (e) => {
    if (e.detail !== "finance") return;
    if (!started) start().catch(err => { $("f-status").textContent = err.message; });
    else { loadStatus(); refreshView(); }
  });
  // 명암을 바꾸면 차트 색도 다시
  document.addEventListener("click", (e) => { if (e.target.id === "theme" && started) setTimeout(() => refreshView(), 50); });
})();
