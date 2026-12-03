// 금융 탭 ⑧ 기업 심층 분석 (v16): 목록 → 한 회사(판 고르기) → 한눈에 요약·달라진 것 → 숫자(재무 흐름) → 밸류에이션 → 다른 기업과의 관계(v43: 그림 없이 역할별 목록 + 후보 채택·기각) → 10칸.
// 회사 등록과 글은 Claude 가 채팅 요청으로 쓴다. 여기서는 읽기 + 자동 갱신 멈춤·동종 회사·지우기만.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const B = (v) => v == null ? "–" : (v / 1e9).toLocaleString(undefined, { maximumFractionDigits: Math.abs(v) >= 1e10 ? 1 : 2 });
  const P = (v, sign = false) => v == null ? "–" : `${sign && v > 0 ? "+" : ""}${(+v).toFixed(1)}%`;
  const X = (v, nd = 1) => v == null ? "–" : `${(+v).toFixed(nd)}배`;
  const ROLE_CLASS = { "고객": "r-cust", "공급사": "r-supp", "경쟁사": "r-comp", "제휴": "r-part", "합작": "r-part", "투자한 곳": "r-inv", "투자자": "r-inv" };

  let cur = null, curN = null, inited = false, delArm = null;
  const charts = {};

  async function api(path, opts = {}) {
    const res = await fetch(`/api/finance${path}`, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                                     body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) {
      const d = body?.detail;
      throw new Error(typeof d === "string" ? d : Array.isArray(d) ? "입력 칸을 확인해 주세요" : `오류 ${res.status}`);
    }
    return body;
  }

  // ---------------------------------------------------------------- 짧은 마크다운 (Claude 가 쓴 칸 본문)
  function inline(s) {   // s 는 이미 esc 된 글
    return s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
            .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  }

  function md(text) {
    const out = [];
    let para = [], list = null, table = null;
    const fPara = () => { if (para.length) out.push(`<p>${inline(esc(para.join(" ")))}</p>`); para = []; };
    const fList = () => { if (list) out.push(`<${list.tag}>${list.items.map(i => `<li>${inline(esc(i))}</li>`).join("")}</${list.tag}>`); list = null; };
    const fTable = () => {
      if (!table) return;
      const [h, ...rows] = table;
      out.push(`<div class="tscroll"><table class="ftable mdt" data-nofold><thead><tr>${h.map(c => `<th>${inline(esc(c))}</th>`).join("")}</tr></thead>`
        + `<tbody>${rows.map(r => `<tr>${r.map(c => `<td>${inline(esc(c))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
      table = null;
    };
    for (const raw of (text || "").replace(/\r/g, "").split("\n")) {
      const l = raw.trim();
      let m;
      if (!l) { fPara(); fList(); fTable(); continue; }
      if (/^\|.*\|$/.test(l)) {
        fPara(); fList();
        const cells = l.slice(1, -1).split("|").map(c => c.trim());
        if (!cells.every(c => /^:?-{2,}:?$/.test(c))) (table ??= []).push(cells);
        continue;
      }
      fTable();
      if ((m = l.match(/^#{1,4}\s+(.*)$/))) { fPara(); fList(); out.push(`<h4>${inline(esc(m[1]))}</h4>`); continue; }
      if ((m = l.match(/^[-*•]\s+(.*)$/))) { fPara(); if (list && list.tag !== "ul") fList(); (list ??= { tag: "ul", items: [] }).items.push(m[1]); continue; }
      if ((m = l.match(/^\d+[.)]\s+(.*)$/))) { fPara(); if (list && list.tag !== "ol") fList(); (list ??= { tag: "ol", items: [] }).items.push(m[1]); continue; }
      if ((m = l.match(/^>\s?(.*)$/))) { fPara(); fList(); out.push(`<blockquote>${inline(esc(m[1]))}</blockquote>`); continue; }
      fList();
      para.push(l);
    }
    fPara(); fList(); fTable();
    return out.join("");
  }

  // ---------------------------------------------------------------- 목록
  async function renderList() {
    cur = null; curN = null;
    $("dz-detail").hidden = true;
    $("dz-listpanel").hidden = false;
    let d;
    try { d = await api("/dossiers"); } catch (e) { $("dz-list").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    const items = d.items;
    $("dz-info").textContent = items.length ? `${items.length}곳` : "";
    $("dz-list").innerHTML = items.length ? items.map(x => `
      <button type="button" class="dzcard" data-t="${esc(x.ticker)}">
        <span class="dzhead"><b>${esc(x.name)}</b> <span class="tiny">${esc(x.ticker)}</span>
          ${x.status === "멈춤" ? `<span class="badge">자동 갱신 멈춤</span>` : ""}
          ${x.drafting ? `<span class="badge s-후보">쓰는 중</span>` : ""}
          ${x.last_n ? `<span class="badge ok">${x.last_n}판 · ${esc(x.as_of_period ?? "")}</span>` : `<span class="badge">완성된 판 없음</span>`}</span>
        ${x.summary ? `<span class="dzsnip">${esc(x.summary)}${x.summary.length >= 180 ? "…" : ""}</span>`
                    : x.note ? `<span class="dzsnip">요청: ${esc(x.note)}</span>` : ""}
        <span class="tiny">${x.finished_at ? `마지막 판 ${esc(x.finished_at.slice(0, 10))}` : `등록 ${esc((x.created_at || "").slice(0, 10))}`}</span>
      </button>`).join("")
      : `<div class="panel empty"><b>아직 없습니다.</b> 채팅에서 “○○ 심층 분석해줘”라고 요청하면 여기에 생깁니다.</div>`;
  }

  // ---------------------------------------------------------------- 한 회사
  async function openDossier(t, n = null) {
    let d;
    try { d = await api(`/dossiers/${encodeURIComponent(t)}${n ? `?n=${n}` : ""}`); }
    catch (e) { await renderList(); $("dz-info").textContent = e.message; return; }
    cur = d.ticker; curN = n;
    $("dz-listpanel").hidden = true;
    $("dz-detail").hidden = false;
    $("dz-err").textContent = "";
    const v = d.version, u = d.universe || {};
    $("dz-title").textContent = `${d.name} (${d.ticker})`;
    $("dz-sub").textContent = [u.sector_ko, u.sub_industry].filter(Boolean).join(" · ");
    $("dz-ver").innerHTML = d.versions.length
      ? d.versions.slice().reverse().map(x => `<option value="${x.n}">${x.n}판 · ${esc(x.trigger)} · ${esc(x.as_of_period ?? "")}${x.state === "작성 중" ? " (쓰는 중)" : ""}</option>`).join("")
      : `<option value="">판 없음</option>`;
    if (v) $("dz-ver").value = v.n;
    $("dz-pause").textContent = d.status === "멈춤" ? "자동 갱신 다시 켜기" : "자동 갱신 멈추기";
    $("dz-pause").dataset.next = d.status === "멈춤" ? "분석 중" : "멈춤";
    disarmDelete();
    $("dz-peers").value = (d.peers || []).join(", ");
    $("dz-note").textContent = d.note ? `요청할 때 적은 관심사: ${d.note}` : "";
    const lr = d.latest_report;
    const newer = v && lr && v.as_of_period && lr.label !== v.as_of_period && v.state === "완성" && d.versions.at(-1)?.n === v.n;
    $("dz-meta").innerHTML = v ? [
      v.as_of_period ? `기준 분기 <b>${esc(v.as_of_period)}</b>` : "",
      v.facts?.taken_at ? `숫자 저장 ${esc(v.facts.taken_at)}` : "",
      v.state === "완성" ? `완성 ${esc((v.finished_at || "").slice(0, 16))}` : `쓰는 중 — ${9 - v.missing.length}/9칸`,
      d.status === "멈춤" ? "자동 갱신 멈춤" : "새 분기 실적이 나오면 자동으로 새 판",
      newer ? `<span class="badge s-후보">새 실적 ${esc(lr.label)} 들어옴 — 다음 정기 작업 때 새 판</span>` : "",
    ].filter(Boolean).join(" · ") : "아직 쓴 판이 없습니다 — Claude 가 쓰는 중이거나 다음 정기 작업 때 씁니다.";

    for (const id of ["dz-sumpanel", "dz-toc"]) $(id).hidden = !v;
    for (const k of ["dz-numbers", "dz-valuation"]) document.querySelector(`[data-fold="${k}"]`).hidden = !v?.facts?.financials;
    document.querySelector('[data-fold="dz-gurus"]').hidden = !v;
    window.finEvidence?.mount($("dz-evidence"), d.ticker);       // v59 Step 5 근거 카드 (참고 자료)
    window.finAckman?.mount($("dz-ackman"), d.ticker);           // v65 에크먼 렌즈 (참고 렌즈)
    document.dispatchEvent(new CustomEvent("fincompany", { detail: { ticker: d.ticker, what: "dossier", n: v?.n ?? null } }));   // v66 ③ 연동 줄도 새로
    if (!v) { $("dz-sections").innerHTML = ""; drawRelations(d.ticker); drawVideos(d.ticker); window.ytCharts?.mountDossier($("dz-ytcharts"), d.ticker); return; }

    $("dz-summary").innerHTML = v.summary ? md(v.summary)
      : `<p class="tiny">아직 요약 전 (쓰는 중). 다 쓴 칸은 아래에서 먼저 볼 수 있습니다.</p>`;
    $("dz-sumwhen").textContent = `${v.n}판 · ${v.trigger === "실적" ? "실적 뒤 갱신" : v.trigger === "다시" ? "다시 쓴 판" : v.trigger === "영상" ? "새 유튜브 영상 반영" : "처음 요청"}`;
    $("dz-changes").hidden = !v.changes;
    $("dz-changes").innerHTML = v.changes ? `<b>${v.n - 1}판과 달라진 것</b>${md(v.changes)}` : "";
    $("dz-toc").innerHTML = d.section_order.map((s, i) => {
      const x = v.sections[s.key];
      const tag = !x ? "없음" : x.carried ? "그대로" : "새로";
      return `<button type="button" data-go="${s.key}" class="${!x ? "none" : x.carried ? "carried" : ""}" title="${tag === "그대로" ? "지난 판 그대로" : tag === "새로" ? "이번 판에 새로 씀" : "아직 안 씀"}">${i + 1}. ${esc(s.title)}</button>`;
    }).join("") + `<button type="button" data-go="relations-list">관계 목록</button><button type="button" data-go="gurus">구루의 눈</button>`;
    if (v.facts?.financials) { drawNumbers(v.facts.financials); drawValuation(v.facts.valuation); }
    drawSections(v, d.section_order);
    drawGurus(d.ticker, v.state === "완성" ? v.n : null);
    drawRelations(d.ticker);
    drawVideos(d.ticker);                                         // v41 유튜브 영상 요약
    window.ytCharts?.mountDossier($("dz-ytcharts"), d.ticker);   // v35 유튜브 장표
  }

  // ---- v41 유튜브 영상 — 이 회사 (요약·주장·금융 렌즈)
  async function drawVideos(t) {
    const el = $("dz-ytvideos"); if (!el) return;
    const info = document.querySelector("[data-dzvinfo]");
    let d;
    try { d = await fetch(`/api/youtube/dossier-videos/${encodeURIComponent(t)}`).then(r => r.ok ? r.json() : Promise.reject(new Error(`오류 ${r.status}`))); }
    catch (err) { el.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
    if (info) info.textContent = `${d.items.length}편`;
    const KIND = { "사실": "fact", "의견": "opin", "전망": "fore" };
    const li = (xs, f) => (xs || []).length ? `<ul>${xs.map(f).join("")}</ul>` : "";
    el.innerHTML = d.items.length ? `<details class="dzvids"><summary class="tiny">영상 ${d.items.length}편 펼치기</summary>` + d.items.map((v, i) => {
      const L = v.lens || {};
      const me = v.about_this || [];
      return `<details class="dzvid">
        <summary><b>${esc(v.title || "")}</b> <span class="tiny">${esc(v.channel || "")} · ${esc(String(v.published || v.summarized_at || "").slice(0, 10))}${v.minutes ? ` · ${Math.round(v.minutes)}분` : ""}${v.how === "자막" ? " · 자막으로 정리" : ""}</span></summary>
        ${v.one_line ? `<p class="dzv1"><b>한 줄</b> ${esc(v.one_line)}</p>` : ""}
        ${me.length ? `<p class="dzvme"><b>이 회사</b> ${me.map(c => `${esc(c.role || "")}${c.stance ? ` <span class="badge">${esc(c.stance)}</span>` : ""}${c.check ? ` <span class="tiny">확인: ${esc(c.check)}</span>` : ""}`).join(" / ")}</p>` : ""}
        <div class="md">${md(v.summary || "")}</div>
        ${L.thesis ? `<p><b>투자 논리(금융 렌즈)</b> ${esc(L.thesis)}</p>` : `<p class="tiny">금융 렌즈 아직 없음 — 렌즈가 밀려 있으면 곧 채워집니다.</p>`}
        ${L.chain?.length ? `<details class="tiny"><summary>논리 사슬 ${L.chain.length}단계</summary>${li(L.chain, c => `<li><b>${esc(c.step || "")}</b> ${esc(c.text || "")}${c.t ? ` <span class="tiny">${esc(c.t)}</span>` : ""}</li>`)}</details>` : ""}
        ${v.claims?.length ? `<details class="tiny"><summary>주장과 근거 ${v.claims.length}개</summary>${li(v.claims, c => `<li><span class="ytk ${KIND[c.kind] || ""}">${esc(c.kind || "")}</span> ${esc(c.claim || "")} — <span class="tiny">${esc(c.evidence || "")}</span>${c.url ? ` <a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.t || "")}</a>` : ""}</li>`)}</details>` : ""}
        ${L.counter ? `<details class="tiny"><summary>반대 논리 · 약점</summary>${Array.isArray(L.counter) ? li(L.counter, c => `<li>${esc(typeof c === "string" ? c : (c.point || c.text || JSON.stringify(c)))}</li>`) : `<p>${esc(L.counter)}</p>`}</details>` : ""}
        ${L.checkpoints?.length ? `<details class="tiny"><summary>맞았는지 확인할 지표</summary>${li(L.checkpoints, c => `<li><b>${esc(c.what || "")}</b>${c.when ? ` (${esc(c.when)})` : ""} — ${esc(c.means || "")}</li>`)}</details>` : ""}
        ${v.caution ? `<p class="tiny">주의: ${esc(v.caution)}</p>` : ""}
        <p class="tiny"><a href="${esc(v.url)}" target="_blank" rel="noopener">영상 보기</a></p>
      </details>`;
    }).join("") + `</details>` : `<p class="tiny">아직 이 회사가 나온 요약 영상이 없습니다.</p>`;
  }

  // ---- 숫자: 신호 · 작은 그래프 넷 · 최근 1년 vs 1년 전 · 회계연도
  function chart(key, canvas, config) {
    if (charts[key]) charts[key].destroy();
    if (!window.Chart || !canvas) return;
    charts[key] = new Chart(canvas, config);
  }

  function drawNumbers(F) {
    const Q = F.quarters || [], t = F.ttm || {}, p = F.ttm_prev || {};
    $("dz-numinfo").textContent = Q.length ? `${Q[0].label} ~ ${Q.at(-1).label} · ${Q.length}분기` : "";
    // v26: 계산하거나 다른 출처로 메운 지표의 정의(notes)와 그래도 비어 있는 지표(blanks)를 숫자 위에 밝힌다
    const fills = [...(F.notes || []),
                   ...(Object.keys(F.blanks || {}).length ? [`공시 숫자에 없어 비어 있는 지표: ${Object.values(F.blanks).join(", ")} — 아래 '재무제표 흐름' 칸에서 다룸`] : [])];
    $("dz-signals").innerHTML = ((F.signals || []).length
      ? `<b class="tiny">설명이 필요한 변화</b><ul>${F.signals.map(s => `<li>${esc(s.text)}</li>`).join("")}</ul>` : "")
      + (fills.length ? `<b class="tiny">계산해서 메운 값 · 빈칸</b><ul>${fills.map(n => `<li>${esc(n)}</li>`).join("")}</ul>` : "");
    const SM = [
      { key: "rev", title: "매출(B$)과 전년 같은 분기 대비 성장률", bars: [["revenue", "매출", "--indigo"]], lines: [["yoy", "성장률 %", "--gold"]], y2: true },
      { key: "mg", title: "이익률 — 총이익 · 영업 · 순이익 · FCF (%)", lines: [["gross_margin", "총이익률", "--muted"], ["op_margin", "영업이익률", "--pine"], ["net_margin", "순이익률", "--indigo"], ["fcf_margin", "FCF 마진", "--gold"]] },
      { key: "cash", title: "현금 — 영업현금흐름 · 설비투자 · FCF (B$)", bars: [["ocf", "영업현금흐름", "--pine"], ["capex", "설비투자", "--clay"], ["fcf", "FCF", "--gold"]] },
      { key: "cost", title: "매출 대비 비용 — 연구개발 · 판관비 · 주식보상 · 설비투자 (%)", lines: [["rnd_pct", "연구개발", "--indigo"], ["sga_pct", "판관비", "--muted"], ["sbc_pct", "주식보상", "--clay"], ["capex_pct", "설비투자", "--gold"]] },
    ];
    $("dz-charts").innerHTML = SM.map(s => `<div class="panel small"><div class="tiny">${esc(s.title)}</div><div class="chartbox mini"><canvas id="dzc-${s.key}"></canvas></div></div>`).join("");
    if (window.Chart) { Chart.defaults.color = css("--muted"); Chart.defaults.borderColor = css("--line"); Chart.defaults.font.size = 11; }
    const labels = Q.map(q => q.label);
    for (const s of SM) {
      const ds = [];
      for (const [k, l, c] of s.bars || []) ds.push({ type: "bar", label: l, data: Q.map(q => q[k] == null ? null : q[k] / 1e9), backgroundColor: css(c), yAxisID: "y" });
      for (const [k, l, c] of s.lines || []) ds.push({ type: "line", label: l, data: Q.map(q => q[k] ?? null), borderColor: css(c), backgroundColor: css(c),
                                                       pointRadius: 2, borderWidth: 1.5, spanGaps: true, yAxisID: s.y2 ? "y2" : "y" });
      const pctAxis = !s.bars;
      chart(`dz-${s.key}`, $(`dzc-${s.key}`), {
        data: { labels, datasets: ds },
        options: { responsive: true, maintainAspectRatio: false, animation: false,
                   scales: { y: { ticks: { callback: v => pctAxis ? v + "%" : v } },
                             ...(s.y2 ? { y2: { position: "right", grid: { display: false }, ticks: { callback: v => v + "%" } } } : {}) },
                   plugins: { legend: { display: ds.length > 1, labels: { boxWidth: 8 } },
                              tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.raw == null ? "–" : (c.dataset.type === "bar" ? c.raw.toFixed(2) + "B" : c.raw + "%")}` } } } },
      });
    }
    const rows = [
      ["매출", B(t.revenue) + "B", B(p.revenue) + "B", t.revenue_growth != null ? P(t.revenue_growth, true) : ""],
      ["매출총이익률", P(t.gross_margin), P(p.gross_margin), d(t.gross_margin, p.gross_margin)],
      ["영업이익률", P(t.op_margin), P(p.op_margin), d(t.op_margin, p.op_margin)],
      ["순이익률", P(t.net_margin), P(p.net_margin), d(t.net_margin, p.net_margin)],
      ["FCF 마진 (잉여현금흐름 ÷ 매출)", P(t.fcf_margin), P(p.fcf_margin), d(t.fcf_margin, p.fcf_margin)],
      ["연구개발비 ÷ 매출", P(t.rnd_pct), P(p.rnd_pct), d(t.rnd_pct, p.rnd_pct)],
      ["주식보상 ÷ 매출", P(t.sbc_pct), P(p.sbc_pct), d(t.sbc_pct, p.sbc_pct)],
      ["설비투자 ÷ 매출", P(t.capex_pct), P(p.capex_pct), d(t.capex_pct, p.capex_pct)],
      ["영업현금흐름 ÷ 순이익", X(t.cash_conv, 2), X(p.cash_conv, 2), ""],
      ["자사주 + 배당", B(t.shareholder_return) + "B", B(p.shareholder_return) + "B", ""],
      ["순현금 (+) · 순부채 (−)", B(t.net_cash) + "B", B(p.net_cash) + "B", ""],
    ];
    function d(a, b) { return a == null || b == null ? "" : `${a - b > 0 ? "+" : ""}${(a - b).toFixed(1)}%p`; }
    $("dz-ttm").innerHTML = `<thead><tr><th>최근 1년 (TTM)</th><th class="num">${esc(t.label ?? "")}까지</th><th class="num">1년 전 (${esc(p.label ?? "–")}까지)</th><th class="num">변화</th></tr></thead><tbody>`
      + rows.map(r => `<tr><td>${esc(r[0])}</td><td class="num">${r[1]}</td><td class="num">${r[2]}</td><td class="num">${r[3]}</td></tr>`).join("") + "</tbody>";
    const A = F.annual || [];
    $("dz-annual").innerHTML = A.length ? `<thead><tr><th>회계연도</th>${A.map(a => `<th class="num">${esc(a.fy)}</th>`).join("")}</tr></thead><tbody>`
      + [["매출 (B)", a => B(a.revenue)], ["성장률", a => P(a.revenue_growth, true)], ["영업이익률", a => P(a.op_margin)],
         ["순이익률", a => P(a.net_margin)], ["FCF 마진", a => P(a.fcf_margin)], ["자사주 매입 (B)", a => B(a.buyback)]]
        .map(([l, f]) => `<tr><td>${l}</td>${A.map(a => `<td class="num">${f(a)}</td>`).join("")}</tr>`).join("") + "</tbody>" : "";
  }

  // ---- 밸류에이션
  function drawValuation(V) {
    if (!V) return;
    const c = V.company || {};
    const all = [c, ...(V.peers || [])];
    $("dz-valinfo").textContent = c.price_date ? `${c.price_date} 종가 기준` : "";
    $("dz-val").innerHTML = `<thead><tr><th>회사</th><th class="num">주가</th><th class="num">시가총액</th><th class="num">PER</th><th class="num">선행 PER</th>`
      + `<th class="num">PSR</th><th class="num">EV/EBITDA</th><th class="num">FCF 수익률</th><th class="num">매출 성장</th><th class="num">영업이익률</th></tr></thead><tbody>`
      + all.map((x, i) => x.note && x.pe == null && x.ps == null
        ? `<tr class="dim"><td>${esc(x.name ?? x.ticker)} <span class="tiny">${esc(x.ticker)}</span></td><td colspan="9" class="tiny">${esc(x.note)}</td></tr>`
        : `<tr${i === 0 ? ' class="dzme"' : ""}><td>${esc(x.name ?? x.ticker)} <span class="tiny">${esc(x.ticker)}</span></td>`
          + `<td class="num">${x.price != null ? "$" + x.price.toLocaleString() : "–"}</td><td class="num">${B(x.market_cap)}B</td>`
          + `<td class="num">${X(x.pe)}</td><td class="num">${X(x.fwd_pe)}</td><td class="num">${X(x.ps, 2)}</td><td class="num">${X(x.ev_ebitda)}</td>`
          + `<td class="num">${P(x.fcf_yield)}</td><td class="num">${P(x.revenue_growth, true)}</td><td class="num">${P(x.op_margin)}</td></tr>`).join("")
      + "</tbody>";
    const r = c.pe_range;
    $("dz-valnote").innerHTML = [
      r ? `과거 PER 범위(분기 말 ${r.n}개): 최저 ${r.min}배 · 가운데 ${r.median}배 · 최고 ${r.max}배 — 지금 ${c.pe ?? "–"}배` : "",
      "PER = 시가총액 ÷ 최근 1년 순이익 · 선행 PER = 주가 ÷ 다음 회계연도 EPS 컨센서스 · PSR = 시가총액 ÷ 최근 1년 매출 · "
      + "EV/EBITDA = (시가총액 − 현금 + 부채) ÷ (영업이익 + 감가상각) · FCF 수익률 = 최근 1년 잉여현금흐름 ÷ 시가총액. 비교용 숫자이지 판단이 아닙니다.",
      c.shares_kind === "희석" ? "주식 수는 희석 주식 수로 계산(표지 발행 주식 수가 없음)." : "",
      c.run_rate ? `1년 실적이 아직 없어 연환산(${c.run_rate.label}) 기준: 매출 ${B(c.run_rate.revenue)}B · PSR ${X(c.run_rate.ps, 2)}`
        + ` · EV/EBITDA ${X(c.run_rate.ev_ebitda)} · 순이익 ${B(c.run_rate.net_income)}B — 성장 중인 회사는 실제 1년 값과 다름` : "",
      c.price_error ? `주가 새로 받기 실패: ${c.price_error}` : "",
    ].filter(Boolean).map(esc).join("<br>");
    const H = c.history || [];
    chart("dz-pe", $("dz-pechart"), {
      data: { labels: H.map(h => h.label), datasets: [
        { type: "line", label: "PER (분기 말)", data: H.map(h => h.pe ?? null), borderColor: css("--pine"), pointRadius: 2, borderWidth: 1.5, yAxisID: "y", spanGaps: true },
        { type: "line", label: "PSR", data: H.map(h => h.ps ?? null), borderColor: css("--gold"), pointRadius: 2, borderWidth: 1.2, borderDash: [4, 3], yAxisID: "y2", spanGaps: true },
      ] },
      options: { responsive: true, maintainAspectRatio: false, animation: false,
                 scales: { y: { title: { display: true, text: "PER 배" } }, y2: { position: "right", grid: { display: false }, title: { display: true, text: "PSR 배" } } },
                 plugins: { legend: { labels: { boxWidth: 8 } } } },
    });
  }

  // ---- 다른 기업과의 관계 (v43: ④ 관계 그래프 화면을 없애고 관계만 여기로 — 그림 없이 역할별 목록 + 후보 채택·기각)
  const REL_GROUPS = [
    ["mixed", "여러 겹 — 한 회사가 두 역할 (예: 고객이면서 경쟁사)"],
    ["공급사", "공급사 — 이 회사가 사 오는 곳"], ["고객", "고객 — 이 회사가 파는 곳"], ["경쟁사", "경쟁사 — 같은 시장에서 부딪히는 곳"],
    ["제휴", "제휴 · 합작 — 손잡은 곳"], ["투자", "투자 — 주식을 사고판 관계"],
  ];
  const groupOf = (l) => {
    if (l.mixed && new Set(l.roles || []).size > 1) return "mixed";
    const r = (l.roles || [])[0] || "";
    return r === "합작" ? "제휴" : r.startsWith("투자") ? "투자" : r;
  };
  let relT = null;

  async function drawRelations(t) {
    relT = t;
    let g;
    const cand = $("dz-relcand")?.checked !== false;
    try { g = await api(`/graph?center=${encodeURIComponent(t)}&hops=1&scope=all&candidates=${cand}`); }
    catch (e) { $("dz-rel").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    const links = (g.links || []).filter(l => l.other);
    const inScope = Object.fromEntries(g.nodes.map(n => [n.id, n.in_scope]));
    const waiting = links.reduce((n, l) => n + l.facets.filter(f => f.status === "후보").length, 0);
    const out = links.filter(l => inScope[l.other] === false).length;
    $("dz-relinfo").textContent = links.length ? `${links.length}곳${out ? ` (범위 밖 ${out}곳)` : ""}${waiting ? ` · 결정 기다리는 후보 ${waiting}개` : ""}` : "";
    if (!links.length) {
      $("dz-rel").innerHTML = `<p class="tiny">아직 이 회사의 관계가 없습니다. 심층 분석을 쓰며 Claude 가 찾은 관계를 후보로 올리거나, 아래 ‘관계 직접 넣기’로 넣을 수 있습니다.</p>`;
      return;
    }
    const decisions = window.finUI?.meta()?.edge_decisions || ["채택", "기각"];
    const facet = (f) => `
      <li class="relf" data-id="${f.id}">
        <span class="badge k-${esc(f.kind)}">${esc(f.kind === "파트너" ? "제휴" : f.kind)}</span> <b>${esc(f.sentence)}</b>
        <span class="badge ${f.confidence === "공시" ? "ok" : ""}">${esc(f.confidence)}</span>
        ${f.status === "후보" ? `<span class="badge s-후보">후보</span>` : f.status === "채택" ? `<span class="badge ok">채택</span>` : `<span class="badge">${esc(f.status)}</span>`}
        ${f.why ? `<div class="why">왜? ${esc(f.why)}</div>` : `<div class="why none">왜? — 아직 설명이 없습니다</div>`}
        ${f.note ? `<div class="tiny gtext">근거: ${esc(f.note)}</div>` : ""}
        <div class="tiny">${esc([f.section, f.as_of].filter(Boolean).join(" · "))}
          ${f.source_url ? ` <a href="${esc(f.source_url)}" target="_blank" rel="noopener">근거 문서 ↗</a>` : ""}</div>
        ${f.status === "후보" ? `
        <details class="tiny eedit"><summary>무엇을·왜 고치기</summary>
          <div class="row"><input type="text" class="ei-item" value="${esc(f.item || "")}" placeholder="무엇을" style="flex:1;min-width:180px">
          <input type="text" class="ei-why" value="${esc(f.why || "")}" placeholder="왜 이 관계인가" style="flex:2;min-width:200px">
          <button type="button" class="mini" data-rsave="${f.id}">저장</button></div></details>
        <div class="decide">
          <textarea placeholder="판단 근거 (필수) — 예: 10-K 고객 집중도 문단에서 확인"></textarea>
          <div class="btns">${decisions.map(d => `<button type="button" data-rd="${esc(d)}" disabled>${esc(d)}</button>`).join("")}<span class="error"></span></div>
        </div>` : ""}
      </li>`;
    const card = (l) => `
      <details class="relx${l.mixed ? " mixed" : ""}" data-o="${esc(l.other)}">
        <summary><span class="relx-t">${esc(l.other_name)}</span><span class="tiny">${esc(l.other)}</span>
          ${(l.roles || []).map(r => `<span class="badge ${ROLE_CLASS[r] ?? ""}">${esc(r)}</span>`).join("")}
          ${inScope[l.other] === false ? `<span class="badge">범위 밖</span>` : ""}
          ${l.facets.some(f => f.status === "후보") ? `<span class="badge s-후보">후보</span>` : ""}
          <span class="relx-s">${esc(l.summary ?? "")}</span></summary>
        <div class="relx-b">
          ${l.summary ? `<p class="relx-sum">${esc(l.summary)}</p>` : ""}
          <ul>${l.facets.map(facet).join("")}</ul>
        </div>
      </details>`;
    const groups = {};
    for (const l of links) (groups[groupOf(l)] ||= []).push(l);
    const known = new Set(REL_GROUPS.map(x => x[0]));
    const rest = Object.keys(groups).filter(k => !known.has(k));
    $("dz-rel").innerHTML = [...REL_GROUPS, ...rest.map(k => [k, k || "그 밖의 관계"])]
      .filter(([k]) => groups[k]?.length)
      .map(([k, title]) => `<div class="relgrp"><div class="relgrp-h"><b>${esc(title)}</b> <span class="tiny">${groups[k].length}곳</span></div>
        <div class="foldlist">${groups[k].map(card).join("")}</div></div>`).join("");
  }

  async function relAction(e) {
    const sv = e.target.closest("[data-rsave]");
    const dc = e.target.closest("[data-rd]");
    if (!sv && !(dc && !dc.disabled)) return;
    const li = e.target.closest(".relf"), id = li.dataset.id;
    const err = li.querySelector(".decide .error");
    try {
      if (sv) await api(`/edges/${id}`, { method: "PATCH", body: { item: li.querySelector(".ei-item").value, why: li.querySelector(".ei-why").value || null } });
      else {
        await api(`/edges/${id}/decision`, { method: "POST", body: { decision: dc.dataset.rd, basis: li.querySelector("textarea").value } });
        document.dispatchEvent(new Event("notes-changed"));
      }
      const open = [...$("dz-rel").querySelectorAll("details.relx[open]")].map(d => d.dataset.o);
      await drawRelations(relT);
      for (const o of open) { const d = $("dz-rel").querySelector(`details[data-o="${CSS.escape(o)}"]`); if (d) d.open = true; }
    } catch (x) { if (err) err.textContent = x.message; else $("dz-err").textContent = x.message; }
  }

  async function relAdd(e) {
    e.preventDefault();
    $("dzr-err").textContent = "";
    const other = $("dzr-other").value.trim().toUpperCase(), me = relT;
    const outDir = $("dzr-dir").value === "out";
    try {
      await api("/edges", { method: "POST", body: { src: outDir ? me : other, dst: outDir ? other : me, kind: $("dzr-kind").value,
        item: $("dzr-item").value, why: $("dzr-why").value || null, confidence: $("dzr-conf").value, source_url: $("dzr-url").value || null } });
      $("dz-relform").reset();
      drawRelations(me);
    } catch (x) { $("dzr-err").textContent = x.message; }
  }

  // ---- 9칸
  function drawSections(v, order) {
    $("dz-sections").innerHTML = order.map((s, i) => {
      const x = v.sections[s.key];
      if (!x) return `<details class="panel dzsec none" id="dz-s-${s.key}"><summary><b>${i + 1}. ${esc(s.title)}</b> <span class="badge">아직 안 씀</span></summary></details>`;
      const src = x.sources || [];
      return `<details class="panel dzsec" id="dz-s-${s.key}" open>
        <summary><b>${i + 1}. ${esc(s.title)}</b> ${x.carried ? `<span class="badge" title="이번 판에서 다시 쓰지 않고 지난 판 글을 그대로 가져옴">지난 판 그대로</span>` : `<span class="badge ok">이번 판에 씀</span>`}
          <span class="tiny">${esc((x.updated_at || "").slice(0, 16))}</span></summary>
        ${x.delta ? `<p class="dzdelta"><b>지난 판과 달라진 점</b> ${esc(x.delta)}</p>` : ""}
        <div class="md">${md(x.body)}</div>
        ${src.length ? `<details class="dzsrc"><summary class="tiny">자료 ${src.length}개</summary><ol>${src.map(r =>
          `<li>${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title)}</a>` : esc(r.title)}${r.date ? ` <span class="tiny">${esc(r.date)}</span>` : ""}</li>`).join("")}</ol></details>` : ""}
      </details>`;
    }).join("");
  }

  // ---- v39 구루의 눈: 유명 투자자 기준 평가 (우선 빌 애크먼)
  let guruKey = null;
  const GCLS = { "○": "ok", "△": "mid", "✕": "no", "?": "unk" };
  const GLBL = { "○": "맞음", "△": "일부만 맞음", "✕": "어긋남", "?": "판단할 자료 부족" };
  // v41 (병철 2026-10-25): 원칙 표를 좌우로 읽기 불편 → 원칙 목록만 두고, 누르면 팝업(그 원칙의 판정 · 뜻 · 이 회사는)
  const CAN_POP = typeof HTMLDialogElement === "function";
  let gpDlg = null, gpList = [], gpName = "", gpAt = 0;
  function gpHtml(i) {
    const c = gpList[i];
    return `<div class="panel gpop">
      <div class="gphead"><span class="g ${GCLS[c.grade] ?? ""}">${esc(c.grade)}</span><span class="gplbl ${GCLS[c.grade] ?? ""}">${esc(GLBL[c.grade] ?? "")}</span>
        <span class="tiny">${esc(gpName)}의 원칙 ${i + 1} / ${gpList.length}</span><button type="button" class="mini" data-close>닫기 ✕</button></div>
      <h3>${esc(c.title)}</h3>
      ${c.what ? `<div class="gpsec"><b class="tiny">이 원칙이 뜻하는 것</b><p>${esc(c.what)}</p></div>` : ""}
      <div class="gpsec"><b class="tiny">이 회사는</b><div class="md">${md(c.why)}</div></div>
      <div class="gpnav"><button type="button" class="mini" data-gpgo="-1"${i ? "" : " disabled"}>‹ 앞 원칙</button>
        <span class="tiny">← → 키로도 넘김 · Esc 닫기</span>
        <button type="button" class="mini" data-gpgo="1"${i < gpList.length - 1 ? "" : " disabled"}>다음 원칙 ›</button></div>
    </div>`;
  }
  function gpOpen(i) {
    if (!gpDlg) {
      gpDlg = document.createElement("dialog");
      gpDlg.className = "jddialog gdialog";
      document.body.appendChild(gpDlg);
      gpDlg.addEventListener("click", (e) => {
        if (e.target === gpDlg || e.target.closest("[data-close]")) { gpDlg.close(); return; }
        const b = e.target.closest("[data-gpgo]"); if (b && !b.disabled) gpOpen(gpAt + Number(b.dataset.gpgo));
      });
      // v41.4: 내용을 새로 그리면 초점이 사라져 dialog 의 keydown 이 첫 장에서만 됐음 → 문서 전체에서 받고, 팝업이 열려 있을 때만
      document.addEventListener("keydown", (e) => {
        if (!gpDlg.open || e.altKey || e.ctrlKey || e.metaKey) return;
        if (e.key === "ArrowRight" && gpAt < gpList.length - 1) { e.preventDefault(); gpOpen(gpAt + 1); }
        else if (e.key === "ArrowLeft" && gpAt > 0) { e.preventDefault(); gpOpen(gpAt - 1); }
      });
    }
    gpAt = Math.max(0, Math.min(i, gpList.length - 1));
    gpDlg.innerHTML = gpHtml(gpAt);
    if (!gpDlg.open) gpDlg.showModal();
    gpDlg.querySelector(".gpop").tabIndex = -1; gpDlg.querySelector(".gpop").focus({ preventScroll: true });   // 초점을 팝업 안에 (Esc · 스크롤 키)
  }
  function gpListHtml(list) {
    if (!CAN_POP)   // 팝업을 못 쓰는 브라우저 → 열고 닫기
      return `<div class="gprin">${list.map(c => `<details class="gpitem"><summary><span class="g ${GCLS[c.grade] ?? ""}">${esc(c.grade)}</span><b>${esc(c.title)}</b></summary>
        <div class="gpbody"><p class="tiny">${esc(GLBL[c.grade] ?? "")}</p>${c.what ? `<p class="gwhat">${esc(c.what)}</p>` : ""}<div class="md">${md(c.why)}</div></div></details>`).join("")}</div>`;
    return `<div class="gprin">${list.map((c, i) => `<button type="button" class="gpitem" data-gp="${i}" title="${esc(GLBL[c.grade] ?? "")} — 눌러서 자세히">
      <span class="g ${GCLS[c.grade] ?? ""}">${esc(c.grade)}</span><b>${esc(c.title)}</b><span class="gpmore tiny">자세히 ›</span></button>`).join("")}</div>`;
  }
  const BASIS = { eps_next_fy: "다음 회계연도 EPS 컨센서스", eps_ttm: "최근 1년 EPS", fcf_per_share: "주당 잉여현금흐름", fcf_after_sbc_per_share: "주당 FCF(주식보상 뺌)" };
  async function drawGurus(t, n) {
    let g;
    try { g = await api(`/dossiers/${encodeURIComponent(t)}/gurus${n ? `?n=${n}` : ""}`); }
    catch (e) { $("dz-gurus").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    const items = g.items || [];
    if (!items.find(x => x.guru.key === guruKey)) guruKey = (items.find(x => x.review) || items[0])?.guru.key;
    $("dz-guruinfo").textContent = `${items.filter(x => x.review).length}/${items.length}명 평가`;
    $("dz-gurutabs").innerHTML = items.length > 1 ? items.map(x => `<button type="button" class="mini${x.guru.key === guruKey ? " on" : ""}" data-guru="${esc(x.guru.key)}">${esc(x.guru.name)}${x.review ? "" : " (아직)"}</button>`).join("") : "";
    $("dz-gurutabs").onclick = (e) => { const b = e.target.closest("[data-guru]"); if (b) { guruKey = b.dataset.guru; drawGurus(t, n); } };
    const it = items.find(x => x.guru.key === guruKey);
    if (!it) { $("dz-gurus").innerHTML = ""; return; }
    const G = it.guru, r = it.review;
    const lensHtml = `<details class="glens"><summary class="tiny">${esc(G.name)}의 방식 — 원칙·값 매기기·파는 이유·출처</summary>
      <div class="md"><p>${esc(G.about)}</p><h4>값 매기는 방식</h4><p>${esc(G.valuation_how)}</p>
      <h4>파는 이유 (실제 사례)</h4><ul>${G.sells.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
      <h4>피하는 것</h4><ul>${G.avoids.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>
      <ol class="tiny">${G.sources.map(x => `<li><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a> ${esc(x.date ?? "")}</li>`).join("")}</ol></details>`;
    if (!r) {
      $("dz-gurus").innerHTML = `<div class="ghead"><b>${esc(G.name)}</b><span class="tiny">${esc(G.fund)} · ${esc(G.style)}</span></div>
        <p class="tiny">아직 이 회사의 ${esc(G.name)} 평가가 없습니다 — 다음 정기 작업(심층 분석 갱신) 때 Claude 가 씁니다.</p>${lensHtml}`;
      return;
    }
    gpList = r.checklist || []; gpName = G.name;
    $("dz-gurus").onclick = (e) => { const b = e.target.closest("[data-gp]"); if (b) gpOpen(Number(b.dataset.gp)); };
    const T = r.tally || {};
    const old = n && r.dossier_n < n;
    const sc = r.scorecard || {}, V = sc.valuation || {}, C = sc.cash || {}, P2 = sc.predictability || {}, BL = sc.balance || {}, RT = sc.returns || {};
    $("dz-gurus").innerHTML = `
      <div class="ghead"><b>${esc(G.name)}</b><span class="tiny">${esc(G.fund)}</span>
        <span class="badge">${esc(r.holding)}</span><span class="badge ok">${r.dossier_n}판 기준</span>
        ${old ? `<span class="badge s-후보">지금 보는 ${n}판보다 앞선 판 기준 — 다음 정기 작업 때 새로</span>` : ""}
        <span class="tiny">${esc((r.updated_at || "").slice(0, 16))}</span></div>
      <p class="gline">${esc(r.headline)}</p>
      <div class="gtally"><span>○ 맞음 <b>${T["○"] ?? 0}</b></span><span>△ 일부 <b>${T["△"] ?? 0}</b></span><span>✕ 어긋남 <b>${T["✕"] ?? 0}</b></span><span>? 자료 부족 <b>${T["?"] ?? 0}</b></span></div>
      <div class="gactual"><b class="tiny">${esc(G.name)}이(가) 이 회사에 실제로 한 일</b><div class="md">${md(r.actual)}</div></div>
      <b class="tiny">원칙 ${r.checklist.length}개 — 누르면 판정 · 원칙의 뜻 · 이 회사는</b>
      ${gpListHtml(r.checklist)}
      ${(r.scenarios || []).length ? `<b class="tiny">값 매기기 — 기준 주당 값 × (1 + 성장률)^년 × 그때 배수 → 지금 주가에서의 연 수익률 (배당 빼고, 계산은 프로그램). 기간 = 기준 값 시점까지(예: 다음 회계연도 끝) + 키우는 햇수</b>
      <div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>시나리오</th><th>기준</th><th class="num">기준 값</th><th class="num">성장/년</th><th class="num">기간(년)</th><th class="num">그때 배수</th><th class="num">그때 주가</th><th class="num">지금 주가</th><th class="num">연 수익률</th><th>가정의 이유</th></tr></thead><tbody>
        ${r.scenarios.map(s => `<tr><td><b>${esc(s.name)}</b></td><td class="tiny">${esc(BASIS[s.basis] ?? s.basis)}</td><td class="num">$${(+s.base).toFixed(2)}</td><td class="num">${s.growth}%</td><td class="num">${s.total_years ?? s.years}${s.lead_years ? `<span class="tiny"> (${s.lead_years}+${s.years})</span>` : ""}</td><td class="num">${s.exit_pe}배</td>
          <td class="num">$${(+s.price_then).toLocaleString()}</td><td class="num">${s.price_now != null ? "$" + (+s.price_now).toLocaleString() : "–"}</td>
          <td class="num gret ${s.annual_return >= 20 ? "hi" : s.annual_return < 10 ? "lo" : ""}">${s.annual_return != null ? P(s.annual_return, true) : "–"}</td><td class="tiny">${esc(s.why)}</td></tr>`).join("")}
      </tbody></table></div>` : ""}
      <details class="dzsrc"><summary class="tiny">원칙에 대 본 숫자 (쓸 때 ${esc(V.price_date ?? "")} 기준)</summary>
        <div class="tscroll"><table class="ftable" data-nofold><tbody>
          <tr><td>분기 매출 성장(YoY)이 음수였던 횟수</td><td class="num">${P2.negative_growth_quarters ?? "–"} / ${P2.of_quarters ?? "–"}분기</td></tr>
          <tr><td>영업이익률 흔들림(표준편차)</td><td class="num">${P2.op_margin_stdev != null ? P2.op_margin_stdev + "%p" : "–"}</td></tr>
          <tr><td>FCF 마진 · 주식보상 뺀 FCF 마진</td><td class="num">${P(C.fcf_margin)} · ${P(C.fcf_after_sbc_margin)}</td></tr>
          <tr><td>FCF ÷ 순이익</td><td class="num">${X(C.fcf_to_net_income, 2)}</td></tr>
          <tr><td>투하자본이익률(근사)</td><td class="num">${P(RT.roic_approx)}</td></tr>
          <tr><td>순현금(+) · 순부채(−)</td><td class="num">${B(BL.net_cash)}B</td></tr>
          <tr><td>주식 수 변화 (${esc(BL.shares_change_span ?? "")})</td><td class="num">${BL.shares_change_pct != null ? P(BL.shares_change_pct, true) : `<span class="tiny">${esc(BL.shares_change_note ?? "–")}</span>`}</td></tr>
          <tr><td>PER · 선행 PER · FCF 수익률</td><td class="num">${X(V.pe)} · ${X(V.fwd_pe)} · ${P(V.fcf_yield)}</td></tr>
        </tbody></table></div><p class="tiny">${esc(RT.roic_note ?? "")}</p></details>
      <details class="dzsec" open><summary><b>평가 본문</b></summary><div class="md">${md(r.body)}</div></details>
      ${(r.sources || []).length ? `<details class="dzsrc"><summary class="tiny">자료 ${r.sources.length}개</summary><ol>${r.sources.map(x =>
        `<li>${x.url ? `<a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a>` : esc(x.title)}${x.date ? ` <span class="tiny">${esc(x.date)}</span>` : ""}</li>`).join("")}</ol></details>` : ""}
      ${lensHtml}`;
  }

  // ---------------------------------------------------------------- 손으로 하는 것: 멈춤 · 동종 회사 · 지우기
  function disarmDelete() { clearTimeout(delArm); delArm = null; $("dz-del").textContent = "목록에서 지우기"; }

  function init() {
    inited = true;
    initSearch();   // v66 기업 찾기
    $("dz-list").addEventListener("click", (e) => { const b = e.target.closest("[data-t]"); if (b) openDossier(b.dataset.t); });
    $("dz-back").addEventListener("click", renderList);
    $("dz-ver").addEventListener("change", () => { if ($("dz-ver").value) openDossier(cur, +$("dz-ver").value); });
    $("dz-pause").addEventListener("click", async () => {
      try { await api(`/dossiers/${encodeURIComponent(cur)}`, { method: "PATCH", body: { status: $("dz-pause").dataset.next } }); openDossier(cur, curN); }
      catch (e) { $("dz-err").textContent = e.message; }
    });
    $("dz-del").addEventListener("click", async () => {
      if (!delArm) { $("dz-del").textContent = "정말 지울까요? 한 번 더 누르면 모든 판이 지워집니다"; delArm = setTimeout(disarmDelete, 5000); return; }
      disarmDelete();
      try { await api(`/dossiers/${encodeURIComponent(cur)}`, { method: "DELETE" }); renderList(); }
      catch (e) { $("dz-err").textContent = e.message; }
    });
    $("dz-peerform").addEventListener("submit", async (e) => {
      e.preventDefault();
      const peers = $("dz-peers").value.split(/[\s,]+/).map(s => s.trim().toUpperCase()).filter(Boolean).slice(0, 6);
      try { await api(`/dossiers/${encodeURIComponent(cur)}`, { method: "PATCH", body: { peers } }); $("dz-err").textContent = ""; openDossier(cur, curN); }
      catch (err) { $("dz-err").textContent = err.message; }
    });
    $("dz-toc").addEventListener("click", (e) => {
      const b = e.target.closest("[data-go]"); if (!b) return;
      const el = $(`dz-s-${b.dataset.go}`); if (!el) return;
      if (el.tagName === "DETAILS") el.open = true; el.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    $("dz-open").addEventListener("click", () => $("dz-sections").querySelectorAll("details.dzsec:not(.none)").forEach(d => { d.open = true; }));
    $("dz-close").addEventListener("click", () => $("dz-sections").querySelectorAll("details.dzsec").forEach(d => { d.open = false; }));
    // v43 관계 목록: 후보 채택·기각 · 설명 고치기 · 직접 넣기
    $("dz-rel").addEventListener("input", (e) => {
      if (e.target.tagName !== "TEXTAREA") return;
      for (const b of e.target.closest(".relf").querySelectorAll("button[data-rd]")) b.disabled = !e.target.value.trim();
    });
    $("dz-rel").addEventListener("click", relAction);
    $("dz-relcand").addEventListener("change", () => { if (relT) drawRelations(relT); });
    $("dz-relopen").addEventListener("click", () => $("dz-rel").querySelectorAll("details.relx").forEach(d => { d.open = true; }));
    $("dz-relclose").addEventListener("click", () => $("dz-rel").querySelectorAll("details.relx").forEach(d => { d.open = false; }));
    $("dzr-kind").innerHTML = (window.finUI?.meta()?.edge_kinds || ["공급", "경쟁", "파트너", "합작", "투자"]).map(k => `<option value="${esc(k)}">${esc(k === "파트너" ? "제휴" : k)}</option>`).join("");
    $("dz-relform").addEventListener("submit", relAdd);
  }

  // ---------------------------------------------------------------- v66 기업 찾기 (티커·기업명, 영문·한글, 대소문자 무시)
  // 적는 대로 ① 아래 목록 카드를 바로 거르고 ② 자동완성 목록(보고서가 있는 회사 먼저)을 띄운다. 고르면 그 회사 보고서로.
  let qItems = [], qAt = -1, qTimer = null, qSeq = 0;
  const qnorm = (s) => String(s || "").toLowerCase().replace(/[\s.,&()'\-·]+/g, "");
  function qClose() { $("dz-qlist").hidden = true; $("dz-q").setAttribute("aria-expanded", "false"); qAt = -1; }
  function qPaint() {
    const L = $("dz-qlist");
    L.innerHTML = qItems.length ? qItems.map((c, i) => `<button type="button" role="option" class="dzs-it${i === qAt ? " on" : ""}" aria-selected="${i === qAt}" data-qi="${i}">
        <b>${esc(c.ticker)}</b> <span>${esc(c.name_ko || "")}${c.name_ko && c.name_en ? " · " : ""}<span class="tiny">${esc(c.name_en || "")}</span></span>
        <span class="dzs-tags">${c.dossier ? `<span class="badge ok">보고서</span>` : `<span class="badge">보고서 없음</span>`}${c.holding ? `<span class="badge">보유</span>` : ""}${c.pick ? `<span class="badge">③ ${esc(c.pick)}</span>` : ""}</span></button>`).join("")
      : `<p class="tiny dzs-none">맞는 회사가 없습니다.</p>`;
    L.hidden = false;
    $("dz-q").setAttribute("aria-expanded", "true");
  }
  function qFilterList(q, hits) {   // 목록 카드 바로 거르기 (검색 결과 티커 + 카드 글자)
    const n = qnorm(q), set = new Set((hits || []).map(c => c.ticker));
    let shown = 0;
    for (const b of $("dz-list").querySelectorAll(".dzcard[data-t]")) {
      const ok = !n || set.has(b.dataset.t) || qnorm(b.dataset.t).includes(n) || qnorm(b.querySelector(".dzhead b")?.textContent).includes(n);
      b.hidden = !ok; shown += ok ? 1 : 0;
    }
    if (n) $("dz-info").textContent = `찾은 것 ${shown}곳`;
  }
  async function qRun() {
    const q = $("dz-q").value.trim(), seq = ++qSeq;
    qFilterList(q, []);
    if (!q) { qClose(); return; }
    let d;
    try { d = await api(`/company-search?q=${encodeURIComponent(q)}&limit=12`); } catch (e) { $("dz-qinfo").textContent = e.message; return; }
    if (seq !== qSeq) return;   // 더 새 검색어가 있음
    qItems = d.items; qAt = qItems.length ? 0 : -1;
    qFilterList(q, qItems);
    qPaint();
  }
  function qPick(c) {
    if (!c) return;
    qClose();
    if (c.dossier) { $("dz-q").value = ""; qFilterList("", []); $("dz-qinfo").textContent = `${c.ticker} 보고서를 엽니다`; openDossier(c.ticker); return; }
    $("dz-qinfo").innerHTML = `<b>${esc(c.ticker)}</b>${c.name_ko || c.name_en ? ` (${esc(c.name_ko || c.name_en)})` : ""} 는 아직 기업 보고서가 없습니다 — 채팅에서 “${esc(c.ticker)} 심층 분석해줘”라고 요청하면 생깁니다.`;
  }
  function initSearch() {
    const I = $("dz-q");
    I.addEventListener("input", () => { clearTimeout(qTimer); qTimer = setTimeout(qRun, 120); });
    I.addEventListener("focus", () => { if (I.value.trim() && qItems.length) qPaint(); });
    I.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (!qItems.length) return;
        e.preventDefault();
        qAt = (qAt + (e.key === "ArrowDown" ? 1 : -1) + qItems.length) % qItems.length;
        qPaint();
      } else if (e.key === "Enter") {
        e.preventDefault();
        clearTimeout(qTimer);
        if (qItems.length && $("dz-qlist").hidden === false) qPick(qItems[Math.max(qAt, 0)]);
        else qRun().then(() => qPick(qItems[0]));
      } else if (e.key === "Escape") { qClose(); }
    });
    $("dz-qlist").addEventListener("mousedown", (e) => {   // mousedown: 입력 칸이 blur 되기 전에 고름
      const b = e.target.closest("[data-qi]"); if (!b) return;
      e.preventDefault(); qPick(qItems[+b.dataset.qi]);
    });
    I.addEventListener("blur", () => setTimeout(qClose, 150));
  }

  // v35: 다른 화면(유튜브 장표 카드)에서 그 회사 심층 분석 열기
  window.finMd = (t) => md(t);   // v57: ③ 기업 분석(fin_build.js)도 같은 마크다운 그리기를 씀
  window.finDossier = { open: (t) => { if (!inited) init(); cur = String(t || "").toUpperCase(); curN = null; window.finUI?.setView("dossier"); } };

  document.addEventListener("findossier", () => {
    if (!inited) init();
    if (cur) openDossier(cur, curN); else renderList();
  });
})();
