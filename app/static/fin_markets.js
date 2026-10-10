// 금융 탭 맨 위 '시장 지표' 띠 (v23, 병철 요청 2026-10-11): 지수 · 원자재 · 환율 · 금리.
// 칸 = 최근 값 · 전일 대비 · 작은 그림(40거래일). 칸을 누르면 바로 아래 큰 차트(fin_portfolio.js CandleBox)가 그 지표로.
// 출처는 서버(markets.py)가 고른다: 토스 시장 지표 일봉 → 따라가는 ETF 일봉 → FRED 일별 값(선).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* 그대로 */ } },
  };
  const BADGE = { toss_ind: ["토스", "mk-toss", "토스증권 시장 지표 일봉 (진짜 지표)"], etf: ["ETF", "mk-etf", "지표를 따라가는 ETF 일봉으로 대신"],
                  fred: ["FRED", "mk-fred", "FRED 일별 값 (종가만 — 선으로)"] };
  let data = null, group = store.get("mk:group", "지수"), timer = null, started = false;

  const fmt = (v, d) => v == null ? "–" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const digits = (it) => it.rate ? 3 : (it.close ?? 0) >= 1000 ? 2 : (it.close ?? 0) >= 10 ? 2 : 3;
  const cls = (v) => v == null ? "" : v > 0 ? "ixup" : v < 0 ? "ixdown" : "";

  function pic(it) {
    const B = it.bars ?? []; if (B.length < 2) return "";
    const w = 120, h = 28;
    const line = it.source?.line;
    const lo = Math.min(...B.map(b => line ? b.c : b.l)), hi = Math.max(...B.map(b => line ? b.c : b.h)), span = hi - lo || 1;
    const Y = (v) => (h - 1 - (v - lo) / span * (h - 2)).toFixed(1), step = w / B.length;
    if (line) {
      const up = B.at(-1).c >= B[0].c;
      return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><polyline class="${up ? "ixup" : "ixdown"}" points="${B.map((b, i) => `${(i * step + step / 2).toFixed(1)},${Y(b.c)}`).join(" ")}"/></svg>`;
    }
    const bw = Math.max(step * 0.62, 0.8);
    return `<svg class="spark candles" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">` + B.map((b, i) => {
      const x = i * step + step / 2, top = Y(Math.max(b.o, b.c)), bot = Y(Math.min(b.o, b.c));
      return `<g class="${b.c >= b.o ? "ixup" : "ixdown"}"><line x1="${x.toFixed(1)}" x2="${x.toFixed(1)}" y1="${Y(b.h)}" y2="${Y(b.l)}"/>`
        + `<rect x="${(x - bw / 2).toFixed(1)}" y="${top}" width="${bw.toFixed(1)}" height="${Math.max(bot - top, 0.6).toFixed(1)}"/></g>`;
    }).join("") + "</svg>";
  }

  function draw() {
    if (!data) return;
    $("mk-groups").innerHTML = data.groups.map(g => `<button type="button" data-g="${esc(g)}" aria-pressed="${g === group}">${esc(g)}</button>`).join("");
    const list = data.items.filter(it => it.group === group);
    $("mk-tiles").innerHTML = list.map(it => {
      const b = BADGE[it.source?.kind] ?? ["?", "", ""];
      const d = digits(it), unit = it.unit === "%" || it.unit === "%p" ? "%" : "";
      const chg = it.change == null ? "" : it.rate ? `${it.change > 0 ? "+" : ""}${Math.round(it.change * 100)}bp`
        : `${it.change > 0 ? "▲" : it.change < 0 ? "▼" : ""}${Math.abs(it.change_pct ?? 0).toFixed(2)}%`;
      return it.close == null
        ? `<div class="mk empty" title="${esc(it.error ?? "")}"><div class="ixn">${esc(it.name)}</div><div class="tiny">${it.error ? "받지 못함 (아래 '받지 못한 것')" : "받는 중…"}</div></div>`
        : `<button type="button" class="mk" data-mk="${esc(it.id)}" data-name="${esc(it.name)}" title="${esc(`${it.name} — ${it.source.note}`)}">
            <div class="ixn">${esc(it.name)} <span class="mkb ${b[1]}" title="${esc(b[2])}">${b[0]}${it.source.kind === "etf" ? " " + esc(it.source.symbol) : ""}</span></div>
            <div class="mkv">${fmt(it.close, d)}${unit}</div>
            <div class="ixc ${cls(it.change)}">${chg}</div>
            ${pic(it)}
            <div class="tiny">${esc((it.date ?? "").slice(5).replace("-", "/"))}</div>
          </button>`;
    }).join("") || `<p class="tiny">이 묶음에 지표가 없습니다.</p>`;
    const sup = data.toss_supported ?? [];
    $("mk-info").textContent = (data.loading ? "받는 중… (처음은 1~2분) · " : "") + (data.fetched_at ? `받은 때 ${data.fetched_at.slice(5, 16)} · 3시간마다` : "");
    $("mk-note").innerHTML = `<span class="mkb mk-toss">토스</span> 토스증권 시장 지표 일봉(진짜 지표) · <span class="mkb mk-etf">ETF</span> 토스가 이 지표를 주지 않아 따라가는 ETF 캔들로 대신 · <span class="mkb mk-fred">FRED</span> 미국 연준 일별 값(하루 한 값 → 선)`
      + ` — 토스증권 Open API 가 지금 일봉을 주는 시장 지표: <b>${sup.length ? esc(sup.join(", ")) : (data.toss_ready ? "확인 중" : "토스 키 없음")}</b>`
      + (data.toss_checked?.length ? ` (후보 ${data.toss_checked.length}개를 하루 한 번 물어봄 — 토스가 해외 지수·원자재·환율을 열면 자동으로 토스 것으로 바뀜)` : "")
      + (data.errors?.length ? `<details><summary class="error">받지 못한 것 ${data.errors.length}건</summary>${data.errors.map(e => `<div>${esc(e)}</div>`).join("")}</details>` : "");
  }

  async function load() {
    clearTimeout(timer);
    try { data = await window.finUI.api("/markets"); }
    catch (e) { $("mk-info").textContent = e.message; return; }
    draw();
    if (data.loading) timer = setTimeout(load, 15000);
  }

  function start() {
    if (started) { load(); return; }
    started = true;
    $("mk-groups").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-g]"); if (!b) return;
      group = b.dataset.g; store.set("mk:group", group); draw();
    });
    $("mk-tiles").addEventListener("click", (e) => {
      const b = e.target.closest("[data-mk]"); if (!b) return;
      window.finCandle?.showMarket(b.dataset.mk, b.dataset.name);
    });
    load();
  }
  document.addEventListener("tabshown", (e) => { if (e.detail === "finance") start(); });
})();
