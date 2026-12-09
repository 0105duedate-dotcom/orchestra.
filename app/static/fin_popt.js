// v71 (병철 텔레그램 2026-12-10) 포트폴리오 최적화 엔진 화면 — ③ 포트폴리오 구성의 '4단계 · 권장 비중 지도' · '상관 전제 vs 현재'.
// 서버 app/modules/finance/portfolio_optimizer.py · API /api/finance/popt/*. 결정은 만들지 않음 — 계산 지도일 뿐, 비중은 병철이 정한다.
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const num = (v, d = 1) => v == null || v === "" ? "–" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 });
  const sg = (v, d = 1, u = "%p") => v == null ? "–" : `${v > 0 ? "+" : ""}${Number(v).toFixed(d)}${u}`;

  async function api(path, opts = {}) {
    const r = await fetch(`/api/finance${path}`, {
      method: opts.method || "GET", headers: opts.body ? { "Content-Type": "application/json" } : {},
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    const b = await r.json().catch(() => null);
    if (!r.ok) {
      const d = b?.detail;
      throw new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map(x => `${x.loc?.at(-1)}: ${x.msg}`).join(" · ") : `오류 ${r.status}`);
    }
    return b;
  }

  // ================================================================ 1) 권장 비중 지도 (트리맵)
  let meta = null, last = null;

  async function mountMap(box) {
    if (box.dataset.ready) return;
    box.dataset.ready = "1";
    try { meta = await api("/popt/meta"); } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; box.dataset.ready = ""; return; }
    const d = meta.defaults;
    box.innerHTML = `
      <div class="row"><b class="ptitle">4단계 · 권장 비중 지도 — 전체 자산 100% 중 종목·인덱스 펀드가 차지할 바람직한 몫</b></div>
      <details class="howto"><summary class="tiny"><b>어떻게 계산하나 (쉽게)</b></summary>
        <p class="tiny"><b>① 후보</b> — 지금 보유 종목 + 매수 결정 종목(개별주, 위성) + 인덱스 펀드 풀(기본 VOO · QQQ · SCHD · TLT · KODEX 200, 중심). 풀은 아래에서 더하고 뺄 수 있습니다.</p>
        <p class="tiny"><b>② 0% 로 빠지지 않게</b> — 모든 후보에 하한(기본 3%)과 상한(기본 25%)을 겁니다. 그래서 어떤 방법을 골라도 한 종목이 통째로 빠지거나 한 종목에 몰리지 않습니다.</p>
        <p class="tiny"><b>③ 위험 다듬기(Ledoit–Wolf 수축)</b> — 1년치 수익률로 잰 '함께 흔들리는 정도' 표는 우연한 들쭉날쭉이 섞입니다. 그 값을 평균 쪽으로 조금 당겨(얼마나 당길지는 자료가 정함) 계산이 한쪽으로 튀지 않게 합니다.</p>
        <p class="tiny"><b>④ 총수익 = 가격 기대 + 배당</b> — 가격 기대 = 무위험 + β × 시장 위험 프리미엄 − S&P 500 배당(시장 기대에는 배당이 이미 들어 있어서 빼고), 2단계에 적은 내 기대 수익을 '믿음'만큼 섞음. 여기에 그 종목 배당수익률(Yahoo, 하루 한 번)을 더합니다.</p>
        <p class="tiny"><b>⑤ 배당 선택</b> — '목표 최소 배당'은 포트폴리오 전체 배당이 그 값 이상이 되게 강제, '배당 가중치'는 배당 1%p 를 기대 수익에 얼마만큼 더 쳐 줄지.</p>
        <p class="tiny"><b>⑥ 방법 넷</b> — 최대 샤프(위험 한 단위당 수익) · 최소 변동성 · 리스크 패리티(종목마다 전체 흔들림에서 차지하는 몫을 같게) · 상관 분산형(서로 덜 닮은 것끼리). 지도는 고른 방법의 비중으로 그립니다.</p>
        <p class="tiny"><b>⑦ 지도 읽기</b> — 네모 넓이 = 권장 비중. 색 = 지금 비중과의 차이: <span class="pp-key over">과다(지금이 더 많음)</span> <span class="pp-key ok">적정(±${esc(String(1.5))}%p 안)</span> <span class="pp-key under">부족(지금이 더 적음)</span>.</p>
      </details>
      <div class="row pp-ctl">
        <label class="field">방법 <select id="pp-method">${Object.entries(meta.methods).map(([k, v]) => `<option value="${k}">${esc(v.split(" — ")[0])}</option>`).join("")}</select></label>
        <label class="field">하한 <input type="range" id="pp-min" min="1" max="10" step="0.5" value="${d.min_weight}"> <b id="pp-min-v">${d.min_weight}%</b></label>
        <label class="field">상한 <input type="range" id="pp-max" min="10" max="50" step="1" value="${d.max_weight}"> <b id="pp-max-v">${d.max_weight}%</b></label>
        <label class="field">인덱스 전체 최소 <input type="range" id="pp-imin" min="0" max="80" step="5" value="${Math.round(d.index_min)}"> <b id="pp-imin-v">${Math.round(d.index_min)}%</b></label>
      </div>
      <div class="row pp-ctl">
        <label class="field"><input type="checkbox" id="pp-divon"> 목표 최소 배당 <input type="range" id="pp-div" min="1" max="4" step="0.1" value="2.0"> <b id="pp-div-v">2.0%</b></label>
        <label class="field">배당 가중치 <input type="range" id="pp-dw" min="0" max="3" step="0.25" value="0"> <b id="pp-dw-v">0</b></label>
        <label class="field">내 기대 수익 믿음 <input type="range" id="pp-trust" min="0" max="1" step="0.1" value="${d.trust}"> <b id="pp-trust-v">${d.trust}</b></label>
        <label class="field"><input type="checkbox" id="pp-idx" checked> 인덱스 펀드 편입</label>
        <button type="button" class="send" id="pp-run">계산</button>
      </div>
      <div class="row pp-pool"><span class="tiny"><b>인덱스 펀드 풀</b></span><span id="pp-chips"></span>
        <input id="pp-add" placeholder="티커 (VTI · 360750)" maxlength="12" style="width:130px"><button type="button" class="mini" id="pp-addb">더하기</button>
        <button type="button" class="mini" id="pp-reset" title="VOO · QQQ · SCHD · TLT · KODEX 200">기본으로</button><span class="error" id="pp-perr"></span></div>
      <div id="pp-out"><p class="tiny">[계산]을 누르면 일봉·배당을 모아 권장 비중을 찾습니다 (처음엔 30초쯤).</p></div>`;
    const q = (id) => box.querySelector(`#${id}`);
    const lab = [["pp-min", "%"], ["pp-max", "%"], ["pp-imin", "%"], ["pp-div", "%"], ["pp-dw", ""], ["pp-trust", ""]];
    for (const [id, u] of lab) q(id).addEventListener("input", () => { q(`${id}-v`).textContent = (id === "pp-div" ? Number(q(id).value).toFixed(1) : q(id).value) + u; });
    q("pp-run").onclick = () => run(box);
    q("pp-method").onchange = () => { if (last) run(box); };
    let pool = meta.settings.index_pool.slice();
    const chips = () => {
      q("pp-chips").innerHTML = pool.map(s => `<span class="pp-chip">${esc(s)}<small>${esc(meta.index_names[s] || "")}</small><button type="button" data-rm="${esc(s)}" title="빼기">×</button></span>`).join("") || `<span class="tiny">비어 있음 — 개별주만으로 계산</span>`;
    };
    const save = async (p, imin) => {
      q("pp-perr").textContent = "";
      try { const s = await api("/popt/pool", { method: "PUT", body: { symbols: p, index_min: imin } }); pool = s.index_pool; chips(); }
      catch (e) { q("pp-perr").textContent = e.message; }
    };
    chips();
    q("pp-chips").addEventListener("click", (e) => { const b = e.target.closest("[data-rm]"); if (b) save(pool.filter(x => x !== b.dataset.rm)); });
    q("pp-addb").onclick = () => { const v = q("pp-add").value.trim().toUpperCase(); if (v) { q("pp-add").value = ""; save([...pool, v]); } };
    q("pp-reset").onclick = () => save(meta.default_pool.slice());
    q("pp-imin").addEventListener("change", () => save(null, Number(q("pp-imin").value)));
  }

  async function run(box) {
    const q = (id) => box.querySelector(`#${id}`);
    const out = q("pp-out");
    out.innerHTML = `<p class="tiny">일봉·배당을 모아 계산 중…</p>`;
    const body = {
      method: q("pp-method").value, min_weight: Number(q("pp-min").value), max_weight: Number(q("pp-max").value),
      index_min: Number(q("pp-imin").value), div_target: q("pp-divon").checked ? Number(q("pp-div").value) : null,
      div_weight: Number(q("pp-dw").value), include_index: q("pp-idx").checked, trust: Number(q("pp-trust").value),
    };
    let r;
    try { r = await api("/popt/run", { method: "POST", body }); } catch (e) { out.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    if (!r.ok) { out.innerHTML = `<p class="tiny">${esc(r.note)}</p>`; return; }
    last = r;
    const keys = Object.keys(r.sets);
    const short = { max_sharpe: "최대 샤프", min_vol: "최소 변동성", risk_parity: "리스크 패리티", max_div: "상관 분산형" };
    const cur = Object.fromEntries(r.tiles.map(t => [t.ticker, t.current]));
    const S = r.sets[r.method];
    out.innerHTML = `
      ${r.notes.length ? `<p class="bd-act">⚠ ${r.notes.map(esc).join(" · ")}</p>` : ""}
      <div class="row pp-sum"><b>${esc(r.method_label)}</b>
        <span>총 기대 수익 <b>${num(S.exp, 2)}%</b></span><span>예상 변동성 <b>${num(S.vol, 2)}%</b></span><span>샤프 <b>${num(S.sharpe, 2)}</b></span>
        <span>배당 <b>${num(S.div, 2)}%</b>${r.div_target != null ? ` <small>(목표 ${num(r.div_target, 1)}%)</small>` : ""}</span>
        <span>인덱스 <b>${num(S.index_share)}%</b>${r.index_min ? ` <small>(최소 ${num(r.index_min)}%)</small>` : ""}</span>
        <span class="tiny">하한 ${num(r.min_weight)}% · 상한 ${num(r.max_weight)}%</span></div>
      <div class="pp-tree" id="pp-tree"></div>
      <div class="pp-legend tiny"><span class="pp-key over">과다 — 지금이 권장보다 많음</span><span class="pp-key ok">적정 (±${num(r.band)}%p)</span><span class="pp-key under">부족 — 지금이 권장보다 적음</span><span>넓이 = 권장 비중 · 색이 진할수록 차이가 큼 · 굵은 테두리 = 인덱스(중심)</span></div>
      <h5 class="bd-ph">비중 비교 (%) — 지금 vs 방법별 권장</h5>
      <div class="tscroll"><table class="ftable bd-opt" data-nofold><thead><tr><th>종목</th><th>구분</th><th class="num">배당</th><th class="num">총 기대 수익</th><th class="num">지금</th>${keys.map(k => `<th class="num${k === r.method ? " pp-on" : ""}" title="${esc(r.sets[k].label)}">${esc(short[k] || k)}</th>`).join("")}<th class="num">Δ (권장 − 지금)</th></tr></thead>
      <tbody>${r.assets.map((a, i) => `<tr><td title="${esc(a.name)}"><b>${esc(a.ticker)}</b> <small class="tiny">${esc(a.name)}</small>${a.premise === "약화" || a.premise === "깨짐" ? ` <b class="bd-st ${esc(a.premise)}">${esc(a.premise)}</b>` : ""}</td>
        <td>${esc(a.kind)}</td><td class="num" title="${esc(a.div_note || a.div_src || "")}">${a.div_note && a.div_src == null ? "?" : num(a.div, 2) + "%"}</td>
        <td class="num" title="가격 기대 ${num(a.price_exp, 2)}% + 배당 ${num(a.div, 2)}% · β ${num(a.beta, 2)}${a.view != null ? ` · 내 값 ${num(a.view)}%` : ""}">${num(a.total_exp, 2)}%</td>
        <td class="num">${num(cur[a.ticker], 1)}</td>${keys.map(k => `<td class="num${k === r.method ? " pp-on" : ""}">${num(r.sets[k].w[i], 1)}</td>`).join("")}
        <td class="num ${r.sets[r.method].w[i] - cur[a.ticker] > 0 ? "up" : "down"}">${sg(r.sets[r.method].w[i] - cur[a.ticker])}</td></tr>`).join("")}
        <tr class="sum"><th colspan="5">총 기대 수익(연)</th>${keys.map(k => `<td class="num">${num(r.sets[k].exp, 2)}%</td>`).join("")}<td></td></tr>
        <tr class="sum"><th colspan="5">예상 변동성(연)</th>${keys.map(k => `<td class="num">${num(r.sets[k].vol, 2)}%</td>`).join("")}<td></td></tr>
        <tr class="sum"><th colspan="5">샤프</th>${keys.map(k => `<td class="num">${num(r.sets[k].sharpe, 2)}</td>`).join("")}<td></td></tr>
        <tr class="sum"><th colspan="5">배당수익률</th>${keys.map(k => `<td class="num">${num(r.sets[k].div, 2)}%</td>`).join("")}<td></td></tr>
        <tr class="sum"><th colspan="5">인덱스 합</th>${keys.map(k => `<td class="num">${num(r.sets[k].index_share)}%</td>`).join("")}<td></td></tr>
      </tbody></table></div>
      <p class="tiny">${esc(r.reads)} · ${esc(r.rf_note)} · 위험 프리미엄 ${r.erp}%p · S&P 500 배당 ${num(r.mkt_div, 2)}% · ${esc(r.start)}~${esc(r.end)} (${r.n_days}거래일)
        · '지금' = 후보 안에서 다시 100% 로 맞춘 현재 비중${r.outside?.length ? ` · 후보 밖 보유(작은 종목): ${r.outside.map(esc).join(", ")}` : ""}</p>
      <p class="tiny"><b>${esc(r.not_advice)}</b></p>`;
    drawTree(out.querySelector("#pp-tree"), r.tiles);
  }

  // squarified treemap — 넓이 = 권장 비중
  function squarify(items, x, y, w, h) {
    const out = [];
    let rest = items.slice();
    const worst = (row, s) => {
      const sum = row.reduce((a, r) => a + r.area, 0), mx = Math.max(...row.map(r => r.area)), mn = Math.min(...row.map(r => r.area));
      return Math.max((s * s * mx) / (sum * sum), (sum * sum) / (s * s * mn));
    };
    while (rest.length) {
      const s = Math.min(w, h);
      const row = [rest[0]];
      let i = 1;
      while (i < rest.length && worst([...row, rest[i]], s) <= worst(row, s)) { row.push(rest[i]); i++; }
      const sum = row.reduce((a, r) => a + r.area, 0);
      if (w >= h) {
        const cw = h ? sum / h : 0; let cy = y;
        for (const r of row) { const rh = cw ? r.area / cw : 0; out.push({ ...r, x, y: cy, w: cw, h: rh }); cy += rh; }
        x += cw; w -= cw;
      } else {
        const rh = w ? sum / w : 0; let cx = x;
        for (const r of row) { const rw = rh ? r.area / rh : 0; out.push({ ...r, x: cx, y, w: rw, h: rh }); cx += rw; }
        y += rh; h -= rh;
      }
      rest = rest.slice(i);
    }
    return out;
  }

  function tileColor(t, band) {
    const over = t.current - t.target;             // + = 지금이 더 많음(과다)
    if (Math.abs(over) <= band) return `rgba(60,154,95,${0.35 + Math.min(Math.abs(over) / band, 1) * 0.1})`;
    const a = 0.35 + Math.min((Math.abs(over) - band) / 15, 1) * 0.55;
    return over > 0 ? `rgba(205,64,52,${a.toFixed(2)})` : `rgba(52,104,210,${a.toFixed(2)})`;
  }

  function drawTree(el, tiles) {
    const W = Math.max(el.clientWidth || 640, 320), H = Math.round(Math.min(460, Math.max(300, W * 0.5)));
    el.style.height = `${H}px`;
    const items = tiles.filter(t => t.target > 0).map(t => ({ ...t, area: (t.target / 100) * W * H }));
    const rects = squarify(items, 0, 0, W, H);
    const band = last?.band ?? 1.5;
    el.innerHTML = rects.map(r => {
      const tip = `${r.ticker} · ${r.name}\n현재 ${num(r.current, 1)}% → 권장 ${num(r.target, 1)}% (${sg(r.delta)})\n예상 배당수익률 ${num(r.div, 2)}%\n자산구분: ${r.kind}${r.kind === "인덱스" ? " (Core)" : " (Satellite)"}\n판정: ${r.state}`;
      const big = r.w > 90 && r.h > 54, mid = r.w > 54 && r.h > 30;
      return `<div class="pp-tile${r.kind === "인덱스" ? " idx" : ""}" style="left:${r.x}px;top:${r.y}px;width:${Math.max(r.w - 2, 0)}px;height:${Math.max(r.h - 2, 0)}px;background:${tileColor(r, band)}" title="${esc(tip)}" data-tip="${esc(tip)}">
        ${mid ? `<b>${esc(r.ticker)}</b>` : ""}${big ? `<span>${num(r.current, 1)}% → <b>${num(r.target, 1)}%</b></span><span>${sg(r.delta)} · 배당 ${num(r.div, 1)}%</span><span class="pp-kind">${esc(r.kind)}</span>` : mid ? `<span>${num(r.target, 1)}%</span>` : ""}
      </div>`;
    }).join("");
  }

  window.addEventListener("resize", () => {
    const el = document.getElementById("pp-tree");
    if (el && last && el.offsetParent) drawTree(el, last.tiles);
  });

  // ================================================================ 2) 상관 전제 vs 현재
  let cview = "daily", cwin = "60", cadj = null;   // cadj null = 서버에 남은 방식(기본 지수 보정)

  function spark(series, base, w = 150, h = 34) {
    const v = series.map(p => p.rho).filter(x => x != null);
    if (!v.length) return "";
    const lo = Math.min(-1, ...v, base ?? 0), hi = Math.max(1, ...v, base ?? 0);
    const X = (i) => (series.length < 2 ? w / 2 : (i / (series.length - 1)) * (w - 4) + 2);
    const Y = (r) => h - 2 - ((r - lo) / (hi - lo)) * (h - 4);
    const pts = series.map((p, i) => p.rho == null ? null : `${X(i).toFixed(1)},${Y(p.rho).toFixed(1)}`).filter(Boolean).join(" ");
    return `<svg class="pp-spark" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="상관 추이">
      <line x1="0" x2="${w}" y1="${Y(0)}" y2="${Y(0)}" class="zero"/>
      ${base != null ? `<line x1="0" x2="${w}" y1="${Y(base)}" y2="${Y(base)}" class="base"/>` : ""}
      <polyline points="${pts}" class="now"/></svg>`;
  }

  async function mountCorr(box) {
    if (!box.dataset.ready) {
      box.dataset.ready = "1";
      box.innerHTML = `
        <div class="row"><b class="ptitle">상관 전제 vs 현재 — 포트폴리오를 정할 때의 상관이 아직 맞나</b>
          <span class="row" style="margin-left:auto;gap:6px"><button type="button" class="mini" id="pq-snap">전제 상관 스냅숏 저장</button><button type="button" class="mini" id="pq-run">지금 일일 상관 기록</button></span></div>
        <details class="howto"><summary class="tiny"><b>무엇을 보나</b></summary>
          <p class="tiny"><b>전제 상관</b> — 포트폴리오를 확정할 때 [전제 상관 스냅숏 저장]을 누르면 그때 1년(252거래일) 수익률로 잰 짝마다의 상관이 남습니다. 짝을 눌러 값을 손으로 보정하거나 메모를 달 수 있습니다(예: '둘은 서로 헤지 — −0.3 이하 기대').</p>
          <p class="tiny"><b>현재 상관</b> — 매일 아침 7시 뒤(미국 장 마감 뒤) 최근 60거래일(단기)·252거래일(중기)로 새로 잽니다.</p>
          <p class="tiny"><b>괴리</b> — 현재 − 전제. 0.25 이상 벌어졌거나 음(−)이던 짝이 양(+)으로 바뀌면 '전제 이탈 경고' — 서로 받쳐 주던 종목이 같이 움직이기 시작했다는 뜻이라 분산 효과가 줄어듭니다. 경고는 텔레그램(아침 신문 요약 포함)으로도 갑니다.</p>
          <p class="tiny"><b>지수 보정</b> — 주식은 시장 전체가 오르내릴 때 다 같이 움직여서 상관이 높게 나오기 쉽습니다. 종목마다 '지수(미국 S&P 500 · 국내 코스피 200)와 함께 움직이는 몫'을 빼고 남은 움직임끼리 재면 종목끼리의 고유한 관계만 보입니다. 지수와 거의 똑같이 움직이는 인덱스 펀드는 보정하면 남는 게 잡음뿐이라 빠집니다.</p>
          <p class="tiny"><b>추적 종목</b> — 기본은 권장 비중 지도의 후보 전체(보유 + 매수 결정 + 인덱스 풀)입니다. 아래 칸에서 직접 더하고 빼거나 [매수 결정 종목만]처럼 빠르게 고를 수 있고, 바꾸면 일일 상관을 다시 기록합니다.</p>
        </details>
        <div class="row pp-pool"><span class="tiny"><b>추적 종목</b> <span id="pq-tmode"></span></span><span id="pq-tchips"></span>
          <input id="pq-tadd" placeholder="티커 (AAPL · 005930)" maxlength="12" style="width:140px"><button type="button" class="mini" id="pq-taddb">더하기</button>
          <button type="button" class="mini" data-preset="decided" title="2단계에서 매수 결정한 종목만">매수 결정 종목만</button>
          <button type="button" class="mini" data-preset="held_decided" title="보유 + 매수 결정 (인덱스 펀드 빼고)">보유 + 결정</button>
          <button type="button" class="mini" data-preset="reset" title="권장 비중 지도의 후보 전체">후보 전체(기본)</button><span class="error" id="pq-terr"></span></div>
        <div class="row"><span class="seg pseg" id="pq-tabs" role="group" aria-label="상관 보기">
            <button type="button" data-v="baseline" aria-pressed="false">전제 상관관계</button><button type="button" data-v="daily" aria-pressed="true">현재 상관관계</button><button type="button" data-v="diff" aria-pressed="false">괴리 (현재 − 전제)</button></span>
          <label class="field">현재 창 <select id="pq-win"><option value="60">60거래일 (단기)</option><option value="252">252거래일 (중기)</option></select></label>
          <label class="field">수익률 <select id="pq-adj"><option value="beta">지수 보정 (r − β×지수)</option><option value="raw">원래 수익률</option></select></label>
          <span class="tiny" id="pq-info"></span></div>
        <div id="pq-mat"></div>
        <form class="row pp-pairform" id="pq-form" hidden>
          <b id="pq-pair"></b><label class="field"><span id="pq-rlab">전제 상관 보정</span> <input type="number" id="pq-rho" min="-1" max="1" step="0.01" style="width:80px"></label>
          <input id="pq-memo" placeholder="메모 (왜 이 값을 전제로 하나)" maxlength="1000" style="flex:1;min-width:200px">
          <button type="submit" class="send">남기기</button><button type="button" class="mini" id="pq-clear">보정 지우기</button><button type="button" class="mini" id="pq-close">닫기</button><span class="error" id="pq-err"></span>
        </form>
        <h5 class="bd-ph">비중 조절 검토 신호 — 상관관계 전제 이탈</h5>
        <div id="pq-alerts"></div>
        <p class="tiny" id="pq-reads"></p>`;
      const q = (id) => box.querySelector(`#${id}`);
      q("pq-tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-v]"); if (b) { cview = b.dataset.v; loadCorr(box); } });
      q("pq-win").onchange = () => { cwin = q("pq-win").value; loadCorr(box); };
      q("pq-adj").onchange = async () => {
        cadj = q("pq-adj").value;
        try { await api("/popt/corr/track", { method: "PUT", body: { adjust: cadj } }); } catch (e) { q("pq-terr").textContent = e.message; }
        loadCorr(box);
      };
      const track = async (body) => {
        q("pq-terr").textContent = "";
        try {
          const r = await api("/popt/corr/track", { method: "PUT", body });
          q("pq-terr").textContent = r.refresh === "started" ? "일일 상관을 다시 기록 중… (잠시 뒤 표가 바뀝니다)" : "";
          if (r.refresh === "started") setTimeout(() => loadCorr(box), 9000);
          loadCorr(box);
        } catch (e) { q("pq-terr").textContent = e.message; }
      };
      q("pq-tchips").addEventListener("click", (e) => {
        const b = e.target.closest("[data-rm]");
        if (b) track({ symbols: (lastCorr?.track?.symbols || []).filter(x => x !== b.dataset.rm) });
      });
      q("pq-taddb").onclick = () => {
        const v = q("pq-tadd").value.trim().toUpperCase();
        if (v) { q("pq-tadd").value = ""; track({ symbols: [...(lastCorr?.track?.symbols || []), v] }); }
      };
      box.querySelectorAll("[data-preset]").forEach(b => b.onclick = () => {
        const p = b.dataset.preset;
        if (p === "reset") return track({ reset: true });
        const list = lastCorr?.track?.presets?.[p] || [];
        if (list.length < 2) { q("pq-terr").textContent = "고를 종목이 둘이 안 됩니다"; return; }
        track({ symbols: list });
      });
      q("pq-snap").onclick = async () => {
        if (!confirm("지금 1년 상관을 새 '전제 상관'으로 저장합니다. 지난 스냅숏은 기록으로 남고, 손 보정·메모는 같은 짝이면 옮겨집니다.")) return;
        q("pq-snap").textContent = "저장 중…";
        try { await api("/popt/corr/baseline", { method: "POST" }); } catch (e) { alert(e.message); }
        q("pq-snap").textContent = "전제 상관 스냅숏 저장"; loadCorr(box);
      };
      q("pq-run").onclick = async () => {
        q("pq-run").textContent = "기록 중…";
        try { await api("/popt/corr/daily", { method: "POST" }); } catch (e) { alert(e.message); }
        setTimeout(() => { q("pq-run").textContent = "지금 일일 상관 기록"; loadCorr(box); }, 8000);
      };
      q("pq-mat").addEventListener("click", (e) => {
        const c = e.target.closest("[data-a]");
        if (!c) return;
        q("pq-form").hidden = false;
        q("pq-form").dataset.a = c.dataset.a; q("pq-form").dataset.b = c.dataset.b;
        q("pq-pair").textContent = `${c.dataset.a} · ${c.dataset.b}`;
        const m = (lastCorr?.memos || {})[[c.dataset.a, c.dataset.b].sort().join("|")] || {};
        q("pq-rho").value = m.manual ?? ""; q("pq-memo").value = m.memo ?? ""; q("pq-err").textContent = "";
      });
      const send = async (body) => {
        const f = q("pq-form");
        try { await api(`/popt/corr/baseline/${encodeURIComponent(f.dataset.a)}/${encodeURIComponent(f.dataset.b)}`, { method: "PUT", body: { ...body, adjust: cadj } }); f.hidden = true; loadCorr(box); }
        catch (e) { q("pq-err").textContent = e.message; }
      };
      q("pq-form").addEventListener("submit", (e) => { e.preventDefault(); send({ rho: q("pq-rho").value === "" ? null : Number(q("pq-rho").value), memo: q("pq-memo").value }); });
      q("pq-clear").onclick = () => send({ clear: true });
      q("pq-close").onclick = () => { q("pq-form").hidden = true; };
    }
    loadCorr(box);
  }

  let lastCorr = null;
  async function loadCorr(box) {
    const q = (id) => box.querySelector(`#${id}`);
    for (const b of q("pq-tabs").querySelectorAll("[data-v]")) b.setAttribute("aria-pressed", b.dataset.v === cview);
    q("pq-mat").innerHTML = `<p class="tiny">불러오는 중…</p>`;
    let c;
    try { c = await api(`/popt/corr?view=${cview}&window=${cwin}${cadj ? `&adjust=${cadj}` : ""}`); } catch (e) { q("pq-mat").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    lastCorr = c;
    cadj = c.adjust; q("pq-adj").value = c.adjust;
    const tr = c.track || { symbols: c.symbols, custom: false };
    q("pq-tmode").textContent = tr.custom ? `(직접 고름 ${tr.symbols.length}개)` : `(후보 전체 ${tr.symbols.length}개 — 기본)`;
    q("pq-tchips").innerHTML = tr.symbols.map(s => `<span class="pp-chip">${esc(s)}<button type="button" data-rm="${esc(s)}" title="추적에서 빼기">×</button></span>`).join("");
    q("pq-rlab").textContent = `전제 상관 보정 (${c.adjust === "beta" ? "지수 보정" : "원래"})`;
    const al = c.alerts || [];
    q("pq-alerts").innerHTML = al.length ? `<div class="pp-alerts"><b>⚠ 상관관계 전제 이탈 경고 ${al.length}짝</b> <span class="tiny">(${esc(c.adjust_label)} · 현재 ${esc(cwin)}거래일 · ${esc(c.day || "")} · |Δρ| ≥ ${c.threshold} 또는 음→양 반전)</span>
        ${al.map(x => `<div class="pp-alert${x.flip ? " flip" : ""}"><b>${esc(x.a)} · ${esc(x.b)}</b>
          <span>전제 ${sg(x.base, 2, "")}${x.manual ? " <small>(손 보정)</small>" : ""} → 현재 ${sg(x.now, 2, "")} <b>(${sg(x.diff, 2, "")})</b>${x.mid != null ? ` <small>· 252일 ${sg(x.mid, 2, "")}</small>` : ""}</span>
          ${spark(x.series || [], x.base)}<span class="tiny">${esc(x.why)}${x.memo ? ` · 메모: ${esc(x.memo)}` : ""}</span></div>`).join("")}</div>`
      : `<p class="tiny">상관관계 전제 이탈 경고 없음${c.day ? ` (현재 ${esc(cwin)}거래일 · ${esc(c.day)})` : ""}.</p>`;
    const b = c.baseline;
    q("pq-info").textContent = `${b ? `전제: ${b.end} 기준 ${b.window}거래일 · ${b.reason} (${String(b.created_at).slice(0, 16)})` : "전제 스냅숏 없음 — [전제 상관 스냅숏 저장]"} · ${c.day ? `현재: ${c.day}` : "일일 기록 없음 — [지금 일일 상관 기록]"}${c.state?.running ? " · 기록 중…" : ""}`;
    q("pq-reads").textContent = c.reads;
    const extra = [];
    if (c.adjust === "beta" && c.beta_skipped?.length) extra.push(`지수와 거의 같이 움직여 지수 보정에서 뺀 것: ${c.beta_skipped.join(", ")}`);
    if (c.not_yet?.length) extra.push(`아직 기록 없음(일일 상관을 기록하면 들어감): ${c.not_yet.join(", ")}`);
    const extraHtml = extra.length ? `<p class="tiny">${extra.map(esc).join(" · ")}</p>` : "";
    if (!c.symbols.length) { q("pq-mat").innerHTML = `<p class="tiny">아직 상관 기록이 없습니다.</p>${extraHtml}`; return; }
    const color = (r) => {
      if (r == null) return "";
      const k = cview === "diff" ? Math.min(Math.abs(r) / 0.5, 1) : Math.abs(r);
      return r >= 0 ? `background:color-mix(in srgb, var(--clay) ${Math.round(k * 70)}%, transparent)` : `background:color-mix(in srgb, var(--indigo) ${Math.round(k * 70)}%, transparent)`;
    };
    const flagged = new Set(al.map(x => `${x.a}|${x.b}`));
    q("pq-mat").innerHTML = `<div class="tscroll"><table class="ftable bd-corr pp-mat" data-nofold>
      <thead><tr><th></th>${c.symbols.map((s, i) => `<th class="num" title="${esc(c.names[i])}">${esc(s)}</th>`).join("")}</tr></thead>
      <tbody>${c.symbols.map((s, i) => `<tr><th title="${esc(c.names[i])}">${esc(s)}</th>${c.matrix[i].map((r, j) => {
        if (i === j) return `<td class="num">—</td>`;
        const key = [s, c.symbols[j]].sort().join("|");
        const m = c.memos[key];
        return `<td class="num${flagged.has(key) ? " pp-flag" : ""}${m ? " pp-memo" : ""}" style="${color(r)}" data-a="${esc(s)}" data-b="${esc(c.symbols[j])}" title="${esc(`${s}·${c.symbols[j]}${m?.manual != null ? ` · 손 보정 ${m.manual} (잰 값 ${m.rho})` : ""}${m?.memo ? ` · ${m.memo}` : ""} — 누르면 전제 보정·메모`)}">${cview === "diff" && r != null ? sg(r, 2, "") : num(r, 2)}</td>`;
      }).join("")}</tr>`).join("")}</tbody></table></div>
      <p class="tiny">칸을 누르면 그 짝의 전제 상관을 손으로 보정하거나 메모를 남깁니다 · 빨간 테두리 = 경고 짝(아래 신호) · 점 = 보정·메모가 있는 짝</p>${extraHtml}`;
  }

  window.finPopt = { mountMap, mountCorr };
})();
