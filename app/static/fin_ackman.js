// 에크먼 렌즈 (v65, 2026-12-03) — ④ 기업 보고서(심층 분석) · ⑤ 보고서 대결 화면이 함께 쓴다.
// API: GET /api/ackman/analysis/{ticker} · POST /api/ackman/analyze/{ticker}?force= (뒤에서 1~3분, Gemini 4 Neon → 3.1 Pro).
// 의견(Long/Pass/Short)은 '에크먼의 기준으로 보면'이라는 렌즈일 뿐 — 결정은 병철이 화면 버튼으로.
// 색은 한국식: 오른다·Long·Pass(통과) = 빨강 계열(--clay), 내린다·Short·Fail = 파랑 계열(--indigo).
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const G = { Pass: ["통과", "ak-pass"], Watch: ["지켜봄", "ak-watch"], Fail: ["미달", "ak-fail"] };
  const V = { Long: ["Long — 산다면", "ak-pass"], Pass: ["Pass — 지나친다", "ak-watch"], Short: ["Short — 판다면", "ak-fail"] };
  const NOTE = `<p class="tiny">에크먼 렌즈 = 빌 애크먼(퍼싱 스퀘어)의 8대 원칙과 그의 과거 성공·실패 사례(코퍼스)·13F 로 이 종목을 본 것. 매매 결정이 아니라 참고 렌즈입니다 — 결정은 병철이 버튼으로.</p>`;
  const timers = {};

  async function get(t) {
    const r = await fetch(`/api/ackman/analysis/${encodeURIComponent(t)}`);
    if (!r.ok) throw new Error(`에크먼 렌즈를 못 읽음 (${r.status})`);
    return r.json();
  }

  function principleRows(a) {
    return `<table class="ak-tab"><thead><tr><th>원칙</th><th>판정</th><th>이유</th></tr></thead><tbody>${(a.principles || []).map((p) => {
      const [ko, cls] = G[p.grade] || G.Watch;
      return `<tr><td>${esc(p.title)}</td><td><span class="ak-g ${cls}">${ko}</span></td><td>${esc(p.reason)}${(p.corpus_ids || []).length ? ` <span class="tiny">(코퍼스 #${p.corpus_ids.join(", #")})</span>` : ""}</td></tr>`;
    }).join("")}</tbody></table>`;
  }

  function list(title, items, fmt) {
    return items && items.length ? `<h5 class="ak-h">${esc(title)}</h5><ul class="ak-ul">${items.map((x) => `<li>${fmt(x)}</li>`).join("")}</ul>` : "";
  }

  function view(a) {
    const [vk, vcls] = V[a.verdict] || V.Pass;
    const sc = a.score || {};
    return `<div class="ak-head"><span class="ak-verdict ${vcls}">${esc(vk)}</span>
        <span class="tiny">확신 ${a.conviction == null ? "–" : Math.round(a.conviction * 100) + "%"} · 통과 ${sc.Pass ?? 0} · 지켜봄 ${sc.Watch ?? 0} · 미달 ${sc.Fail ?? 0}
        · ${esc(String(a.created_at || "").slice(0, 16))} · ${esc(a.model || "")}${a.usd ? ` ($${Number(a.usd).toFixed(3)})` : ""}</span></div>
      ${a.summary_ko ? `<p class="ak-sum">${esc(a.summary_ko)}</p>` : ""}
      ${a.thesis ? `<p>${esc(a.thesis)}</p>` : ""}
      ${principleRows(a)}
      ${list("핵심 촉매", a.catalysts, (c) => `<b>${esc(c.what)}</b>${c.when ? ` <span class="tiny">(${esc(c.when)})</span>` : ""} — ${esc(c.why)}`)}
      ${list("과거 에크먼 언행 대조", a.ackman_parallels, (p) => `<b>${esc(p.case)}</b>${p.corpus_id ? ` <span class="tiny">#${p.corpus_id}</span>` : ""} — ${esc(p.similarity)} <br><span class="tiny">교훈: ${esc(p.lesson)}</span>`)}
      ${a.ackman_actual ? `<h5 class="ak-h">퍼싱 스퀘어가 실제로 한 일</h5><p>${esc(a.ackman_actual)}</p>` : ""}
      ${list("킬 스위치 — 이렇게 되면 틀린 것 (손절 조건)", a.kill_switch, (k) => `${esc(k.condition)}${k.metric ? ` <span class="tiny">[${esc(k.metric)} ${esc(k.threshold)}]</span>` : ""}`)}
      ${a.valuation_view ? `<h5 class="ak-h">기대 수익률 관점</h5><p>${esc(a.valuation_view)}</p>` : ""}
      ${list("더 필요한 자료", a.data_gaps, (g) => esc(g))}`;
  }

  function poll(el, t, after) {
    clearTimeout(timers[t]);
    timers[t] = setTimeout(async () => {
      try {
        const d = await get(t);
        if (d.running) return poll(el, t, after);
        after(d);
      } catch (e) { el.querySelector(".ak-msg").textContent = e.message; }
    }, 8000);
  }

  function button(el, t, has, after) {
    const b = el.querySelector(".ak-run");
    b?.addEventListener("click", async () => {
      b.disabled = true;
      el.querySelector(".ak-msg").textContent = "에크먼 렌즈로 보는 중… (Gemini 4 Neon, 1~3분)";
      try {
        const r = await fetch(`/api/ackman/analyze/${encodeURIComponent(t)}?force=${has ? "true" : "false"}`, { method: "POST" });
        if (!r.ok) throw new Error(`시작하지 못함 (${r.status})`);
        poll(el, t, after);
      } catch (e) { el.querySelector(".ak-msg").textContent = e.message; b.disabled = false; }
    });
  }

  const bar = (has, running) => `<div class="row"><button type="button" class="mini ak-run" ${running ? "disabled" : ""}>${has ? "에크먼 렌즈 다시 보기" : "에크먼 렌즈로 보기"}</button>
    <span class="tiny ak-msg">${running ? "에크먼 렌즈로 보는 중… (1~3분)" : "Vertex 크레딧(장부 상한 안)으로 Gemini 4 Neon 이 분석합니다 — 24시간 안에는 저장된 결과를 다시 씁니다."}</span></div>`;

  // ④ 기업 보고서
  async function mount(el, ticker) {
    if (!el || !ticker) return;
    el.innerHTML = `<p class="tiny">에크먼 렌즈 읽는 중…</p>`;
    let d;
    try { d = await get(ticker); } catch (e) { el.innerHTML = `<p class="tiny">${esc(e.message)}</p>`; return; }
    const a = d.analysis;
    el.innerHTML = NOTE + bar(!!a, d.running) + (a ? view(a) : `<p class="tiny">아직 이 종목의 에크먼 렌즈가 없습니다.</p>`);
    button(el, ticker, !!a, () => mount(el, ticker));
    if (d.running) poll(el, ticker, () => mount(el, ticker));
  }

  // ⑤ 보고서 대결 — 에크먼 원칙 중 롱 진영과 닿는 것(통과) · 숏 진영과 닿는 것(미달)을 나란히
  async function mountCompare(el, ticker) {
    if (!el || !ticker) return;
    el.innerHTML = `<p class="tiny">에크먼 렌즈 읽는 중…</p>`;
    let d;
    try { d = await get(ticker); } catch (e) { el.innerHTML = `<p class="tiny">${esc(e.message)}</p>`; return; }
    const a = d.analysis;
    if (!a) {
      el.innerHTML = NOTE + bar(false, d.running) + `<p class="tiny">아직 렌즈가 없습니다 — 돌리면 대결의 두 진영 옆에 에크먼의 판정을 놓아 비교합니다.</p>`;
      button(el, ticker, false, () => mountCompare(el, ticker));
      if (d.running) poll(el, ticker, () => mountCompare(el, ticker));
      return;
    }
    const ps = a.principles || [];
    const col = (arr) => arr.length ? `<ul class="ak-ul">${arr.map((p) => `<li><b>${esc(p.title)}</b> — ${esc(p.reason)}</li>`).join("")}</ul>` : `<p class="tiny">없음</p>`;
    const [vk, vcls] = V[a.verdict] || V.Pass;
    el.innerHTML = NOTE + bar(true, d.running) + `<div class="ak-head"><span class="ak-verdict ${vcls}">에크먼 렌즈: ${esc(vk)}</span>
        <span class="tiny">${esc(String(a.created_at || "").slice(0, 16))} · ${esc(a.model || "")}</span></div>
      <div class="dl-vs"><section class="dl-col g"><h5 class="dl-h g">롱 진영 편 — 에크먼 원칙 통과 ${ps.filter((p) => p.grade === "Pass").length}</h5>${col(ps.filter((p) => p.grade === "Pass"))}</section>
        <section class="dl-col b"><h5 class="dl-h b">숏 진영 편 — 에크먼 원칙 미달 ${ps.filter((p) => p.grade === "Fail").length}</h5>${col(ps.filter((p) => p.grade === "Fail"))}</section></div>
      ${ps.some((p) => p.grade === "Watch") ? `<details><summary class="tiny">지켜볼 원칙 ${ps.filter((p) => p.grade === "Watch").length}개</summary>${col(ps.filter((p) => p.grade === "Watch"))}</details>` : ""}
      ${list("킬 스위치", a.kill_switch, (k) => esc(k.condition))}
      ${list("과거 에크먼 사례와 닮은 점", a.ackman_parallels, (p) => `<b>${esc(p.case)}</b> — ${esc(p.lesson)}`)}
      <p class="tiny">에크먼 렌즈는 대결 글(LLM)에 넣지 않았습니다 — 두 진영 논지 옆에 놓고 비교해 보는 자료입니다.</p>`;
    button(el, ticker, true, () => mountCompare(el, ticker));
    if (d.running) poll(el, ticker, () => mountCompare(el, ticker));
  }

  window.finAckman = { mount, mountCompare };
})();
