// 금융 탭 맨 위 '지수 캔들'과 ② 내 포트폴리오 · 상관 (v20, 병철 요청 2026-10-10).
// - 캔들: Chart.js 막대 두 겹(가는 막대 = 고가~저가 꼬리, 굵은 막대 = 시가~종가 몸통) + 이동평균 선 6개 + 거래량. 플러그인 없이 Chart.js 만.
// - 히트맵: 넓이 = 평가금액(원화 환산), 색 = 수익률 — FINVIZ 색(오름 초록·내림 빨강, 0 은 짙은 회색, v22 병철 요청). 직사각형 나누기(squarified treemap)는 직접 계산.
// - 바구니 실험실(v25 → v27 → v33 세부 그룹): 왼쪽 목록에서 끌어 바구니에 넣고 빼고 바꾸기 → 계좌 총액 안에서 주식 수 → 가격 그래프 vs S&P 500 · 3~24개월 상회/하회 · 상관 표.
(() => {
  const $ = (id) => document.getElementById(id);

  // v61.1 (2026-12-01 병철 '토스 수익률과 괴리'): 장외에는 정규장 종가 기준이라 토스 앱(장전·장후·주간거래 가격)과 다르다 —
  // 같은 조회 때 토스가 준 현재가(last_toss)로 다시 보면 얼마인지 함께 적어, 차이가 '가격 기준' 때문인지 바로 보이게.
  function tossGap(s, items) {
    if (!s?.price_basis || s.price_basis.mode === "live" || !items?.length) return "";
    let v = 0, vt = 0;
    for (const it of items) {
      const vk = Number(it.value_krw) || 0;
      if (!vk) continue;
      v += vk;
      vt += it.last_toss && it.last ? vk * it.last_toss / it.last : vk;
    }
    const base = s.basis?.krw?.pl_rate ?? s.pl_rate;
    if (!v || base == null || Math.abs(vt / v - 1) < 0.0005) return "";
    const r = ((1 + base / 100) * vt / v - 1) * 100;
    return ` · 토스 앱 현재가(장외 거래 포함)로 보면 원화 수익률 ≈ ${r > 0 ? "+" : ""}${r.toFixed(2)}% (차이 ${(r - base) > 0 ? "+" : ""}${(r - base).toFixed(2)}%p = 정규장 마감 뒤 가격 움직임)`;
  }
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const api = (p, o) => window.finUI.api(p, o);
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* 저장 안 돼도 화면은 그대로 */ } },
  };
  const MA = [5, 10, 20, 60, 120, 200];
  const MA_COLOR = { 5: "--ma5", 10: "--ma10", 20: "--ma20", 60: "--ma60", 120: "--ma120", 200: "--ma200" };
  const N_DEFAULT = { d: 120, w: 120, m: 120 };
  const charts = {};

  function waitChart() {
    if (window.Chart) return Promise.resolve();
    return new Promise((ok, fail) => {
      let t = 0;
      const iv = setInterval(() => {
        if (window.Chart) { clearInterval(iv); ok(); }
        else if ((t += 200) > 12000) { clearInterval(iv); window.finUI.loadScript("Chart").then(ok, fail); }
      }, 200);
    });
  }
  function mkChart(key, canvas, cfg) {
    charts[key]?.destroy();
    if (!canvas || !window.Chart) return null;
    Chart.defaults.color = css("--muted");
    Chart.defaults.borderColor = css("--line");
    Chart.defaults.font.family = css("--sans") || "sans-serif";
    Chart.defaults.font.size = 11;
    charts[key] = new Chart(canvas, cfg);
    return charts[key];
  }
  const num = (v, d = 2) => v == null ? "–" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const won = (v) => v == null ? "–" : `${Math.round(v).toLocaleString("ko-KR")}원`;
  const sgn = (v, d = 2) => v == null ? "–" : `${v > 0 ? "+" : ""}${Number(v).toFixed(d)}%`;
  const updn = (v) => v == null ? "" : v > 0 ? "ixup" : v < 0 ? "ixdown" : "";
  const money = (v, cur) => v == null ? "–" : cur === "KRW" ? won(v) : `$${num(v)}`;

  // ================================================================ 캔들 상자 (맨 위 지수 · 종목)
  function CandleBox(root, opt) {
    const p = opt.prefix;
    const saved = store.get(`candle:${p}`, {});
    const st = { symbol: opt.symbol, title: opt.title ?? "", tf: saved.tf ?? "d", n: saved.n ?? null, on: saved.on ?? MA.slice(), data: null };
    const headHTML = `
        <b class="ptitle" id="${p}-title"></b><span class="tiny" id="${p}-sub"></span>
        <span class="row" style="margin-left:auto">
          ${opt.picker ? `<span class="seg pseg" id="${p}-pick" role="group" aria-label="지수 고르기"></span>` : ""}
          <span class="seg pseg" id="${p}-tf" role="group" aria-label="봉 단위">
            <button type="button" data-tf="d">일봉</button><button type="button" data-tf="w">주봉</button><button type="button" data-tf="m">월봉</button>
          </span>
          <label class="field">봉 <select id="${p}-n"><option>60</option><option>120</option><option>250</option><option>500</option><option value="1000">1000</option></select></label>
          ${opt.closable ? `<button type="button" class="mini" id="${p}-close">닫기</button>` : ""}
        </span>`;
    // 머리줄은 패널의 첫 줄(.row)에 넣는다 — fold.js 가 그 줄에 [접기]를 붙이므로 innerHTML 로 덮지 않고 앞에 끼움
    if (opt.head) opt.head.insertAdjacentHTML("afterbegin", headHTML);
    root.innerHTML = (opt.head ? "" : `<div class="row">${headHTML}</div>`) + `
      <div class="row matog" id="${p}-ma" aria-label="이동평균선 켜고 끄기">
        <span class="tiny">이동평균</span>
        ${MA.map(k => `<label class="matag"><input type="checkbox" data-ma="${k}"><i style="--c:var(${MA_COLOR[k]})"></i>${k}</label>`).join("")}
      </div>
      <div class="chartbox candlebox"><canvas id="${p}-chart"></canvas></div>
      <p class="tiny" id="${p}-info"></p>`;
    const sync = () => {
      for (const b of document.querySelectorAll(`#${p}-tf button`)) b.setAttribute("aria-pressed", b.dataset.tf === st.tf);
      $(`${p}-n`).value = String(st.n ?? N_DEFAULT[st.tf]);
      for (const c of document.querySelectorAll(`#${p}-ma input`)) c.checked = st.on.includes(+c.dataset.ma);
      store.set(`candle:${p}`, { tf: st.tf, n: st.n, on: st.on });
    };
    $(`${p}-tf`).addEventListener("click", (e) => {
      const b = e.target.closest("button[data-tf]"); if (!b || b.dataset.tf === st.tf) return;
      st.tf = b.dataset.tf; st.n = null; sync(); load();
    });
    $(`${p}-n`).addEventListener("change", () => { st.n = +$(`${p}-n`).value; sync(); load(); });
    $(`${p}-ma`).addEventListener("change", (e) => {
      const k = +e.target.dataset.ma; if (!k) return;
      st.on = e.target.checked ? [...new Set([...st.on, k])] : st.on.filter(x => x !== k);
      sync();
      const ch = charts[p];
      if (ch) { for (const ds of ch.data.datasets) if (ds.ma) ds.hidden = !st.on.includes(ds.ma); ch.update("none"); }
    });
    if (opt.closable) $(`${p}-close`).addEventListener("click", () => opt.onClose?.());

    async function load() {
      if (!st.symbol) { $(`${p}-info`).textContent = "아직 고른 종목이 없습니다."; return; }
      $(`${p}-title`).textContent = st.title || st.symbol;
      $(`${p}-info`).textContent = "불러오는 중… (처음 보는 종목·월봉은 과거 일봉을 받느라 10~40초 걸릴 수 있습니다)";
      let d;
      const q = { tf: st.tf, n: st.n ?? N_DEFAULT[st.tf] };
      // 'M:아이디' = 시장 지표(지수·원자재·환율·금리, v23 fin_markets.js) — 출처를 서버가 골라 줌
      const url = st.symbol.startsWith("M:") ? `/markets/candles?${new URLSearchParams({ id: st.symbol.slice(2), ...q })}`
        : `/candles?${new URLSearchParams({ symbol: st.symbol, ...q })}`;
      const my = st.seq = (st.seq ?? 0) + 1;   // 그사이 다른 것을 고르면 늦게 온 답은 버림
      try { d = await api(url); }
      catch (e) { if (my === st.seq) $(`${p}-info`).innerHTML = `<span class="error">${esc(e.message)}</span>`; return; }
      if (my !== st.seq) return;
      st.data = d;
      await waitChart().catch(() => {});
      draw();
    }
    function draw() {
      const d = st.data; if (!d) return;
      const title = opt.picker && d.index ? d.index.name : (st.title || d.name || d.symbol);
      $(`${p}-title`).textContent = title;
      const last = d.bars.at(-1), prev = d.bars.at(-2), dg = d.rate ? 3 : 2;
      const chg = !prev ? "" : d.rate ? `${last.c - prev.c > 0 ? "+" : ""}${((last.c - prev.c) * 100).toFixed(0)}bp` : sgn((last.c / prev.c - 1) * 100);
      $(`${p}-sub`).innerHTML = last ? `${esc(d.market ? d.source : d.symbol)} · ${esc(d.tf_label)} · 마지막 ${esc(last.end ?? last.t)} ${d.line ? "값" : "종가"} <b>${num(last.c, dg)}${d.unit === "%" || d.unit === "%p" ? "%" : ""}</b>`
        + (prev ? ` <span class="${updn(last.c - prev.c)}">${chg}</span>` : "") : "";
      if (opt.picker) for (const b of document.querySelectorAll(`#${p}-pick button`)) b.setAttribute("aria-pressed", !!d.index && b.dataset.sym === d.symbol);
      const up = css("--up") || "#c0392b", dn = css("--down") || "#2d5da1";
      const B = d.bars, col = B.map(b => b.c >= b.o ? up : dn);
      const alpha = (c) => c.startsWith("#") && c.length === 7 ? c + "55" : c;
      const maSets = MA.map(k => ({ type: "line", label: `MA${k}`, ma: k, data: d.ma[String(k)], borderColor: css(MA_COLOR[k]), backgroundColor: css(MA_COLOR[k]),
          borderWidth: k >= 120 ? 1.6 : 1.1, pointRadius: 0, pointHoverRadius: 0, spanGaps: false, hidden: !st.on.includes(k), yAxisID: "y", order: 1 }));
      if (d.line) {   // 종가만 있는 출처(FRED 환율·금리·유가): 캔들 대신 선 + 이동평균
        mkChart(p, $(`${p}-chart`), {
          data: { labels: B.map(b => b.t), datasets: [
            { type: "line", label: d.name, data: B.map(b => b.c), borderColor: css("--clay"), backgroundColor: css("--clay"), borderWidth: 2, pointRadius: 0, pointHoverRadius: 2, yAxisID: "y", order: 2 },
            ...maSets] },
          options: { animation: false, responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
            scales: { x: { ticks: { maxTicksLimit: 8, autoSkip: true, maxRotation: 0 }, grid: { display: false } },
              y: { position: "right", grace: "3%", beginAtZero: false } },
            plugins: { legend: { labels: { boxWidth: 14, boxHeight: 2 } },
              tooltip: { filter: (it) => it.raw != null, callbacks: { label: (c) => `${c.dataset.label} ${num(c.raw, dg)}` } } } },
        });
        drawInfo(d);
        return;
      }
      const ds = [
        { type: "bar", label: "_body", data: B.map(b => b.o === b.c ? [b.o * 0.9997, b.c * 1.0003] : [Math.min(b.o, b.c), Math.max(b.o, b.c)]),
          backgroundColor: col, grouped: false, barPercentage: 0.78, categoryPercentage: 0.92, yAxisID: "y", order: 2 },
        { type: "bar", label: "_wick", data: B.map(b => [b.l, b.h]), backgroundColor: col, grouped: false, barThickness: 1, yAxisID: "y", order: 3 },
        ...maSets,
        { type: "bar", label: "_vol", data: B.map(b => b.v), backgroundColor: col.map(alpha), grouped: false, yAxisID: "yv", order: 4 },
      ];
      mkChart(p, $(`${p}-chart`), {
        data: { labels: B.map(b => b.t), datasets: ds },
        options: {
          animation: false, responsive: true, maintainAspectRatio: false,
          interaction: { mode: "index", intersect: false },
          scales: {
            x: { ticks: { maxTicksLimit: 8, autoSkip: true, maxRotation: 0 }, grid: { display: false } },
            y: { position: "right", stack: "pv", stackWeight: 4, grace: "2%", beginAtZero: false },
            yv: { position: "right", stack: "pv", stackWeight: 1, offset: true, beginAtZero: true, ticks: { display: false }, grid: { display: false } },
          },
          plugins: {
            legend: { labels: { boxWidth: 14, boxHeight: 2, filter: (it) => !it.text.startsWith("_") } },
            tooltip: {
              filter: (it) => it.dataset.label !== "_wick" && it.raw != null,
              callbacks: {
                label: (c) => {
                  const b = B[c.dataIndex];
                  if (c.dataset.label === "_body") {
                    const pb = B[c.dataIndex - 1];
                    return `시가 ${num(b.o, dg)} · 고가 ${num(b.h, dg)} · 저가 ${num(b.l, dg)} · 종가 ${num(b.c, dg)}${pb ? ` (${sgn((b.c / pb.c - 1) * 100)})` : ""}`;
                  }
                  if (c.dataset.label === "_vol") return b.v == null ? "" : `거래량 ${Math.round(b.v).toLocaleString("ko-KR")}`;
                  return `${c.dataset.label} ${num(c.raw, dg)}`;
                },
              },
            },
          },
        },
      });
      drawInfo(d);
    }
    function drawInfo(d) {
      const notReady = MA.filter(k => !d.ma_ready[String(k)]);
      $(`${p}-info`).innerHTML = [
        d.source_info ? `<b>${esc(d.source_info.note)}</b>` : "",
        d.index ? `<b>지수 자체가 아니라 ${esc(d.index.note)}</b>의 캔들입니다 — 미국 지수의 시가·고가·저가는 무료로 받을 곳이 없어서 같은 모양으로 움직이는 ETF 로 대신합니다(맨 위 숫자는 FRED 지수 종가).` : "",
        `${esc(d.adjusted)} · 출처 ${esc(d.source ?? "")} · ${esc(d.first ?? "")}부터 ${d.total.toLocaleString()}개 ${esc(d.tf_label)}`,
        `이동평균 = 최근 N개 ${esc(d.tf_label)} 종가의 평균 (MA20 = 일봉이면 약 한 달, 주봉이면 약 다섯 달)`,
        notReady.length ? `봉이 모자라 아직 못 그리는 선: ${notReady.map(k => "MA" + k).join(", ")}` : "",
        d.error ? `<span class="error">새로 받기 실패(있는 값으로 그림): ${esc(d.error)}</span>` : "",
      ].filter(Boolean).join(" · ");
    }
    sync();
    return {
      show(symbol, title) { st.symbol = symbol; st.title = title ?? ""; load(); },
      reload: load, redraw: draw, state: st,
      setPicker(list) {
        const el = $(`${p}-pick`); if (!el) return;
        el.innerHTML = list.filter(x => x.symbol).map(x => `<button type="button" data-sym="${esc(x.symbol)}" title="${esc(x.note ?? "")}">${esc(x.name)}</button>`).join("");
        el.onclick = (e) => { const b = e.target.closest("button[data-sym]"); if (b) { opt.onPick?.(b.dataset.sym); } };
      },
    };
  }

  // ---- 맨 위 지수 캔들
  let top = null, topReady = false;
  async function initTop() {
    if (topReady) return;
    topReady = true;
    top = CandleBox($("f-candle"), { prefix: "ixc", head: $("f-candle-head"), picker: true, onPick: (s) => showIndex(s) });
    let list = [];
    try { list = (await api("/index-candles?n=5")).indices; } catch { /* 지수 목록이 없어도 SPY 로 */ }
    top.setPicker(list);
    const last = store.get("candle:ix-symbol", "SPY");
    if (String(last).startsWith("M:")) top.show(last); else showIndex(last);
  }
  function showIndex(sym) {
    if (!top || !sym) return;
    store.set("candle:ix-symbol", sym);
    top.show(sym);
  }
  window.finCandle = {
    showIndex: (s) => { initTop(); showIndex(s); $("f-candle").scrollIntoView({ behavior: "smooth", block: "nearest" }); },
    // 시장 지표 칸(fin_markets.js)을 누르면 같은 큰 차트에 그 지표 (v23)
    showMarket: async (id, name) => {
      await initTop();
      store.set("candle:ix-symbol", `M:${id}`);
      top.show(`M:${id}`, name);
      $("f-candle").scrollIntoView({ behavior: "smooth", block: "nearest" });
    },
    reload: () => { top?.reload(); },
  };

  // ================================================================ ② 내 계좌
  let pf = null, metric = store.get("pf:metric", "pl_rate"), pfBox = null;
  // v36 원화 기준 · 달러 기준 (병철 2026-10-21): 원화 = 살 때 환율로 매입·지금 환율로 평가(주가 + 환율 효과), 달러 = 주가만
  let basis = store.get("pf:basis", "KRW");
  const usd = (v) => v == null ? "–" : `${v < 0 ? "−" : ""}$${num(Math.abs(v))}`;
  const amt = (v) => basis === "USD" ? usd(v) : won(v);
  const plus = (v, f) => v == null ? "–" : `${v > 0 ? "+" : ""}${f(v)}`;
  const SCALE = { pl_rate: 30, day_rate: 3 };   // 색이 가장 짙어지는 수익률 (%) — 오늘은 FINVIZ 와 같은 ±3%
  // FINVIZ 지도 색 7단계 (−3 · −2 · −1 · 0 · +1 · +2 · +3 칸). 그 사이는 RGB 를 선형으로 섞는다.
  const FINVIZ = ["#f63538", "#bf4045", "#8b444e", "#414554", "#35764e", "#2f9e4f", "#30cc5a"].map(h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16)));

  async function loadPortfolio(refresh = "auto") {
    $("pf-err").textContent = "";
    $("pf-src").textContent = refresh === "now" ? "토스증권에서 받는 중…" : "불러오는 중…";
    try { pf = await api(`/portfolio?refresh=${refresh}`); }
    catch (e) { $("pf-err").textContent = e.message; $("pf-src").textContent = ""; return; }
    drawPortfolio();
    // v67 (병철 2026-12-04 '하나증권 종목이 정규장에 안 움직임'): 정규장 종목이 있으면 5분마다 조용히 다시 불러 현재가를 반영.
    // 화면이 안 보이거나 '직접 적기' 칸을 여는 중이면(적던 글이 지워지지 않게) 건너뛴다.
    // v67.2: 정규장 종목이 있으면 1분마다(다른 계좌 종목 현재가는 서버가 60초 묶음, 토스 계좌는 5분마다 새로), 장외여도 5분마다 —
    // 장이 열리기 전에 화면을 열어 둔 채로 두면 전에는 다시 불러오지 않아 정규장이 열려도 안 움직였다.
    clearTimeout(loadPortfolio.timer);
    const mode = pf?.current?.summary?.price_basis?.mode;
    const wait = (mode === "live" || mode === "mixed") ? 60000 : 300000;
    const tick = () => {
      if (document.hidden || $("pf-manualbox")?.open || !$("pf-heat")?.offsetParent) { loadPortfolio.timer = setTimeout(tick, wait); return; }
      loadPortfolio("auto");
    };
    loadPortfolio.timer = setTimeout(tick, wait);
  }

  function drawPortfolio() {
    const d = pf; if (!d) return;
    const cur = d.current;
    for (const b of document.querySelectorAll("#pf-metric button")) b.setAttribute("aria-pressed", b.dataset.m === metric);
    $("pf-err").innerHTML = d.error ? `${esc(d.error)}${cur?.source === "manual" ? " — 아래는 직접 적은 보유 종목입니다." : ""}` : "";
    $("pf-manual").value = (d.manual ?? []).map(m => `${m.symbol} ${m.qty} ${m.avg}${m.currency && m.currency !== (/^\d/.test(m.symbol) ? "KRW" : "USD") ? " " + m.currency : ""}${m.buy_fx ? " " + m.buy_fx : ""}`).join("\n");
    if (!d.toss_ready && !(d.manual ?? []).length) $("pf-manualbox").open = true;
    drawExtraList(d.manual ?? []);
    if (!cur || !cur.items?.length) {
      $("pf-src").textContent = d.toss_ready ? "토스증권 계좌" : "토스증권 키 없음";
      $("pf-cards").innerHTML = `<div class="panel empty"><b>보유 종목이 없습니다</b>${d.toss_ready ? "토스증권 계좌에 보유 종목이 없거나 아직 받지 못했습니다. [지금 받기]를 눌러 보세요." : "아래 '보유 종목 직접 적기'에 적어 주세요."}</div>`;
      $("pf-heat").innerHTML = ""; $("pf-heat").hidden = true; $("pf-table").innerHTML = ""; $("pf-legend").textContent = ""; $("pf-histbox").hidden = true;
      return;
    }
    const s = cur.summary;
    const PB = s.price_basis, cds = Object.keys(PB?.close_dates ?? {}).sort();
    const pbTxt = !PB ? "" : PB.mode === "live" ? " · 정규장 — 조회 시각 현재가 기준 (5분마다 새로)"
      : PB.mode === "close" ? ` · 장외 — ${cds.length ? cds.map(d => d.slice(5)).join("·") + " " : "최근 "}정규장 종가 기준 (애프터·프리마켓 가격 뺌)`
      : ` · 정규장 종목은 현재가, 장외 종목(${esc((PB.closed ?? []).join(", "))})은 ${cds.map(d => d.slice(5)).join("·")} 정규장 종가`;
    $("pf-src").textContent = `${s.source_label ?? ""}${s.accounts?.length ? " " + s.accounts.join(", ") : ""} · ${cur.taken_at?.slice(5, 16) ?? ""} 조회${pbTxt}`
      + (PB?.missing?.length ? ` · 종가를 못 구해 토스 현재가 그대로: ${PB.missing.join(", ")}` : "")
      + (s.stale_holdings ? ` · ⚠ 토스 계좌를 새로 받지 못해 보유 수량은 ${s.stale_holdings.slice(5, 16)} 기록, 가격만 최신 종가로 다시 계산` : "")
      + (s.extra ? ` · 다른 계좌 ${s.extra.n}종목 합침(${esc(s.extra.symbols.join(", "))})${s.extra.errors?.length ? " ⚠ " + esc(s.extra.errors.join("; ")) : ""}` : "")
      + tossGap(s, cur.items);
    const card = (lbl, big, sub, cls = "") => `<div class="pfcard"><div class="tiny">${lbl}</div><div class="pfbig ${cls}">${big}</div><div class="tiny">${sub}</div></div>`;
    for (const b of document.querySelectorAll("#pf-basis button")) b.setAttribute("aria-pressed", b.dataset.b === basis);
    const B = s.basis || { krw: { value: s.value_krw, cost: s.cost_krw, pl: s.pl_krw, pl_rate: s.pl_rate }, usd: {} };
    const K = B.krw, U = B.usd;
    const fxTxt = s.fx ? `1달러 = ${num(s.fx, 1)}원` : "환율 없음";
    const gap = K.pl_rate != null && U.pl_rate != null ? K.pl_rate - U.pl_rate : null;
    if (basis === "USD") {
      $("pf-cards").innerHTML =
        card("평가금액 (달러)", usd(U.value), `매입 ${usd(U.cost)}`)
        + card("계좌 수익률 — 달러 기준", sgn(U.pl_rate), `${plus(U.pl, usd)} · 주가만의 수익 (환율 효과 없음)`, updn(U.pl_rate))
        + card("오늘", sgn(U.day_rate), plus(U.day_pl, usd), updn(U.day_rate))
        + card("환율", fxTxt, gap != null ? `원화로 보면 ${sgn(K.pl_rate)} — 차이 ${sgn(gap)}p 가 환율 효과` : esc(s.fx_source ?? ""));
    } else {
      $("pf-cards").innerHTML =
        card("평가금액 (원화)", won(K.value), `매입 ${won(K.cost)}${K.buy_fx ? " (살 때 환율)" : ""}`)
        + card("계좌 수익률 — 원화 기준", sgn(K.pl_rate), `${plus(K.pl, won)} = 주가 ${plus(K.price_effect, won)} · 환율 ${plus(K.fx_effect, won)}${s.pl_rate_after_cost != null ? ` · 세금·수수료 빼면 ${sgn(s.pl_rate_after_cost)}` : ""}`, updn(K.pl_rate))
        + card("오늘", sgn(s.day_rate), plus(s.day_pl_krw, won), updn(s.day_rate))
        + card("환율 — 지금 / 살 때", `${fxTxt}`, K.buy_fx ? `평균 매수 ${num(K.buy_fx, 1)}원 (${esc(K.buy_fx_how)}) · 달러로는 ${sgn(U.pl_rate)}` : `살 때 환율 ${esc(K.buy_fx_how ?? "모름")}`);
    }
    $("pf-heat").hidden = false;
    drawHeat(cur.items);
    const rateName = basis === "USD" ? "달러 기준 총 수익률(주가만)" : "원화 기준 총 수익률(평균 매수 환율로 추정)";
    $("pf-legend").innerHTML = `넓이 = 평가금액 · 색 = ${metric === "pl_rate" ? rateName : (PB?.mode === "close" ? "오늘 수익률(최근 정규장 종가 ÷ 그 전 거래일 종가)" : "오늘 수익률(전날 종가 대비)")} — `
      + `<span class="hmscale fvscale">${[-3, -2, -1, 0, 1, 2, 3].map(k => `<i style="background:${hmColor(k / 3 * SCALE[metric], metric)}">${k ? (k > 0 ? "+" : "−") + Math.abs(k / 3 * SCALE[metric]) + "%" : "0"}</i>`).join("")}</span> (FINVIZ 색) · 칸을 누르면 아래에 그 종목 캔들`
      + (s.errors?.length ? ` · <span class="error">${esc(s.errors.join(" / "))}</span>` : "");
    const krwV = basis !== "USD";
    $("pf-table").innerHTML = `<thead><tr><th>종목</th><th class="num">수량</th><th class="num">평균 단가</th><th class="num">현재가</th><th class="num">평가(${krwV ? "원" : "달러"})</th><th class="num">비중</th>`
      + (krwV ? `<th class="num" title="주가만의 수익률 (그 종목 통화)">주가 수익률</th><th class="num" title="평균 매수 환율로 추정한 원화 수익률 (종목마다 산 날이 달라 실제와 조금 다를 수 있음)">원화 수익률</th><th class="num">환율 효과</th>`
              : `<th class="num">수익률</th><th class="num">손익($)</th>`)
      + `<th class="num">오늘</th></tr></thead><tbody>`
      + cur.items.map(it => `<tr class="click" data-sym="${esc(it.symbol)}" data-name="${esc(it.name)}">
          <td><b>${esc(it.name)}</b> <span class="tiny">${esc(it.symbol)}</span></td><td class="num">${num(it.qty, it.qty % 1 ? 4 : 0)}</td>
          <td class="num">${money(it.avg, it.currency)}</td><td class="num">${money(it.last, it.currency)}</td><td class="num">${krwV ? won(it.value_krw) : usd(it.value_usd)}</td>
          <td class="num">${it.weight == null ? "–" : it.weight.toFixed(1) + "%"}</td>
          <td class="num ${updn(it.pl_rate)}">${sgn(it.pl_rate)}</td>`
          + (krwV ? `<td class="num ${updn(it.pl_rate_krw)}">${sgn(it.pl_rate_krw)}</td><td class="num ${updn(it.fx_effect_krw)}">${it.currency === "USD" ? plus(it.fx_effect_krw, won) : "–"}</td>`
                  : `<td class="num ${updn(it.pl_usd)}">${plus(it.pl_usd, usd)}</td>`)
          + `<td class="num ${updn(it.day_rate)}">${sgn(it.day_rate)}</td></tr>`).join("") + "</tbody>";
    $("pf-buyfx").value = pf.buy_fx_manual ?? "";
    $("pf-buyfx").placeholder = K.buy_fx && !pf.buy_fx_manual ? `계산값 ${num(K.buy_fx, 1)}` : "예: 1349.3";
    drawHistory(d.history ?? []);
  }

  function hmColor(r, m) {
    if (r == null) return "#414554";
    const x = Math.max(-1, Math.min(1, r / SCALE[m])) * 3 + 3;   // 0 ~ 6 (FINVIZ 칸 위치)
    const i = Math.min(Math.floor(x), 5), f = x - i, a = FINVIZ[i], b = FINVIZ[i + 1];
    return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(",")})`;
  }

  // 정사각형에 가깝게 나누기 (Bruls·Huizing·van Wijk 2000 의 squarified treemap)
  function squarify(vals, W, H) {
    const total = vals.reduce((a, v) => a + v, 0) || 1;
    const areas = vals.map(v => v / total * W * H);
    const rects = [];
    let x = 0, y = 0, w = W, h = H, row = [], start = 0;
    const worst = (r, side) => { const s = r.reduce((a, b) => a + b, 0), mx = Math.max(...r), mn = Math.min(...r); return Math.max(side * side * mx / (s * s), (s * s) / (side * side * mn)); };
    const lay = (r, i0) => {
      const s = r.reduce((a, b) => a + b, 0);
      if (w >= h) { const cw = s / h; let yy = y; r.forEach((a, k) => { rects[i0 + k] = { x, y: yy, w: cw, h: a / cw }; yy += a / cw; }); x += cw; w -= cw; }
      else { const rh = s / w; let xx = x; r.forEach((a, k) => { rects[i0 + k] = { x: xx, y, w: a / rh, h: rh }; xx += a / rh; }); y += rh; h -= rh; }
    };
    areas.forEach((a, i) => {
      const side = Math.min(w, h);
      if (!row.length || worst([...row, a], side) <= worst(row, side)) row.push(a);
      else { lay(row, start); start = i; row = [a]; }
    });
    if (row.length) lay(row, start);
    return rects;
  }

  function drawHeat(items) {
    const box = $("pf-heat");
    const list = items.filter(it => (it.value_krw ?? 0) > 0);
    const W = box.clientWidth || 800, H = Math.max(240, Math.min(420, W * 0.42));
    box.style.height = `${H}px`;
    const rects = squarify(list.map(it => it.value_krw), W, H);
    box.innerHTML = list.map((it, i) => {
      const r = rects[i], v = metric === "pl_rate" && basis !== "USD" ? (it.pl_rate_krw ?? it.pl_rate) : it[metric], big = r.w > 90 && r.h > 54, mid = r.w > 46 && r.h > 30;
      return `<button type="button" class="hm fv" data-sym="${esc(it.symbol)}" data-name="${esc(it.name)}"
        style="left:${r.x / W * 100}%;top:${r.y / H * 100}%;width:${r.w / W * 100}%;height:${r.h / H * 100}%;background:${hmColor(v, metric)}"
        title="${esc(`${it.name} (${it.symbol}) · 비중 ${it.weight ?? "–"}% · 주가 수익률 ${sgn(it.pl_rate)}${it.currency === "USD" ? ` · 원화 수익률(추정) ${sgn(it.pl_rate_krw)}` : ""} · 오늘 ${sgn(it.day_rate)} · 평가 ${won(it.value_krw)} / ${usd(it.value_usd)}`)}">
        ${mid ? `<span class="hmn">${esc(big ? it.name : it.symbol)}</span><span class="hmr">${sgn(v)}</span>${big ? `<span class="hmw">${it.weight?.toFixed(1)}% · ${esc(it.symbol)}</span>` : ""}` : ""}
      </button>`;
    }).join("");
  }

  function drawHistory(h) {
    const key = basis === "USD" ? "pl_rate_usd" : "pl_rate_krw";
    const pts = h.filter(x => (x[key] ?? x.pl_rate) != null);
    $("pf-histbox").hidden = pts.length < 2;
    if (pts.length < 2) return;
    const other = basis === "USD" ? "pl_rate_krw" : "pl_rate_usd";
    mkChart("pf-hist", $("pf-hist"), {
      type: "line",
      data: { labels: pts.map(x => x.day.slice(5)), datasets: [
        { label: basis === "USD" ? "달러 기준 %" : "원화 기준 %", data: pts.map(x => x[key] ?? x.pl_rate), borderColor: css("--pine"), backgroundColor: css("--pine"), pointRadius: 2, borderWidth: 1.8, tension: 0 },
        { label: basis === "USD" ? "원화 기준 % (비교)" : "달러 기준 % (비교)", data: pts.map(x => x[other]), borderColor: css("--muted"), backgroundColor: css("--muted"), borderDash: [4, 3], pointRadius: 0, borderWidth: 1.2, tension: 0 }] },
      options: { animation: false, maintainAspectRatio: false, plugins: { legend: { display: true, labels: { boxWidth: 10 } }, tooltip: { mode: "index", intersect: false } }, scales: { y: { ticks: { callback: (v) => v + "%" } } } },
    });
  }

  function openStock(sym, name) {
    $("pf-candlepanel").hidden = false;
    if (!pfBox) pfBox = CandleBox($("pf-candle"), { prefix: "pfc", head: $("pf-candle-head"), closable: true, onClose: () => { $("pf-candlepanel").hidden = true; } });
    pfBox.show(sym, `${name || sym}`);
    setTimeout(() => $("pf-candlepanel").scrollIntoView({ behavior: "smooth", block: "nearest" }), 50);
  }

  async function addExtra(e) {   // v61.2 다른 계좌 종목 한 줄 더하기 (같은 종목이면 수량 합치고 평균 단가 가중 평균)
    e.preventDefault();
    $("pf-add-msg").textContent = "";
    const body = { symbol: $("pf-add-sym").value.trim().toUpperCase(), qty: +$("pf-add-qty").value, avg: +$("pf-add-avg").value };
    if ($("pf-add-fx").value) body.buy_fx = +$("pf-add-fx").value;
    try { await api("/portfolio/manual/add", { method: "POST", body }); }
    catch (er) { $("pf-add-msg").textContent = er.message; return; }
    $("pf-add-msg").textContent = `${body.symbol} ${body.qty}주 더함`;
    for (const id of ["pf-add-sym", "pf-add-qty", "pf-add-avg", "pf-add-fx"]) $(id).value = "";
    await loadPortfolio("no");
  }

  // v76 (병철 2026-12-10) 히트맵에서 빼기 — 직접 더한 종목만. 수량을 비우면 통째로, 적으면 그만큼만 줄임.
  async function removeExtra(sym, qty) {
    $("pf-add-msg").textContent = "";
    sym = (sym || "").trim().toUpperCase();
    if (!sym) { $("pf-add-msg").textContent = "뺄 종목의 티커를 적어 주세요"; return; }
    if (qty != null && !(qty > 0)) { $("pf-add-msg").textContent = "뺄 수량은 0 보다 큰 숫자여야 합니다"; return; }
    if (qty == null && !confirm(`${sym} 을(를) 히트맵에서 통째로 뺄까요? (직접 더한 몫만 — 토스 계좌 보유는 그대로)`)) return;
    try { await api(`/portfolio/manual/${encodeURIComponent(sym)}${qty != null ? `?qty=${qty}` : ""}`, { method: "DELETE" }); }
    catch (er) {
      // v76.1 'Not Found' = 서버가 아직 빼기 기능 전의 옛 코드로 떠 있음(새 API 가 없음) — 무엇을 하면 되는지 알려 줌
      $("pf-add-msg").textContent = /^not found$/i.test(er.message)
        ? "웹 서버가 아직 옛 코드로 떠 있어 빼기 기능이 없습니다 — [업데이트 적용](또는 업데이트.bat)으로 서버를 다시 켠 뒤 다시 눌러 주세요"
        : er.message;
      return;
    }
    $("pf-add-msg").textContent = qty != null ? `${sym} ${qty}주 뺌` : `${sym} 뺌`;
    for (const id of ["pf-add-sym", "pf-add-qty", "pf-add-avg", "pf-add-fx"]) $(id).value = "";
    await loadPortfolio("no");
  }

  function drawExtraList(manual) {
    const box = $("pf-extra-list"); if (!box) return;
    box.hidden = !manual.length;
    box.innerHTML = manual.length ? `<span>직접 더한 종목:</span> ` + manual.map(m =>
      `<span class="chip">${esc(m.symbol)} ${num(m.qty, m.qty % 1 ? 4 : 0)}주 <button type="button" class="mini" data-pfdel="${esc(m.symbol)}" title="${esc(m.symbol)} 을(를) 히트맵에서 통째로 빼기" aria-label="${esc(m.symbol)} 빼기">✕</button></span>`).join(" ") : "";
  }

  async function saveManual() {
    $("pf-manual-err").textContent = "";
    const rows = [];
    for (const line of $("pf-manual").value.split(/\n/)) {
      const t = line.trim().split(/[\s,]+/).filter(Boolean);
      if (!t.length) continue;
      if (t.length < 3) { $("pf-manual-err").textContent = `'${line.trim()}' — 티커 수량 평균단가 세 칸이 필요합니다`; return; }
      const extra = t.slice(3), cur = extra.find(x => /^(KRW|USD)$/i.test(x)), fxv = extra.find(x => /^[\d.,]+$/.test(x));
      rows.push({ symbol: t[0].toUpperCase(), qty: +t[1].replace(/,/g, ""), avg: +t[2].replace(/,/g, ""), ...(cur ? { currency: cur.toUpperCase() } : {}),
        ...(fxv ? { buy_fx: +fxv.replace(/,/g, "") } : {}) });
    }
    if (rows.some(r => !(r.qty > 0) || !(r.avg > 0))) { $("pf-manual-err").textContent = "수량과 평균 단가는 0 보다 큰 숫자여야 합니다"; return; }
    try { await api("/portfolio/manual", { method: "PUT", body: { rows } }); }
    catch (e) { $("pf-manual-err").textContent = e.message; return; }
    await loadPortfolio("no");
    loadPool();
  }

  // ================================================================ ② 바구니 실험실 (v25 상관 실험실 + 비중 + S&P 500 대비 → v27 계좌 총액 · 주식 수, 병철 요청 2026-10-11)
  // 계좌 총액을 적고, 그 돈 안에서 종목마다 '주식 수'를 올리고 내린다 → 줄마다 주식 수 · 금액 · 비율(총액 대비), 남은 현금.
  // 가격 그래프 · 기간별(3·6·9·12·24개월) 상회/하회 · 위험 기여는 서버에 다시 묻지 않고 바로 바뀐다(가격은 /basket/prices 로 한 번 받아 둠).
  // 상관 표는 바구니·기간·보는 방식이 바뀔 때만 /corr.
  const RANGES = [3, 6, 9, 12, 24];
  const MAXB = 20;
  const lab = {
    basket: store.get("corr:basket", null), pool: null, res: null, px: null, pxKey: "", pxSeq: 0,
    range: store.get("corr:range", 12), showStocks: store.get("corr:showstocks", false),
    period: store.get("corr:period", "1y"), cap: store.get("corr:cap", "0.35"),
    seq: 0, timer: null, pxTimer: null, pair: null, q: "", pending: null,
    adjust: store.get("corr:adjust", "beta"), bench: store.get("corr:bench", "auto"), benchList: null,   // v22 공유 지수 빼고 보기
    open: store.get("corr:poolopen", {}),
    // v27 계좌 총액 · 주식 수
    total: store.get("corr:total", null), cur: store.get("corr:cur", "KRW"), sh: store.get("corr:sh", null),
    cashIn: store.get("corr:cashin", true), frac: store.get("corr:frac", false),
    want: {}, alloc: null,   // want = 새로 담은 종목이 이어받을 금액, alloc = 가격이 오면 이 비중으로 주식 수를 나눔
    // v33 세부 그룹(폴더): groups = [{id, name}] 순서대로, gof = {종목: 그룹 id}
    groups: store.get("corr:groups", []), gof: store.get("corr:gof", {}), showGroups: store.get("corr:showgroups", false),
    gfold: store.get("corr:gfold", {}),   // v33.1 접은 그룹 {그룹 id 또는 '__none': true}
  };
  const ADJ_SHORT = { raw: "원래 수익률", excess: "지수를 뺀 수익률", beta: "β 만큼 지수를 뺀 수익률" };
  const nameOf = (s) => lab.pool?.names?.[s] ?? lab.px?.names?.[s] ?? lab.spName?.[s] ?? s;
  const pctf = (v, d = 1) => v == null ? "–" : `${Number(v).toFixed(d)}%`;

  // ---------------------------------------------------------------- 돈 · 주식 수
  const fmtMoney = (v, cur = lab.cur) => v == null || !isFinite(v) ? "–"
    : cur === "USD" ? `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : `${Math.round(v).toLocaleString("ko-KR")}원`;
  const nativeCur = (s) => lab.px?.currency?.[s] ?? (/^\d/.test(s) && s.length === 6 ? "KRW" : "USD");
  function lastPrice(s) { const ser = lab.px?.series?.[s]; if (!ser) return null; for (let k = ser.length - 1; k >= 0; k--) if (ser[k] != null) return ser[k]; return null; }
  function conv(from, to) { if (from === to) return 1; const fx = lab.px?.fx; if (!fx) return null; return from === "USD" ? fx : 1 / fx; }
  function unitPrice(s) { const p = lastPrice(s), c = conv(nativeCur(s), lab.cur); return p != null && c != null ? p * c : null; }   // 1주 값 (계좌 통화)
  const stepOf = (s) => lab.frac && nativeCur(s) === "USD" ? 0.01 : 1;
  const floorStep = (x, st) => Math.max(0, Math.floor(x / st + 1e-9) * st);
  const roundStep = (x, st) => Math.max(0, +(Math.round(x / st) * st).toFixed(4));
  const shOf = (s) => +(lab.sh?.[s] ?? 0) || 0;
  function amountOf(s) { const u = unitPrice(s); return u == null ? 0 : shOf(s) * u; }
  function invested() { return lab.basket.reduce((a, s) => a + amountOf(s), 0); }
  function cashLeft() { return (lab.total || 0) - invested(); }
  function saveSh() { store.set("corr:sh", lab.sh); }
  function wmap() {   // 성과·위험 계산용: 종목 사이 비중(금액 비율, 합 1) + 남은 현금 몫
    const inv = invested(), tot = lab.total || 0;
    const w = Object.fromEntries(lab.basket.map(s => [s, inv > 0 ? amountOf(s) / inv : 0]));
    const cashW = lab.cashIn && tot > 0 && inv < tot ? (tot - inv) / tot : 0;
    return { w, inv, cashW, stockW: 1 - cashW };
  }
  // ---------------------------------------------------------------- v33 세부 그룹 (폴더)
  // 병철 2026-10-17 '계좌 안의 세부그룹 — 빅테크 폴더를 만들고 그 안에 종목을 넣으면 세부그룹의 비중이 나오게. 경기방어·기술주·고베타 등으로 구성해 보고 싶다'
  // 그룹은 바구니 종목에 붙는 이름표일 뿐 — 주식 수·성과 계산은 그대로, 그룹마다 금액·비중·위험 기여·β·변동성·기간 수익을 더해 보여 줌.
  const GCOLS = ["--clay", "--indigo", "--pine", "--gold", "--ma20", "--ma60", "--ma120", "--ma5", "--ma200"];
  const GSUGGEST = ["빅테크", "기술주", "반도체", "경기방어", "고베타", "저베타", "배당", "금융", "헬스케어", "에너지", "소비재", "산업재", "국내", "ETF"];
  const gcolor = (g) => css(GCOLS[Math.max(0, lab.groups.findIndex(x => x.id === g)) % GCOLS.length]);
  const groupOf = (sym) => { const g = lab.gof[sym]; return g && lab.groups.some(x => x.id === g) ? g : ""; };
  function saveGroups() { store.set("corr:groups", lab.groups); store.set("corr:gof", lab.gof); }
  function addGroup(name) {
    name = (name || "").trim().slice(0, 20);
    if (!name) return null;
    const have = lab.groups.find(g => g.name === name); if (have) return have.id;
    const id = `g${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`;
    lab.groups.push({ id, name }); saveGroups(); return id;
  }
  // 그룹마다 숫자: 금액 · 계좌 비중 · 주식 중 비중 · 위험 기여(합) · β(금액 가중) · 연 변동성(그룹만 따로) · 고른 기간 수익
  function groupStats(rs, path) {
    const inv = invested(), tot = lab.total || 0;
    const list = [...lab.groups.map(g => ({ ...g })), { id: "", name: "그룹 없음" }];
    for (const g of list) {
      g.syms = lab.basket.filter(s => groupOf(s) === g.id);
      g.amt = g.syms.reduce((a, s) => a + amountOf(s), 0);
      g.pct = tot > 0 ? g.amt / tot * 100 : null;
      g.pinv = inv > 0 ? g.amt / inv * 100 : null;
      if (rs) {
        g.rc = g.syms.reduce((a, s) => a + (rs.rc[s] ?? 0), 0);
        const ws = g.syms.filter(s => rs.idx[s] != null).map(s => [rs.idx[s], amountOf(s)]).filter(([, w]) => w > 0);
        const sw = ws.reduce((a, [, w]) => a + w, 0);
        if (sw > 0) {
          g.beta = ws.reduce((a, [i, w]) => a + w * (rs.beta[i] ?? 0), 0) / sw;
          let v = 0; for (const [i, wi] of ws) for (const [j, wj] of ws) v += wi * wj * rs.C[i][j];
          g.vol = Math.sqrt(Math.max(v / sw / sw, 0) * 252) * 100;
        }
      }
      if (path?.each) {
        const ws = g.syms.filter(s => path.each[s]).map(s => [s, amountOf(s)]).filter(([, w]) => w > 0);
        const sw = ws.reduce((a, [, w]) => a + w, 0);
        if (sw > 0) {
          g.line = path.each[ws[0][0]].map((_, t) => ws.reduce((a, [s, w]) => a + w * path.each[s][t], 0) / sw);
          g.ret = (g.line.at(-1) - 1) * 100;
        }
      }
    }
    return list.filter(g => g.id || g.syms.length);
  }
  function drawGroups(rs, path, bret) {
    const box = $("c-gsum"); if (!box) return;
    const st = groupStats(rs, path);
    for (const g of st) {   // 바구니 표의 그룹 머리 줄
      const q = (k) => document.querySelector(`#c-chips [data-g${k}="${CSS.escape(g.id || "__none")}"]`);
      const a = q("amt"), pc = q("pct"), rc = q("rc");
      if (a) a.innerHTML = `<b>${fmtMoney(g.amt)}</b>`;
      if (pc) pc.innerHTML = g.pct == null ? "–" : `<b>${pctf(g.pct)}</b>`;
      if (rc) { rc.querySelector("i").style.width = `${Math.max(0, Math.min(g.rc ?? 0, 100))}%`; rc.querySelector("em").textContent = g.rc == null ? "" : `위험 ${g.rc.toFixed(0)}%`; }
    }
    if (!lab.groups.length) { box.innerHTML = ""; return; }
    const tot = lab.total || 0, cash = Math.max(cashLeft(), 0);
    const seg = st.filter(g => g.amt > 0).map(g => `<i style="width:${(g.amt / (tot || 1) * 100).toFixed(2)}%;background:${g.id ? gcolor(g.id) : "var(--muted)"}" title="${esc(g.name)} ${pctf(g.pct)}"></i>`).join("")
      + (tot > 0 && cash > 0 ? `<i class="gcash" style="width:${(cash / tot * 100).toFixed(2)}%" title="현금 ${pctf(cash / tot * 100)}"></i>` : "");
    const dot = (g) => `<span class="gdot" style="background:${g.id ? gcolor(g.id) : "var(--muted)"}"></span>`;
    box.innerHTML = `<div class="gbar">${seg}</div>
      <div class="tscroll"><table class="ftable gtable" data-nofold><thead><tr><th>그룹</th><th class="num">종목</th><th class="num">금액</th><th class="num">계좌 비중</th><th class="num">주식 중</th>
        <th class="num" title="바구니 흔들림(최근 1년) 가운데 이 그룹 몫">위험 기여</th><th class="num" title="S&amp;P 500 이 1% 움직일 때 이 그룹이 평균 몇 % 움직였나 (최근 1년, 금액 가중)">β</th>
        <th class="num" title="이 그룹만 따로 들고 있었을 때의 연 변동성">변동성</th><th class="num">${lab.range}개월 수익</th></tr></thead><tbody>`
      + st.map(g => `<tr><td>${dot(g)}<b>${esc(g.name)}</b></td><td class="num">${g.syms.length}</td><td class="num">${fmtMoney(g.amt)}</td>
          <td class="num"><b>${g.pct == null ? "–" : pctf(g.pct)}</b></td><td class="num">${g.pinv == null ? "–" : pctf(g.pinv)}</td>
          <td class="num">${g.rc == null ? "–" : pctf(g.rc, 0)}</td><td class="num">${g.beta == null ? "–" : g.beta.toFixed(2)}</td>
          <td class="num">${g.vol == null ? "–" : pctf(g.vol)}</td><td class="num ${updn(g.ret)}">${g.ret == null ? "–" : sgn(g.ret, 1)}</td></tr>`).join("")
      + (tot > 0 ? `<tr class="gcashrow"><td><span class="gdot gcash"></span>현금</td><td></td><td class="num">${fmtMoney(cashLeft())}</td><td class="num">${pctf(cashLeft() / tot * 100)}</td><td></td><td></td><td></td><td></td><td class="num">${bret == null ? "" : `<span class="tiny">S&amp;P 500 ${sgn(bret, 1)}</span>`}</td></tr>` : "")
      + `</tbody></table></div>
      <p class="tiny">계좌 비중 = 계좌 총액 대비, 주식 중 = 담은 주식 금액 대비. β·변동성·위험 기여는 최근 1년 하루 수익률, 기간 수익은 그 기간 첫날에 지금 금액 비율대로 사서 들고 간 값입니다. ${esc(lab.px?.not_advice ?? "")}</p>`;
  }

  // 목표 비중(합 아무거나) → 총액 안에서 주식 수로: 먼저 내림, 남은 돈은 목표보다 가장 모자란 종목에 한 주씩
  function allocate(target) {
    const tot = lab.total || 0, b = lab.basket;
    const tw = Object.fromEntries(b.map(s => [s, Math.max(+target[s] || 0, 0)]));
    const sum = Object.values(tw).reduce((a, v) => a + v, 0);
    if (!(sum > 0) || !(tot > 0)) return false;
    for (const s in tw) tw[s] /= sum;
    lab.sh = lab.sh || {};
    for (const s of b) { const u = unitPrice(s); lab.sh[s] = u ? floorStep(tot * tw[s] / u, stepOf(s)) : 0; }
    for (let it = 0; it < 20000; it++) {
      const cash = cashLeft(); let best = null, gap = 0;
      for (const s of b) {
        const u = unitPrice(s); if (!u) continue;
        const c = u * stepOf(s); if (c > cash + 1e-9) continue;
        const g = tot * tw[s] - amountOf(s);
        if (g > c / 2 && g > gap) { gap = g; best = s; }
      }
      if (!best) break;
      lab.sh[best] = +(shOf(best) + stepOf(best)).toFixed(4);
    }
    saveSh();
    return true;
  }
  // 가격이 온 뒤: 처음이면 같은 비중(또는 옛 비중)으로, 새로 담은 종목은 이어받은 금액(없으면 남은 현금 안에서 1/n)만큼
  function initShares() {
    if (!lab.px) return;
    if (lab.total == null) {   // 처음: 내 계좌 평가금액(원) 또는 1,000만원
      const v = pf?.current?.summary?.value_krw;
      lab.total = v > 0 ? Math.round(v) : 10_000_000; lab.cur = "KRW";
      store.set("corr:total", lab.total); store.set("corr:cur", lab.cur);
    }
    if (lab.alloc) { const a = lab.alloc; lab.alloc = null; if (allocate(a)) return; }
    if (!lab.sh) {
      const old = store.get("corr:w", null);   // v25 의 비중(%)이 있으면 그 비율대로
      allocate(old && lab.basket.some(s => old[s] > 0) ? old : Object.fromEntries(lab.basket.map(s => [s, 1])));
      return;
    }
    let changed = false;
    for (const s of lab.basket) {
      if (lab.sh[s] != null) continue;
      const u = unitPrice(s); if (!u) continue;
      const target = lab.want[s] ?? Math.min(Math.max(cashLeft(), 0), (lab.total || 0) / lab.basket.length);
      lab.sh[s] = floorStep(target / u, stepOf(s));
      delete lab.want[s];
      changed = true;
    }
    if (changed) saveSh();
  }
  function applyPreset(kind) {
    const b = lab.basket; if (!b.length) return;
    $("c-err").textContent = "";
    if (!lab.px || [...b].sort().join(",") !== lab.pxKey) { $("c-err").textContent = "가격을 받는 중입니다 — 잠시 뒤 다시 눌러 주세요"; return; }
    if (kind === "zero") { for (const s of b) lab.sh[s] = 0; saveSh(); updateMoney(); return; }
    if (kind === "equal") { allocate(Object.fromEntries(b.map(s => [s, 1]))); updateMoney(); return; }
    if (kind === "qty") {   // 내 계좌에 실제로 든 수량 그대로 (계좌에 없는 종목은 0주)
      const items = pf?.current?.items ?? [];
      const q = Object.fromEntries(items.map(it => [it.symbol, +it.qty || 0]));
      if (!b.some(s => q[s] > 0)) { $("c-err").textContent = "바구니에 내 계좌 종목이 없습니다"; return; }
      for (const s of b) lab.sh[s] = q[s] || 0;
      saveSh(); updateMoney(); return;
    }
    const r = lab.res;   // 최소 분산 — 상관 계산(/corr) 결과의 비중을 주식 수로
    const fresh = r && r.symbols.length === b.length && b.every(s => r.symbols.includes(s)) && r._cap === lab.cap;
    if (!fresh) { lab.pending = kind; compute(); $("c-wstat").textContent = "계산 중…"; return; }
    const set = r.sets[kind];
    if (!set) { $("c-err").textContent = "계산하지 못했습니다"; return; }
    allocate(Object.fromEntries(r.symbols.map((s, i) => [s, set.w[i]])));
    updateMoney();
  }

  // ---------------------------------------------------------------- 왼쪽 종목 목록
  async function loadPool() {
    try { lab.pool = await api("/corr/pool"); } catch (e) { $("c-err").textContent = e.message; return; }
    lab.spName = Object.fromEntries((lab.pool.sp500 ?? []).map(x => [x.s, x.n]));
    if (!Array.isArray(lab.basket) || !lab.basket.length) {
      lab.basket = (lab.pool.held.length >= 2 ? lab.pool.held : [...lab.pool.held, ...lab.pool.tracked]).slice(0, 6);
    }
    drawPool(); drawBasket();
  }

  function chip(sym, from, extra = "", label = null) {
    const inB = lab.basket.includes(sym), nm = label ?? nameOf(sym);
    return `<span class="dchip${inB && from === "pool" ? " in" : ""}" draggable="true" data-dsym="${esc(sym)}" data-from="${from}" tabindex="0"
      title="${esc(nm)} (${esc(sym)}) — 끌어서 바구니로${from === "pool" ? " · 누르면 넣고 빼기" : ""}"><span class="dn">${esc(nm === sym ? sym : nm)}</span>${nm === sym ? "" : `<span class="tiny"> ${esc(sym)}</span>`}${extra}</span>`;
  }

  function drawPool() {
    const P = lab.pool; if (!P) return;
    const q = lab.q.trim().toLowerCase();
    const grp = (key, title, list, x = false) => {
      if (!list.length) return "";
      const open = lab.open[key] ?? (key !== "sp" && !key.startsWith("sp:"));
      return `<details class="pgrp" data-g="${esc(key)}" ${open ? "open" : ""}><summary class="tiny">${title} <span>${list.length}</span></summary><div class="plist">${list.map(s => typeof s === "string"
        ? chip(s, "pool", x ? `<button type="button" class="cx" data-xdel="${esc(s)}" title="목록에서 빼기">×</button>` : "")
        : chip(s.s, "pool", "", s.n)).join("")}</div></details>`;
    };
    let body;
    if (q) {   // 찾기: 모든 묶음에서 이름·티커로
      const all = [...P.held, ...P.tracked, ...P.extra].map(s => ({ s, n: nameOf(s) }));
      for (const x of P.sp500 ?? []) if (!all.some(a => a.s === x.s)) all.push(x);
      const hit = all.filter(x => x.s.toLowerCase().includes(q) || (x.n ?? "").toLowerCase().includes(q) || (x.t ?? "").toLowerCase().includes(q)).slice(0, 80);
      body = hit.length ? `<div class="plist">${hit.map(x => chip(x.s, "pool", "", x.n)).join("")}</div>`
        : `<p class="tiny">목록에 없습니다 — Enter 를 누르면 '${esc(lab.q.trim().toUpperCase())}' 를 토스증권에서 받아 넣습니다.</p>`;
    } else {
      const bySec = {};
      for (const x of P.sp500 ?? []) (bySec[x.sec] ??= []).push(x);
      body = grp("held", "★ 내 계좌", P.held) + grp("tracked", "관심 기업 (⑦)", P.tracked) + grp("extra", "직접 넣은 종목", P.extra, true)
        + (P.baskets.length ? `<details class="pgrp" data-g="baskets" ${lab.open.baskets ?? true ? "open" : ""}><summary class="tiny">저장한 바구니 <span>${P.baskets.length}</span></summary><div class="plist">${P.baskets.map((b, i) => `<span class="bchip" data-bload="${i}" title="${esc(b.symbols.join(", "))} — 누르면 불러오기">${esc(b.name)} <span class="tiny">${b.symbols.length}${b.shares ? ` · ${b.total ? fmtMoney(b.total, b.cur || "KRW") : "주식 수"}` : b.weights ? " · 비중" : ""}</span><button type="button" class="cx" data-bdel="${i}" title="지우기">×</button></span>`).join("")}</div></details>` : "")
        + (Object.keys(bySec).length ? `<div class="tiny pgh">S&amp;P 500 — 섹터별 ${(P.sp500 ?? []).length}종목</div>` + Object.keys(bySec).sort().map(k => grp(`sp:${k}`, esc(k), bySec[k].sort((a, b) => a.n.localeCompare(b.n)))).join("") : "");
    }
    $("c-pool").innerHTML = `<form class="psearch" id="c-addform"><input type="search" id="c-add" placeholder="찾기 · 티커 넣기 (PLTR, 005930)" maxlength="40" value="${esc(lab.q)}" autocomplete="off"></form><span class="error" id="c-adderr"></span>`
      + `<div class="pbody">${body}</div>`
      + `<form class="row" id="c-saveform" hidden style="margin-top:6px"><input type="text" id="c-savename" placeholder="바구니 이름" maxlength="40" style="width:100%"><button type="submit" class="mini">저장</button><button type="button" class="mini" id="c-savecancel">그만</button></form>`;
  }

  // ---------------------------------------------------------------- 바구니 줄 (주식 수 · 금액 · 비율)
  function drawBasket() {
    const b = lab.basket;
    if (lab.sh) for (const k of Object.keys(lab.sh)) if (!b.includes(k)) delete lab.sh[k];
    initShares();
    const gsel = (s) => lab.groups.length ? `<select class="bwg" data-gset="${esc(s)}" aria-label="${esc(nameOf(s))} 그룹" title="이 종목의 그룹">${[["", "그룹 없음"], ...lab.groups.map(g => [g.id, g.name])].map(([v, l]) => `<option value="${esc(v)}"${groupOf(s) === v ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>` : "";
    const folded = (s) => lab.groups.length && lab.gfold[groupOf(s) || "__none"];
    const row = (s, i) => `<div class="bwrow slot" data-slot="${i}"${groupOf(s) ? ` style="border-left:3px solid ${gcolor(groupOf(s))}"` : ""}${folded(s) ? " hidden" : ""}>
        <b class="cidx">${i + 1}</b>
        <span class="bwname">${chip(s, "basket")}<span class="tiny bwpx" data-px="${esc(s)}"></span>${gsel(s)}</span>
        <span class="bwnum"><button type="button" class="mini bws" data-ws="${esc(s)}" data-d="-1" title="한 주 줄이기">−</button><input type="number" class="bwn" data-wn="${esc(s)}" min="0" step="${stepOf(s)}" value="${shOf(s)}" aria-label="${esc(nameOf(s))} 주식 수"><span class="tiny">주</span><button type="button" class="mini bws" data-ws="${esc(s)}" data-d="1" title="한 주 늘리기">+</button></span>
        <span class="bwamt num" data-amt="${esc(s)}"></span>
        <span class="bwpct num" data-pct="${esc(s)}"></span>
        <span class="bwrc" data-rc="${esc(s)}" title="바구니 흔들림 가운데 이 종목 몫 (최근 1년)"><i></i><em></em></span>
        <button type="button" class="cx" data-bx="${i}" title="바구니에서 빼기">×</button></div>`;
    // v33 그룹이 있으면 그룹마다 머리 줄(금액·계좌 비중·위험 기여 합) 아래에 그 종목들, 마지막에 '그룹 없음'
    const ghead = (g) => { const fk = g.id || "__none", f = !!lab.gfold[fk]; return `<div class="bwrow bwgrp${f ? " folded" : ""}" data-gdrop="${esc(g.id)}" style="--gc:${g.id ? gcolor(g.id) : "var(--muted)"}">
        <button type="button" class="gfold" data-gfold="${esc(fk)}" aria-expanded="${!f}" title="${f ? "펼치기" : "접기"}">${f ? "▸" : "▾"}</button>
        <span class="bwname">${g.id ? `<input type="text" class="bwgname" data-gname="${esc(g.id)}" value="${esc(g.name)}" maxlength="20" aria-label="그룹 이름">` : `<b>그룹 없음</b>`}
          <span class="tiny">${b.filter(s => groupOf(s) === g.id).length}종목${f ? " (접힘)" : ""} — 종목을 여기로 끌어 놓으면 이 그룹으로</span></span>
        <span></span><span class="bwamt num" data-gamt="${esc(g.id || "__none")}"></span><span class="bwpct num" data-gpct="${esc(g.id || "__none")}"></span>
        <span class="bwrc" data-grc="${esc(g.id || "__none")}"><i></i><em></em></span>
        ${g.id ? `<button type="button" class="cx" data-gdel="${esc(g.id)}" title="그룹 지우기 (종목은 '그룹 없음'으로)">×</button>` : "<span></span>"}</div>`; };
    let rowsHtml;
    if (lab.groups.length) {
      const idx = new Map(b.map((s, i) => [s, i]));
      rowsHtml = lab.groups.map(g => ghead(g) + b.filter(s => groupOf(s) === g.id).map(s => row(s, idx.get(s))).join("")).join("");
      const none = b.filter(s => !groupOf(s));
      if (none.length) rowsHtml += ghead({ id: "", name: "그룹 없음" }) + none.map(s => row(s, idx.get(s))).join("");
    } else rowsHtml = b.map(row).join("");
    $("c-chips").innerHTML = b.length ? `<div class="bwhead tiny"><span></span><span>종목 · 1주 값</span><span>주식 수</span><span class="num">금액</span><span class="num">비율</span><span>위험 기여</span><span></span></div>`
      + rowsHtml
        + `<div class="bwrow bwcash"><span></span><span class="bwname"><b>현금</b> <span class="tiny">총액 − 담은 금액</span></span><span></span><span class="bwamt num" data-amt="__cash"></span><span class="bwpct num" data-pct="__cash"></span><span></span><span></span></div>`
      : `<span class="tiny cempty">왼쪽 목록에서 종목을 여기로 끌어 놓으세요 (누르기만 해도 들어옵니다)</span>`;
    if (b.length && b.length < MAXB) $("c-chips").insertAdjacentHTML("beforeend", `<div class="bwadd tiny">+ 여기에 놓으면 바구니에 더하기 · 줄 위에 놓으면 그 종목과 바꾸기(금액을 이어받음) · 목록으로 끌어내면 빠짐</div>`);
    for (const el of document.querySelectorAll("#c-pool .dchip")) el.classList.toggle("in", b.includes(el.dataset.dsym));
    store.set("corr:basket", b);
    drawGroupTools();
    if (lab.pair && !(b.includes(lab.pair.a) && b.includes(lab.pair.b))) { $("c-pairbox").hidden = true; lab.pair = null; }   // 빠진 종목의 짝 그래프는 닫음
    schedule();
    schedulePx();
    updateMoney();
  }

  function drawGroupTools() {   // v33 그룹 만들기 · 한 번에 나누기
    const box = $("c-gtools"); if (!box) return;
    if (!box.firstChild) box.innerHTML = `<b class="tiny">세부 그룹</b>
      <form class="row" id="c-gform" style="gap:4px"><input type="text" id="c-gnew" list="c-gsug" maxlength="20" placeholder="새 그룹 이름 (예: 빅테크)" style="width:150px"><datalist id="c-gsug">${GSUGGEST.map(x => `<option value="${esc(x)}">`).join("")}</datalist>
        <button type="submit" class="mini">그룹 만들기</button></form>
      <span class="seg pseg" role="group" aria-label="한 번에 나누기">
        <button type="button" data-gauto="sector" title="S&amp;P 500 섹터 이름으로 (목록에 없는 종목은 그룹 없음)">섹터로 나누기</button><button type="button" data-gauto="beta" title="최근 1년 S&amp;P 500 대비 β: 고베타 ≥ 1.2 · 시장 0.8~1.2 · 저베타 < 0.8">β 로 나누기</button><button type="button" data-gauto="clear">그룹 모두 지우기</button>
      </span>
      <span class="seg pseg" role="group" aria-label="그룹 접기"><button type="button" data-gfoldall="1">모두 접기</button><button type="button" data-gfoldall="0">모두 펼치기</button></span>
      <span class="tiny">종목 줄의 그룹 칸에서 고르거나, 종목을 그룹 머리 줄로 끌어 놓으세요.</span>`;
  }

  function drawAcct() {   // 계좌 총액 칸 (한 번만 그림 — 적는 중에 다시 그리지 않게)
    if ($("c-total")) return;
    $("c-acct").innerHTML = `<label class="field">계좌 총액 <input type="text" inputmode="decimal" id="c-total" autocomplete="off" style="width:140px;text-align:right"></label>
      <select id="c-cur" aria-label="총액 통화"><option value="KRW">원</option><option value="USD">달러</option></select>
      <button type="button" class="mini" id="c-total-acct" title="토스증권(또는 직접 적은) 내 계좌 평가금액을 총액으로">내 계좌 평가금액으로</button>
      <label class="field" title="남은 현금도 계좌의 일부로 보고 수익률을 계산 (현금은 0%)"><input type="checkbox" id="c-cashin"> 남은 현금도 계좌 수익에 넣기</label>
      <label class="field" title="토스증권 해외 주식 소수점 거래처럼 0.01주 단위로"><input type="checkbox" id="c-frac"> 미국 주식 소수점</label>
      <span class="tiny" id="c-fx"></span>
      <div class="bmoney" id="c-moneyline"></div>`;
  }
  function syncAcct() {
    drawAcct();
    const t = $("c-total");
    if (document.activeElement !== t) t.value = lab.total == null ? "" : lab.cur === "USD" ? (+lab.total).toLocaleString("en-US", { maximumFractionDigits: 2 }) : Math.round(lab.total).toLocaleString("ko-KR");
    $("c-cur").value = lab.cur; $("c-cashin").checked = lab.cashIn; $("c-frac").checked = lab.frac;
    const P = lab.px;
    $("c-fx").textContent = P?.fx ? `1달러 = ${P.fx.toLocaleString("ko-KR", { maximumFractionDigits: 1 })}원 (${P.fx_source ?? ""})` : P ? "환율 없음 — 미국 종목은 달러 총액으로 적어 주세요" : "";
  }

  // 주식 수가 바뀐 뒤: 줄의 숫자·금액·비율만 고쳐 쓰고(줄을 다시 만들지 않음) 그래프·표 다시
  function updateMoney(except = null) {
    syncAcct();
    const tot = lab.total || 0, cash = cashLeft(), inv = invested();
    for (const s of lab.basket) {
      const u = unitPrice(s), p = lastPrice(s), nc = nativeCur(s);
      const n = document.querySelector(`#c-chips input[data-wn="${CSS.escape(s)}"]`);
      if (n && n !== except) n.value = shOf(s);
      const px = document.querySelector(`#c-chips [data-px="${CSS.escape(s)}"]`);
      if (px) px.textContent = p == null ? "가격 받는 중…" : `${fmtMoney(p, nc)}/주` + (nc !== lab.cur ? (u ? ` ≈ ${fmtMoney(u)}` : " (환율 없음)") : "");
      const a = document.querySelector(`#c-chips [data-amt="${CSS.escape(s)}"]`);
      if (a) a.innerHTML = u == null ? "–" : `<b>${fmtMoney(amountOf(s))}</b>` + (nc !== lab.cur && p != null ? `<span class="tiny">${fmtMoney(shOf(s) * p, nc)}</span>` : "");
      const pc = document.querySelector(`#c-chips [data-pct="${CSS.escape(s)}"]`);
      if (pc) pc.textContent = tot > 0 ? pctf(amountOf(s) / tot * 100) : "–";
      const plus = document.querySelector(`#c-chips [data-ws="${CSS.escape(s)}"][data-d="1"]`);
      if (plus) { const lack = u != null && u * stepOf(s) > cash + 1e-9; plus.disabled = lack; plus.title = lack ? `남은 현금(${fmtMoney(Math.max(cash, 0))})으로 한 주를 더 살 수 없습니다` : "한 주 늘리기"; }
    }
    const ca = document.querySelector('#c-chips [data-amt="__cash"]'), cp = document.querySelector('#c-chips [data-pct="__cash"]');
    if (ca) ca.innerHTML = `<b class="${cash < -1e-6 ? "error" : ""}">${fmtMoney(cash)}</b>`;
    if (cp) cp.textContent = tot > 0 ? pctf(cash / tot * 100) : "–";
    $("c-count").textContent = `${lab.basket.length}개 (최대 ${MAXB})`;
    const ml = $("c-moneyline");
    if (ml) ml.innerHTML = !(tot > 0) ? `<span class="error">계좌 총액을 적어 주세요</span>`
      : `담은 금액 <b>${fmtMoney(inv)}</b> (${pctf(inv / tot * 100)}) · 남은 현금 <b class="${cash < -1e-6 ? "error" : ""}">${fmtMoney(cash)}</b>`
        + (cash < -1e-6 ? ` <span class="error">— 총액보다 ${fmtMoney(-cash)} 많습니다. 주식 수를 줄이거나 총액을 늘려 주세요</span>` : "")
        + (lab.basket.some(s => unitPrice(s) == null && lastPrice(s) != null) ? ` <span class="error">— 환율이 없어 원화로 못 바꾼 종목이 있습니다</span>` : "");
    drawPerf();
    scheduleCmp();   // v34 비교 표의 '지금 바구니'도 함께
  }

  function schedule() { clearTimeout(lab.timer); lab.timer = setTimeout(compute, 250); }
  function schedulePx() { clearTimeout(lab.pxTimer); lab.pxTimer = setTimeout(loadPx, 200); }

  // ---------------------------------------------------------------- 가격 받기 · 계산 (화면에서)
  async function loadPx() {
    const b = lab.basket;
    const key = [...b].sort().join(",");
    if (!b.length) { lab.px = null; lab.pxKey = ""; drawPerf(); return; }
    if (key === lab.pxKey && lab.px) { initShares(); updateMoney(); return; }
    const seq = ++lab.pxSeq;
    $("c-perfinfo").textContent = "가격 받는 중… (처음 보는 종목은 2년치 일봉을 받느라 몇 초)";
    let r;
    try { r = await api(`/basket/prices?${new URLSearchParams({ symbols: b.join(","), months: 24 })}`); }
    catch (e) { if (seq === lab.pxSeq) $("c-perfinfo").innerHTML = `<span class="error">${esc(e.message)}</span>`; return; }
    if (seq !== lab.pxSeq) return;
    lab.px = r; lab.pxKey = key;
    await waitChart().catch(() => {});
    initShares();
    updateMoney();
  }

  function startIndex(dates, months) {   // 마지막 날에서 달력으로 months 개월 앞 → 그날이나 그 뒤 첫 거래일
    let [y, m, d] = dates.at(-1).split("-").map(Number);
    m -= months;
    while (m < 1) { m += 12; y -= 1; }
    d = Math.min(d, new Date(y, m, 0).getDate());
    const iso = `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    if (iso < dates[0]) return null;
    const i = dates.findIndex(x => x >= iso);
    return i < 0 ? null : i;
  }
  const mddOf = (vals) => { let pk = -Infinity, m = 0; for (const v of vals) { pk = Math.max(pk, v); m = Math.min(m, v / pk - 1); } return -m * 100; };
  const volOf = (vals) => {
    const r = []; for (let t = 1; t < vals.length; t++) r.push(Math.log(vals[t] / vals[t - 1]));
    if (r.length < 5) return null;
    const m = r.reduce((a, x) => a + x, 0) / r.length;
    return Math.sqrt(r.reduce((a, x) => a + (x - m) ** 2, 0) / (r.length - 1) * 252) * 100;
  };
  function closeAt(ser, t) { for (let k = t; k >= 0; k--) if (ser[k] != null) return ser[k]; return null; }

  // 기간 첫날에 지금 주식 수의 금액 비율대로 사서 그대로 들고 간 바구니 값 (처음 = 1)
  function pathFor(i0) {
    const P = lab.px, D = P.dates;
    const syms = lab.basket.filter(s => P.series[s]);
    const missing = syms.filter(s => P.series[s][i0] == null).map(s => `${s}(${P.first[s]}부터)`);
    const nodata = lab.basket.filter(s => !P.series[s]);
    if (missing.length || !syms.length) return { missing, nodata };
    const W = wmap();
    if (!(W.inv > 0)) return { missing: [], nodata, empty: true };   // 모두 0주
    const port = [], bench = [], each = {};
    for (const s of syms) each[s] = [];
    for (let t = i0; t < D.length; t++) {
      let v = 0;
      for (const s of syms) {
        const x = closeAt(P.series[s], t) / P.series[s][i0];
        v += W.w[s] * x;
        each[s].push(x);
      }
      port.push(W.cashW + W.stockW * v);   // 남은 현금(0%)도 넣으면 계좌 전체, 아니면 담은 주식만
      bench.push(P.bench_close[t] / P.bench_close[i0]);
    }
    return { port, bench, each, syms, nodata, missing: [] };
  }

  function riskStats() {   // 최근 1년(있는 만큼) 하루 로그 수익률 공분산으로 바구니 변동성 · 위험 기여
    const P = lab.px; if (!P) return null;
    const syms = lab.basket.filter(s => P.series[s]);
    if (syms.length < 1) return null;
    const D = P.dates, n0 = Math.max(1, D.length - 252);
    const R = syms.map(() => []);
    for (let t = n0; t < D.length; t++) {
      const ok = syms.every(s => P.series[s][t] != null && P.series[s][t - 1] != null);
      if (!ok) continue;
      syms.forEach((s, i) => R[i].push(Math.log(P.series[s][t] / P.series[s][t - 1])));
    }
    const B = [];   // v33 같은 날 S&P 500(SPY) 하루 수익률 — 종목 β
    for (let t = n0; t < D.length; t++) {
      const ok = syms.every(s => P.series[s][t] != null && P.series[s][t - 1] != null);
      if (ok) B.push(P.bench_close?.[t] != null && P.bench_close?.[t - 1] != null ? Math.log(P.bench_close[t] / P.bench_close[t - 1]) : 0);
    }
    const T = R[0].length; if (T < 20) return null;
    const mu = R.map(r => r.reduce((a, x) => a + x, 0) / T);
    const mb = B.reduce((a, x) => a + x, 0) / T, vb = B.reduce((a, x) => a + (x - mb) ** 2, 0) / (T - 1);
    const beta = R.map((r, i) => { let c = 0; for (let t = 0; t < T; t++) c += (r[t] - mu[i]) * (B[t] - mb); return vb > 0 ? c / (T - 1) / vb : null; });
    const C = syms.map((_, i) => syms.map((_, j) => { let c = 0; for (let t = 0; t < T; t++) c += (R[i][t] - mu[i]) * (R[j][t] - mu[j]); return c / (T - 1); }));
    const W = wmap(); if (!(W.inv > 0)) return null;
    const w = syms.map(s => W.w[s]);
    const Sw = C.map(row => row.reduce((a, c, j) => a + c * w[j], 0));
    const varp = w.reduce((a, x, i) => a + x * Sw[i], 0);
    const vol = Math.sqrt(Math.max(varp, 0) * 252) * 100;
    const each = C.map((row, i) => Math.sqrt(row[i] * 252) * 100);
    const avg = w.reduce((a, x, i) => a + x * each[i], 0);
    return { syms, vol, avg, div: vol ? avg / vol : null, rc: Object.fromEntries(syms.map((s, i) => [s, varp ? w[i] * Sw[i] / varp * 100 : null])), days: T,
             C, beta, idx: Object.fromEntries(syms.map((s, i) => [s, i])) };
  }

  function drawPerf() {
    const P = lab.px;
    for (const b of document.querySelectorAll("#c-range button")) b.setAttribute("aria-pressed", +b.dataset.m === lab.range);
    if (!P || !lab.basket.length) {
      charts["c-price"]?.destroy(); delete charts["c-price"];
      $("c-periods").innerHTML = ""; $("c-wstat").textContent = ""; if (!lab.basket.length) $("c-perfinfo").textContent = "";
      drawGroups(null, null, null);
      return;
    }
    if ([...lab.basket].sort().join(",") !== lab.pxKey) { $("c-perfinfo").textContent = "가격 받는 중…"; return; }   // 바구니가 바뀌어 새 가격을 기다리는 중
    const D = P.dates;
    // 위험
    const rs = riskStats();
    for (const s of lab.basket) {
      const el = document.querySelector(`#c-chips [data-rc="${CSS.escape(s)}"]`); if (!el) continue;
      const v = rs?.rc[s];
      el.querySelector("i").style.width = `${Math.max(0, Math.min(v ?? 0, 100))}%`;
      el.querySelector("em").textContent = v == null ? "" : `위험 ${v.toFixed(0)}%`;
    }
    $("c-wstat").innerHTML = rs ? `바구니 연 변동성 <b>${rs.vol.toFixed(1)}%</b> · 종목 변동성 평균 ${rs.avg.toFixed(1)}% · 분산 비율 ${rs.div?.toFixed(2) ?? "–"} (클수록 섞어서 위험이 많이 줄어듦) · 최근 ${rs.days}거래일 기준`
      : "주식 수를 바꾸면 위험(변동성)도 여기서 다시 계산합니다";
    // 기간별 표
    const rows = RANGES.map(m => {
      const i0 = startIndex(D, m);
      if (i0 == null) return { m, na: "자료 모자람" };
      const p = pathFor(i0);
      if (p.empty) return { m, na: "모두 0주 — 주식 수를 늘려 주세요", start: D[i0] };
      if (!p.port) return { m, na: p.missing.length ? `${p.missing.slice(0, 3).join(", ")}${p.missing.length > 3 ? " 등" : ""} — 그때 일봉 없음` : "가격 없음", start: D[i0] };
      const ret = (p.port.at(-1) - 1) * 100, bret = (p.bench.at(-1) - 1) * 100;
      return { m, start: D[i0], ret, bret, diff: ret - bret, mdd: mddOf(p.port), bmdd: mddOf(p.bench), vol: volOf(p.port), bvol: volOf(p.bench) };
    });
    const ok = rows.filter(r => r.ret != null);
    const nUp = ok.filter(r => r.diff > 0).length, nDn = ok.filter(r => r.mdd <= r.bmdd).length;
    const badge = (good, yes, no) => `<span class="opchip ${good ? "ok" : "no"}">${good ? yes : no}</span>`;
    // 감당 가능한 변동성(v26, 병철 기준 = S&P 500): 변동성·최대 낙폭 모두 이하 = 안, 1.2배 이하 = 경계, 그 밖 = 초과 (서버 optimizer.tolerance 와 같은 규칙)
    const tolOf = (r) => {
      if (!(r.bvol > 0) || !(r.bmdd > 0)) return null;
      const m = Math.max(r.vol / r.bvol, r.mdd / r.bmdd);
      return m <= 1 ? "안" : m <= 1.2 ? "경계" : "초과";
    };
    const tolBadge = (r) => { const t = tolOf(r); return t ? ` <span class="opchip ${t === "안" ? "ok" : "no"}" title="S&P 500 의 변동성·최대 낙폭과 비교 (안: 모두 이하 · 경계: 1.2배 이하 · 초과)">${t}</span>` : ""; };
    const dfmt = (d) => { const t = d.toFixed(1); return `${t === "-0.0" ? "0.0" : (d > 0 ? "+" : "") + t}%p`; };
    $("c-periods").innerHTML = `<thead><tr><th>기간</th><th>시작</th><th class="num">바구니</th><th class="num">S&amp;P 500</th><th>차이</th><th>최대 낙폭 <span class="vs">바구니 / S&amp;P</span></th><th class="num">변동성 <span class="vs">바구니 / S&amp;P</span></th></tr></thead><tbody>`
      + rows.map(r => r.ret == null
        ? `<tr class="click${r.m === lab.range ? " on" : ""}" data-range="${r.m}"><td><b>${r.m}개월</b></td><td class="tiny">${esc(r.start ?? "")}</td><td colspan="5" class="tiny">${esc(r.na)}</td></tr>`
        : `<tr class="click${r.m === lab.range ? " on" : ""}" data-range="${r.m}"><td><b>${r.m}개월</b></td><td class="tiny">${esc(r.start)}</td>
            <td class="num ${updn(r.ret)}"><b>${sgn(r.ret, 1)}</b></td><td class="num ${updn(r.bret)}">${sgn(r.bret, 1)}</td>
            <td><b>${dfmt(r.diff)}</b>${badge(r.diff > 0, "상회", "하회")}</td>
            <td>${pctf(r.mdd)} <span class="vs">/ ${pctf(r.bmdd)}</span>${badge(r.mdd <= r.bmdd, "덜 빠짐", "더 빠짐")}</td>
            <td class="num">${pctf(r.vol)} <span class="vs">/ ${pctf(r.bvol)}</span>${tolBadge(r)}</td></tr>`).join("") + "</tbody>";
    const W0 = wmap();
    $("c-perfnote").innerHTML = (W0.cashW > 0 ? `남은 현금 ${pctf(W0.cashW * 100)}를 0% 수익으로 넣은 계좌 전체 값입니다 (끄면 담은 주식만). ` : "") + `${ok.length}개 기간 중 S&amp;P 500 <b>상회 ${nUp}</b> · <b>덜 빠짐 ${nDn}</b> · <b>감당 가능(변동성·낙폭 모두 S&amp;P 500 이하) ${ok.filter(r => tolOf(r) === "안").length}</b> — 줄을 누르면 그 기간 그래프. ${esc(P.note)}.`
      + (Object.keys(P.errors ?? {}).length ? ` <span class="error">새로 받기 실패(있는 값으로 계산): ${esc(Object.entries(P.errors).map(([s, e]) => `${s}: ${e}`).join(" / "))}</span>` : "")
      + ` ${esc(P.not_advice)}`;
    // 그래프
    const sel = rows.find(r => r.m === lab.range);
    const i0 = startIndex(D, lab.range);
    const p = i0 == null ? null : pathFor(i0);
    if (!p?.port) {
      charts["c-price"]?.destroy(); delete charts["c-price"];
      $("c-perfinfo").textContent = sel?.na ? `${lab.range}개월: ${sel.na} — 더 짧은 기간을 골라 보세요` : "";
      drawGroups(rs, null, null);
      return;
    }
    const gst = groupStats(rs, p);
    drawGroups(rs, p, sel?.bret);
    $("c-perfinfo").innerHTML = `${esc(D[i0])} ~ ${esc(D.at(-1))} · 바구니 <b class="${updn(sel.ret)}">${sgn(sel.ret, 1)}</b> vs S&amp;P 500 <b class="${updn(sel.bret)}">${sgn(sel.bret, 1)}</b>`
      + ` <label class="field" style="margin-left:6px"><input type="checkbox" id="c-showstocks" ${lab.showStocks ? "checked" : ""}> 종목별 선도</label>`
      + (lab.groups.length ? ` <label class="field"><input type="checkbox" id="c-showgroups" ${lab.showGroups ? "checked" : ""}> 그룹별 선도</label>` : "");
    const labels = D.slice(i0);
    const port = p.port.map(v => +(v * 100).toFixed(2)), bench = p.bench.map(v => +(v * 100).toFixed(2));
    const COLS = ["--ma5", "--ma10", "--ma20", "--ma60", "--ma120", "--ma200", "--gold", "--pine", "--muted"];
    const stockSets = lab.showStocks ? p.syms.map((s, k) => ({ label: s, data: p.each[s].map(v => +(v * 100).toFixed(2)), borderColor: css(COLS[k % COLS.length]), borderWidth: 0.9, pointRadius: 0, order: 3, stock: true })) : [];
    if (lab.showGroups && lab.groups.length) for (const g of gst) if (g.line) stockSets.push({ label: `[${g.name}]`, data: g.line.map(v => +(v * 100).toFixed(2)), borderColor: g.id ? gcolor(g.id) : css("--muted"), borderWidth: 1.6, borderDash: [2, 2], pointRadius: 0, order: 3, stock: true });
    const ch = charts["c-price"];
    const sig = `${labels[0]}|${labels.length}|${lab.showStocks ? p.syms.join(",") : ""}|${lab.showGroups ? stockSets.filter(d => d.label.startsWith("[")).map(d => d.label).join(",") : ""}`;
    if (ch && ch._sig === sig) {   // 같은 기간·같은 선 — 값만 바꿔 끼움(비중 막대를 끄는 동안 깜빡이지 않게)
      ch.data.datasets[0].data = port; ch.data.datasets[1].data = bench;
      stockSets.forEach((d, k) => { if (ch.data.datasets[2 + k]) ch.data.datasets[2 + k].data = d.data; });
      ch.update("none");
      return;
    }
    const c = mkChart("c-price", $("c-price"), {
      type: "line",
      data: { labels, datasets: [
        { label: (wmap().cashW > 0 ? "계좌 (주식 + 남은 현금" : "바구니 (지금 주식 수") + ", 처음 = 100)", data: port, borderColor: css("--clay"), backgroundColor: css("--clay"), borderWidth: 2.2, pointRadius: 0, order: 1 },
        { label: "S&P 500 (SPY)", data: bench, borderColor: css("--indigo"), backgroundColor: css("--indigo"), borderWidth: 1.5, borderDash: [5, 3], pointRadius: 0, order: 2 },
        ...stockSets] },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { ticks: { maxTicksLimit: 7, maxRotation: 0 }, grid: { display: false } }, y: { position: "right", grace: "3%" } },
        plugins: { legend: { labels: { boxWidth: 12, boxHeight: 2, filter: (it, d) => !d.datasets[it.datasetIndex].stock || lab.showStocks || lab.showGroups } },
          tooltip: { callbacks: {
            label: (x) => `${x.dataset.label.split(" (")[0]} ${x.raw.toFixed(1)}`,
            afterBody: (items) => { const k = items[0]?.dataIndex; if (k == null) return ""; const d = port[k] - bench[k]; return `차이 ${d > 0 ? "+" : ""}${d.toFixed(1)} (바구니 − S&P 500)`; } } } } },
    });
    if (c) c._sig = sig;
  }

  // ---------------------------------------------------------------- 끌어 놓기
  function dropTo(info, target) {
    const b = lab.basket.slice();
    const at = b.indexOf(info.sym);
    if (target.kind === "slot") {
      const j = target.idx; if (j < 0 || j >= b.length) return;
      if (at >= 0) { [b[at], b[j]] = [b[j], b[at]]; }        // 바구니 안끼리 → 자리 바꾸기 (주식 수는 종목을 따라감)
      else { lab.want[info.sym] = amountOf(b[j]); if (lab.sh) { delete lab.sh[b[j]]; delete lab.sh[info.sym]; } b[j] = info.sym; }   // 목록에서 → 그 자리 종목과 바꾸기(금액을 이어받아 주식 수로)
    } else if (target.kind === "basket") {
      if (at >= 0) { b.splice(at, 1); b.push(info.sym); }
      else if (b.length < MAXB) b.push(info.sym);
      else { $("c-err").textContent = `바구니는 ${MAXB}개까지입니다`; return; }
    } else if (target.kind === "group") {   // v33 그룹 머리 줄에 놓기 = 그 그룹으로 (목록에서 오면 바구니에 넣고)
      if (at < 0) { if (b.length >= MAXB) { $("c-err").textContent = `바구니는 ${MAXB}개까지입니다`; return; } b.push(info.sym); }
      if (target.id) lab.gof[info.sym] = target.id; else delete lab.gof[info.sym];
      saveGroups();
    } else if (target.kind === "pool") {
      if (at >= 0) { b.splice(at, 1); if (lab.sh) delete lab.sh[info.sym]; }
    }
    lab.basket = b;
    drawBasket();
  }

  function targetOf(el) {
    const gd = el.closest("[data-gdrop]");
    if (gd) return { kind: "group", id: gd.dataset.gdrop };
    const slot = el.closest("[data-slot]");
    if (slot) return { kind: "slot", idx: +slot.dataset.slot };
    if (el.closest("#c-basket")) return { kind: "basket" };
    if (el.closest("#c-pool")) return { kind: "pool" };
    return null;
  }

  function bindDnD() {
    const root = $("fv-portfolio");
    root.addEventListener("dragstart", (e) => {
      if (e.target.matches?.("input")) return;
      const c = e.target.closest?.("[data-dsym]"); if (!c) return;
      e.dataTransfer.setData("text/plain", JSON.stringify({ sym: c.dataset.dsym, from: c.dataset.from }));
      e.dataTransfer.effectAllowed = "move";
      c.classList.add("dragging");
      root.classList.add("dragging-on");
    });
    root.addEventListener("dragend", (e) => {
      e.target.closest?.("[data-dsym]")?.classList.remove("dragging");
      root.classList.remove("dragging-on");
      for (const x of root.querySelectorAll(".over")) x.classList.remove("over");
    });
    root.addEventListener("dragover", (e) => {
      const t = targetOf(e.target); if (!t) return;
      e.preventDefault(); e.dataTransfer.dropEffect = "move";
      for (const x of root.querySelectorAll(".over")) x.classList.remove("over");
      (e.target.closest("[data-gdrop], [data-slot], .bwadd") ?? e.target.closest("#c-basket, #c-pool"))?.classList.add("over");
    });
    root.addEventListener("drop", (e) => {
      const t = targetOf(e.target); if (!t) return;
      e.preventDefault();
      for (const x of root.querySelectorAll(".over")) x.classList.remove("over");
      let info; try { info = JSON.parse(e.dataTransfer.getData("text/plain")); } catch { return; }
      if (info?.sym) dropTo(info, t);
    });
  }

  // ---------------------------------------------------------------- 상관 표 (서버 /corr)
  async function compute() {
    const syms = lab.basket;
    $("c-err").textContent = "";
    if (syms.length < 2) {
      $("c-matrix").innerHTML = ""; $("c-stocks").innerHTML = ""; $("c-pairs").innerHTML = ""; $("c-scale").textContent = "";
      $("c-info").textContent = syms.length ? "상관계수는 종목이 둘 이상일 때 (가격 그래프는 한 종목도 됨)" : ""; return;
    }
    const seq = ++lab.seq;
    $("c-info").textContent = "상관 계산 중… (처음 보는 종목은 일봉을 받느라 몇 초)";
    const q = new URLSearchParams({ symbols: syms.join(","), period: lab.period, cap: lab.cap, adjust: lab.adjust, bench: lab.bench });
    let r;
    try { r = await api(`/corr?${q}`); }
    catch (e) { if (seq === lab.seq) { $("c-err").textContent = e.message; $("c-info").textContent = ""; } return; }
    if (seq !== lab.seq) return;   // 그사이 바구니가 또 바뀜
    r._cap = lab.cap;
    lab.res = r;
    drawCorr();
    if (lab.pair) openPair(lab.pair.a, lab.pair.b);
    if (lab.pending) { const k = lab.pending; lab.pending = null; applyPreset(k); }
  }

  function corrBg(v) {
    if (v == null) return "transparent";
    const t = Math.min(Math.abs(v), 1);
    return `color-mix(in srgb, var(${v >= 0 ? "--corrhi" : "--corrlo"}) ${Math.round(6 + 74 * t)}%, var(--card))`;
  }

  function drawCorr() {
    const r = lab.res; if (!r) return;
    const S = r.symbols, N = r.names, n = S.length;
    const adj = r.adjust !== "raw";
    for (const b of document.querySelectorAll("#c-adjust button")) b.setAttribute("aria-pressed", b.dataset.adj === r.adjust);
    $("c-bench").disabled = !adj;
    const bret = Object.entries(r.bench.ret).map(([b, v]) => `${esc(r.bench.names[b])} ${sgn(v, 1)}`).join(" · ");
    $("c-benchinfo").innerHTML = adj
      ? `<b>${esc(r.bench.label)}</b> — ${esc(r.bench.reason)} · 같은 기간 지수 ${bret}`
        + (r.bench.sector_hint && lab.bench === "auto" ? ` · 모두 ${esc(r.bench.sector_hint.sector)} 섹터 — <a class="click" data-bench="${esc(r.bench.sector_hint.symbol)}">섹터(${esc(r.bench.sector_hint.symbol)})까지 빼 보기</a>` : "")
      : `지수를 빼지 않은 그대로 — 시장이 같이 움직인 몫이 섞여 있음 ('베타 보정'을 누르면 빼고 봄)`;
    $("c-info").textContent = `${r.start} ~ ${r.end} · 함께 거래된 ${r.n_days}일의 ${ADJ_SHORT[r.adjust]} · 평균 상관 ${r.avg_corr ?? "–"}${adj && r.avg_corr_raw != null ? ` (원래 ${r.avg_corr_raw})` : ""}`
      + (r.dropped.length ? ` · 자료가 없어 뺀 종목: ${r.dropped.join(", ")}` : "")
      + (r.mixed_markets ? " · 국내·미국이 섞임(두 나라가 모두 연 날만, 시차 때문에 상관이 낮게 나옴)" : "");
    if (Object.keys(r.errors ?? {}).length) $("c-err").textContent = Object.values(r.errors).join(" / ");
    const head = `<thead><tr><th></th>${S.map((s, i) => `<th class="cmh" data-slot="${lab.basket.indexOf(s)}"><span draggable="true" data-dsym="${esc(s)}" data-from="basket" title="${esc(N[i])} — 끌어서 다른 종목과 바꾸기">${esc(s)}</span></th>`).join("")}<th class="num">평균</th></tr></thead>`;
    const body = S.map((s, i) => `<tr><th class="cmr" data-slot="${lab.basket.indexOf(s)}"><span draggable="true" data-dsym="${esc(s)}" data-from="basket"><b>${esc(N[i])}</b>${N[i] !== s ? ` <span class="tiny">${esc(s)}</span>` : ""}</span></th>`
      + S.map((t, j) => {
        const v = r.matrix[i][j];
        const w = adj ? r.matrix_raw[i][j] : null;
        return i === j ? `<td class="cself">1</td>` : `<td class="cv${Math.abs(v) >= 0.6 ? " dark" : ""}" data-i="${i}" data-j="${j}" style="background:${corrBg(v)}" title="${esc(`${N[i]} × ${N[j]} 상관 ${v}${adj ? ` (지수를 빼기 전 ${w})` : ""} — 누르면 시간에 따른 변화`)}">${v == null ? "–" : v.toFixed(2)}${adj && w != null ? `<small class="craw">원래 ${w.toFixed(2)}</small>` : ""}</td>`;
      }).join("") + `<td class="num tiny">${r.avg_corr_each[i]?.toFixed(2) ?? "–"}</td></tr>`).join("");
    $("c-matrix").innerHTML = head + "<tbody>" + body + "</tbody>";
    $("c-scale").innerHTML = `<span class="hmscale"><i style="background:${corrBg(-1)}"></i>−1 반대로<i style="background:${corrBg(0)}"></i>0 서로 무관<i style="background:${corrBg(1)}"></i>+1 같이</span> · 칸을 누르면 아래에 두 종목의 상관이 시간에 따라 어떻게 바뀌었는지`;
    const pr = (lst) => lst.map(p => `${esc(nameOf(p.a))} × ${esc(nameOf(p.b))} <b>${p.r.toFixed(2)}</b>${adj && p.raw != null ? ` <span class="tiny">(원래 ${p.raw.toFixed(2)})</span>` : ""}`).join(" · ");
    $("c-pairs").innerHTML = adj
      ? `<div><b>지수를 빼도 남는 짝</b> (같은 업종·같은 재료로 묶인 진짜 짝)<br>${pr(r.pairs_high)}</div>`
        + `<div style="margin-top:6px"><b>시장 탓이던 짝</b> (지수를 빼자 상관이 가장 많이 줄어듦 — 둘 다 시장을 탄 것)<br>${pr(r.pairs_market)}</div>`
        + `<div style="margin-top:6px"><b>지수를 빼면 따로 노는 짝</b><br>${pr(r.pairs_low)}</div>`
      : `<div><b>가장 따로 움직이는 짝</b> (섞으면 위험이 많이 줄어듦)<br>${pr(r.pairs_low)}</div><div style="margin-top:6px"><b>가장 닮은 짝</b> (둘 다 들고 있으면 사실상 한 종목에 몰린 것과 비슷)<br>${pr(r.pairs_high)}</div>`;
    $("c-stocks").innerHTML = `<thead><tr><th>종목</th><th class="num">연 변동성</th><th class="num">${esc(r.period_label)} 수익률</th>`
      + `<th class="num" title="지수가 1% 움직일 때 이 종목이 평균 몇 % 움직였나">β</th><th class="num" title="하루 움직임 가운데 지수로 설명되는 몫 (R²)">지수 설명 몫</th><th class="num" title="지수 몫을 뺀 나머지의 연 변동성">고유 변동성</th>`
      + `<th class="num">다른 종목과 평균 상관</th></tr></thead><tbody>`
      + S.map((s, i) => `<tr><td><b>${esc(N[i])}</b> <span class="tiny">${esc(s)}</span>${r.bench.used.length > 1 ? ` <span class="tiny">vs ${esc(r.bench.per[i])}</span>` : ""}</td><td class="num">${r.vol[i].toFixed(1)}%</td>
          <td class="num ${updn(r.ret[i])}">${sgn(r.ret[i], 1)}</td>
          <td class="num">${r.beta[i].toFixed(2)}</td><td class="num"><span class="rcbar" style="--w:${Math.max(0, Math.min(r.r2[i], 100))}%"></span>${r.r2[i].toFixed(0)}%</td><td class="num">${r.idio_vol[i].toFixed(1)}%</td>
          <td class="num">${r.avg_corr_each[i]?.toFixed(2) ?? "–"}</td></tr>`).join("") + "</tbody>";
    $("c-advice").textContent = `${adj ? "상관 표는 지수를 뺀 값, 비중·바구니 변동성은 원래 수익률 기준. " : ""}비중·최소 분산·기간별 비교는 ${r.not_advice}`;
  }

  async function openPair(a, b) {
    lab.pair = { a, b };
    $("c-pairbox").hidden = false;
    $("c-pairtitle").textContent = `${nameOf(a)} × ${nameOf(b)} — 불러오는 중…`;
    let d;
    const R = lab.res, ia = R?.symbols.indexOf(a) ?? -1, ib = R?.symbols.indexOf(b) ?? -1;
    const pb = R && ia >= 0 && ib >= 0 ? `${R.bench.per[ia]},${R.bench.per[ib]}` : lab.bench;
    try { d = await api(`/corr/pair?${new URLSearchParams({ a, b, period: lab.period, window: $("c-window").value, adjust: lab.adjust, bench: pb })}`); }
    catch (e) { $("c-pairtitle").textContent = e.message; return; }
    if (!lab.pair || lab.pair.a !== a || lab.pair.b !== b) return;
    await waitChart().catch(() => {});
    const adj = d.adjust !== "raw";
    $("c-pairtitle").textContent = `${d.name_a} × ${d.name_b} · ${d.period_label} 상관 ${d.corr?.toFixed(2) ?? "–"}`
      + (adj ? ` (${d.adjust_label}, 원래 ${d.corr_raw?.toFixed(2) ?? "–"}) · β ${d.beta_a} / ${d.beta_b} · 기준 ${d.bench_label}` : "");
    mkChart("c-roll", $("c-roll"), {
      type: "line",
      data: { labels: d.roll_dates, datasets: [{ label: `굴러가는 ${d.window}거래일 상관`, data: d.roll, borderColor: css("--clay"), pointRadius: 0, borderWidth: 1.4 },
        { label: "0", data: d.roll_dates.map(() => 0), borderColor: css("--line"), pointRadius: 0, borderWidth: 1, borderDash: [4, 3] }] },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { ticks: { maxTicksLimit: 6, maxRotation: 0 } }, y: { min: -1, max: 1 } },
        plugins: { legend: { labels: { boxWidth: 12, filter: (it) => it.text !== "0" } } } },
    });
    const ds = adj ? [
        { label: `${d.name_a} — 지수 몫을 뺀 누적 (처음 = 100)`, data: d.a_adj, borderColor: css("--indigo"), pointRadius: 0, borderWidth: 1.4 },
        { label: `${d.name_b} — 지수 몫을 뺀 누적`, data: d.b_adj, borderColor: css("--gold"), pointRadius: 0, borderWidth: 1.4 },
        { label: "100", data: d.dates.map(() => 100), borderColor: css("--line"), pointRadius: 0, borderWidth: 1, borderDash: [4, 3] }]
      : [
        { label: `${d.name_a} (처음 = 100)`, data: d.a_norm, borderColor: css("--indigo"), pointRadius: 0, borderWidth: 1.4 },
        { label: `${d.name_b} (처음 = 100)`, data: d.b_norm, borderColor: css("--gold"), pointRadius: 0, borderWidth: 1.4 },
        ...(d.bench_norm ? [{ label: `지수 ${d.bench_label.split(" (")[0]}`, data: d.bench_norm, borderColor: css("--muted"), pointRadius: 0, borderWidth: 1.2, borderDash: [5, 3] }] : [])];
    mkChart("c-norm", $("c-norm"), {
      type: "line",
      data: { labels: d.dates, datasets: ds },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { ticks: { maxTicksLimit: 6, maxRotation: 0 } } }, plugins: { legend: { labels: { boxWidth: 12, filter: (it) => it.text !== "100" } } } },
    });
  }

  async function saveBasket(name) {
    const P = lab.pool; if (!P || lab.basket.length < 2) { $("c-err").textContent = "바구니에 종목이 둘 이상 있어야 저장합니다"; return; }
    const list = P.baskets.filter(b => b.name !== name);
    const W = wmap();
    list.unshift({ name, symbols: lab.basket.slice(), weights: Object.fromEntries(lab.basket.map(s => [s, +((W.w[s] ?? 0) * 100).toFixed(2)])),
                   shares: Object.fromEntries(lab.basket.map(s => [s, shOf(s)])), total: lab.total, cur: lab.cur,
                   groups: lab.groups.length ? lab.groups : null, gof: lab.groups.length ? Object.fromEntries(lab.basket.filter(s => groupOf(s)).map(s => [s, groupOf(s)])) : null });
    try { P.baskets = await api("/corr/baskets", { method: "PUT", body: { baskets: list } }); }
    catch (e) { $("c-err").textContent = e.message; return; }
    drawPool(); scheduleCmp();
  }
  async function deleteBasket(i) {
    const P = lab.pool; const list = P.baskets.filter((_, k) => k !== i);
    try { P.baskets = await api("/corr/baskets", { method: "PUT", body: { baskets: list } }); } catch (e) { $("c-err").textContent = e.message; return; }
    drawPool();
  }
  // 저장한 바구니 불러오기 — 주식 수가 있으면 그대로(총액도), 비중만 있으면(v25) 지금 총액 안에서 주식 수로 나눔
  function loadBasket(symbols, weights, shares = null, total = null, cur = null, groups = undefined, gof = null) {
    lab.basket = symbols.slice(0, MAXB);
    if (groups !== undefined) { lab.groups = Array.isArray(groups) ? groups : []; lab.gof = gof || {}; saveGroups(); }   // v33 저장한 바구니의 그룹 (없던 바구니면 그룹 없이)
    if (shares) {
      lab.sh = Object.fromEntries(lab.basket.map(s => [s, +shares[s] || 0]));
      if (total > 0) { lab.total = total; lab.cur = cur === "USD" ? "USD" : "KRW"; store.set("corr:total", lab.total); store.set("corr:cur", lab.cur); }
      saveSh();
    } else {
      lab.sh = {}; lab.alloc = weights || Object.fromEntries(lab.basket.map(s => [s, 1]));
      if (lab.px && [...lab.basket].sort().join(",") === lab.pxKey) { const a = lab.alloc; lab.alloc = null; allocate(a); }
    }
    drawBasket();
  }

  // ================================================================ v34 포트폴리오끼리 비교
  // 병철 2026-10-17 '포트폴리오끼리 수익률 비교하는 것도 구축해줘'
  // 고를 수 있는 것: 지금 바구니 · 내 계좌(실제 평가금액 비율) · 저장한 바구니들. 각자 /basket/prices(20종목까지)를 따로 받아(날짜는 모두 SPY 거래일이라 같음)
  // 기간 첫날에 그 포트폴리오의 금액 비율대로 사서 그대로 들고 간 값으로 비교 — 기간별 수익 · 최대 낙폭 · 변동성 · β · 수익/변동성, 그래프는 처음 = 100.
  const cmp = { sel: store.get("corr:cmpsel", ["now", "acct"]), range: store.get("corr:cmprange", 12), px: {}, busy: {}, err: {} };
  const CMP_COLS = ["--clay", "--pine", "--gold", "--ma20", "--ma60", "--ma120", "--ma5", "--ma200", "--muted"];
  function cmpList() {   // [{key, name, syms, w(금액 비율 원본), total, cur, cashFixed}]
    const out = [];
    if (lab.basket?.length) out.push({ key: "now", name: "지금 바구니", syms: lab.basket.slice(), now: true });
    const items = (pf?.current?.items ?? []).filter(it => it.symbol && it.value_krw > 0).sort((a, b) => b.value_krw - a.value_krw).slice(0, MAXB);
    if (items.length) out.push({ key: "acct", name: "내 계좌 (실제)", syms: items.map(it => it.symbol), val: Object.fromEntries(items.map(it => [it.symbol, it.value_krw])) });
    for (const b of lab.pool?.baskets ?? []) out.push({ key: `b:${b.name}`, name: b.name, syms: b.symbols.slice(0, MAXB), b });
    return out;
  }
  function cmpWeights(P, r) {   // → {w: {종목: 비율 합 1}, cashW}
    if (P.now) { const W = wmap(); return { w: W.w, cashW: W.cashW, inv: W.inv }; }
    let amt = {};
    if (P.val) amt = { ...P.val };
    else if (P.b?.shares) {
      const cur = P.b.cur === "USD" ? "USD" : "KRW";
      for (const s of P.syms) {
        const ser = r.series?.[s]; let last = null; if (ser) for (let k = ser.length - 1; k >= 0; k--) if (ser[k] != null) { last = ser[k]; break; }
        const nc = r.currency?.[s] ?? (/^\d/.test(s) && s.length === 6 ? "KRW" : "USD");
        const c = nc === cur ? 1 : r.fx ? (nc === "USD" ? r.fx : 1 / r.fx) : null;
        amt[s] = last != null && c != null ? (+P.b.shares[s] || 0) * last * c : 0;
      }
    } else if (P.b?.weights) amt = { ...P.b.weights };
    else amt = Object.fromEntries(P.syms.map(s => [s, 1]));
    const inv = P.syms.reduce((a, s) => a + (+amt[s] || 0), 0);
    const w = Object.fromEntries(P.syms.map(s => [s, inv > 0 ? (+amt[s] || 0) / inv : 0]));
    const tot = P.b?.shares && P.b?.total > 0 ? P.b.total : null;
    const cashW = lab.cashIn && tot && inv < tot ? (tot - inv) / tot : 0;
    return { w, cashW, inv };
  }
  function cmpPath(r, W, i0) {
    const syms = Object.keys(W.w).filter(s => W.w[s] > 0 && r.series?.[s]);
    if (!syms.length) return { na: "담은 종목이 없음" };
    const miss = syms.filter(s => r.series[s][i0] == null);
    if (miss.length) return { na: `${miss.slice(0, 2).join(", ")}${miss.length > 2 ? " 등" : ""} — 그때 일봉 없음` };
    const sw = syms.reduce((a, s) => a + W.w[s], 0), out = [];
    for (let t = i0; t < r.dates.length; t++) {
      let v = 0; for (const s of syms) v += W.w[s] / sw * closeAt(r.series[s], t) / r.series[s][i0];
      out.push(W.cashW + (1 - W.cashW) * v);
    }
    return { port: out };
  }
  function betaOf(port, bench) {
    const a = [], b = [];
    for (let t = 1; t < port.length; t++) { a.push(Math.log(port[t] / port[t - 1])); b.push(Math.log(bench[t] / bench[t - 1])); }
    if (a.length < 20) return null;
    const ma = a.reduce((x, y) => x + y, 0) / a.length, mb = b.reduce((x, y) => x + y, 0) / b.length;
    let c = 0, v = 0; for (let k = 0; k < a.length; k++) { c += (a[k] - ma) * (b[k] - mb); v += (b[k] - mb) ** 2; }
    return v > 0 ? c / v : null;
  }
  function drawCmpPick() {
    const box = $("c-cmppick"); if (!box) return;
    const L = cmpList();
    cmp.sel = cmp.sel.filter(k => L.some(P => P.key === k) || k === "now" || k === "acct");
    box.innerHTML = L.length ? L.map(P => `<label class="cmpchip${cmp.sel.includes(P.key) ? " on" : ""}"><input type="checkbox" data-cmpk="${esc(P.key)}"${cmp.sel.includes(P.key) ? " checked" : ""}> ${esc(P.name)} <span class="tiny">${P.syms.length}종목</span></label>`).join("")
      : `<span class="tiny">비교할 포트폴리오가 없습니다 — 바구니를 저장하면 여기 나옵니다.</span>`;
    for (const b of document.querySelectorAll("#c-cmprange button")) b.setAttribute("aria-pressed", +b.dataset.m === cmp.range);
  }
  async function loadCmp() {
    drawCmpPick();
    const L = cmpList().filter(P => cmp.sel.includes(P.key));
    const need = L.filter(P => { const k = [...P.syms].sort().join(","); return !(P.now && lab.px && k === lab.pxKey) && !cmp.px[k] && !cmp.busy[k]; });
    if (need.length) $("c-cmpinfo").textContent = `가격 받는 중… (${need.length}개 포트폴리오)`;
    await Promise.all(need.map(async (P) => {
      const k = [...P.syms].sort().join(",");
      cmp.busy[k] = true;
      try { cmp.px[k] = await api(`/basket/prices?${new URLSearchParams({ symbols: P.syms.join(","), months: 24 })}`); delete cmp.err[k]; }
      catch (e) { cmp.err[k] = e.message; }
      finally { delete cmp.busy[k]; }
    }));
    drawCmp();
  }
  function drawCmp() {
    const L = cmpList().filter(P => cmp.sel.includes(P.key));
    const tb = $("c-cmptable"), info = $("c-cmpinfo");
    if (!tb) return;
    if (!L.length) { tb.innerHTML = ""; info.textContent = "위에서 비교할 포트폴리오를 둘 이상 고르세요"; charts["c-cmpchart"]?.destroy(); delete charts["c-cmpchart"]; return; }
    const res = [];
    let ref = null;
    for (const P of L) {
      const k = [...P.syms].sort().join(",");
      const r = P.now && lab.px && k === lab.pxKey ? lab.px : cmp.px[k];
      if (!r) { res.push({ P, na: cmp.err[k] ?? "가격 받는 중…" }); continue; }
      ref = ref ?? r;
      const W = cmpWeights(P, r);
      if (!(W.inv > 0)) { res.push({ P, na: "모두 0주" }); continue; }
      const row = { P, r, W, m: {} };
      for (const mo of RANGES) {
        const i0 = startIndex(r.dates, mo); if (i0 == null) continue;
        const p = cmpPath(r, W, i0); if (!p.port) { row.m[mo] = { na: p.na }; continue; }
        const bench = r.dates.slice(i0).map((_, t) => r.bench_close[i0 + t] / r.bench_close[i0]);
        row.m[mo] = { port: p.port, bench, ret: (p.port.at(-1) - 1) * 100, bret: (bench.at(-1) - 1) * 100, mdd: mddOf(p.port), vol: volOf(p.port), beta: betaOf(p.port, bench), start: r.dates[i0] };
      }
      res.push(row);
    }
    const sel = cmp.range;
    const best = {};
    for (const mo of RANGES) best[mo] = Math.max(...res.map(x => x.m?.[mo]?.ret ?? -Infinity));
    const sp = res.find(x => x.m?.[sel]?.bench);
    tb.innerHTML = `<thead><tr><th>포트폴리오</th>${RANGES.map(mo => `<th class="num${mo === sel ? " on" : ""}">${mo}개월</th>`).join("")}
        <th class="num" title="${sel}개월 동안 고점에서 가장 크게 빠진 폭">최대 낙폭</th><th class="num">변동성</th><th class="num" title="S&amp;P 500 이 1% 움직일 때 평균 몇 % (${sel}개월)">β</th><th class="num" title="${sel}개월 수익 ÷ 변동성 — 흔들림 한 단위당 번 수익">수익/변동성</th></tr></thead><tbody>`
      + res.map((x, k) => {
        const col = css(CMP_COLS[k % CMP_COLS.length]);
        if (x.na) return `<tr><td><span class="gdot" style="background:${col}"></span><b>${esc(x.P.name)}</b></td><td colspan="${RANGES.length + 4}" class="tiny">${esc(x.na)}</td></tr>`;
        const s0 = x.m[sel];
        return `<tr><td><span class="gdot" style="background:${col}"></span><b>${esc(x.P.name)}</b><span class="tiny"> ${x.P.syms.length}종목${x.W.cashW > 0 ? ` · 현금 ${pctf(x.W.cashW * 100, 0)}` : ""}</span></td>`
          + RANGES.map(mo => { const z = x.m[mo]; return `<td class="num ${updn(z?.ret)}${mo === sel ? " on" : ""}">${z?.ret == null ? `<span class="tiny" title="${esc(z?.na ?? "자료 모자람")}">${z?.na ? "상장 전 종목 있음" : "–"}</span>` : `${z.ret === best[mo] && res.filter(y => y.m?.[mo]?.ret != null).length > 1 ? "<b>" : ""}${sgn(z.ret, 1)}${z.ret === best[mo] ? "</b>" : ""}`}</td>`; }).join("")
          + (s0?.na ? `<td colspan="4" class="tiny">${sel}개월: ${esc(s0.na)}</td></tr>` : "")
          + (s0?.na ? "" : `<td class="num">${s0?.mdd == null ? "–" : pctf(s0.mdd)}</td><td class="num">${s0?.vol == null ? "–" : pctf(s0.vol)}</td>
             <td class="num">${s0?.beta == null ? "–" : s0.beta.toFixed(2)}</td><td class="num">${s0?.ret != null && s0?.vol ? (s0.ret / s0.vol).toFixed(2) : "–"}</td></tr>`);
      }).join("")
      + (sp ? `<tr class="cmpspy"><td><span class="gdot" style="background:${css("--indigo")}"></span>S&amp;P 500 (SPY)</td>${RANGES.map(mo => { const z = res.find(x => x.m?.[mo]?.bench)?.m[mo]; return `<td class="num ${updn(z?.bret)}${mo === sel ? " on" : ""}">${z ? sgn(z.bret, 1) : "–"}</td>`; }).join("")}
          <td class="num">${pctf(mddOf(sp.m[sel].bench))}</td><td class="num">${pctf(volOf(sp.m[sel].bench))}</td><td class="num">1.00</td><td class="num">${(sp.m[sel].bret / volOf(sp.m[sel].bench)).toFixed(2)}</td></tr>` : "")
      + "</tbody>";
    info.innerHTML = sp ? `${esc(sp.m[sel].start)} ~ ${esc(sp.r.dates.at(-1))} · 열을 누르면 그 기간 그래프 · 굵은 숫자 = 그 기간 가장 높은 수익. 그 기간 첫날에 지금 금액 비율대로 사서 들고 간 값(리밸런싱·거래 비용 없음)${lab.cashIn ? ", 저장한 바구니의 남은 현금은 0% 로 넣음" : ""}. ${esc(sp.r.not_advice ?? "")}`
      : res.some(x => x.na === "가격 받는 중…") ? "가격 받는 중…" : `${sel}개월 자료가 모자랍니다 — 더 짧은 기간을 골라 보세요`;
    // 그래프
    const lines = res.map((x, k) => ({ x, k })).filter(({ x }) => x.m?.[sel]?.port);
    if (!lines.length) { charts["c-cmpchart"]?.destroy(); delete charts["c-cmpchart"]; return; }
    const labels = sp.r.dates.slice(sp.r.dates.length - sp.m[sel].port.length);
    mkChart("c-cmpchart", $("c-cmpchart"), {
      type: "line",
      data: { labels, datasets: [...lines.map(({ x, k }) => ({ label: x.P.name, data: x.m[sel].port.map(v => +(v * 100).toFixed(2)), borderColor: css(CMP_COLS[k % CMP_COLS.length]), backgroundColor: css(CMP_COLS[k % CMP_COLS.length]), borderWidth: 2, pointRadius: 0 })),
        { label: "S&P 500 (SPY)", data: sp.m[sel].bench.map(v => +(v * 100).toFixed(2)), borderColor: css("--indigo"), backgroundColor: css("--indigo"), borderWidth: 1.4, borderDash: [5, 3], pointRadius: 0 }] },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { ticks: { maxTicksLimit: 7, maxRotation: 0 }, grid: { display: false } }, y: { position: "right", grace: "3%" } },
        plugins: { legend: { labels: { boxWidth: 12, boxHeight: 2 } }, tooltip: { callbacks: { label: (t) => `${t.dataset.label} ${t.raw.toFixed(1)}` } } } },
    });
  }
  let cmpT = null;
  function scheduleCmp() { clearTimeout(cmpT); cmpT = setTimeout(() => { if ($("c-cmp")?.open) loadCmp(); }, 400); }
  window.finLab = { load: loadBasket };

  async function addTyped() {
    const v = lab.q.trim().toUpperCase(); if (!v) return;
    const P = lab.pool;
    const known = [...(P?.held ?? []), ...(P?.tracked ?? []), ...(P?.extra ?? []), ...(P?.sp500 ?? []).map(x => x.s)];
    const hitList = [...document.querySelectorAll("#c-pool .pbody [data-dsym]")].map(el => el.dataset.dsym);
    const sym = known.includes(v) ? v : hitList.length === 1 ? hitList[0] : null;
    if (sym) { if (!lab.basket.includes(sym) && lab.basket.length < MAXB) { lab.basket.push(sym); drawBasket(); } lab.q = ""; drawPool(); return; }
    $("c-adderr").textContent = "받는 중…";
    try { await api("/corr/extra", { method: "POST", body: { symbol: v } }); }
    catch (err) { $("c-adderr").textContent = err.message; return; }
    if (!lab.basket.includes(v) && lab.basket.length < MAXB) lab.basket.push(v);
    lab.q = "";
    await loadPool();
  }

  function bindLab() {
    bindDnD();
    $("c-period").value = lab.period; $("c-cap").value = lab.cap;
    $("c-period").addEventListener("change", () => { lab.period = $("c-period").value; store.set("corr:period", lab.period); compute(); });
    $("c-cap").addEventListener("change", () => { lab.cap = $("c-cap").value; store.set("corr:cap", lab.cap); compute(); });
    $("c-window").addEventListener("change", () => { if (lab.pair) openPair(lab.pair.a, lab.pair.b); });
    const setBench = (v) => { lab.bench = v; store.set("corr:bench", v); if (![...$("c-bench").options].some(o => o.value === v)) $("c-bench").insertAdjacentHTML("beforeend", `<option value="${esc(v)}">${esc(v)}</option>`); $("c-bench").value = v; compute(); };
    $("c-adjust").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-adj]"); if (!b) return;
      lab.adjust = b.dataset.adj; store.set("corr:adjust", lab.adjust);
      for (const x of document.querySelectorAll("#c-adjust button")) x.setAttribute("aria-pressed", x === b);
      compute();
    });
    $("c-bench").addEventListener("change", () => setBench($("c-bench").value));
    $("c-benchinfo").addEventListener("click", (e) => { const a = e.target.closest("[data-bench]"); if (a) setBench(a.dataset.bench); });
    for (const x of document.querySelectorAll("#c-adjust button")) x.setAttribute("aria-pressed", x.dataset.adj === lab.adjust);
    api("/corr/bench").then((bl) => {
      lab.benchList = bl;
      $("c-bench").innerHTML = `<option value="auto">${esc(bl.auto)}</option>` + bl.list.map(o => `<option value="${esc(o.symbol)}">${esc(o.label)}</option>`).join("");
      if (lab.bench !== "auto" && !bl.list.some(o => o.symbol === lab.bench)) $("c-bench").insertAdjacentHTML("beforeend", `<option value="${esc(lab.bench)}">${esc(lab.bench)}</option>`);
      $("c-bench").value = lab.bench;
    }).catch(() => {});
    $("c-pairclose").addEventListener("click", () => { $("c-pairbox").hidden = true; lab.pair = null; });
    $("c-held").addEventListener("click", () => {   // 내 계좌 종목을 실제 보유 수량 그대로, 총액 = 평가금액
      if (!lab.pool?.held.length) return;
      lab.basket = lab.pool.held.slice(0, MAXB);
      const q = Object.fromEntries((pf?.current?.items ?? []).map(it => [it.symbol, +it.qty || 0]));
      lab.sh = Object.fromEntries(lab.basket.map(s => [s, q[s] || 0])); saveSh();
      const v = pf?.current?.summary?.value_krw;
      if (v > 0 && lab.cur === "KRW") { lab.total = Math.round(v); store.set("corr:total", lab.total); }
      drawBasket();
    });
    $("c-clear").addEventListener("click", () => { lab.basket = []; lab.sh = {}; saveSh(); drawBasket(); });
    $("c-save").addEventListener("click", () => {
      const f = $("c-saveform"); if (!f) return;
      f.hidden = false; $("c-savename").focus(); f.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
    $("c-wpreset").addEventListener("click", (e) => { const b = e.target.closest("button[data-wp]"); if (b) applyPreset(b.dataset.wp); });
    // 주식 수 · −/+ — 'input' 때마다 바로 (전에는 숫자 칸을 벗어나야 반영돼 안 바뀌는 것처럼 보였음)
    $("c-chips").addEventListener("input", (e) => {
      const s = e.target.dataset.wn; if (!s) return;
      if (e.target.value === "" || isNaN(+e.target.value)) return;
      lab.sh = lab.sh || {};
      lab.sh[s] = roundStep(+e.target.value, stepOf(s)); saveSh();
      updateMoney(e.target);
    });
    $("c-chips").addEventListener("change", (e) => { if (e.target.dataset.wn) updateMoney(); });
    $("c-chips").addEventListener("click", (e) => {
      const b = e.target.closest("[data-ws]"); if (!b || b.disabled) return;
      const s = b.dataset.ws; lab.sh = lab.sh || {};
      lab.sh[s] = roundStep(shOf(s) + +b.dataset.d * stepOf(s), stepOf(s)); saveSh();
      updateMoney();
    });
    // 계좌 총액 · 통화 · 현금 넣기 · 소수점
    $("c-acct").addEventListener("input", (e) => {
      if (e.target.id !== "c-total") return;
      const v = +e.target.value.replace(/[,\s원$]/g, "");
      if (!isFinite(v) || v < 0) return;
      lab.total = v; store.set("corr:total", v); updateMoney();
    });
    $("c-acct").addEventListener("change", (e) => {
      const id = e.target.id;
      if (id === "c-total") updateMoney();
      else if (id === "c-cur") {
        const to = e.target.value, c = conv(lab.cur, to);
        const back = lab.curPrev && lab.curPrev.cur === to && lab.curPrev.from === lab.total;   // 원→달러→원 이면 처음 적은 값 그대로 (환산 반올림이 쌓이지 않게)
        const was = { cur: lab.cur, value: lab.total };
        if (back) lab.total = lab.curPrev.value;
        else if (lab.total != null && c != null) lab.total = to === "USD" ? Math.round(lab.total * c * 100) / 100 : Math.round(lab.total * c);
        else if (c == null && lab.total != null) $("c-err").textContent = "환율이 없어 총액을 바꾸지 못했습니다 — 새 통화로 다시 적어 주세요";
        lab.curPrev = back ? null : { cur: was.cur, value: was.value, from: lab.total };
        lab.cur = to; store.set("corr:cur", to); store.set("corr:total", lab.total);
        const t = $("c-total"); t.blur(); updateMoney();
      } else if (id === "c-cashin") { lab.cashIn = e.target.checked; store.set("corr:cashin", lab.cashIn); updateMoney(); }
      else if (id === "c-frac") { lab.frac = e.target.checked; store.set("corr:frac", lab.frac); drawBasket(); }
    });
    $("c-acct").addEventListener("click", (e) => {
      if (e.target.id !== "c-total-acct") return;
      const v = pf?.current?.summary?.value_krw;
      if (!(v > 0)) { $("c-err").textContent = "내 계좌 평가금액을 아직 받지 못했습니다 — 위 '내 계좌'에서 [지금 받기]"; return; }
      const c = conv("KRW", lab.cur);
      lab.total = lab.cur === "USD" ? (c ? Math.round(v * c * 100) / 100 : lab.total) : Math.round(v);
      store.set("corr:total", lab.total); $("c-total").blur(); updateMoney();
    });
    $("c-acct").addEventListener("keydown", (e) => { if (e.target.id === "c-total" && e.key === "Enter") { e.preventDefault(); e.target.blur(); updateMoney(); } });
    $("c-range").addEventListener("click", (e) => { const b = e.target.closest("button[data-m]"); if (!b) return; lab.range = +b.dataset.m; store.set("corr:range", lab.range); drawPerf(); });
    $("c-periods").addEventListener("click", (e) => { const tr = e.target.closest("tr[data-range]"); if (!tr) return; lab.range = +tr.dataset.range; store.set("corr:range", lab.range); drawPerf(); });
    $("c-perfinfo").addEventListener("change", (e) => {
      if (e.target.id === "c-showstocks") { lab.showStocks = e.target.checked; store.set("corr:showstocks", lab.showStocks); drawPerf(); }
      if (e.target.id === "c-showgroups") { lab.showGroups = e.target.checked; store.set("corr:showgroups", lab.showGroups); drawPerf(); }
    });
    // v34 포트폴리오 비교
    $("c-cmp").addEventListener("toggle", () => { if ($("c-cmp").open) loadCmp(); });
    $("c-cmppick").addEventListener("change", (e) => {
      const k = e.target.dataset.cmpk; if (k == null) return;
      cmp.sel = e.target.checked ? [...new Set([...cmp.sel, k])] : cmp.sel.filter(x => x !== k);
      store.set("corr:cmpsel", cmp.sel); loadCmp();
    });
    const setCmpRange = (m) => { cmp.range = m; store.set("corr:cmprange", m); drawCmpPick(); drawCmp(); };
    $("c-cmprange").addEventListener("click", (e) => { const b = e.target.closest("button[data-m]"); if (b) setCmpRange(+b.dataset.m); });
    $("c-cmptable").addEventListener("click", (e) => { const th = e.target.closest("th, td"); if (!th) return; const i = [...th.parentElement.children].indexOf(th) - 1; if (i >= 0 && i < RANGES.length) setCmpRange(RANGES[i]); });
    // v33 세부 그룹
    $("c-gtools").addEventListener("submit", (e) => {
      if (e.target.id !== "c-gform") return;
      e.preventDefault();
      const id = addGroup($("c-gnew").value); if (!id) return;
      $("c-gnew").value = ""; drawBasket();
    });
    $("c-gtools").addEventListener("click", (e) => {
      const fa = e.target.closest("[data-gfoldall]");
      if (fa) { lab.gfold = fa.dataset.gfoldall === "1" ? Object.fromEntries([...lab.groups.map(g => g.id), "__none"].map(k => [k, true])) : {}; store.set("corr:gfold", lab.gfold); drawBasket(); return; }
      const b = e.target.closest("[data-gauto]"); if (!b) return;
      const how = b.dataset.gauto;
      if (how === "clear") { if (!lab.groups.length || !confirm("그룹을 모두 지울까요? (종목·주식 수는 그대로)")) return; lab.groups = []; lab.gof = {}; saveGroups(); drawBasket(); return; }
      if (lab.groups.length && !confirm("지금 그룹을 지우고 새로 나눌까요?")) return;
      lab.groups = []; lab.gof = {};
      if (how === "sector") {
        const sec = Object.fromEntries((lab.pool?.sp500 ?? []).map(x => [x.s, x.sec]));
        for (const s of lab.basket) if (sec[s]) lab.gof[s] = addGroup(sec[s]);
      } else if (how === "beta") {
        const rs = riskStats();
        if (!rs) { $("c-err").textContent = "β 를 구할 가격이 아직 없습니다 — 가격을 받은 뒤 다시 눌러 주세요"; saveGroups(); drawBasket(); return; }
        const hi = addGroup("고베타 (β≥1.2)"), mid = addGroup("시장 (β 0.8~1.2)"), lo = addGroup("저베타 (β<0.8)");
        for (const s of lab.basket) { const i = rs.idx[s], bt = i == null ? null : rs.beta[i]; if (bt != null) lab.gof[s] = bt >= 1.2 ? hi : bt >= 0.8 ? mid : lo; }
        lab.groups = lab.groups.filter(g => lab.basket.some(s => lab.gof[s] === g.id));
      }
      saveGroups(); drawBasket();
    });
    $("c-chips").addEventListener("change", (e) => {
      const gs = e.target.dataset.gset;
      if (gs != null) { if (e.target.value) lab.gof[gs] = e.target.value; else delete lab.gof[gs]; saveGroups(); drawBasket(); return; }
      const gn = e.target.dataset.gname;
      if (gn) { const g = lab.groups.find(x => x.id === gn), v = e.target.value.trim().slice(0, 20); if (g && v) { g.name = v; saveGroups(); } drawBasket(); }
    });
    $("c-chips").addEventListener("keydown", (e) => { if (e.target.dataset.gname && e.key === "Enter") { e.preventDefault(); e.target.blur(); } });
    $("c-chips").addEventListener("click", (e) => {
      const gf = e.target.closest("[data-gfold]");
      if (gf) { const k = gf.dataset.gfold; if (lab.gfold[k]) delete lab.gfold[k]; else lab.gfold[k] = true; store.set("corr:gfold", lab.gfold); drawBasket(); return; }
      const gd = e.target.closest("[data-gdel]"); if (!gd) return;
      const g = lab.groups.find(x => x.id === gd.dataset.gdel);
      if (!g || !confirm(`'${g.name}' 그룹을 지울까요? (종목은 '그룹 없음'으로)`)) return;
      lab.groups = lab.groups.filter(x => x.id !== g.id);
      for (const s of Object.keys(lab.gof)) if (lab.gof[s] === g.id) delete lab.gof[s];
      saveGroups(); drawBasket();
    });
    $("c-matrix").addEventListener("click", (e) => {
      const td = e.target.closest("td[data-i]"); if (!td || !lab.res) return;
      openPair(lab.res.symbols[+td.dataset.i], lab.res.symbols[+td.dataset.j]);
      setTimeout(() => $("c-pairbox").scrollIntoView({ behavior: "smooth", block: "nearest" }), 80);
    });
    // 왼쪽 목록: 찾기 · 묶음 접기 기억
    $("c-pool").addEventListener("input", (e) => {
      if (e.target.id !== "c-add") return;
      lab.q = e.target.value;
      const pos = e.target.selectionStart;
      drawPool();
      const inp = $("c-add"); inp.focus(); try { inp.setSelectionRange(pos, pos); } catch { /* search 칸 */ }
    });
    $("c-pool").addEventListener("toggle", (e) => {
      const d = e.target.closest?.("details[data-g]"); if (!d) return;
      lab.open[d.dataset.g] = d.open; store.set("corr:poolopen", lab.open);
    }, true);
    const root = $("fv-portfolio");
    root.addEventListener("click", async (e) => {
      const bx = e.target.closest("[data-bx]");
      if (bx) { const s = lab.basket[+bx.dataset.bx]; lab.basket.splice(+bx.dataset.bx, 1); if (lab.sh) delete lab.sh[s]; drawBasket(); return; }
      const xd = e.target.closest("[data-xdel]");
      if (xd) { e.stopPropagation(); await api(`/corr/extra/${encodeURIComponent(xd.dataset.xdel)}`, { method: "DELETE" }).catch(() => {}); lab.basket = lab.basket.filter(s => s !== xd.dataset.xdel); await loadPool(); return; }
      const bd = e.target.closest("[data-bdel]");
      if (bd) { e.stopPropagation(); deleteBasket(+bd.dataset.bdel); return; }
      const bl = e.target.closest("[data-bload]");
      if (bl) { const b = lab.pool.baskets[+bl.dataset.bload]; loadBasket(b.symbols, b.weights, b.shares, b.total, b.cur, b.groups ?? null, b.gof); return; }
      if (e.target.id === "c-savecancel") { $("c-saveform").hidden = true; return; }
      const pc = e.target.closest("#c-pool [data-dsym]");
      if (pc) {
        const s = pc.dataset.dsym;
        if (lab.basket.includes(s)) { lab.basket = lab.basket.filter(x => x !== s); if (lab.sh) delete lab.sh[s]; }
        else if (lab.basket.length < MAXB) lab.basket = [...lab.basket, s];
        else { $("c-err").textContent = `바구니는 ${MAXB}개까지입니다`; return; }
        drawBasket(); return;
      }
      const hm = e.target.closest("#pf-heat [data-sym], #pf-table tr[data-sym]");
      if (hm) openStock(hm.dataset.sym, hm.dataset.name);
    });
    root.addEventListener("keydown", (e) => {   // 키보드: 칩에서 Enter = 누르기
      if (e.key === "Enter" && e.target.matches?.("[data-dsym]")) e.target.click();
    });
    root.addEventListener("submit", async (e) => {
      if (e.target.id === "c-addform") { e.preventDefault(); await addTyped(); }
      else if (e.target.id === "c-saveform") {
        e.preventDefault();
        const name = $("c-savename").value.trim(); if (!name) return;
        await saveBasket(name);
      }
    });
    $("pf-metric").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-m]"); if (!b) return;
      metric = b.dataset.m; store.set("pf:metric", metric); drawPortfolio();
    });
    $("pf-refresh").addEventListener("click", () => loadPortfolio("now"));
    $("pf-basis").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-b]"); if (!b) return;
      basis = b.dataset.b; store.set("pf:basis", basis); drawPortfolio();
    });
    $("pf-buyfx-save").addEventListener("click", async () => {
      const v = $("pf-buyfx").value.trim();
      try {
        await api("/portfolio/buyfx", { method: "PUT", body: { rate: v ? +v : null } });
        $("pf-buyfx-msg").textContent = v ? `평균 매수 환율 ${v}원으로 계산합니다` : "지웠습니다 — 토스 계좌 수익률에서 계산합니다";
        await loadPortfolio("no");
      } catch (err) { $("pf-buyfx-msg").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
    });
    $("pf-manual-save").addEventListener("click", saveManual);
    $("pf-add").addEventListener("submit", addExtra);
    $("pf-del-btn").addEventListener("click", () => removeExtra($("pf-add-sym").value, $("pf-add-qty").value ? +$("pf-add-qty").value : null));
    $("pf-extra-list").addEventListener("click", (e) => { const b = e.target.closest("[data-pfdel]"); if (b) removeExtra(b.dataset.pfdel, null); });
    if (window.ResizeObserver) {
      let w = 0;
      new ResizeObserver(() => { const nw = $("pf-heat").clientWidth; if (Math.abs(nw - w) > 8 && pf?.current?.items) { w = nw; drawHeat(pf.current.items); } }).observe($("pf-heat"));
    }
  }

  // ================================================================ 이어 붙이기
  let bound = false;
  async function showPortfolio() {
    if (!bound) { bound = true; bindLab(); await Promise.all([loadPortfolio("auto"), loadPool()]); return; }
    drawPortfolio(); drawCorr(); drawPerf();
  }
  document.addEventListener("finportfolio", () => { showPortfolio().catch(e => { $("pf-err").textContent = e.message; }); });
  document.addEventListener("tabshown", (e) => { if (e.detail === "finance") initTop(); });
  // 명암을 바꾸면 차트·히트맵 색도 다시
  document.addEventListener("click", (e) => {
    if (e.target.id !== "theme") return;
    setTimeout(() => { top?.redraw(); pfBox?.redraw(); if (bound) { drawPortfolio(); drawCorr(); if (charts["c-price"]) charts["c-price"]._sig = null; drawPerf(); } }, 60);
  });
})();
