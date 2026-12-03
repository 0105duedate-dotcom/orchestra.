// 에크먼 렌즈 (v65, 2026-12-03) — ④ 기업 보고서(심층 분석) · ⑤ 보고서 대결 · ③ 퍼싱 스퀘어(v66) 화면이 함께 쓴다.
// API: GET /api/ackman/analysis/{ticker} · POST /api/ackman/analyze/{ticker}?force= (뒤에서 1~3분, Gemini 4 Neon → 3.1 Pro).
// 의견(Long/Pass/Short)은 '에크먼의 기준으로 보면'이라는 렌즈일 뿐 — 결정은 병철이 화면 버튼으로.
// 색은 한국식: 오른다·Long·Pass(통과) = 빨강 계열(--clay), 내린다·Short·Fail = 파랑 계열(--indigo).
// v66 (2026-12-04 '에크먼 렌즈를 펼친 뒤 3초쯤 뒤 저절로 접힘'): 화면이 다시 그려져도(5초 새로고침·자료 받기 끝·명암 바꾸기)
//   ① 받은 내용이 같으면 DOM 을 건드리지 않고(keepUI) ② 칸(<details data-akk>)의 열림은 이 브라우저에 기억해 되살린다.
//   분석이 끝나면 'finackman' 이벤트 → 같은 종목을 띄운 다른 화면(④·⑤·③)도 함께 새로 그림.
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const G = { Pass: ["통과", "ak-pass"], Watch: ["지켜봄", "ak-watch"], Fail: ["미달", "ak-fail"] };
  const V = { Long: ["Long — 산다면", "ak-pass"], Pass: ["Pass — 지나친다", "ak-watch"], Short: ["Short — 판다면", "ak-fail"] };
  const NOTE = `<p class="tiny">에크먼 렌즈 = 빌 애크먼(퍼싱 스퀘어)의 8대 원칙과 그의 과거 성공·실패 사례(코퍼스)·13F 로 이 종목을 본 것. 매매 결정이 아니라 참고 렌즈입니다 — 결정은 병철이 버튼으로.</p>`;

  // ---- 열린 칸 기억 (닫기 버튼을 누르기 전까지 열린 채로)
  const OPEN_KEY = "orchestra.ackman.open";
  let openMem = {};
  try { openMem = JSON.parse(localStorage.getItem(OPEN_KEY) || "{}") || {}; } catch (e) { openMem = {}; }
  const isOpen = (k, dflt) => (k in openMem ? !!openMem[k] : dflt);
  function remember(k, open) {
    openMem[k] = open ? 1 : 0;
    const ks = Object.keys(openMem); if (ks.length > 300) for (const x of ks.slice(0, ks.length - 300)) delete openMem[x];
    try { localStorage.setItem(OPEN_KEY, JSON.stringify(openMem)); } catch (e) { /* 저장 못 해도 이번 화면에선 유지 */ }
  }
  // 칸 하나: data-akk = 화면:종목:이름 — 열고 닫을 때마다 기억
  const fold = (key, title, body, dflt = true) => body ? `<details class="ak-fold" data-akk="${esc(key)}"${isOpen(key, dflt) ? " open" : ""}><summary class="ak-h">${esc(title)}</summary>${body}</details>` : "";

  function paint(el, html) {
    const changed = window.keepUI ? window.keepUI(el, html) : (el.innerHTML !== html && ((el.innerHTML = html), true));
    for (const d of el.querySelectorAll("details[data-akk]")) {
      if (d.open !== isOpen(d.dataset.akk, d.open)) d.open = isOpen(d.dataset.akk, d.open);
      if (!d._akBound) { d._akBound = true; d.addEventListener("toggle", () => remember(d.dataset.akk, d.open)); }
    }
    return changed;
  }

  // ---- 같은 종목을 띄운 화면들 (분석이 끝나면 함께 새로)
  const mounts = new Map();   // el → {ticker, redraw}
  document.addEventListener("finackman", (e) => {
    const t = e.detail?.ticker;
    for (const [el, m] of [...mounts]) {
      if (!el.isConnected) { mounts.delete(el); continue; }
      if (m.ticker === t && e.detail?.from !== el) m.redraw();
    }
  });
  const announce = (t, from) => document.dispatchEvent(new CustomEvent("finackman", { detail: { ticker: t, from } }));

  async function get(t) {
    const r = await fetch(`/api/ackman/analysis/${encodeURIComponent(t)}`);
    if (!r.ok) throw new Error(`에크먼 렌즈를 못 읽음 (${r.status})`);
    return r.json();
  }

  function principleRows(a) {
    return `<table class="ak-tab" data-nofold><thead><tr><th>원칙</th><th>판정</th><th>이유</th></tr></thead><tbody>${(a.principles || []).map((p) => {
      const [ko, cls] = G[p.grade] || G.Watch;
      return `<tr><td>${esc(p.title)}</td><td><span class="ak-g ${cls}">${ko}</span></td><td>${esc(p.reason)}${(p.corpus_ids || []).length ? ` <span class="tiny">(코퍼스 #${p.corpus_ids.join(", #")})</span>` : ""}</td></tr>`;
    }).join("")}</tbody></table>`;
  }

  function ul(items, fmt) {
    return items && items.length ? `<ul class="ak-ul">${items.map((x) => `<li>${fmt(x)}</li>`).join("")}</ul>` : "";
  }

  function view(a, ns) {
    const [vk, vcls] = V[a.verdict] || V.Pass;
    const sc = a.score || {};
    return `<div class="ak-head"><span class="ak-verdict ${vcls}">${esc(vk)}</span>
        <span class="tiny">확신 ${a.conviction == null ? "–" : Math.round(a.conviction * 100) + "%"} · 통과 ${sc.Pass ?? 0} · 지켜봄 ${sc.Watch ?? 0} · 미달 ${sc.Fail ?? 0}
        · ${esc(String(a.created_at || "").slice(0, 16))} · ${esc(a.model || "")}${a.usd ? ` ($${Number(a.usd).toFixed(3)})` : ""}</span></div>
      ${a.summary_ko ? `<p class="ak-sum">${esc(a.summary_ko)}</p>` : ""}
      ${a.thesis ? `<p>${esc(a.thesis)}</p>` : ""}
      ${fold(`${ns}:principles`, "퍼싱 스퀘어 8대 원칙 채점", principleRows(a))}
      ${fold(`${ns}:catalysts`, "핵심 촉매", ul(a.catalysts, (c) => `<b>${esc(c.what)}</b>${c.when ? ` <span class="tiny">(${esc(c.when)})</span>` : ""} — ${esc(c.why)}`))}
      ${fold(`${ns}:parallels`, "과거 에크먼 언행 대조", ul(a.ackman_parallels, (p) => `<b>${esc(p.case)}</b>${p.corpus_id ? ` <span class="tiny">#${p.corpus_id}</span>` : ""} — ${esc(p.similarity)} <br><span class="tiny">교훈: ${esc(p.lesson)}</span>`))}
      ${fold(`${ns}:actual`, "퍼싱 스퀘어가 실제로 한 일", a.ackman_actual ? `<p>${esc(a.ackman_actual)}</p>` : "")}
      ${fold(`${ns}:kill`, "킬 스위치 — 이렇게 되면 틀린 것 (손절 조건)", ul(a.kill_switch, (k) => `${esc(k.condition)}${k.metric ? ` <span class="tiny">[${esc(k.metric)} ${esc(k.threshold)}]</span>` : ""}`))}
      ${fold(`${ns}:val`, "기대 수익률 관점", a.valuation_view ? `<p>${esc(a.valuation_view)}</p>` : "")}
      ${fold(`${ns}:gaps`, "더 필요한 자료", ul(a.data_gaps, (g) => esc(g)), false)}`;
  }

  function poll(el, t, after) {
    clearTimeout(el._akTimer);
    el._akTimer = setTimeout(async () => {
      el._akTimer = null;
      try {
        const d = await get(t);
        if (mounts.get(el)?.ticker !== t) return;   // 그사이 다른 종목으로 바뀜
        if (d.running) return poll(el, t, after);
        after(d);
        announce(t, el);
      } catch (e) { const m = el.querySelector(".ak-msg"); if (m) m.textContent = e.message; }
    }, 8000);
  }

  // 버튼은 매번 새로 그려질 수 있으므로 위임(el 에 한 번만)으로 받는다
  function bindRun(el) {
    if (el._akRunBound) return;
    el._akRunBound = true;
    el.addEventListener("click", async (e) => {
      const b = e.target.closest(".ak-run"); if (!b || !el.contains(b)) return;
      const m = mounts.get(el); if (!m) return;
      b.disabled = true;
      const msg = el.querySelector(".ak-msg");
      if (msg) msg.textContent = "에크먼 렌즈로 보는 중… (Gemini 4 Neon, 1~3분)";
      try {
        const r = await fetch(`/api/ackman/analyze/${encodeURIComponent(m.ticker)}?force=${b.dataset.has === "1" ? "true" : "false"}`, { method: "POST" });
        if (!r.ok) throw new Error(`시작하지 못함 (${r.status})`);
        poll(el, m.ticker, () => m.redraw());
      } catch (err) { if (msg) msg.textContent = err.message; b.disabled = false; }
    });
  }

  const bar = (has, running) => `<div class="row"><button type="button" class="mini ak-run" data-has="${has ? 1 : 0}" ${running ? "disabled" : ""}>${has ? "에크먼 렌즈 다시 보기" : "에크먼 렌즈로 보기"}</button>
    <span class="tiny ak-msg">${running ? "에크먼 렌즈로 보는 중… (1~3분)" : "Vertex 크레딧(장부 상한 안)으로 Gemini 4 Neon 이 분석합니다 — 24시간 안에는 저장된 결과를 다시 씁니다."}</span></div>`;

  // 공통 그리기: 처음(또는 종목이 바뀔 때)만 '읽는 중'을 보이고, 새로고침 때는 받은 뒤 바뀐 부분만
  async function render(el, ticker, ns, body) {
    if (!el || !ticker) return;
    const fresh = mounts.get(el)?.ticker !== ticker;
    if (fresh) { clearTimeout(el._akTimer); el._akTimer = null; }   // 앞 종목의 기다림은 그만
    mounts.set(el, { ticker, redraw: () => render(el, ticker, ns, body) });
    bindRun(el);
    if (fresh) paint(el, `<p class="tiny">에크먼 렌즈 읽는 중…</p>`);
    let d;
    try { d = await get(ticker); } catch (e) { paint(el, `<p class="tiny">${esc(e.message)}</p>`); return; }
    if (mounts.get(el)?.ticker !== ticker) return;   // 그사이 다른 종목으로 바뀜
    paint(el, body(d, `${ns}:${ticker}`));
    if (d.running && !el._akTimer) poll(el, ticker, () => render(el, ticker, ns, body));
    if (!d.running) { clearTimeout(el._akTimer); el._akTimer = null; }
  }

  // ④ 기업 보고서
  function mount(el, ticker) {
    return render(el, ticker, "dz", (d, ns) => {
      const a = d.analysis;
      return NOTE + bar(!!a, d.running) + (a ? view(a, ns) : `<p class="tiny">아직 이 종목의 에크먼 렌즈가 없습니다.</p>`);
    });
  }

  // ⑤ 보고서 대결 — 에크먼 원칙 중 롱 진영과 닿는 것(통과) · 숏 진영과 닿는 것(미달)을 나란히
  function mountCompare(el, ticker) {
    return render(el, ticker, "dl", (d, ns) => {
      const a = d.analysis;
      if (!a) return NOTE + bar(false, d.running) + `<p class="tiny">아직 렌즈가 없습니다 — 돌리면 대결의 두 진영 옆에 에크먼의 판정을 놓아 비교합니다.</p>`;
      const ps = a.principles || [];
      const col = (arr) => arr.length ? `<ul class="ak-ul">${arr.map((p) => `<li><b>${esc(p.title)}</b> — ${esc(p.reason)}</li>`).join("")}</ul>` : `<p class="tiny">없음</p>`;
      const [vk, vcls] = V[a.verdict] || V.Pass;
      return NOTE + bar(true, d.running) + `<div class="ak-head"><span class="ak-verdict ${vcls}">에크먼 렌즈: ${esc(vk)}</span>
          <span class="tiny">${esc(String(a.created_at || "").slice(0, 16))} · ${esc(a.model || "")}</span></div>
        <div class="dl-vs"><section class="dl-col g"><h5 class="dl-h g">롱 진영 편 — 에크먼 원칙 통과 ${ps.filter((p) => p.grade === "Pass").length}</h5>${col(ps.filter((p) => p.grade === "Pass"))}</section>
          <section class="dl-col b"><h5 class="dl-h b">숏 진영 편 — 에크먼 원칙 미달 ${ps.filter((p) => p.grade === "Fail").length}</h5>${col(ps.filter((p) => p.grade === "Fail"))}</section></div>
        ${ps.some((p) => p.grade === "Watch") ? fold(`${ns}:watch`, `지켜볼 원칙 ${ps.filter((p) => p.grade === "Watch").length}개`, col(ps.filter((p) => p.grade === "Watch")), false) : ""}
        ${fold(`${ns}:kill`, "킬 스위치", ul(a.kill_switch, (k) => esc(k.condition)))}
        ${fold(`${ns}:parallels`, "과거 에크먼 사례와 닮은 점", ul(a.ackman_parallels, (p) => `<b>${esc(p.case)}</b> — ${esc(p.lesson)}`))}
        <p class="tiny">에크먼 렌즈는 대결 글(LLM)에 넣지 않았습니다 — 두 진영 논지 옆에 놓고 비교해 보는 자료입니다.</p>`;
    });
  }

  // ③ 퍼싱 스퀘어 (v66) — 한 종목 전용 뷰: 렌즈 전체 + 퍼싱의 실제 13F·13D 기록
  function mountPershing(el, ticker) {
    return render(el, ticker, "ps", (d, ns) => {
      const a = d.analysis;
      const head = `<p class="tiny">빌 애크먼의 시선 — 퍼싱 스퀘어 8대 원칙(단순·예측가능성 · 잉여현금흐름 · 시장 지배력 · 진입장벽 · 외부변수 저노출 · 재무건전성 · 경영진·지배구조 · 밸류에이션)을 통과/지켜봄/미달로 채점하고, 최종 의견 Long/Pass/Short · 핵심 촉매 · 과거 에크먼 언행 대조 · 킬 스위치를 냅니다. 참고 렌즈일 뿐 결정은 병철이 버튼으로.</p>`;
      return head + bar(!!a, d.running) + (a ? view(a, ns)
        : `<div class="panel empty"><b>아직 이 종목의 에크먼 분석이 없습니다.</b> 위 [에크먼 렌즈로 보기]를 누르면 바로 분석합니다 (1~3분, Vertex 크레딧 장부 상한 안).</div>`)
        + `<div class="ak-13f" data-ak13f="${esc(d.ticker)}"></div>`;
    }).then(() => fill13f(el, ticker));
  }

  const CH = { new: "신규", increase: "증액", decrease: "감액", same: "유지", exit: "전량 매도", "13d": "13D 공시", "13d_amend": "13D 정정" };
  async function fill13f(el, t) {
    const box = el.querySelector(`[data-ak13f="${CSS.escape(t)}"]`); if (!box) return;
    let rows = [];
    try { rows = (await fetch(`/api/ackman/13f?ticker=${encodeURIComponent(t)}&limit=12`).then(r => r.ok ? r.json() : { rows: [] })).rows || []; } catch (e) { rows = []; }
    const html = rows.length ? `<details class="ak-fold" data-akk="ps:${esc(t)}:13f"${isOpen(`ps:${t}:13f`, true) ? " open" : ""}><summary class="ak-h">퍼싱 스퀘어의 실제 공시 — 13F · 13D (SEC)</summary>
        <div class="tscroll"><table class="ak-tab" data-nofold><thead><tr><th>분기·공시일</th><th>종류</th><th>변화</th><th>비중</th><th>평가액</th></tr></thead><tbody>${rows.map(r => `<tr>
          <td>${esc(r.period || r.filed_at || "")}</td><td>${esc(r.filing_type)}${r.put_call ? ` ${esc(r.put_call)}` : ""}</td>
          <td>${esc(CH[r.change] || r.change || "–")}${r.change_pct != null && r.change !== "exit" ? ` <span class="tiny">${r.change_pct > 0 ? "+" : ""}${Number(r.change_pct).toFixed(1)}%</span>` : ""}${r.percent_of_class != null ? ` <span class="tiny">지분 ${r.percent_of_class}%</span>` : ""}</td>
          <td>${r.weight != null ? (r.weight * 100).toFixed(1) + "%" : "–"}</td><td>${r.value_usd ? "$" + (r.value_usd / 1e9).toFixed(2) + "B" : "–"}</td></tr>`).join("")}</tbody></table></div></details>`
      : `<p class="tiny">퍼싱 스퀘어의 13F·13D 기록에 이 종목이 없습니다 (최근 8분기 기준).</p>`;
    paint(box, html);
  }

  window.finAckman = { mount, mountCompare, mountPershing };
})();
