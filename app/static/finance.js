// 금융 탭 (6단계): ① 거시 선행·후행 ② 섹터 상대강도 ③ 분기 실적 궤적 ④ 기업 관계 그래프.
// 차트는 Chart.js, 그래프는 cytoscape.js (둘 다 CDN, 금융 탭을 처음 열 때만 불러옴).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const CDN = {
    Chart: "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.js",
    cytoscape: "https://cdn.jsdelivr.net/npm/cytoscape@3.30.2/dist/cytoscape.min.js",
  };
  const KIND_COLOR = { "고객": "--pine", "공급": "--indigo", "경쟁": "--clay", "파트너": "--gold", "합작": "--muted" };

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
    if (run) poll = setTimeout(async () => { await loadStatus(); if (!(await api("/status")).auto?.running) refreshView(true); }, 3000);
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
    const rows = lastPair.xcorr.lags;
    const thr = rows.length ? rows[Math.floor(rows.length / 2)].threshold : 0;
    chart("xcorr", "m-xcorr", {
      type: "bar",
      data: { labels: rows.map(r => (r.lag > 0 ? "+" : "") + r.lag),
              datasets: [
                { data: rows.map(r => r.r), backgroundColor: rows.map(r => r.significant ? css("--pine") : css("--line")) },
                { type: "line", data: rows.map(() => thr), borderColor: css("--gold"), borderDash: [4, 3], pointRadius: 0, borderWidth: 1 },
                { type: "line", data: rows.map(() => -thr), borderColor: css("--gold"), borderDash: [4, 3], pointRadius: 0, borderWidth: 1 },
              ] },
      options: { responsive: true, maintainAspectRatio: false, animation: false,
                 scales: { y: { min: -1, max: 1 }, x: { title: { display: true, text: "시차(개월): + 면 A 가 먼저" } } },
                 plugins: { legend: { display: false },
                            tooltip: { callbacks: { label: (c) => c.datasetIndex ? `기준선 ±${thr}` : `r=${c.raw} (n=${rows[c.dataIndex].n})` } } } },
    });
  }

  function drawTests() {
    const p = lastPair, adf = (x, who) => x
      ? `<div><span class="badge ${x.stationary ? "ok" : "bad"}">${x.stationary ? "통과" : "미통과"}</span> ${who} 단위근 검정 t=${x.t} (기준 ${x.crit5})</div>`
      : `<div>${who}: 자료가 짧아 검정 못 함</div>`;
    const gr = (g, txt) => g
      ? `<div><span class="badge ${g.helps ? "ok" : ""}">${g.helps ? "도움 됨" : "도움 안 됨"}</span> ${txt} (p=${g.p})</div>` : `<div>${txt}: 계산 못 함</div>`;
    const best = p.xcorr.best;
    $("m-tests").innerHTML = `
      ${adf(p.adf.a, "A")}${adf(p.adf.b, "B")}
      ${best ? `<div><span class="badge ${best.significant ? "ok" : "bad"}">${best.significant ? "기준 넘음" : "우연일 수 있음"}</span>
        가장 강한 시차 ${best.lag > 0 ? "+" : ""}${best.lag}개월, r=${best.r}, 보정 기준 ±${best.threshold} (${p.xcorr.tests}번 시험)</div>` : ""}
      ${gr(p.granger.a_to_b, "A 의 과거 → B 예측")}${gr(p.granger.b_to_a, "B 의 과거 → A 예측")}
      <div class="tiny">그랜저 검정은 참고용입니다. '먼저 움직인다'가 '원인이다'는 아닙니다.</div>`;
  }

  async function loadMatrix() {
    const q = new URLSearchParams({ mode: $("m-mx-mode").value });
    if ($("m-since").value) q.set("since", $("m-since").value);
    let rows;
    try { rows = await api(`/macro/matrix?${q}`); } catch (e) { $("m-mx-info").textContent = e.message; return; }
    const sig = rows.filter(r => r.significant).length;
    $("m-mx-info").textContent = `${rows.length}쌍 중 ${sig}쌍이 보정 기준을 넘음 · 줄을 누르면 위에서 자세히`;
    $("m-matrix").innerHTML = `<thead><tr><th>먼저 움직이는 쪽</th><th></th><th>따라오는 쪽</th><th class="num">몇 개월</th><th class="num">상관 r</th><th class="num">기준</th></tr></thead><tbody>`
      + rows.map(r => `<tr class="click ${r.significant ? "" : "dim"}" data-a="${esc(r.lead)}" data-b="${esc(r.follow)}">
          <td>${esc(r.lead_name)}</td><td>→</td><td>${esc(r.follow_name)}</td>
          <td class="num">${r.months ? r.months : "같은 달"}</td><td class="num">${r.r}</td>
          <td class="num">${r.significant ? "넘음" : "못 넘음"}</td></tr>`).join("") + "</tbody>";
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
    catch (e) { $("rp-table").innerHTML = ""; $("rp-info").textContent = e.message; return null; }
    const c = d.company, up = d.upcoming[0];
    const cons = d.consensus.has_key ? `컨센서스: 오늘 Alpha Vantage ${d.consensus.used_today}/${d.consensus.limit}번 사용`
                                     : "컨센서스: Alpha Vantage 키 없음 (.env ALPHAVANTAGE_API_KEY)";
    $("rp-info").innerHTML = [c.fye_label ? `회계연도 끝 ${esc(c.fye_label)}` : "",
      ...(c.indexes ?? []).map(x => `<span class="badge idx">${x === "S&P500" ? "S&P 500" : "나스닥 100"}</span>`),
      (c.indexes ?? []).length ? "" : `<span class="badge">지수 밖</span>`,
      up?.announce_date ? `다음 발표 <b>${esc(up.announce_date)}</b> ${esc(up.announce_time ?? "")}` : "",
      cons].filter(Boolean).join(" · ");
    const head = `<thead><tr><th>회계분기 <span class="tiny">(기간)</span></th><th>실적발표일</th>
      <th class="num grp">매출 발표</th><th class="num">컨센서스</th><th class="num">차이</th>
      <th class="num grp">조정 EPS 발표</th><th class="num">컨센서스</th><th class="num">차이</th>
      <th class="num grp">희석 EPS(회계기준)</th><th class="num">영업이익</th><th class="num">순이익</th><th class="grp">검증</th></tr></thead>`;
    const plan = d.upcoming.map(r => `<tr class="plan"><td><b>${esc(r.label)}</b> <span class="badge">예정</span><div class="tiny">~${esc(r.period_end ?? "")}</div></td>
      <td>${esc(r.announce_date ?? "미정")} ${esc(r.announce_time ?? "")}</td>
      <td class="num grp">–</td><td class="num">${usd(r.rev_est)}${r.rev_est_n ? `<div class="tiny">${r.rev_est_n}명</div>` : ""}</td><td class="num">–</td>
      <td class="num grp">–</td><td class="num">${eps(r.eps_est)}${r.eps_est_n ? `<div class="tiny">${r.eps_est_n}명</div>` : ""}</td><td class="num">–</td>
      <td class="num grp">–</td><td class="num">–</td><td class="num">–</td><td class="grp tiny">발표 전</td></tr>`).join("");
    const star = (r, k) => (r.derived ?? []).includes(k) ? "*" : "";
    const body = d.reports.map((r, i) => `<tr><td><b>${esc(r.label)}</b>${r.form ? "" : ` <span class="badge">10-Q 전</span>`}
      <div class="tiny">${esc((r.period_start ?? "").slice(2))} ~ ${esc((r.period_end ?? "").slice(2))}</div></td>
      <td>${esc(r.announce_date ?? "–")} <span class="tiny">${esc(r.announce_time ?? "")}</span></td>
      <td class="num grp">${r.revenue == null && r.prov?.revenue != null ? `<span class="tiny" title="Alpha Vantage 임시값">${usd(r.prov.revenue)} (AV)</span>` : usd(r.revenue) + star(r, "revenue")}</td><td class="num">${usd(r.rev_est)}</td>${sur(r.rev_surprise ?? (r.prov?.revenue != null && r.rev_est ? (r.prov.revenue / r.rev_est - 1) * 100 : null))}
      <td class="num grp">${eps(r.eps_adj)}</td><td class="num">${eps(r.eps_est)}</td>${sur(r.eps_surprise)}
      <td class="num grp">${eps(r.eps_gaap_now)}${star(r, "eps_gaap")}${r.split_factor && r.split_factor !== 1 ? `<div class="tiny">분할 전 ${eps(r.eps_gaap)}</div>` : ""}</td>
      <td class="num">${r.op_income == null && r.prov?.op_income != null ? `<span class="tiny">${usd(r.prov.op_income)} (AV)</span>` : usd(r.op_income) + star(r, "op_income")}</td>
      <td class="num">${r.net_income == null && r.prov?.net_income != null ? `<span class="tiny">${usd(r.prov.net_income)} (AV)</span>` : usd(r.net_income) + star(r, "net_income")}</td>
      ${verdictCell(r, i)}</tr>${detailRow(r, i)}`).join("");
    $("rp-table").innerHTML = head + "<tbody>" + plan + body + "</tbody>";
    $("rp-src").innerHTML = `<ul>${Object.entries(d.sources).map(([k, v]) => `<li><b>${esc(k)}</b> — ${esc(v)}</li>`).join("")}
      <li><b>검증</b> — 두 출처 일치: SEC 숫자와 Alpha Vantage 재무제표가 1% 안에서 같음 · 정의 차이: 다르지만 컨센서스와는 가까움(회사·자료 회사마다 매출 정의가 조금씩 다름) · 확인 필요: 숫자끼리 안 맞음 · 대조 전: 아직 Alpha Vantage 를 못 받음 (무료 키 하루 25번이라 며칠에 나눠 받음)</li>
      <li><b>조정 EPS vs 희석 EPS</b> — 컨센서스는 보통 회사가 강조하는 '조정(비GAAP)' EPS 기준이라 조정 EPS 와 비교합니다. 희석 EPS 는 회계기준 그대로의 값이고, 주식분할이 있었으면 지금 주식 수 기준으로 나눠 보여 줍니다.</li>
      <li>* = 10-K 에 1년 값만 있어 '1년 − 9개월'로 만든 4분기 값</li></ul>`;
    return d;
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
    const rep = await loadReports(t);
    const estBy = Object.fromEntries((rep?.reports ?? []).filter(r => r.rev_est != null).map(r => [r.period_end, r.rev_est]));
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
      if (s.key === "revenue" && Object.keys(estBy).length)  // 매출 컨센서스를 점으로 겹쳐 본다
        ds.push({ type: "line", label: "컨센서스", data: Q.map(q => estBy[q.period_end] != null ? estBy[q.period_end] / 1e9 : null),
                  borderColor: css("--gold"), backgroundColor: css("--gold"), showLine: false, pointRadius: 4, pointStyle: "rectRot", yAxisID: "y" });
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
    const q = new URLSearchParams({ hops: $("e-hops").value, candidates: $("e-cand").checked });
    if ($("e-center").value) q.set("center", $("e-center").value);
    const ks = kindsSelected();
    if (ks.length && ks.length < meta.edge_kinds.length) q.set("kinds", ks.join(","));
    const [g, all] = await Promise.all([api(`/graph?${q}`), api("/edges")]);
    // 중심 선택지: 관계에 나오는 모든 회사 + 받은 회사
    const cos = await api("/companies");
    const ids = [...new Set([...cos.map(c => c.ticker), ...all.flatMap(e => [e.src, e.dst])])].sort();
    const cur = $("e-center").value;
    $("e-center").innerHTML = `<option value="">전체</option>` + ids.map(t => `<option>${esc(t)}</option>`).join("");
    $("e-center").value = ids.includes(cur) ? cur : "";
    drawGraph(g);
    drawCandidates(all.filter(e => e.status === "후보"), all);
  }

  function drawGraph(g) {
    const box = $("e-graph");
    if (!window.cytoscape) { box.innerHTML = `<p class="tiny">그래프 도구를 불러오지 못했습니다.</p>`; return; }
    if (!g.edges.length) {
      if (cy) { cy.destroy(); cy = null; }
      box.innerHTML = `<div class="panel empty"><b>아직 관계가 없습니다</b>Claude 가 공시에서 찾아 후보로 올리거나, 아래에서 직접 올리면 여기에 그려집니다.</div>`;
      return;
    }
    box.innerHTML = "";
    if (cy) cy.destroy();
    cy = cytoscape({
      container: box,
      elements: [
        ...g.nodes.map(n => ({ data: { id: n.id, label: n.id, center: n.center ? 1 : 0, watched: n.name ? 1 : 0 } })),
        ...g.edges.map(e => ({ data: { id: "e" + e.id, source: e.src, target: e.dst, label: e.kind, kind: e.kind,
                                       conf: e.confidence, status: e.status } })),
      ],
      style: [
        { selector: "node", style: { label: "data(label)", "font-size": 11, color: css("--ink"), "text-valign": "bottom", "text-margin-y": 4,
                                     "background-color": css("--muted"), width: 18, height: 18 } },
        { selector: "node[watched = 1]", style: { "background-color": css("--pine") } },
        { selector: "node[center = 1]", style: { width: 28, height: 28, "border-width": 3, "border-color": css("--gold") } },
        { selector: "edge", style: { width: 2, "curve-style": "bezier", "target-arrow-shape": "triangle", label: "data(label)",
                                     "font-size": 9, color: css("--muted"), "text-background-color": css("--card"), "text-background-opacity": 1,
                                     "text-background-padding": 2 } },
        ...Object.entries(KIND_COLOR).map(([k, v]) => ({ selector: `edge[kind = "${k}"]`, style: { "line-color": css(v), "target-arrow-color": css(v) } })),
        { selector: 'edge[conf = "추정"]', style: { "line-style": "dashed" } },
        { selector: 'edge[status = "후보"]', style: { opacity: 0.4 } },
      ],
      layout: { name: g.nodes.some(n => n.center) ? "concentric" : "cose", animate: false, padding: 30,
                concentric: (n) => n.data("center") ? 2 : 1, levelWidth: () => 1, minNodeSpacing: 40 },
      wheelSensitivity: 0.3, maxZoom: 1.4,
    });
    cy.on("tap", "node", (ev) => { $("e-center").value = ev.target.id(); loadGraph(); });
  }

  function drawCandidates(cands) {
    $("e-count").textContent = `${cands.length}건`;
    $("e-cands").innerHTML = cands.length ? cands.map(e => `
      <div class="ecand" data-id="${e.id}">
        <div class="row">
          <b>${esc(e.src)}</b> <span class="badge k-${esc(e.kind)}">${esc(e.kind)}</span> <b>${esc(e.dst)}</b>
          <span class="badge ${e.confidence === "공시" ? "ok" : ""}">${esc(e.confidence)}</span>
          <span class="tiny">#${e.id} · ${esc(e.created_by === "claude" ? "Claude" : e.created_by === "byeong" ? "병철" : e.created_by)} · ${esc(e.created_at?.slice(0, 16))}</span>
        </div>
        ${e.section || e.as_of ? `<div class="tiny">${esc([e.section, e.as_of].filter(Boolean).join(" · "))}</div>` : ""}
        ${e.source_url ? `<div class="tiny"><a href="${esc(e.source_url)}" target="_blank" rel="noopener">${esc(e.source_url)}</a></div>` : ""}
        ${e.note ? `<p class="gtext">${esc(e.note)}</p>` : ""}
        <div class="decide">
          <textarea placeholder="판단 근거 (필수)"></textarea>
          <div class="btns">${meta.edge_decisions.map(d => `<button type="button" data-d="${d}" disabled>${d}</button>`).join("")}<span class="error"></span></div>
        </div>
      </div>`).join("") : `<p class="tiny">결정할 후보가 없습니다.</p>`;
  }

  async function decideEdge(btn) {
    const box = btn.closest(".ecand"), err = box.querySelector(".error");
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
        src: $("ef-src").value, dst: $("ef-dst").value, kind: $("ef-kind").value, confidence: $("ef-conf").value,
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
    for (const id of ["e-center", "e-hops", "e-cand"]) $(id).addEventListener("change", loadGraph);
    $("e-kinds").addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      b.setAttribute("aria-pressed", b.getAttribute("aria-pressed") !== "true"); loadGraph();
    });
    $("e-cands").addEventListener("input", (e) => {
      if (e.target.tagName !== "TEXTAREA") return;
      for (const b of e.target.closest(".ecand").querySelectorAll("button[data-d]")) b.disabled = !e.target.value.trim();
    });
    $("e-cands").addEventListener("click", (e) => { const b = e.target.closest("button[data-d]"); if (b && !b.disabled) decideEdge(b); });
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
    refreshView();
  }

  document.addEventListener("tabshown", (e) => {
    if (e.detail !== "finance") return;
    if (!started) start().catch(err => { $("f-status").textContent = err.message; });
    else { loadStatus(); refreshView(); }
  });
  // 명암을 바꾸면 차트 색도 다시
  document.addEventListener("click", (e) => { if (e.target.id === "theme" && started) setTimeout(() => refreshView(), 50); });
})();
