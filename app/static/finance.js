// 금융 탭 (6단계): ④ 섹터 상대강도 ⑦ 분기 실적 궤적 (① 아침 신문은 fin_paper.js, ② 내 포트폴리오는 fin_portfolio.js, ③ 보유 종목 호재·악재는 fin_news.js,
// ⑤ 섹터 내러티브는 fin_narrative.js, ⑧ 심층 분석(+기업 관계, v43 — 관계 그래프 화면은 없앰)은 fin_dossier.js).
// 화면 번호는 왼쪽 메뉴의 위→아래 순서 (v44, 2026-11-11 다시 매김 — 옛 번호 ①포트폴리오 ②섹터 ③실적 ④호재·악재 ⑤심층 ⑥판단 ⑦유튜브 ⑧거시).
// 차트는 Chart.js (CDN, 금융 탭을 처음 열 때만 불러옴).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const CDN = {
    Chart: "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.js",
    cytoscape: "https://cdn.jsdelivr.net/npm/cytoscape@3.30.2/dist/cytoscape.min.js",
  };

  let meta = null, started = false, view = "portfolio", poll = null;
  const charts = {};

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
  // 작은 캔들 (최근 40거래일, 지수를 따라가는 ETF 일봉) — 한국식: 오름(종가 ≥ 시가) 빨강 · 내림 파랑
  function miniCandles(bars) {
    if (!bars || bars.length < 2) return "";
    const w = 120, h = 30, lo = Math.min(...bars.map(b => b.l)), hi = Math.max(...bars.map(b => b.h)), span = hi - lo || 1;
    const Y = (v) => (h - 1 - (v - lo) / span * (h - 2)).toFixed(1), step = w / bars.length, bw = Math.max(step * 0.62, 0.8);
    return `<svg class="spark candles" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">` + bars.map((b, i) => {
      const x = i * step + step / 2, up = b.c >= b.o, top = Y(Math.max(b.o, b.c)), bot = Y(Math.min(b.o, b.c));
      return `<g class="${up ? "ixup" : "ixdown"}"><line x1="${x.toFixed(1)}" x2="${x.toFixed(1)}" y1="${Y(b.h)}" y2="${Y(b.l)}"/>`
        + `<rect x="${(x - bw / 2).toFixed(1)}" y="${top}" width="${bw.toFixed(1)}" height="${Math.max(bot - top, 0.6).toFixed(1)}"/></g>`;
    }).join("") + "</svg>";
  }
  async function loadIndices() {
    let d, c = { indices: [] };
    try { [d, c] = await Promise.all([api("/indices"), api("/index-candles").catch(() => ({ indices: [] }))]); }
    catch (e) { $("f-indices-info").textContent = e.message; return; }
    const cmap = Object.fromEntries((c.indices ?? []).map(x => [x.id, x]));
    $("f-indices").innerHTML = d.indices.map(i => {
      const cx = cmap[i.id] ?? {};
      return i.close == null
      ? `<div class="ix empty"><div class="ixn">${esc(i.name)}</div><div class="tiny">아직 없음 — [지금 새로 받기]</div></div>`
      : `<button type="button" class="ix" data-candle="${esc(cx.symbol ?? "")}" title="누르면 아래에 ${esc(i.name)} 캔들 (일·주·월봉, 이동평균)">
          <div class="ixn">${esc(i.name)}${i.proxy ? ` <span class="tiny">(${esc(i.symbol)} 로 대신)</span>` : ""}</div>
          <div class="ixv">${fmtNum(i.close)}</div>
          <div class="ixc ${pctCls(i.change_pct)}">${i.change == null ? "" : (i.change > 0 ? "+" : "") + fmtNum(i.change)} ${pctTxt(i.change_pct)}</div>
          ${cx.bars?.length ? miniCandles(cx.bars) : spark(i.spark)}
          <div class="tiny"${i.estimated?.length ? ` title="${esc(i.estimate_note ?? "")}"` : ""}>${esc(i.date.slice(5).replace("-", "/"))} 종가${i.estimated?.length ? ` <b>(추정 · FRED ${esc((i.fred_date ?? "").slice(5).replace("-", "/"))}까지)</b>` : ""}${cx.symbol ? ` · 캔들 ${esc(cx.symbol)}` : ""}</div>
          <div class="tiny">1개월 <span class="${pctCls(i.month_pct)}">${pctTxt(i.month_pct)}</span> · 올해 <span class="${pctCls(i.ytd_pct)}">${pctTxt(i.ytd_pct)}</span></div>
        </button>`;
    }).join("");
    const proxy = d.indices.find(i => i.proxy);
    $("f-indices-info").textContent = `숫자 = 미국 장 마감 지수 종가(FRED) · 작은 캔들 = 최근 40거래일, 지수를 따라가는 ETF 일봉으로 대신(지수 자체의 시가·고가·저가는 무료 출처가 없음) · 받은 때 ${d.fetched_at ? d.fetched_at.slice(5, 16) : "아직"} (3시간마다 확인)`
      + (c.loading ? " · 캔들 처음 받는 중(1~2분)…" : "")
      + (proxy ? ` · ${proxy.name}: ${proxy.proxy}` : "")
      + d.indices.filter(i => i.estimate_note).map(i => ` · ${i.name}: ${i.estimate_note}`).join("") + (d.errors?.length ? ` · 오류: ${d.errors.join(" / ")}` : "");
    if (c.loading) setTimeout(loadIndices, 20000);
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
    if (run) poll = setTimeout(async () => { await loadStatus(); if (!(await api("/status")).auto?.running) { refreshView(true); loadIndices(); window.finCandle?.reload(); } }, 3000);
    return s;
  }

  async function refreshAll() {
    try { await api("/refresh", { method: "POST", body: { part: "all" } }); }
    catch (e) { $("f-errors").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
    loadStatus();
  }

  // 거시 선행·후행 화면은 2026-10-10 병철 요청으로 뺐다 (서버 API /macro/* 와 MCP macro_lead_lag 는 그대로).
  // 그 자리는 '내 포트폴리오 · 상관' (fin_portfolio.js, 지금 번호 ②).

  // ---------------------------------------------------------------- ④ 섹터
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
          <td class="tiny">${x.companies.join(", ") || "없음 — ⑦에서 기업을 추가하면 계산됨"}</td></tr>`).join("") + "</tbody>";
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

  // ---------------------------------------------------------------- ⑦ 기업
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
                  ["net_income", "순이익"], ["rnd", "연구개발비"], ["sga", "판관비"], ["da", "감가상각"], ["capex", "설비투자"], ["ocf", "영업현금흐름"],
                  ["fcf", "FCF"], ["inventory", "재고"]];
    const cell = (q, k) => {
      const v = q[k];
      if (v == null) return "–";
      const star = (q.derived ?? []).includes(k) ? "*" : (q.av ?? []).includes(k) ? " (AV)" : "";
      return k.endsWith("margin") ? v.toFixed(1) + "%" : B(v) + star;
    };
    // v26: 계산하거나 다른 출처로 메운 지표의 정의, 그래도 비어 있는 지표
    const blank = Object.values(d.blanks ?? {});
    $("co-notes").innerHTML = [...(d.notes ?? []).map(n => `· ${esc(n)}`),
                               blank.length ? `· 공시 숫자에 없어 비어 있는 지표: ${esc(blank.join(", "))}` : ""].filter(Boolean).join("<br>");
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

  // ---------------------------------------------------------------- 화면 전환
  async function refreshView(all = false) {
    try {
      if (view === "portfolio") {
        document.dispatchEvent(new CustomEvent("finportfolio", { detail: { all } }));   // fin_portfolio.js (v20) — 바구니 실험실(v25)
      }
      if (view === "paper") document.dispatchEvent(new CustomEvent("finpaper"));   // fin_paper.js (v44) 아침 신문
      if (view === "narrative") document.dispatchEvent(new CustomEvent("finnarrative"));   // fin_narrative.js (v44) 섹터 내러티브
      if (view === "duel") document.dispatchEvent(new CustomEvent("finduel"));   // fin_duel.js (v47) 리포트 대결 → v57 ⑤ 보고서 대결
      if (view === "build") document.dispatchEvent(new CustomEvent("finbuild"));   // fin_build.js (v57) ③ 기업 분석 · 포트폴리오 구성
      if (view === "sector") await loadSector();
      if (view === "company") await initCompany();
      if (view === "news") document.dispatchEvent(new CustomEvent("finnews"));   // fin_news.js (v43) 보유 종목 호재·악재
      if (view === "dossier") document.dispatchEvent(new CustomEvent("findossier"));   // fin_dossier.js
      if (view === "judgment") window.judgmentUI?.mount($("fv-judgment"), "금융");   // judgment.js (v18)
      if (view === "youtube") window.ytUI?.mount($("f-youtube"), "금융");   // youtube.js (v29)
      if (view === "macro") window.ytCharts?.mountMacro($("fv-macro"));   // yt_charts.js (v35) 거시경제 · 유튜브 장표
    } catch (e) { console.error(e); }
  }

  function setView(v) {
    view = v;
    const old = document.querySelector(`#f-oldviews button[data-view="${v}"]`);   // v57: 숨긴 화면으로 가면 접힌 칸을 펼쳐 둠
    if (old) $("f-oldviews").open = true;
    for (const b of document.querySelectorAll("#f-views button[data-view]")) b.setAttribute("aria-selected", b.dataset.view === v);
    for (const s of document.querySelectorAll(".fview")) s.hidden = s.id !== `fv-${v}`;
    refreshView();
  }

  async function start() {
    started = true;
    meta = await api("/meta");
    $("g-metric").innerHTML += Object.entries(meta.metrics).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
    $("co-new-sector").innerHTML += Object.entries(meta.sectors).map(([k, v]) => `<option value="${k}">${esc(v)} ${k}</option>`).join("");

    $("f-refresh").addEventListener("click", refreshAll);
    $("f-views").addEventListener("click", (e) => { const b = e.target.closest("button[data-view]"); if (b) setView(b.dataset.view); });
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
    for (const key of ["sector", "company"]) {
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
    $("f-indices").addEventListener("click", (e) => {   // 지수 칸을 누르면 바로 아래 캔들이 그 지수로 (fin_portfolio.js)
      const b = e.target.closest("[data-candle]"); if (!b) return;
      window.finCandle?.showIndex(b.dataset.candle);
    });
    refreshView();
  }

  // fin_dossier.js · fin_news.js 가 쓰는 것: 화면 전환, 차트, meta(관계 종류 등)
  window.finUI = {
    setView: (v) => setView(v),
    loadScript: (n) => loadScript(n),
    api: (p, o) => api(p, o),
    css: (n) => css(n),
    chart: (k, id, cfg) => chart(k, id, cfg),
    meta: () => meta,
  };


  document.addEventListener("tabshown", (e) => {
    if (e.detail !== "finance") return;
    if (!started) start().catch(err => { $("f-status").textContent = err.message; });
    else { loadStatus(); refreshView(); }
  });
  // 명암을 바꾸면 차트 색도 다시
  document.addEventListener("click", (e) => { if (e.target.id === "theme" && started) setTimeout(() => refreshView(), 50); });
})();
