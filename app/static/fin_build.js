// 금융 탭 ③ 기업 분석 · 포트폴리오 구성 (v57, 병철 2026-11-25 '금융 탭 새로 구축하자').
// 서버 app/modules/finance/build.py · API /api/finance/build/*.
//   기업 분석   1단계 종목 선택(해자 · 패러다임 시나리오 · 장기 호재·악재 · 배당·재무구조 · 업황) → 2단계 합리적 기대 수익(배수 × 이익 × 기간, 지수와 비교)
//   포트폴리오 구성 1단계 기간(3·6·9·12·24개월)별 상관 → 2단계 전제와 비중 조절 검토 신호
// 결정(매수 결정·보류·뺌)은 이 화면의 버튼에서만 — 근거 필수, 기억 저장소에 병철의 '결정'으로 남는다.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const md = (t) => window.finMd ? window.finMd(t) : String(t || "").split(/\n+/).map(x => `<p>${esc(x)}</p>`).join("");
  const num = (v, d = 1) => v == null || v === "" ? "–" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d });
  const sgn = (v, u = "%") => v == null ? "–" : `${v > 0 ? "+" : ""}${Number(v).toFixed(1)}${u}`;
  const B = (v) => v == null ? "–" : `$${(v / 1e9).toLocaleString(undefined, { maximumFractionDigits: Math.abs(v) >= 1e10 ? 1 : 2 })}B`;
  const cls = (v) => v == null ? "" : v > 0 ? "up" : v < 0 ? "down" : "";

  let inited = false, meta = null, tab = "pick", list = [], cur = null, det = null, facts = null, anc = null, idxRef = null, poll = null, prevTimer = null;

  async function api(path, opts = {}) {
    const r = await fetch(`/api/finance${path}`, {
      method: opts.method || "GET", headers: opts.body ? { "Content-Type": "application/json" } : {},
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    if (r.status === 204) return null;
    const b = await r.json().catch(() => null);
    if (!r.ok) {
      const d = b?.detail;
      throw new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map(x => `${x.loc?.at(-1)}: ${x.msg}`).join(" · ") : `오류 ${r.status}`);
    }
    return b;
  }

  // ---------------------------------------------------------------- 뼈대
  function shell() {
    $("fv-build").innerHTML = `
      <div class="panel bd-top">
        <div class="row">
          <span class="seg pseg" id="bd-tabs" role="group" aria-label="기업 분석 또는 포트폴리오 구성">
            <button type="button" data-t="pick" aria-pressed="true">기업 분석</button><button type="button" data-t="pf" aria-pressed="false">포트폴리오 구성</button><button type="button" data-t="ps" aria-pressed="false" title="빌 애크먼의 시선 — 퍼싱 스퀘어 8대 원칙 채점 (v66)">퍼싱 스퀘어</button><button type="button" data-t="cs" aria-pressed="false" title="유명 투자자 포지션 — Short ← 0 → Long (v66)">컨센서스</button>
          </span>
          <span id="bd-sig" class="tiny" style="margin-left:auto"></span>
        </div>
      </div>
      <div id="bd-pick"></div>
      <div id="bd-pf" hidden></div>
      <div id="bd-ps" hidden></div>
      <div id="bd-cs" hidden></div>`;
    $("bd-tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-t]"); if (b) setTab(b.dataset.t); });
    $("bd-sig").addEventListener("click", (e) => { if (e.target.closest("[data-gosig]")) { setTab("pf"); setTimeout(() => $("bd-pfnav") && pfSub("prem"), 300); } });
  }

  function setTab(t) {
    tab = t;
    for (const b of $("bd-tabs").querySelectorAll("[data-t]")) b.setAttribute("aria-pressed", b.dataset.t === t);
    $("bd-pick").hidden = t !== "pick";
    $("bd-pf").hidden = t !== "pf";
    $("bd-ps").hidden = t !== "ps";
    $("bd-cs").hidden = t !== "cs";
    if (t === "pick") renderPick(); else if (t === "pf") renderPf(); else window.finLensTabs?.render(t, cur);
  }

  async function loadSignals() {
    try {
      const s = await api("/build/signals?drift=false");
      const cnt = (l) => s.signals.filter(x => x.level === l).length;
      const strong = cnt("강"), weak = cnt("약"), due = cnt("확인");
      $("bd-sig").innerHTML = s.signals.length
        ? `<button type="button" class="mini bd-sigbtn" data-gosig>비중 조절 검토 신호 <b class="bd-st 깨짐">강 ${strong}</b> <b class="bd-st 약화">약 ${weak}</b>${due ? ` <b class="bd-st 확인">확인 ${due}</b>` : ""}</button>`
        : `<span class="tiny">비중 조절 검토 신호 없음${s.check?.at ? ` · 숫자 전제 확인 ${esc(s.check.at.slice(5, 16))}` : ""}</span>`;
      return s;
    } catch (e) { $("bd-sig").textContent = e.message; }
  }

  // ---------------------------------------------------------------- 기업 분석: 목록
  async function renderPick() {
    const box = $("bd-pick");
    if (!box.dataset.ready) {
      box.innerHTML = `
        <div id="bd-flowbox"></div>
        <div class="bd-layout">
          <div class="panel bd-listpanel">
            <div class="row"><b class="ptitle">고르는 중인 종목</b></div>
            <form class="row bd-add" id="bd-addform">
              <input id="bd-addt" placeholder="티커 또는 기업 이름 (NVDA · 엔비디아)" maxlength="60" style="width:200px" list="bd-addlist" autocomplete="off" required>
              <datalist id="bd-addlist"></datalist>
              <input id="bd-addn" placeholder="왜 관심이 생겼나 (선택)" maxlength="400" style="flex:1;min-width:120px">
              <button type="submit" class="send">더하기</button>
            </form>
            <div class="row bd-addorder tiny">
              <label title="더하자마자 이 종목만 4일 분석 일정을 엽니다"><input type="checkbox" id="bd-addo" checked> 더하고 바로 4일 분석 주문</label>
              <input type="date" id="bd-addd" title="시작일 (오늘이면 지금부터)">
            </div>
            <div id="bd-adderr" class="error"></div>
            <div id="bd-addcands"></div>
            <div id="bd-orderall"></div>
            <div id="bd-list"></div>
            <p class="tiny" style="margin-top:10px">점 여섯 개 = 1단계 관점(해자 · 패러다임 · 호재·악재 · 배당·재무 · 업황 · 이해관계·지정학) 중 채운 것. 오른쪽 숫자 = 2단계 기대 수익(지수 대비).</p>
          </div>
          <div id="bd-detail" class="bd-detail"><div class="panel empty"><b>왼쪽에서 종목을 고르세요.</b>종목을 더하면 다섯 관점으로 분석하고, 기대 수익을 세운 뒤, [결정]으로 매수 기간(3·6·9·12·24개월)을 정합니다.</div></div>
        </div>`;
      box.dataset.ready = "1";
      $("bd-addform").addEventListener("submit", addPick);
      $("bd-addd").value = today(); $("bd-addd").min = today();
      $("bd-addt").addEventListener("input", suggest);
      $("bd-addcands").addEventListener("click", (e) => { const b = e.target.closest("[data-cand]"); if (b) addResolved(b.dataset.cand); });
      $("bd-flowbox").addEventListener("click", flowClick);
      $("bd-list").addEventListener("click", (e) => {
        const o = e.target.closest("[data-order1]");
        if (o) { e.stopPropagation(); orderOne(o.dataset.order1); return; }
        const b = e.target.closest("[data-pick]"); if (b) openPick(b.dataset.pick);
      });
      $("bd-orderall").addEventListener("click", orderAll);
    }
    await loadList();
    if (cur) openPick(cur, true);
  }

  async function loadList() {
    try { list = (await api("/build/picks")).picks; } catch (e) { $("bd-list").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    const keys = meta.steps.filter(s => s.group === "s1").map(s => s.key);
    $("bd-list").innerHTML = list.length ? list.map(p => `
      <button type="button" class="bd-item${p.ticker === cur ? " on" : ""}" data-pick="${esc(p.ticker)}">
        <span class="bd-it1"><b>${esc(p.ticker)}</b> <span class="tiny">${esc(p.name)}</span></span>
        <span class="bd-it2">
          <span class="badge bd-stage s${esc(p.stage.replace(" ", ""))}">${esc(p.stage)}${p.stage === "매수 결정" && p.horizon ? ` · ${p.horizon}개월` : ""}</span>
          <span class="bd-dots">${keys.map(k => `<i class="${p.steps_done.includes(k) ? "on" : ""}"></i>`).join("")}</span>
          ${p.plan && p.plan.state === "진행" ? (p.plan.days[0] && p.plan.days[0].date > today()
            ? `<span class="tiny bd-reserved" title="4일 분석 예약">예약 ${esc(p.plan.days[0].date.slice(5).replace("-", "/"))}</span>`
            : `<span class="tiny" title="4일 일정">일정 ${p.plan.done}/${p.plan.total}</span>`) : ""}
          ${!p.plan && p.stage === "분석 중" ? `<span class="tiny bd-waitorder bd-order1" data-order1="${esc(p.ticker)}" role="button" title="누르면 이 종목만 오늘부터 4일 분석 일정을 엽니다">▶ 4일 분석 주문</span>` : ""}
          ${p.expected != null ? `<span class="tiny ${cls(p.excess)}" title="기대 수익 (지수 대비)">${sgn(p.expected)} <small>(${sgn(p.excess, "%p")})</small></span>` : ""}
          ${p.weak ? `<span class="bd-st 약화" title="약화·깨짐 전제">⚠${p.weak}</span>` : ""}
        </span>
      </button>`).join("") : `<p class="tiny">아직 없습니다. 위에 티커나 기업 이름을 적어 더하세요.</p>`;
    const wait = list.filter(p => !p.plan && p.stage === "분석 중");
    $("bd-orderall").innerHTML = wait.length ? `<div class="row bd-orderrow">
        <span class="tiny">주문 기다리는 종목 <b>${wait.length}</b> (${wait.map(p => esc(p.ticker)).join(" · ")})</span>
        <input type="date" id="bd-orderall-d" value="${today()}" min="${today()}" title="시작일 (오늘이면 지금부터)">
        <button type="button" class="send" data-orderall>모두 4일 분석 주문</button></div>` : "";
  }

  // v57.4 (병철 2026-11-27 '내가 주문을 하면 그때부터 쭉 4일 분량으로') — 주문한 종목만 4일 일정이 열린다
  function today() {
    const d = new Date(Date.now() + 9 * 3600 * 1000);   // 한국 날짜
    return d.toISOString().slice(0, 10);
  }
  async function orderAll(e) {
    if (!e.target.closest("[data-orderall]")) return;
    const start = $("bd-orderall-d").value || null;
    try {
      const r = await api("/build/order", { method: "POST", body: { start } });
      if (r.errors && r.errors.length) alert(r.errors.map(x => `${x.ticker}: ${x.error}`).join("\n"));
      await loadList(); if (cur) openPick(cur, true);
    } catch (er) { alert(er.message); }
  }

  // v69 (병철 2026-12-04 '개별로 4일 계획 · 티커가 아니라 기업이름으로 써도 등록')
  async function orderOne(t) {
    try {
      await api(`/build/picks/${encodeURIComponent(t)}/order`, { method: "POST", body: { start: null } });
      cur = t; await loadList(); openPick(t, true);
    } catch (er) { alert(er.message); }
  }

  let sugT = null;
  function suggest() {
    clearTimeout(sugT);
    const q = $("bd-addt").value.trim();
    if (q.length < 1) { $("bd-addlist").innerHTML = ""; return; }
    sugT = setTimeout(async () => {
      try {
        const items = (await api(`/company-search?q=${encodeURIComponent(q)}&limit=8`)).items || [];
        $("bd-addlist").innerHTML = items.map(c => `<option value="${esc(c.ticker)}">${esc([c.name_ko, c.name_en].filter(Boolean).join(" · ") || c.ticker)}</option>`).join("");
      } catch (_) { /* 자동완성은 없어도 등록은 됨 */ }
    }, 200);
  }

  async function addResolved(t) {
    $("bd-adderr").textContent = ""; $("bd-addcands").innerHTML = "";
    try {
      const p = await api("/build/picks", { method: "POST", body: {
        ticker: t, note: $("bd-addn").value.trim() || null,
        order: $("bd-addo").checked, start: $("bd-addd").value || null } });
      $("bd-addt").value = ""; $("bd-addn").value = ""; $("bd-addlist").innerHTML = "";
      cur = p.ticker;
      await loadList();
      openPick(p.ticker);
    } catch (er) { $("bd-adderr").textContent = er.message; await loadList(); }
  }

  async function addPick(e) {
    e.preventDefault();
    $("bd-adderr").textContent = ""; $("bd-addcands").innerHTML = "";
    const q = $("bd-addt").value.trim();
    if (!q) return;
    let r;
    try { r = await api(`/build/resolve?q=${encodeURIComponent(q)}`); } catch (er) { $("bd-adderr").textContent = er.message; return; }
    if (r.ticker) return addResolved(r.ticker);
    if (r.candidates && r.candidates.length) {
      $("bd-addcands").innerHTML = `<div class="row tiny bd-cands">'${esc(q)}' 후보가 여럿입니다 — 고르세요:
        ${r.candidates.map(c => `<button type="button" class="mini" data-cand="${esc(c.ticker)}">${esc(c.name)} <small>${esc(c.ticker)}</small></button>`).join("")}</div>`;
      return;
    }
    $("bd-adderr").textContent = `'${q}' 는 상장 종목에서 찾지 못했습니다 — 비상장 회사(예: Anthropic·OpenAI)는 주가·재무가 없어 기업 분석에 넣을 수 없습니다. 상장 회사라면 정확한 이름이나 티커(미국 예 NVDA, 국내 6자리 예 005930)로 적어 주세요`;
  }

  // ---------------------------------------------------------------- 기업 분석: 한 종목
  async function openPick(t, keep = false) {
    if (t !== cur) { sec = null; s1sub = null; }
    cur = t;
    for (const b of document.querySelectorAll("#bd-list .bd-item")) b.classList.toggle("on", b.dataset.pick === t);
    if (!keep) $("bd-detail").innerHTML = `<div class="panel"><p class="tiny">불러오는 중…</p></div>`;
    try {
      [det, facts] = await Promise.all([api(`/build/picks/${encodeURIComponent(t)}`), api(`/build/picks/${encodeURIComponent(t)}/facts`).catch(() => null)]);
    } catch (e) { $("bd-detail").innerHTML = `<div class="panel"><p class="error">${esc(e.message)}</p></div>`; return; }
    drawDetail();
    loadAnchors(false);
    clearTimeout(poll);
    if (det.draft?.running) poll = setTimeout(() => cur === t && openPick(t, true), 5000);
  }

  // v57.2 (병철 2026-11-25 '페이지가 너무 세로로 길어. 각 단계마다 끊어서 너무 스크롤해서 내려가지 않도록'):
  // 흐름도의 칸 = 탭. 한 번에 한 단계(sec)만 보인다. 1단계는 관점마다, 2단계는 개념·배수 기준·전문가·계산마다 하위 탭.
  let sec = null, s1sub = null, s2sub = "calc";
  const SECS = { add: "plan", s1: "s1", s2: "s2", dec: "dec", prem: "prem" };

  function drawDetail() {
    const p = det, f = facts || {};
    const dv = f.dividend || {};
    const s1 = p.steps.filter(x => x.group === "s1"), ex = p.steps.find(x => x.key === "experts");
    if (!s1sub || !s1.some(x => x.key === s1sub)) s1sub = (s1.find(x => !x.body) || s1[0]).key;
    $("bd-detail").innerHTML = `
      <div class="panel bd-head">
        <div class="row">
          <b class="ptitle bd-name">${esc(p.ticker)} · ${esc(p.name)}</b>
          <span class="badge bd-stage s${esc(p.stage.replace(" ", ""))}">${esc(p.stage)}${p.stage === "매수 결정" && p.horizon ? ` · ${p.horizon}개월` : ""}${p.weight ? ` · 계획 비중 ${num(p.weight)}%` : ""}</span>
          ${f.sector ? `<span class="tiny">${esc(f.sector)}${f.sub_industry ? ` · ${esc(f.sub_industry)}` : ""}</span>` : ""}
          ${dv.price ? `<span class="tiny">종가 ${num(dv.price, 2)} (${esc((dv.price_date || "").slice(5))})</span>` : ""}
          <span class="row" style="margin-left:auto;gap:6px">
            <button type="button" class="mini" id="bd-todz" title="④ 기업 보고서(심층 분석)로">④ 보고서${p.dossier ? "" : " (없음)"}</button>
            <button type="button" class="mini" id="bd-toduel" title="⑤ 보고서 대결로">⑤ 대결</button>
            <button type="button" class="mini" id="bd-del" title="목록에서 지움 (전제도 거둠)">목록에서 지우기</button>
          </span>
        </div>
        ${p.note ? `<p class="tiny" style="margin:4px 0 0">관심 이유 — ${esc(p.note)}</p>` : ""}
        <div class="bd-link" id="bd-link" data-t="${esc(p.ticker)}"></div>
      </div>

      <div class="panel bd-sec" data-sec="plan" hidden>${planHtml(p)}</div>

      <div class="panel bd-sec" data-sec="s1" id="bd-s1" hidden>
        <div class="row"><b class="ptitle">1단계 · 종목 선택</b>
          <span class="tiny">${s1.filter(x => x.body).length}/${s1.length} 채움 · 깊은 분석은 4일 일정이 매일 이어 씀(종목 병렬)</span>
          <button type="button" class="mini" id="bd-draft" style="margin-left:auto" title="④ 기업 보고서 · 검증된 발언 · 뉴스 · 숫자만으로 빈 칸의 초안 (웹 검색 없음)">${p.draft?.running ? "초안 쓰는 중…" : "있는 자료로 빈 칸 초안"}</button>
        </div>
        ${p.draft?.error ? `<p class="error">초안 실패: ${esc(p.draft.error)}</p>` : ""}
        <div class="bd-subnav" id="bd-s1nav">${s1.map(x => `<button type="button" data-s1="${x.key}" aria-pressed="${x.key === s1sub}"><i class="${x.body ? "on" : ""}"></i>${esc(shortTitle(x))}</button>`).join("")}</div>
        <div id="bd-steps">${s1.map(x => stepCard(x, x.key !== s1sub)).join("")}</div>
      </div>

      <div class="panel bd-sec" data-sec="s2" id="bd-exp" hidden>${expectShell(ex)}</div>

      <div class="panel bd-sec" data-sec="dec" hidden>
        <div class="row"><b class="ptitle">결정</b><span class="tiny">매수 결정 · 보류 · 뺌 — 근거와 함께 기억 저장소에 병철의 '결정'으로 남고, 매수 결정한 종목만 '포트폴리오 구성'으로 갑니다</span></div>
        <form class="bd-decform" id="bd-decform">
          <div class="row">
            <span class="seg pseg" id="bd-dec" role="group">${meta.decisions.map(d => `<button type="button" data-d="${esc(d)}" aria-pressed="${d === (p.stage === "분석 중" ? "매수 결정" : p.stage)}">${esc(d)}</button>`).join("")}</span>
            <label class="field" id="bd-hzbox">기간 <select id="bd-hz">${meta.horizons.map(h => `<option value="${h}"${h === (p.horizon || 12) ? " selected" : ""}>${h}개월</option>`).join("")}</select></label>
            <label class="field">계획 비중 <input type="number" id="bd-w" min="0.1" max="100" step="0.1" style="width:70px" value="${p.weight ?? ""}">%</label>
          </div>
          <textarea id="bd-basis" placeholder="근거 — 무엇을 보고 이렇게 정했나 (관점·기대 수익·전제 중 무엇이 결정적이었나)" required></textarea>
          <div class="row"><button type="submit" class="send">결정 남기기</button><span id="bd-decerr" class="error"></span></div>
        </form>
      </div>

      <div class="panel bd-sec" data-sec="prem" id="bd-prem" hidden>
        <div class="row"><b class="ptitle">이 종목의 전제</b><span class="tiny">약해지면 비중 조절 검토 신호</span>
          <button type="button" class="mini" id="bd-gopf" style="margin-left:auto">전제 더하기 →</button></div>
        ${p.premises.length ? `<div class="bd-prems">${p.premises.map(premRow).join("")}</div>` : `<p class="tiny">아직 없습니다. 이 종목을 사는 이유가 무엇이 깨지면 무너지는지, 한 문장씩 적어 두면 확인합니다.</p>`}
        <details class="bd-evidence" open><summary><b>투자 근거 자료 — 근거 카드</b> <span class="tiny">출처 · 날짜 · 입장 · 확신도 · 원문 (v59)</span></summary>
          <div id="bd-evbox"></div></details>
      </div>`;
    window.finEvidence?.mount($("bd-evbox"), p.ticker);
    window.finLensTabs?.linkStrip($("bd-link"), p.ticker);   // v66 ④ 보고서 · 에크먼 · 컨센서스 지금 상태
    $("bd-flowbox").innerHTML = `<div class="panel bd-flowpanel">${flowBar(p)}</div>`;
    if (!sec) sec = SECS[flowSteps(p).st[Math.max(flowSteps(p).cur, 0)]?.key] || "s1";
    setSec(sec);
    $("bd-todz").onclick = () => window.finDossier?.open(p.ticker);
    $("bd-toduel").onclick = () => window.finUI?.setView("duel");
    $("bd-gopf").onclick = () => { setTab("pf"); setTimeout(() => { pfSub("prem"); const s = $("pm-target"); if (s) s.value = p.ticker; }, 400); };
    $("bd-del").onclick = async () => {
      if (!confirm(`${p.ticker} 를 기업 분석 목록에서 지울까요? (관점·기대 수익이 지워지고 전제는 거둡니다)`)) return;
      await api(`/build/picks/${encodeURIComponent(p.ticker)}`, { method: "DELETE" });
      cur = null; det = null; sec = null; $("bd-flowbox").innerHTML = ""; renderPick();
    };
    $("bd-draft").onclick = async () => {
      const full = det.steps.every(s => s.body);
      const force = full && confirm("모든 칸이 차 있습니다. 있는 자료로 모두 다시 쓸까요?");
      if (full && !force) return;
      try { await api(`/build/picks/${encodeURIComponent(p.ticker)}/draft${force ? "?force=true" : ""}`, { method: "POST" }); } catch (e) { alert(e.message); }
      openPick(p.ticker, true);
    };
    $("bd-s1nav").addEventListener("click", (e) => {
      const b = e.target.closest("[data-s1]"); if (!b) return;
      s1sub = b.dataset.s1;
      for (const x of $("bd-s1nav").querySelectorAll("[data-s1]")) x.setAttribute("aria-pressed", x.dataset.s1 === s1sub);
      for (const c of $("bd-steps").querySelectorAll(".bd-step")) c.hidden = c.dataset.step !== s1sub;
    });
    $("bd-s2nav").addEventListener("click", (e) => {
      const b = e.target.closest("[data-s2]"); if (!b) return;
      s2sub = b.dataset.s2; showS2();
    });
    showS2();
    // 일정 블록 상태 (병철이 손으로)
    $("bd-detail").querySelector('[data-sec="plan"]').addEventListener("change", async (e) => {
      const sel = e.target.closest("[data-blk]"); if (!sel) return;
      const [d, k] = sel.dataset.blk.split(":");
      try { await api(`/build/picks/${encodeURIComponent(p.ticker)}/plan/${d}/${k}`, { method: "PUT", body: { state: sel.value } }); openPick(p.ticker, true); loadList(); }
      catch (er) { alert(er.message); }
    });
    const mk = $("bd-mkplan");
    if (mk) mk.onclick = async () => {
      try { await api(`/build/picks/${encodeURIComponent(p.ticker)}/order`, { method: "POST", body: { start: $("bd-orderd").value || null } }); openPick(p.ticker, true); loadList(); }
      catch (er) { alert(er.message); }
    };
    const cx = $("bd-cancelplan");
    if (cx) cx.onclick = async () => {
      if (!confirm(`${p.ticker} 4일 분석 주문을 취소할까요?`)) return;
      try { await api(`/build/picks/${encodeURIComponent(p.ticker)}/plan`, { method: "DELETE" }); openPick(p.ticker, true); loadList(); }
      catch (er) { alert(er.message); }
    };
    // 결정
    let dec = p.stage === "분석 중" ? "매수 결정" : p.stage;
    const hzShow = () => { $("bd-hzbox").hidden = dec !== "매수 결정"; };
    hzShow();
    $("bd-dec").addEventListener("click", (e) => {
      const b = e.target.closest("[data-d]"); if (!b) return;
      dec = b.dataset.d;
      for (const x of $("bd-dec").querySelectorAll("[data-d]")) x.setAttribute("aria-pressed", x.dataset.d === dec);
      hzShow();
    });
    $("bd-decform").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("bd-decerr").textContent = "";
      try {
        const w = $("bd-w").value;
        await api(`/build/picks/${encodeURIComponent(p.ticker)}/decide`, { method: "POST",
          body: { decision: dec, basis: $("bd-basis").value, horizon: dec === "매수 결정" ? Number($("bd-hz").value) : null, weight: w ? Number(w) : null } });
        await loadList(); openPick(p.ticker);
      } catch (er) { $("bd-decerr").textContent = er.message; }
    });
    $("bd-steps").addEventListener("click", stepClick);
    $("bd-expertsbox").addEventListener("click", stepClick);
    bindExpect();
  }

  const SHORT = { moat: "해자", paradigm: "패러다임", catalysts: "호재·악재", dividend: "배당·재무", industry: "업황", stakes: "이해관계·지정학", experts: "전문가 시각" };
  const shortTitle = (x) => SHORT[x.key] || x.title;

  function setSec(v) {
    sec = v;
    for (const el of $("bd-detail").querySelectorAll(".bd-sec")) el.hidden = el.dataset.sec !== v;
    for (const b of $("bd-flowbox").querySelectorAll("[data-go]")) b.classList.toggle("sel", b.dataset.go === v);
    for (const b of $("bd-flowbox").querySelectorAll("[data-plango]")) b.classList.toggle("sel", v === "plan");
  }

  function showS2() {
    for (const x of $("bd-s2nav").querySelectorAll("[data-s2]")) x.setAttribute("aria-pressed", x.dataset.s2 === s2sub);
    for (const el of $("bd-exp").querySelectorAll("[data-sub]")) el.hidden = el.dataset.sub !== s2sub;
  }

  // ---- 4일 일정 (v57.2 '한 기업을 4일 분석 — 매일 업무 시간을 구획')
  function planHtml(p) {
    const g = p.plan;
    const orderBox = (label) => `<div class="row bd-orderrow">
        <label class="tiny">시작일 <input type="date" id="bd-orderd" value="${today()}" min="${today()}"></label>
        <button type="button" class="send" id="bd-mkplan">${label}</button></div>`;
    if (!g) return `<div class="row"><b class="ptitle">4일 분석 일정</b><span class="tiny bd-waitorder">주문 기다림</span></div>
      <p class="tiny">주문하면 그날부터 주말 포함 이어지는 4일 동안 하루를 시간 블록으로 나눠 분석합니다 — 1일차 회사 자체, 2일차 세상과 위험, 3일차 시간과 남의 눈, 4일차 숫자와 결정 준비. 시작일을 오늘로 두면 지금부터(오늘 몫은 다음 예약 작업 때 바로), 뒷날로 고르면 그날 아침부터 시작하는 예약입니다. 여러 종목을 주문하면 함께(병렬) 진행합니다.</p>
      ${orderBox("4일 분석 주문")}`;
    const ST = meta.block_states || ["대기", "진행", "끝", "건너뜀"];
    const untouched = g.days.every(d => d.blocks.every(b => b.state === "대기"));
    const reserved = g.start_date > today();
    return `<div class="row"><b class="ptitle">4일 분석 일정</b>${reserved ? `<span class="tiny bd-reserved">예약 · ${esc(g.start_date)} 시작</span>` : ""}<span class="tiny">${esc(g.start_date)} 시작 · ${g.done}/${g.total} 블록 · ${esc(g.state)}${g.next ? ` · 다음: ${g.next.day}일차 ${esc(g.next.start)} ${esc(g.next.title.split(" — ")[0])}` : ""} · 예약 작업이 매일(주말 포함) 종목마다 오늘 몫을 이어 함</span>
        ${untouched && g.state === "진행" ? `<button type="button" class="mini" id="bd-cancelplan" title="아직 손대지 않은 일정만 거둘 수 있음">주문 취소</button>` : ""}</div>
      ${g.state === "끝" ? orderBox("다시 4일 분석 주문") : ""}
      <div class="bd-plan">${g.days.map(d => `
        <div class="bd-day${d.today ? " today" : ""}${d.late ? " late" : ""}">
          <div class="bd-dayh"><b>${esc(d.title)}</b><span class="tiny">${esc(d.date.slice(5).replace("-", "/"))} · ${d.done}/${d.total}${d.today ? " · 오늘" : d.late ? " · 밀림" : ""}</span></div>
          ${d.blocks.map((b, i) => `<div class="bd-blk ${b.state === "끝" ? "done" : b.state === "진행" ? "doing" : b.state === "건너뜀" ? "skip" : ""}">
            <div class="row"><span class="bd-bt">${esc(b.start)}–${esc(b.end)}</span>
              <select data-blk="${d.day}:${i}" title="블록 상태">${ST.map(x => `<option${x === b.state ? " selected" : ""}>${esc(x)}</option>`).join("")}</select></div>
            <div class="bd-btt">${esc(b.title)}</div>
            ${b.note ? `<div class="tiny bd-bnote" title="${esc(b.note)}">${esc(b.note)}</div>` : ""}
          </div>`).join("")}
        </div>`).join("")}</div>`;
  }

  // ---- 가로 흐름도 = 탭 (v57.1 도식, v57.2 탭)
  function flowSteps(p) {
    const s1 = p.steps.filter(s => s.group === "s1"), done1 = s1.filter(s => s.body).length;
    const decided = p.stage === "매수 결정";
    const nDecided = list.filter(x => x.stage === "매수 결정").length;
    const weak = p.premises.filter(r => r.status === "약화" || r.status === "깨짐").length;
    const st = [
      { key: "add", group: "기업 분석", title: "종목 추가 · 일정", sub: p.plan ? `4일 일정 ${p.plan.done}/${p.plan.total}` : "주문 기다림", done: !p.plan || p.plan.state === "끝" || done1 > 0, go: "plan" },
      { key: "s1", group: "기업 분석", title: "1단계 · 종목 선택", sub: `${done1}/${s1.length} 채움`, done: done1 === s1.length, pct: done1 / s1.length, go: "s1" },
      { key: "s2", group: "기업 분석", title: "2단계 · 기대 수익", sub: p.expect?.result ? `${sgn(p.expect.result.expected_total)} (지수 ${sgn(p.expect.result.excess, "%p")})` : "아직 없음", done: !!p.expect, go: "s2" },
      { key: "dec", group: "기업 분석", title: "결정",
        sub: decided ? `매수 결정 · ${p.horizon}개월` : p.stage === "분석 중" ? "매수 결정 · 보류 · 뺌" : p.stage, done: p.stage !== "분석 중",
        stop: p.stage === "보류" || p.stage === "뺌", go: "dec" },
      { key: "corr", group: "포트폴리오 구성", title: "1단계 · 기간별 상관", sub: !decided ? "매수 결정 뒤" : nDecided < 2 ? "결정 종목이 둘 이상이면" : `결정 종목 ${nDecided}개와`, done: decided && nDecided >= 2, wait: decided && nDecided < 2, go: "pf" },
      { key: "prem", group: "포트폴리오 구성", title: "2단계 · 전제와 신호", sub: p.premises.length ? `전제 ${p.premises.length}개${weak ? ` · ⚠ ${weak}` : " · 모두 유지"}` : "전제 없음", done: p.premises.length > 0 && !weak, warn: weak > 0, go: "prem" },
    ];
    let cur = st.findIndex(x => !x.done && !x.wait);
    if (st[3].stop) cur = 3;
    st.forEach((x, i) => { x.state = x.warn ? "warn" : i === cur ? "now" : x.done ? "done" : x.wait ? "wait" : "todo"; });
    return { st, cur };
  }

  function flowBar(p) {
    const { st, cur } = flowSteps(p);
    const LBL = { done: "끝남", now: "지금 여기", todo: "아직", wait: "기다림", warn: "신호" };
    const groups = [["기업 분석", st.filter(x => x.group === "기업 분석")], ["포트폴리오 구성", st.filter(x => x.group === "포트폴리오 구성")]];
    const box = (x) => `<button type="button" class="bd-fs ${x.state}${x.stop ? " stop" : ""}" data-go="${x.go}" title="${esc(LBL[x.state])} — 눌러서 이 단계만 보기">
        <span class="bd-fst">${esc(x.title)}</span><span class="bd-fss">${esc(x.sub)}</span>
        ${x.key === "s1" ? `<span class="bd-fbar"><i style="width:${Math.round((x.pct || 0) * 100)}%"></i></span>` : ""}
        <span class="bd-fsl">${esc(LBL[x.state])}</span></button>`;
    const nowTxt = cur >= 0 ? (st[cur].stop ? `${p.stage} — 결정 칸에서 멈춤` : `지금: ${st[cur].title}`) : "모든 단계를 지났습니다 — 신호를 지켜보는 중";
    const g = p.plan;
    const days = g ? `<span class="bd-dchips">${g.days.map(d => `<button type="button" class="bd-dchip${d.today ? " today" : ""}${d.late ? " late" : ""}${d.done === d.total ? " done" : ""}" data-plango="1" title="${esc(d.title)}">${d.day}일차 ${esc(d.date.slice(5).replace("-", "/"))} <b>${d.done}/${d.total}</b></button>`).join("")}</span>` : "";
    return `<div class="row"><b class="ptitle">${esc(p.ticker)} 분석 흐름</b><span class="tiny">${esc(nowTxt)} · 칸을 누르면 그 단계만 봅니다</span>${days}</div>
      <div class="bd-flow">${groups.map(([gname, xs], gi) => `<div class="bd-fg${gi ? " pf" : ""}"><span class="bd-fgl">${esc(gname)}</span><div class="bd-fgrow">${xs.map(box).join('<span class="bd-farr" aria-hidden="true">→</span>')}</div></div>`).join('<span class="bd-farr big" aria-hidden="true">→</span>')}
        <span class="bd-fback" aria-hidden="true">↻ 신호가 뜨면 결정으로 돌아가 비중 재검토</span></div>`;
  }

  function flowClick(e) {
    if (e.target.closest("[data-plango]")) { setSec("plan"); return; }
    const b = e.target.closest("[data-go]");
    if (!b) return;
    const go = b.dataset.go;
    if (go === "pf") { setTab("pf"); return; }
    setSec(go);
  }

  // ---- 관점 카드 (한 번에 하나만 보임)
  function stepCard(s, hidden = false) {
    const has = !!s.body;
    return `<div class="bd-step" data-step="${s.key}"${hidden ? " hidden" : ""}>
      <div class="bd-steph"><b>${esc(s.title)}</b> ${has ? `<span class="tiny">— ${esc(s.summary || "")}</span>` : `<span class="tiny bd-empty">아직 비어 있음</span>`}</div>
      <div class="bd-stepbody">
      ${s.key === "dividend" ? divTable(s) : ""}
      ${has ? `${stepData(s)}<div class="md bd-body">${md(s.body)}</div>
        ${s.sources?.length ? `<details class="tiny bd-src"><summary>출처 ${s.sources.length}</summary>${s.sources.map(x => `<div>${x.url ? `<a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a>` : esc(x.title)}${x.date ? ` · ${esc(x.date)}` : ""}</div>`).join("")}</details>` : ""}
        <p class="tiny">${esc(who(s.created_by))} · ${esc((s.updated_at || "").slice(0, 16))}</p>`
        : `<p class="tiny bd-guide">${esc(s.guide)}</p>`}
      </div>
      <details class="bd-mynote"><summary class="tiny">내 메모${s.my_note ? " ✎" : ""} · 직접 고치기</summary>
        <textarea data-note="${s.key}" placeholder="내 메모 — 이 관점에서 내가 보는 것, 의심 가는 것">${esc(s.my_note || "")}</textarea>
        <div class="row"><button type="button" class="mini" data-savenote="${s.key}">메모 저장</button>
          <button type="button" class="mini" data-edit="${s.key}">${has ? "본문 직접 고치기" : "직접 쓰기"}</button><span class="tiny" data-msg="${s.key}"></span></div>
        <form class="bd-editf" data-editf="${s.key}" hidden>
          <input data-es="${s.key}" placeholder="한 줄 요약 (8자 이상)" value="${esc(s.summary || "")}">
          <textarea data-eb="${s.key}" placeholder="본문 (150자 이상, 마크다운)">${esc(s.body || "")}</textarea>
          <div class="row"><button type="submit" class="send">저장</button><span class="error" data-ee="${s.key}"></span></div>
        </form>
      </details>
    </div>`;
  }

  const who = (w) => !w ? "" : w === "byeong" ? "병철" : w === "claude" ? "Claude" : w.startsWith("ai:") ? `초안 ${w.slice(3)}` : w;

  function stepData(s) {
    const d = s.data || {};
    if (s.key === "paradigm" && d.scenarios?.length) {
      return `<div class="bd-scen">${d.scenarios.map(x => `
        <div class="bd-sc">
          <div class="row"><b>${esc(x.name)}</b><span class="bd-prob"><i style="width:${Math.min(x.prob, 100)}%"></i></span><b class="tiny">${num(x.prob, 0)}%</b></div>
          ${x.path ? `<p><span class="tiny">흐름</span> ${esc(x.path)}</p>` : ""}
          ${x.means ? `<p><span class="tiny">이 회사에</span> ${esc(x.means)}</p>` : ""}
          ${x.signposts ? `<p><span class="tiny">이 길이라는 신호</span> ${esc(x.signposts)}</p>` : ""}
          ${x.voices?.length ? `<div class="bd-voices">${x.voices.map(v => `<div class="bd-v"><b>${esc(v.who)}</b> <span class="tiny">${esc(v.role || "")}${v.date ? ` · ${esc(v.date)}` : ""}</span>
            ${v.said ? `<div>“${esc(v.said)}”</div>` : ""}${v.did ? `<div class="tiny">행동 — ${esc(v.did)}</div>` : ""}${v.url ? `<a class="tiny" href="${esc(v.url)}" target="_blank" rel="noopener">출처 ↗</a>` : ""}</div>`).join("")}</div>` : ""}
        </div>`).join("")}</div>`;
    }
    if (s.key === "catalysts" && d.items?.length) {
      const col = (dir) => d.items.filter(i => i.dir === dir).map(i => `<li><span class="bd-size">${"●".repeat(i.size || 1)}</span> ${esc(i.what)}
        ${i.when ? `<span class="tiny">· ${esc(i.when)}</span>` : ""}${i.watch ? `<div class="tiny">볼 것 — ${esc(i.watch)}</div>` : ""}</li>`).join("") || `<li class="tiny">없음</li>`;
      return `<div class="bd-cat"><div><h5 class="up">호재</h5><ul>${col("호재")}</ul></div><div><h5 class="down">악재</h5><ul>${col("악재")}</ul></div></div>`;
    }
    if (s.key === "moat" && (d.strength || d.kinds?.length)) {
      return `<p class="row bd-chips">${d.strength ? `<span class="badge">해자 ${esc(d.strength)}</span>` : ""}${d.trend ? `<span class="badge">${esc(d.trend)}</span>` : ""}${(d.kinds || []).map(k => `<span class="badge">${esc(k)}</span>`).join("")}</p>`;
    }
    if (s.key === "stakes" && (d.actors?.length || d.geo?.length)) {
      const DIR = { "유리": "up", "불리": "down", "양면": "" };
      return `${d.actors?.length ? `<div class="tscroll"><table class="ftable bd-mini" data-nofold><thead><tr><th>이해관계자</th><th>종류</th><th>무엇을 원하나</th><th class="num">힘</th><th>회사에</th></tr></thead><tbody>
        ${d.actors.map(a => `<tr><td><b>${esc(a.who)}</b></td><td class="tiny">${esc(a.kind || "")}</td><td>${esc(a.interest || "")}</td><td class="num">${"●".repeat(a.leverage || 1)}</td><td class="${DIR[a.dir] || ""}">${esc(a.dir || "")}</td></tr>`).join("")}</tbody></table></div>` : ""}
        ${d.geo?.length ? `<div class="tscroll"><table class="ftable bd-mini" data-nofold><thead><tr><th>지정학·정책 리스크</th><th>지역</th><th>가능성</th><th class="num">영향</th><th>볼 것</th></tr></thead><tbody>
        ${d.geo.map(g => `<tr><td>${esc(g.risk)}</td><td class="tiny">${esc(g.region || "")}</td><td><span class="bd-pr ${esc(g.prob)}">${esc(g.prob)}</span></td><td class="num">${"●".repeat(g.impact || 1)}</td><td class="tiny">${esc(g.watch || "")}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
    }
    if (s.key === "experts" && d.views?.length) {
      const c = d.consensus;
      return `${c ? `<p class="bd-verdict">컨센서스 목표가 ${esc(String(c.low ?? "–"))} · <b>${esc(String(c.median ?? "–"))}</b> · ${esc(String(c.high ?? "–"))} <span class="tiny">(최저·가운데·최고, ${esc(String(c.n ?? "?"))}명, ${esc(String(c.as_of ?? ""))})</span></p>` : ""}
        <div class="tscroll"><table class="ftable bd-mini" data-nofold><thead><tr><th>누가</th><th>날짜</th><th>방식</th><th>배수</th><th>목표가</th><th>기대 수익</th><th>시각</th></tr></thead><tbody>
        ${d.views.map(v => `<tr><td><b>${esc(v.who)}</b>${v.house ? `<div class="tiny">${esc(v.house)}</div>` : ""}</td><td class="tiny">${esc(v.date || "")}</td><td class="tiny">${esc(v.method || "")}</td><td>${esc(v.multiple || "")}</td><td>${esc(v.target || "")}</td><td>${esc(v.implied_return || "")}${v.horizon ? `<div class="tiny">${esc(v.horizon)}</div>` : ""}</td><td class="${v.stance === "긍정" ? "up" : v.stance === "부정" ? "down" : ""}">${esc(v.stance || "")}${v.url ? ` <a class="tiny" href="${esc(v.url)}" target="_blank" rel="noopener">↗</a>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
    }
    if (s.key === "industry" && (d.cycle || d.growth)) {
      const C = ["초입", "확장", "정점", "수축"];
      return `<p class="row bd-chips">${d.cycle ? `<span class="bd-cycle">${C.map(c => `<span class="${c === d.cycle ? "on" : ""}">${c}</span>`).join("→")}</span>` : ""}${d.growth ? `<span class="tiny">업종 성장 — ${esc(d.growth)}</span>` : ""}</p>`;
    }
    return "";
  }

  function divTable(s) {
    const d = (facts && facts.dividend) || s.facts || {};
    if (d.note) return `<p class="tiny">${esc(d.note)}</p>`;
    if (!d.market_cap) return "";
    const R = d.reads || {};
    const row = (k, label, v) => `<tr><td>${esc(label)}</td><td class="num">${v}</td><td class="tiny">${esc(R[k] || "")}</td></tr>`;
    return `<div class="tscroll"><table class="ftable bd-divt" data-nofold><tbody>
      ${row("div_yield", "배당 수익률", d.div_yield == null ? "배당 없음" : `${num(d.div_yield, 2)}%`)}
      ${row("payout_ni", "배당 성향 (순이익 대비)", d.payout_ni == null ? "–" : `${num(d.payout_ni)}%`)}
      ${row("payout_fcf", "잉여현금흐름 대비 배당", d.payout_fcf == null ? "–" : `${num(d.payout_fcf)}%`)}
      ${row("shareholder_yield", "주주 환원 수익률 (배당+자사주)", d.shareholder_yield == null ? "–" : `${num(d.shareholder_yield, 2)}%`)}
      ${row("", "주주 환원 ÷ 잉여현금흐름", d.return_to_fcf == null ? "–" : `${num(d.return_to_fcf)}%`)}
      ${row("", "잉여현금흐름 (최근 1년) · 마진", `${B(d.fcf_ttm)} · ${d.fcf_margin == null ? "–" : num(d.fcf_margin) + "%"}`)}
      ${row("", "순현금 (현금·단기투자 − 부채)", B(d.net_cash))}
      ${row("net_debt_to_ebitda", "순부채 ÷ EBITDA", d.net_debt_to_ebitda == null ? (d.net_cash >= 0 ? "순현금" : "–") : `${num(d.net_debt_to_ebitda, 2)}배`)}
      ${row("shares_change_pct", `주식 수 변화 ${d.shares_change_span ? `(${d.shares_change_span})` : ""}`, d.shares_change_pct == null ? "–" : sgn(d.shares_change_pct))}
      ${row("", "투하자본이익률 (근사)", d.roic_approx == null ? "–" : `${num(d.roic_approx)}%`)}
    </tbody></table></div><p class="tiny">${esc(d.ttm_label || "")} 기준 · SEC 원본과 최근 종가로 계산 (프로그램)</p>`;
  }

  async function stepClick(e) {
    const t = det.ticker, root = e.currentTarget;
    let b;
    if ((b = e.target.closest("[data-savenote]"))) {
      const k = b.dataset.savenote, ta = root.querySelector(`[data-note="${k}"]`), msg = root.querySelector(`[data-msg="${k}"]`);
      try { await api(`/build/picks/${encodeURIComponent(t)}/steps/${k}/note`, { method: "PUT", body: { text: ta.value } }); msg.textContent = "저장함"; }
      catch (er) { msg.textContent = er.message; }
    } else if ((b = e.target.closest("[data-edit]"))) {
      const f = root.querySelector(`[data-editf="${b.dataset.edit}"]`);
      f.hidden = !f.hidden;
      if (!f.dataset.bound) {
        f.dataset.bound = "1";
        f.addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const k = f.dataset.editf;
          try {
            const old = det.steps.find(s => s.key === k);
            await api(`/build/picks/${encodeURIComponent(t)}/steps/${k}`, { method: "PUT",
              body: { summary: f.querySelector(`[data-es="${k}"]`).value, body: f.querySelector(`[data-eb="${k}"]`).value, data: old?.data || null } });
            openPick(t, true); loadList();
          } catch (er) { f.querySelector(`[data-ee="${k}"]`).textContent = er.message; }
        });
      }
    }
  }

  // ---------------------------------------------------------------- 2단계: 합리적 기대 수익
  function expectShell(ex) {
    const R = meta.anchor_reads;
    return `
      <div class="row"><b class="ptitle">2단계 · 합리적 기대 수익</b><span class="tiny" id="ex-saved"></span></div>
      <div class="bd-subnav" id="bd-s2nav">
        <button type="button" data-s2="concept">개념 — 배수는 어떻게 정하나</button>
        <button type="button" data-s2="anchors">배수 기준 다섯 가지</button>
        <button type="button" data-s2="experts"><i class="${ex?.body ? "on" : ""}"></i>전문가들의 배수·기대 수익률</button>
        <button type="button" data-s2="calc">시나리오 계산</button>
      </div>
      <div data-sub="concept" class="bd-concept">
        <p class="tiny"><b>① 주가를 두 조각으로 나누기</b> — ${esc(R.what)}</p>
        <p class="tiny"><b>② 그래서 기대 수익은</b> = (그때 이익 ÷ 지금 이익) × (그때 배수 ÷ 지금 배수) − 1 + 배당. 이익이 크는 몫(<i>성장 몫</i>)과 시장이 값을 더 쳐주는 몫(<i>배수 몫</i>)으로 나뉩니다. 결과표에 두 몫을 따로 보여 줍니다.</p>
        <p class="tiny"><b>③ 배수를 고르는 다섯 기준</b> — 하나만 믿지 말고 서로 맞대 봅니다('배수 기준' 탭).</p>
        <ul class="tiny"><li>${esc(R.current)}</li><li>${esc(R.history)}</li><li>${esc(R.peers)}</li><li>${esc(R.peg)}</li><li>${esc(R.hurdle)}</li></ul>
        <p class="tiny"><b>④ 기간에 따라 무게가 달라진다</b> — ${esc(R.short)}</p>
        <p class="tiny"><b>⑤ 남의 눈과 맞대기</b> — 애널리스트들은 어떤 방식(선행 PER·DCF·EV/매출)으로 몇 배를 주었고, 유명 투자자는 연 몇 %를 기준으로 삼는지('전문가들' 탭). 내 가정이 그들과 크게 다르면 그 까닭을 적을 수 있어야 합니다.</p>
        <p class="tiny"><b>⑥ 시나리오와 지수</b> — 1단계 패러다임 시나리오(확률)를 가져와 시나리오마다 '그 세상이면 이익은 얼마나 크고 시장은 몇 배를 줄까'를 적고, 확률 가중 기대 수익을 같은 기간 S&amp;P 500 과 비교합니다('시나리오 계산' 탭).</p>
      </div>
      <div data-sub="anchors"><div id="ex-anchors" class="tiny">배수 기준 불러오는 중…</div></div>
      <div data-sub="experts" id="bd-expertsbox">${ex ? stepCard(ex) : ""}</div>
      <div data-sub="calc">
        <div class="row bd-exrow">
          <label class="field">기준 값 <select id="ex-basis">${Object.entries(meta.bases).map(([k, v]) => `<option value="${k}">${esc(v)} → ${esc(meta.mult_names[k])}</option>`).join("")}</select></label>
          <label class="field">기간 <select id="ex-months">${meta.horizons.map(h => `<option value="${h}">${h}개월</option>`).join("")}</select></label>
          <label class="field">지수 연 기대 수익률 <input type="number" id="ex-idx" step="0.5" min="-30" max="40" style="width:64px" value="8">%</label>
          <span class="tiny" id="ex-idxref"></span>
        </div>
        <div class="tscroll"><table class="ftable bd-exin" data-nofold>
          <thead><tr><th>시나리오</th><th class="num">확률 %</th><th class="num">기준 값 (비우면 위)</th><th class="num">연 성장 %</th><th class="num">그때 배수</th><th>왜 (어느 기준에서 왔나)</th><th></th></tr></thead>
          <tbody id="ex-rows"></tbody></table></div>
        <div class="row"><button type="button" class="mini" id="ex-addrow">시나리오 더하기</button><button type="button" class="mini" id="ex-fromp" title="1단계 패러다임 시나리오가 있으면 그 이름·확률로, 없으면 비관·기본·낙관으로 다시 채움">시작값으로 다시 채우기</button>
          <button type="button" class="send" id="ex-save" style="margin-left:auto">저장</button></div>
        <div id="ex-err" class="error"></div>
        <div id="ex-out"></div>
      </div>`;
  }

  function scRow(s = {}) {
    return `<tr class="ex-r">
      <td><input data-k="name" value="${esc(s.name || "")}" style="width:90px"></td>
      <td class="num"><input type="number" data-k="prob" value="${s.prob ?? ""}" step="1" min="0" max="100" style="width:56px"></td>
      <td class="num"><input type="number" data-k="base" value="${s.base ?? ""}" step="0.01" style="width:76px"></td>
      <td class="num"><input type="number" data-k="growth" value="${s.growth ?? ""}" step="0.5" style="width:62px"></td>
      <td class="num"><input type="number" data-k="multiple" value="${s.multiple ?? ""}" step="0.5" style="width:62px"></td>
      <td><input data-k="why" value="${esc(s.why || "")}" style="width:100%;min-width:160px"></td>
      <td><button type="button" class="mini" data-delrow>×</button></td></tr>`;
  }

  function defaultScenarios() {
    // 기준 배수: 기준 값에 맞는 배수의 '자기 과거 범위'(바닥·가운데·천장). 선행 PER 은 과거 PER 범위를 지금의 선행/후행 비율로 환산.
    const basis = $("ex-basis")?.value || "eps_next_fy";
    const cur = anc?.current?.[basis];
    let rng = null, src = "";
    if (basis === "sales_per_share" && anc?.history_ps) { rng = anc.history_ps; src = "과거 PSR"; }
    else if ((basis === "eps_ttm" || basis === "eps_next_fy") && anc?.history_pe) {
      const k = basis === "eps_next_fy" && anc.current?.eps_ttm && cur ? cur / anc.current.eps_ttm : 1;
      rng = { min: anc.history_pe.min * k, median: anc.history_pe.median * k, max: anc.history_pe.max * k };
      src = basis === "eps_next_fy" ? "과거 PER 범위를 선행 배수로 환산" : "과거 PER";
    }
    const r5 = (x) => Math.round(x * 2) / 2;
    const mult = rng ? [rng.min, rng.median, rng.max].map(r5) : cur ? [cur * 0.8, cur, cur * 1.2].map(r5) : [15, 20, 25];
    if (!rng) src = cur ? "지금 배수 ±20%" : "임시 값";
    const gE = anc?.eps_growth_next, gR = anc?.revenue_growth;
    const g = gE != null && gE > 0 ? Math.min(gE, 60) : gR != null && gR > 0 ? Math.min(gR, 60) : 5;
    const gsrc = gE != null && gE > 0 ? "컨센서스 EPS 성장" : gR != null && gR > 0 ? "최근 1년 매출 성장" : "임시 5%";
    const par = det.steps.find(s => s.key === "paradigm")?.data?.scenarios || [];
    if (par.length >= 2) {   // 패러다임 시나리오 이름·확률을 그대로 — 숫자는 모두 '기본'에서 시작, 그 세상에 맞게 병철이 고침
      return par.map(p => ({ name: p.name, prob: p.prob, growth: Math.round(g), multiple: mult[1],
                             why: `패러다임 '${p.name}' — 시작값(${src} 가운데 · ${gsrc}), 이 세상에 맞게 고치세요` }));
    }
    return [
      { name: "비관", prob: 25, growth: Math.round(g * 0.4), multiple: mult[0], why: `${src}의 바닥 · ${gsrc}의 40%` },
      { name: "기본", prob: 50, growth: Math.round(g), multiple: mult[1], why: `${src}의 가운데 · ${gsrc}` },
      { name: "낙관", prob: 25, growth: Math.round(g * 1.3), multiple: mult[2], why: `${src}의 천장 · ${gsrc}의 1.3배` },
    ];
  }

  function bindExpect() {
    const ex = det.expect?.inputs;
    $("ex-basis").value = ex?.basis || "eps_next_fy";
    $("ex-months").value = String(ex?.months || det.horizon || 12);
    $("ex-idx").value = ex?.index_annual ?? 8;
    $("ex-rows").innerHTML = (ex?.scenarios?.length ? ex.scenarios : []).map(scRow).join("");
    if (det.expect) $("ex-saved").textContent = `저장됨 ${who(det.expect.created_by)} · ${(det.expect.updated_at || "").slice(0, 16)}`;
    $("ex-addrow").onclick = () => { $("ex-rows").insertAdjacentHTML("beforeend", scRow({ name: "시나리오" })); preview(); };
    $("ex-fromp").onclick = () => { $("ex-rows").innerHTML = defaultScenarios().map(scRow).join(""); preview(); };
    $("ex-rows").addEventListener("click", (e) => { if (e.target.closest("[data-delrow]")) { e.target.closest("tr").remove(); preview(); } });
    $("bd-exp").addEventListener("input", () => { clearTimeout(prevTimer); prevTimer = setTimeout(preview, 450); });
    $("ex-months").addEventListener("change", loadIdxRef);
    $("ex-save").onclick = async () => {
      $("ex-err").textContent = "";
      try { const r = await api(`/build/picks/${encodeURIComponent(det.ticker)}/expect`, { method: "PUT", body: inputs() }); drawResult(r); $("ex-saved").textContent = "저장함"; loadList(); }
      catch (e) { $("ex-err").textContent = e.message; }
    };
    loadIdxRef();
    if (ex?.scenarios?.length) preview();
  }

  function inputs() {
    return {
      basis: $("ex-basis").value, months: Number($("ex-months").value), index_annual: Number($("ex-idx").value),
      scenarios: [...$("ex-rows").querySelectorAll("tr.ex-r")].map(tr => {
        const o = {};
        for (const i of tr.querySelectorAll("[data-k]")) o[i.dataset.k] = i.type === "number" ? (i.value === "" ? null : Number(i.value)) : i.value;
        return o;
      }),
    };
  }

  async function preview() {
    if (!$("ex-rows") || !$("ex-rows").children.length) { $("ex-out").innerHTML = ""; return; }
    $("ex-err").textContent = "";
    try { drawResult(await api(`/build/picks/${encodeURIComponent(det.ticker)}/expect/preview`, { method: "POST", body: inputs() })); }
    catch (e) { $("ex-err").textContent = e.message; }
  }

  function drawResult(r) {
    const mx = Math.max(10, ...r.scenarios.map(s => Math.abs(s.total)), Math.abs(r.index_total));
    const bar = (v, c) => `<span class="bd-bar ${c}"><i style="width:${Math.min(Math.abs(v) / mx * 100, 100)}%;${v < 0 ? "margin-left:auto" : ""}"></i></span>`;
    $("ex-out").innerHTML = `
      <div class="tscroll"><table class="ftable bd-exres" data-nofold>
        <thead><tr><th>시나리오</th><th class="num">확률</th><th class="num">그때 주가</th><th class="num">${r.months}개월 수익</th><th></th><th class="num">연환산</th><th class="num">성장 몫</th><th class="num">배수 몫</th></tr></thead>
        <tbody>${r.scenarios.map(s => `<tr><td>${esc(s.name)}</td><td class="num">${num(s.prob, 0)}%</td><td class="num">${num(s.price_then, 2)}</td>
          <td class="num ${cls(s.total)}">${sgn(s.total)}</td><td>${bar(s.total, s.total >= 0 ? "up" : "down")}</td><td class="num">${sgn(s.annual)}</td>
          <td class="num">${sgn(s.from_growth)}</td><td class="num ${cls(s.from_multiple)}">${sgn(s.from_multiple)}</td></tr>`).join("")}
          <tr class="bd-sum"><td><b>확률 가중 기대</b></td><td class="num">${num(r.prob_total, 0)}%</td><td class="num">${num(r.expected_price, 2)}</td>
            <td class="num ${cls(r.expected_total)}"><b>${sgn(r.expected_total)}</b></td><td>${bar(r.expected_total, "mid")}</td><td class="num">${sgn(r.expected_annual)}</td><td></td><td></td></tr>
          <tr><td>S&amp;P 500 (연 ${num(r.index_annual)}%)</td><td></td><td></td><td class="num">${sgn(r.index_total)}</td><td>${bar(r.index_total, "idx")}</td><td class="num">${sgn(r.index_annual)}</td><td></td><td></td></tr>
        </tbody></table></div>
      <p class="bd-verdict">지수 대비 <b class="${cls(r.excess)}">${sgn(r.excess, "%p")}</b> · 가장 나쁜 시나리오 '${esc(r.worst.name)}' ${sgn(r.worst.total)}
        · 지금 ${esc(r.mult_name)} ${r.current_multiple ?? "–"}배 · 배당 ${num(r.div_yield, 2)}%/년</p>
      ${r.hurdle_reads ? `<p class="tiny">역산 — ${esc(r.hurdle_reads)}</p>` : ""}
      <p class="tiny">그때 주가 = 기준 값 ${num(r.base_default, 2)} × (1 + 연 성장)^(${r.months}/12) × 그때 배수 · 지금 주가 ${num(r.price, 2)} (${esc((r.price_date || "").slice(5))}) · 성장 몫 = 이익이 커서 생기는 수익, 배수 몫 = 시장이 값을 더(덜) 쳐줘서 생기는 수익</p>`;
  }

  async function loadAnchors(peers) {
    try { anc = await api(`/build/picks/${encodeURIComponent(det.ticker)}/anchors${peers ? "?peers=true" : ""}`); }
    catch (e) { if ($("ex-anchors")) $("ex-anchors").innerHTML = `<span class="tiny">${esc(e.message)}</span>`; anc = null; return; }
    if (!$("ex-anchors")) return;
    const a = anc, M = meta.mult_names;
    const rng = (r, u = "배") => r ? `${num(r.min)} · <b>${num(r.median)}</b> · ${num(r.max)}${u} <span class="tiny">(${r.n}분기)</span>` : "–";
    $("ex-anchors").innerHTML = `<div class="tscroll"><table class="ftable bd-anc" data-nofold><tbody>
      <tr><td><b>① 지금 배수</b></td><td>${Object.keys(meta.bases).map(k => `${esc(M[k])} ${a.current[k] ?? "–"}배 <span class="tiny">(${esc(meta.bases[k])} ${num(a.bases[k], 2)})</span>`).join(" · ")}</td></tr>
      <tr><td><b>② 자기 과거 범위</b></td><td>PER ${rng(a.history_pe)} · PSR ${rng(a.history_ps)} <span class="tiny">바닥 · 가운데 · 천장</span></td></tr>
      <tr><td><b>③ 동종 회사</b></td><td>${a.peers ? (a.peers.rows.length ? a.peers.rows.map(p => p.error ? `${esc(p.ticker)} (못 받음)` : `${esc(p.ticker)} 선행 ${p.fwd_pe ?? "–"} · PER ${p.pe ?? "–"} · PSR ${p.ps ?? "–"} · 성장 ${sgn(p.revenue_growth)}`).join("<br>")
        + (a.peers.fwd_pe_median ? `<br><b>선행 PER 가운데값 ${a.peers.fwd_pe_median}배</b>` : "") : esc(a.peers.note || "")) : `<button type="button" class="mini" id="ex-peers">동종 회사 배수 불러오기 (몇 초)</button>`}</td></tr>
      <tr><td><b>④ 성장 대비 (PEG 1)</b></td><td>다음 회계연도 EPS 성장 ${sgn(a.eps_growth_next)} → ${a.peg_multiple ? `<b>${a.peg_multiple}배</b> 안팎` : "5~60% 밖이라 맞지 않음"} · 최근 1년 매출 성장 ${sgn(a.revenue_growth)}</td></tr>
      <tr><td><b>⑤ 역산</b></td><td>아래 결과표 밑 '역산' 줄 (기간·지수 수익률에 따라 바뀜)</td></tr>
    </tbody></table></div>`;
    const pb = $("ex-peers");
    if (pb) pb.onclick = () => { pb.textContent = "불러오는 중…"; loadAnchors(true); };
    // 아직 저장한 기대 수익이 없으면 기준(과거 배수·컨센서스 성장)으로 세 시나리오를 미리 채워 둠 — 숫자는 병철이 고침
    if ($("ex-rows") && !$("ex-rows").children.length) { $("ex-rows").innerHTML = defaultScenarios().map(scRow).join(""); preview(); }
  }

  async function loadIdxRef() {
    const m = Number($("ex-months").value);
    try { idxRef = await api(`/build/index-ref?months=${m}`); } catch { idxRef = null; }
    if (!$("ex-idxref")) return;
    if (!idxRef || idxRef.note) { $("ex-idxref").textContent = idxRef?.note || ""; return; }
    const ann = (v) => Math.round((((1 + v / 100) ** (12 / m)) - 1) * 1000) / 10;
    $("ex-idxref").innerHTML = `과거 SPY ${m}개월 수익: 가운데값 ${sgn(idxRef.median)} (연 ${ann(idxRef.median)}%) · 하위 25% ${sgn(idxRef.p25)} · 상위 25% ${sgn(idxRef.p75)} · ${esc(idxRef.from.slice(0, 4))}년부터 연평균 ${idxRef.cagr ?? "–"}%
      <button type="button" class="mini" data-idx="${idxRef.cagr ?? 8}">장기 평균 쓰기</button>`;
    $("ex-idxref").querySelector("[data-idx]").onclick = (e) => { $("ex-idx").value = e.target.dataset.idx; preview(); };
  }

  // ---------------------------------------------------------------- 포트폴리오 구성
  async function renderPf() {
    const box = $("bd-pf");
    if (!box.dataset.ready) {
      box.innerHTML = `
        <div class="bd-subnav bd-pfnav" id="bd-pfnav"><button type="button" data-pf="corr" aria-pressed="true">1단계 · 기간별 상관</button><button type="button" data-pf="prem" aria-pressed="false">2단계 · 전제와 신호</button><button type="button" data-pf="opt" aria-pressed="false">3단계 · 비중 찾기</button><button type="button" data-pf="map" aria-pressed="false" title="v71 전체 자산 대비 권장 비중 지도 — 하한·상한·배당·인덱스 펀드">4단계 · 권장 비중 지도</button><button type="button" data-pf="cdrift" aria-pressed="false" title="v71 전제 상관 vs 일일 상관 · 이탈 경고">상관 전제 vs 현재</button></div>
        <div class="panel" data-pfsub="map" hidden><div id="pp-map"></div></div>
        <div class="panel" data-pfsub="cdrift" hidden><div id="pp-cdrift"></div></div>
        <div class="panel" data-pfsub="corr">
          <div class="row"><b class="ptitle">1단계 · 기간별로 매수 결정한 종목들의 상관</b>
            <label class="field">잴 기간 <select id="pc-period"><option value="3m">3개월</option><option value="6m">6개월</option><option value="1y" selected>1년</option><option value="3y">3년</option></select></label>
            <label class="field">보정 <select id="pc-adj"><option value="raw">그대로</option><option value="excess">지수 빼고</option><option value="beta">베타 보정</option></select></label>
            <label class="field"><input type="checkbox" id="pc-hold"> 지금 보유 종목도</label></div>
          <div id="pc-out"><p class="tiny">불러오는 중…</p></div>
        </div>
        <div class="panel" data-pfsub="prem" hidden>
          <div class="row"><b class="ptitle">2단계 · 전제와 비중 조절 검토 신호</b><span class="tiny" id="pm-check"></span>
            <button type="button" class="mini" id="pm-run" style="margin-left:auto">숫자 전제 지금 다시 재기</button></div>
          <details class="howto"><summary class="tiny"><b>전제·신호는 어떻게 움직이나</b></summary>
            <p class="tiny"><b>① 전제란</b> — 이 종목(또는 포트폴리오)을 이렇게 짠 이유 중 '이것이 틀리면 짠 이유가 무너지는 것' 한 문장. 예: '클라우드 매출이 해마다 20% 넘게 큰다', 'NVDA 와 PLTR 은 3개월 상관이 0.6 아래다'.</p>
            <p class="tiny"><b>② 두 종류</b> — <b>투자 근거</b>(종목을 사는 이유) · <b>상관</b>(종목들이 따로 움직여 위험이 나뉜다는 가정). 상관이 올라가면 분산 효과가 줄어 — 한 사건에 여러 종목이 함께 흔들립니다.</p>
            <p class="tiny"><b>③ 숫자로 재는 전제</b>는 프로그램이 잽니다(화면을 열 때 6시간마다, 또는 버튼): 기준을 어기면 <b class="bd-st 깨짐">깨짐</b>, 기준에 10% 안쪽으로 다가오면 <b class="bd-st 약화">약화</b>. <b>글로 된 전제</b>는 Claude(실적·뉴스·발언을 보고) 또는 병철이 상태를 적습니다.</p>
            <p class="tiny"><b>④ 상관 전제</b> — 매수 결정을 누를 때 그때의 1년 상관을 짝마다 '전제한 상관'으로 남깁니다. <b>베타 보정</b>(시장과 함께 움직이는 몫을 뺀, 종목끼리의 고유한 관계)으로 잽니다. 매일 최근 3개월 상관과 견줘, 차이가 0.15 이상이면서 <b>표본 오차</b>(63일로 잰 상관이 우연만으로도 흔들리는 폭)의 2배를 넘으면 약, 3배를 넘으면 강.</p>
            <p class="tiny"><b>⑤ 시장 동조화(참고)</b> — 원래 수익률 상관만 오르고 베타 보정 상관은 그대로면, 종목들이 서로 닮아진 게 아니라 시장 전체가 함께 흔들리는 중입니다. 종목 비중으로는 못 막는 위험이라 주식 전체 노출(지수·현금)의 문제로 따로 표시합니다.</p>
            <p class="tiny"><b>⑥ 확인할 때(확인)</b> — 글로 된 전제의 '무엇을 보면 아는가'에 적은 날짜(예: 2027-01 말 실적)가 지났는데 그 뒤로 상태를 적지 않았으면 뜹니다. 14일 안에 올 날짜는 '다가오는 확인'에.</p>
            <p class="tiny"><b>⑦ 큰 그림</b> — 투자 근거의 상태는 3단계 비중 찾기의 기대 수익을 바꾸고(약화 → 내 값을 절반만 믿음, 깨짐 → 내 값을 쓰지 않고 비중 상한), 상관 경보는 위험 계산을 '최근 섞기'로 볼 이유가 됩니다. 신호는 '검토하라'는 알림이고, 비중은 병철이 정합니다.</p>
          </details>
          <div id="pm-sigs"></div>
          <div id="pm-due"></div>
          <details class="bd-cpre" id="pm-cpre"><summary class="tiny"><b>전제한 상관 vs 최근 3개월 — 짝마다</b></summary><div id="pm-cpre-out"><p class="tiny">펼치면 계산합니다…</p></div></details>
          <form class="bd-pmform" id="pm-form">
            <div class="row">
              <label class="field">대상 <select id="pm-target"></select></label>
              <label class="field">종류 <select id="pm-kind">${meta.premise_kinds.map(k => `<option>${esc(k)}</option>`).join("")}</select></label>
              <input id="pm-text" placeholder="전제 한 문장" maxlength="400" style="flex:1;min-width:220px" required>
            </div>
            <div class="row">
              <input id="pm-watch" placeholder="무엇을 보면 아는가 (선택)" maxlength="400" style="flex:1;min-width:180px">
              <label class="field">숫자로 재기 <select id="pm-metric"><option value="">— 글로만 (Claude·병철이 상태를 적음)</option>${Object.entries(meta.metrics).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
              <input id="pm-arg" placeholder="상대 종목 / 개월" style="width:110px" hidden>
              <select id="pm-op" hidden><option value=">=">이상이어야 (≥)</option><option value="<=">이하여야 (≤)</option></select>
              <input type="number" id="pm-thr" step="any" placeholder="기준 값" style="width:80px" hidden>
              <button type="submit" class="send">전제 더하기</button>
            </div>
            <div id="pm-err" class="error"></div>
          </form>
          <div id="pm-list"></div>
        </div>
        <div class="panel" data-pfsub="opt" hidden>
          <div class="row"><b class="ptitle">3단계 · 비중 찾기 — 상관으로 본 손실 위험과 기대 수익의 최적해</b></div>
          <details class="howto"><summary class="tiny"><b>어떻게 계산하나 (낱낱의 개념 → 절차 → 큰 그림)</b></summary>
            <p class="tiny"><b>① 기대 수익</b> — 종목마다 1년에 얼마 벌 것으로 보나. 두 값을 섞습니다. <b>시장 값</b> = 무위험 수익률 + β × 시장 위험 프리미엄(5%p). β 는 S&P 500 이 1% 움직일 때 이 종목이 평균 몇 % 움직이나 — 많이 흔들리는 종목일수록 시장이 더 높은 수익을 요구한다는 생각입니다. <b>내 값</b> = 기업 분석 2단계의 기대 수익(연).</p>
            <p class="tiny"><b>② 믿음</b> — 쓴 기대 수익 = 시장 값 + 믿음 × (내 값 − 시장 값). 믿음 1 이면 내 값 그대로, 0 이면 시장 값만. 기대 수익 몇 %p 차이에 비중이 한 종목으로 쏠리는 걸 막는 장치입니다(블랙–리터만의 생각을 쉽게 줄인 것).</p>
            <p class="tiny"><b>③ 투자 근거가 기대 수익을 바꿈</b> — 그 종목의 '투자 근거' 전제 중 가장 나쁜 상태가 약화면 믿음 절반, 깨짐이면 믿음 0 + 비중 상한(계획 비중, 없으면 같은 비중 몫) — '늘리지 않는다'.</p>
            <p class="tiny"><b>④ 위험</b> — 종목 변동성과 종목끼리 상관으로 만든 공분산. 상관이 낮은 종목끼리 섞을수록 바구니 전체의 흔들림이 줄어듭니다. 기간: 1년 · 1년+최근 3개월 섞기(상관 경보가 울렸을 때) · 최근 3개월.</p>
            <p class="tiny"><b>⑤ 효율적 투자선</b> — '기대 수익 − 위험 싫어하는 정도 × 분산'이 가장 큰 비중을, 위험 싫어하는 정도를 바꿔 가며 구한 점들. 선 위의 점은 '같은 위험에서 기대 수익이 가장 큰 조합'입니다.</p>
            <p class="tiny"><b>⑥ 고르는 점</b> — 샤프 최대(위험 한 단위당 무위험을 넘는 수익이 가장 큼) · S&P 500 위험 안(연 변동성이 S&P 500 이하인 점 중 기대 수익 최대) · 최소 분산. 같은 비중·내 계획 비중과 나란히 보고, 점마다 지난 1년 S&P 500 과 견준 낙폭 판정을 붙입니다.</p>
            <p class="tiny"><b>⑦ 큰 그림</b> — 상관(기준 1)은 위험 쪽으로, 투자 근거(기준 2)는 기대 수익 쪽으로 들어가 한 계산에서 만납니다. 결과는 '어느 쪽으로 기우나'를 보는 지도이고, 비중은 병철이 정합니다.</p>
          </details>
          <div class="row">
            <label class="field">위험 기간 <select id="po-win"><option value="1y">1년</option><option value="mix">1년+최근 3개월 섞기</option><option value="3m">최근 3개월</option></select></label>
            <label class="field">내 기대 수익 믿음 <input type="range" id="po-trust" min="0" max="1" step="0.1" value="0.5"> <b id="po-trust-v">0.5</b></label>
            <label class="field">한 종목 최대 <select id="po-cap"><option value="0.25">25%</option><option value="0.35" selected>35%</option><option value="0.5">50%</option><option value="1">제한 없음</option></select></label>
            <label class="field"><input type="checkbox" id="po-idx" checked> S&P 500 지수 펀드도 후보로</label>
            <label class="field"><input type="checkbox" id="po-watch"> 기대 수익을 적은 '분석 중'도</label>
            <button type="button" class="send" id="po-run">계산</button>
          </div>
          <div id="po-out"><p class="tiny">[계산]을 누르면 매수 결정 종목으로 비중을 찾습니다.</p></div>
        </div>`;
      box.dataset.ready = "1";
      $("bd-pfnav").addEventListener("click", (e) => { const b = e.target.closest("[data-pf]"); if (b) pfSub(b.dataset.pf); });
      for (const id of ["pc-period", "pc-adj", "pc-hold"]) $(id).addEventListener("change", loadCorr);
      $("pm-metric").addEventListener("change", () => {
        const m = $("pm-metric").value;
        $("pm-op").hidden = $("pm-thr").hidden = !m;
        $("pm-arg").hidden = !(m === "corr_pair" || m === "group_corr");
        $("pm-arg").placeholder = m === "corr_pair" ? "상대 종목 티커" : "개월 (비우면 전체)";
        if (m === "corr_pair" || m === "group_corr") { $("pm-kind").value = "상관"; $("pm-op").value = "<="; }
        if (m === "drawdown" || m === "excess_since" || m === "rev_growth" || m === "op_margin" || m === "fcf_margin" || m === "div_yield") $("pm-op").value = ">=";
        if (m === "fwd_pe" || m === "pe" || m === "net_debt_ebitda") $("pm-op").value = "<=";
      });
      $("pm-form").addEventListener("submit", addPremise);
      $("pm-run").onclick = async () => { $("pm-run").textContent = "재는 중…"; await api("/build/check", { method: "POST" }); setTimeout(() => { $("pm-run").textContent = "숫자 전제 지금 다시 재기"; loadPremises(); }, 6000); };
      $("pm-list").addEventListener("click", premClick);
      $("pm-sigs").addEventListener("click", premClick);
      $("pm-cpre").addEventListener("toggle", () => { if ($("pm-cpre").open) loadCorrPremise(); });
      $("po-trust").addEventListener("input", () => { $("po-trust-v").textContent = $("po-trust").value; });
      $("po-run").addEventListener("click", loadOpt);
    }
    await loadList();
    $("pm-target").innerHTML = `<option value="">포트폴리오 전체</option>` + list.filter(p => p.stage !== "뺌").map(p => `<option value="${esc(p.ticker)}">${esc(p.ticker)} · ${esc(p.name)} (${esc(p.stage)}${p.horizon && p.stage === "매수 결정" ? ` ${p.horizon}개월` : ""})</option>`).join("");
    if (cur && list.some(p => p.ticker === cur)) $("pm-target").value = cur;
    loadCorr();
    loadPremises();
  }

  function pfSub(v) {
    for (const b of $("bd-pfnav").querySelectorAll("[data-pf]")) b.setAttribute("aria-pressed", b.dataset.pf === v);
    for (const el of $("bd-pf").querySelectorAll("[data-pfsub]")) el.hidden = el.dataset.pfsub !== v;
    if (v === "map") window.finPopt?.mountMap($("pp-map"));   // v71 fin_popt.js
    if (v === "cdrift") window.finPopt?.mountCorr($("pp-cdrift"));
  }

  async function loadCorr() {
    $("pc-out").innerHTML = `<p class="tiny">상관 계산 중…</p>`;
    let c;
    try { c = await api(`/build/corr?period=${$("pc-period").value}&adjust=${$("pc-adj").value}&holdings=${$("pc-hold").checked}`); }
    catch (e) { $("pc-out").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    if (!c.ok) { $("pc-out").innerHTML = `<p class="tiny">${esc(c.note)}</p>`; return; }
    const color = (r) => r == null ? "" : r >= 0
      ? `background:color-mix(in srgb, var(--clay) ${Math.round(r * 70)}%, transparent)`
      : `background:color-mix(in srgb, var(--indigo) ${Math.round(-r * 70)}%, transparent)`;
    const hz = (h) => h ? `${h}개월` : "보유";
    $("pc-out").innerHTML = `
      <div class="row bd-groups">${c.groups.map(g => `<span class="bd-grp"><b>${g.months}개월</b> ${g.symbols.map(esc).join(" · ")}${g.avg_corr != null ? ` <span class="tiny">평균 상관 ${num(g.avg_corr, 2)}</span>` : ""}</span>`).join("")}
        ${c.held_only.length ? `<span class="bd-grp"><b>보유만</b> ${c.held_only.map(esc).join(" · ")}</span>` : ""}<span class="tiny">전체 평균 상관 <b>${num(c.avg_corr, 2)}</b></span></div>
      <div class="tscroll"><table class="ftable bd-corr" data-nofold>
        <thead><tr><th></th>${c.symbols.map((s, i) => `<th class="num" title="${esc(c.names[i])}">${esc(s)}<br><small>${hz(c.horizon[i])}</small></th>`).join("")}<th class="num">변동성</th><th class="num">계획 비중</th></tr></thead>
        <tbody>${c.symbols.map((s, i) => `<tr><th title="${esc(c.names[i])}">${esc(s)} <small class="tiny">${hz(c.horizon[i])}</small></th>
          ${c.matrix[i].map((r, j) => `<td class="num${c.horizon[i] && c.horizon[i] === c.horizon[j] && i !== j ? " same" : ""}" style="${i === j ? "" : color(r)}">${i === j ? "—" : num(r, 2)}</td>`).join("")}
          <td class="num">${num(c.vol[i])}%</td><td class="num">${c.weights[s] != null ? num(c.weights[s]) + "%" : "–"}</td></tr>`).join("")}</tbody></table></div>
      ${c.high.length ? `<p class="tiny"><b>같이 움직이는 짝 (0.7 이상)</b> — ${c.high.map(h => `${esc(h.a)}·${esc(h.b)} ${num(h.r, 2)}${h.same_horizon ? " <b>(같은 기간 묶음)</b>" : ""}`).join(" · ")}</p>` : `<p class="tiny">0.7 넘게 같이 움직이는 짝은 없습니다.</p>`}
      <p class="tiny">${esc(c.reads)} · ${esc(c.period_label)} ${esc(c.start)}~${esc(c.end)} (${c.n_days}거래일) · ${esc(c.adjust_label)}${c.bench ? ` · 기준 ${esc(c.bench)}` : ""} · 굵은 테두리 칸 = 같은 기간 묶음끼리</p>`;
  }

  async function loadPremises() {
    const [s, all] = await Promise.all([loadSignals(), api("/build/picks")]);
    if (!$("pm-list")) return;
    if (s) {
      $("pm-check").textContent = s.check?.running ? "숫자 전제 재는 중…" : s.check?.at ? `숫자 전제 마지막 확인 ${s.check.at.slice(5, 16)}` : "";
      $("pm-sigs").innerHTML = s.signals.length ? `<div class="bd-sigs">${s.signals.map(x => `
        <div class="bd-sigc ${x.level === "강" ? "strong" : x.level === "확인" ? "due" : x.level === "참고" ? "info" : ""}">
          <div class="row"><b class="bd-st ${esc(x.level === "확인" || x.level === "참고" ? x.level : x.status)}">${esc(x.level)}${x.level === "강" || x.level === "약" ? ` · ${esc(x.status)}` : x.level === "확인" ? ` · 지금 ${esc(x.status)}` : ""}</b><b>${esc(x.ticker || "")} ${esc(x.name)}</b>
            ${x.horizon ? `<span class="tiny">${x.horizon}개월</span>` : ""}${x.weight ? `<span class="tiny">계획 비중 ${num(x.weight)}%</span>` : ""}<span class="badge">${esc(x.kind)}</span></div>
          <div>${esc(x.premise)}</div><div class="tiny">${esc(x.why || "")}</div><div class="bd-act">→ ${esc(x.action)}</div>
        </div>`).join("")}</div>` : `<p class="tiny">지금은 신호가 없습니다 — 전제가 모두 '유지'이거나 아직 재지 않았습니다.</p>`;
      $("pm-due").innerHTML = (s.upcoming || []).length ? `<p class="tiny"><b>다가오는 확인 (14일 안)</b> — ${s.upcoming.map(u => `${esc(u.due)}(${u.in_days}일 뒤) ${esc(u.ticker || "전체")}: ${esc(u.premise.slice(0, 60))}…`).join(" · ")}</p>` : "";
      if (s.check?.running) setTimeout(loadPremises, 5000);
    }
    const byT = {};
    const details = await Promise.all(all.picks.filter(p => p.premises).map(p => api(`/build/picks/${encodeURIComponent(p.ticker)}`).catch(() => null)));
    for (const d of details.filter(Boolean)) byT[d.ticker] = d;
    const sec = (title, rows) => rows.length ? `<h5 class="bd-ph">${title}</h5><div class="bd-prems">${rows.map(premRow).join("")}</div>` : "";
    // v59 Step 5: 종목마다 '투자 근거' 전제 아래 근거 카드(펼칠 때 읽음)
    const evBox = (t) => `<details class="bd-evidence" data-evt="${esc(t)}"><summary class="tiny">${esc(t)} 투자 근거 자료 — 근거 카드 펼치기</summary><div></div></details>`;
    $("pm-list").innerHTML = sec("포트폴리오 전체", all.portfolio_premises || [])
      + all.picks.filter(p => byT[p.ticker]).map(p => { const s = sec(`${esc(p.ticker)} · ${esc(p.name)} <span class="tiny">${esc(p.stage)}${p.horizon && p.stage === "매수 결정" ? ` ${p.horizon}개월` : ""}</span>`, byT[p.ticker].premises); return s ? s + evBox(p.ticker) : ""; }).join("")
      || `<p class="tiny">아직 전제가 없습니다. 위에서 대상(종목 또는 포트폴리오 전체)을 고르고 한 문장씩 적으세요.</p>`;
    for (const dEl of $("pm-list").querySelectorAll("details[data-evt]"))
      dEl.addEventListener("toggle", () => { if (dEl.open && !dEl.dataset.done) { dEl.dataset.done = "1"; window.finEvidence?.mount(dEl.querySelector("div"), dEl.dataset.evt); } });
  }

  async function loadCorrPremise() {
    const box = $("pm-cpre-out");
    box.innerHTML = `<p class="tiny">상관 계산 중…</p>`;
    let c;
    try { c = await api("/build/corr-premise"); } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    if (!c.ok) { box.innerHTML = `<p class="tiny">${esc(c.note || "")}</p>`; return; }
    const m = c.market;
    const flag = (p) => Math.abs(p.diff) >= 0.15 && Math.abs(p.z) >= 2 ? (p.diff > 0 ? " up" : " dn") : "";
    box.innerHTML = `
      ${m ? `<p class="tiny">평균 상관 — 원래 수익률 ${num(m.avg_raw_pre, 2)} → 최근 ${num(m.avg_raw_now, 2)} · 시장 몫을 뺀 고유 상관 ${num(m.avg_pre, 2)} → ${num(m.avg_now, 2)}
        (기준: ${esc(c.baseline?.end || "")} 1년, ${esc(c.baseline?.reason || "")})</p>` : ""}
      <div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>짝</th><th class="num">전제(1년)</th><th class="num">최근 3개월</th><th class="num">차이</th><th class="num">우연 폭의 몇 배</th><th class="num">원래 수익률 전제 → 최근</th><th>전제를 남긴 때</th></tr></thead>
      <tbody>${c.pairs.map(p => `<tr class="bd-cp${flag(p)}"><td>${esc(p.a)} · ${esc(p.b)}</td><td class="num">${num(p.pre, 2)}</td><td class="num">${num(p.now, 2)}</td>
        <td class="num ${cls(p.diff)}">${p.diff > 0 ? "+" : ""}${num(p.diff, 2)}</td><td class="num">${num(Math.abs(p.z), 1)}</td>
        <td class="num">${num(p.pre_raw, 2)} → ${num(p.now_raw, 2)}</td><td class="tiny">${esc(p.since)} · ${esc(p.reason)}</td></tr>`).join("")}</tbody></table></div>
      ${c.missing.length ? `<p class="tiny">전제가 없는 새 짝: ${c.missing.map(esc).join(" · ")} — 매수 결정 때 자동으로 남습니다.</p>` : ""}
      <p class="tiny">${esc(c.reads)}</p>
      <button type="button" class="mini" id="pm-cpre-reset">지금 1년 상관을 모든 짝의 새 전제로</button>`;
    $("pm-cpre-reset").onclick = async () => {
      if (!confirm("모든 짝의 전제한 상관을 지금 1년 값으로 바꿉니다. 지난 전제는 기록으로 남습니다.")) return;
      try { await api("/build/corr-premise", { method: "POST" }); loadCorrPremise(); loadPremises(); } catch (e) { alert(e.message); }
    };
  }

  let optChart = null;
  async function loadOpt() {
    const out = $("po-out");
    out.innerHTML = `<p class="tiny">일봉을 모아 계산 중… (처음엔 30초쯤)</p>`;
    const q = new URLSearchParams({ window: $("po-win").value, trust: $("po-trust").value, cap: $("po-cap").value, index: $("po-idx").checked, watch: $("po-watch").checked });
    let o;
    try { o = await api(`/build/optimize?${q}`); } catch (e) { out.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    if (!o.ok) { out.innerHTML = `<p class="tiny">${esc(o.note)}</p>`; return; }
    const keys = Object.keys(o.sets);
    const short = { sharpe: "샤프 최대", spyrisk: "S&P 500 위험 안", minvar: "최소 분산", equal: "같은 비중", plan: "내 계획" };
    const st = (a) => a.status ? `<b class="bd-st ${esc(a.status)}">${esc(a.status)}</b>` : "";
    out.innerHTML = `
      ${o.hint ? `<p class="bd-act">⚠ ${esc(o.hint)}</p>` : ""}
      <h5 class="bd-ph">종목마다 쓴 기대 수익 (연 %)</h5>
      <div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>종목</th><th>투자 근거</th><th class="num">β</th><th class="num">변동성</th><th class="num">시장 값</th><th class="num">내 값</th><th class="num">믿음</th><th class="num">쓴 값</th><th class="num">상한</th><th>왜</th></tr></thead>
      <tbody>${o.assets.map(a => `<tr><td title="${esc(a.name)}"><b>${esc(a.ticker)}</b> <small class="tiny">${esc(a.name)}</small></td><td>${st(a)}${a.premises.map(p => `<div class="tiny">#${p.id} ${esc(p.text.slice(0, 50))}…</div>`).join("")}</td>
        <td class="num">${num(a.beta, 2)}</td><td class="num">${num(a.vol)}%</td><td class="num">${num(a.prior)}%</td><td class="num">${a.view == null ? "–" : num(a.view) + "%"}</td>
        <td class="num">${num(a.trust, 2)}</td><td class="num"><b>${num(a.mu)}%</b></td><td class="num">${num(a.cap)}%</td><td class="tiny">${a.why.map(esc).join(" · ")}</td></tr>`).join("")}</tbody></table></div>
      <h5 class="bd-ph">비중 비교 (%)</h5>
      <div class="tscroll"><table class="ftable bd-opt" data-nofold><thead><tr><th>종목</th>${keys.map(k => `<th class="num" title="${esc(o.sets[k].label)}">${esc(short[k] || k)}</th>`).join("")}</tr></thead>
      <tbody>${o.assets.map((a, i) => `<tr><td>${esc(a.ticker)}</td>${keys.map(k => `<td class="num">${num(o.sets[k].w[i])}</td>`).join("")}</tr>`).join("")}
        <tr class="sum"><th>기대 수익(연)</th>${keys.map(k => `<td class="num">${num(o.sets[k].exp)}%</td>`).join("")}</tr>
        <tr class="sum"><th>예상 변동성(연)</th>${keys.map(k => `<td class="num">${num(o.sets[k].vol)}%</td>`).join("")}</tr>
        <tr class="sum"><th>샤프</th>${keys.map(k => `<td class="num">${num(o.sets[k].sharpe, 2)}</td>`).join("")}</tr>
        <tr class="sum"><th>지난 1년 S&P 500 대비</th>${keys.map(k => { const t = o.sets[k].tolerance || {}; return `<td class="num" title="${esc(t.verdict_text || "")}">${esc(t.verdict || "–")}${t.mdd != null ? `<br><small>낙폭 ${num(t.mdd)}%</small>` : ""}</td>`; }).join("")}</tr>
      </tbody></table></div>
      <div class="bd-optchart"><canvas id="po-chart"></canvas></div>
      <p class="tiny">${esc(o.reads)} · ${esc(o.rf_note)} · 위험 프리미엄 ${o.erp}%p · S&P 500 연 변동성 ${num(o.spy_vol)}% · ${esc(o.start)}~${esc(o.end)}${Object.keys(o.errors || {}).length ? ` · 일봉 받기 오류(저장된 일봉으로 계산): ${Object.entries(o.errors).map(([k, v]) => `${esc(k)} ${esc(String(v).slice(-20))}`).join(", ")}` : ""}</p>
      <p class="tiny"><b>${esc(o.not_advice)}</b></p>`;
    if (window.Chart) {
      if (optChart) optChart.destroy();
      const pts = keys.map(k => ({ label: short[k] || k, data: [{ x: o.sets[k].vol, y: o.sets[k].exp }], pointRadius: 6, showLine: false }));
      optChart = new Chart($("po-chart"), {
        type: "scatter",
        data: { datasets: [{ label: "효율적 투자선", data: o.frontier.map(p => ({ x: p.vol, y: p.exp })), showLine: true, pointRadius: 2, borderWidth: 1.5 }, ...pts,
          { label: "S&P 500 변동성", data: [{ x: o.spy_vol, y: Math.min(...o.frontier.map(p => p.exp)) }, { x: o.spy_vol, y: Math.max(...o.frontier.map(p => p.exp)) }], showLine: true, pointRadius: 0, borderDash: [4, 4], borderWidth: 1 }] },
        options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { labels: { boxWidth: 10, font: { size: 11 } } } },
          scales: { x: { title: { display: true, text: "예상 변동성 (연 %)" } }, y: { title: { display: true, text: "기대 수익 (연 %)" } } } },
      });
    }
  }

  function premRow(r) {
    const thr = r.metric ? `<span class="tiny">${esc(r.metric_ko || r.metric)}${r.arg ? ` (${esc(r.arg)})` : ""} ${esc(r.op)} ${num(r.threshold, 3)}${esc(r.unit || "")}${r.value != null ? ` · 지금 <b>${num(r.value, 3)}${esc(r.unit || "")}</b>` : ""}</span>` : `<span class="tiny">글로 된 전제</span>`;
    return `<div class="bd-prem" data-pid="${r.id}">
      <div class="row"><b class="bd-st ${esc(r.status)}">${esc(r.status)}</b><span class="badge">${esc(r.kind)}</span><span>${esc(r.text)}</span>
        <span class="row" style="margin-left:auto;gap:4px">${r.metric ? `<button type="button" class="mini" data-pcheck="${r.id}">재기</button>` : ""}
          <button type="button" class="mini" data-pstat="${r.id}">상태 적기</button><button type="button" class="mini" data-pdel="${r.id}" title="거두기">×</button></span></div>
      <div class="row">${thr}${r.watch ? `<span class="tiny">볼 것 — ${esc(r.watch)}</span>` : ""}</div>
      ${r.status_why ? `<div class="tiny">${esc(r.status_why)} <span>(${esc(who(r.checked_by))} ${esc((r.checked_at || "").slice(5, 16))})</span></div>` : ""}
      ${r.log?.length > 1 ? `<details class="tiny"><summary>지난 상태 ${r.log.length}</summary>${r.log.map(l => `<div>${esc((l.at || "").slice(5, 16))} <b>${esc(l.status)}</b> ${esc(l.why || "")} (${esc(who(l.by_who))})</div>`).join("")}</details>` : ""}
      <form class="row bd-pstat" data-pform="${r.id}" hidden>
        <select data-ps>${meta.premise_status.map(s => `<option${s === r.status ? " selected" : ""}>${esc(s)}</option>`).join("")}</select>
        <input data-pw placeholder="왜 — 날짜·숫자·출처" style="flex:1;min-width:200px" required><button type="submit" class="send">남기기</button><span class="error" data-perr></span>
      </form>
    </div>`;
  }

  async function premClick(e) {
    let b;
    const refresh = () => { if (tab === "pf") loadPremises(); else if (det) openPick(det.ticker, true); };
    if ((b = e.target.closest("[data-pdel]"))) {
      if (!confirm("이 전제를 거둘까요?")) return;
      await api(`/build/premises/${b.dataset.pdel}`, { method: "DELETE" }); refresh();
    } else if ((b = e.target.closest("[data-pcheck]"))) {
      b.textContent = "…";
      try { await api(`/build/premises/${b.dataset.pcheck}/check`, { method: "POST" }); } catch (er) { alert(er.message); }
      refresh();
    } else if ((b = e.target.closest("[data-pstat]"))) {
      const f = b.closest(".bd-prem").querySelector("[data-pform]");
      f.hidden = !f.hidden;
      if (!f.dataset.bound) {
        f.dataset.bound = "1";
        f.addEventListener("submit", async (ev) => {
          ev.preventDefault();
          try { await api(`/build/premises/${f.dataset.pform}/status`, { method: "PUT", body: { status: f.querySelector("[data-ps]").value, why: f.querySelector("[data-pw]").value } }); refresh(); }
          catch (er) { f.querySelector("[data-perr]").textContent = er.message; }
        });
      }
    }
  }

  async function addPremise(e) {
    e.preventDefault();
    $("pm-err").textContent = "";
    const m = $("pm-metric").value;
    try {
      await api("/build/premises", { method: "POST", body: {
        ticker: $("pm-target").value || null, kind: $("pm-kind").value, text: $("pm-text").value, watch: $("pm-watch").value || null,
        metric: m || null, arg: m ? ($("pm-arg").value || null) : null, op: m ? $("pm-op").value : null, threshold: m && $("pm-thr").value !== "" ? Number($("pm-thr").value) : null } });
      $("pm-text").value = ""; $("pm-watch").value = ""; $("pm-thr").value = ""; $("pm-arg").value = "";
      loadPremises();
    } catch (er) { $("pm-err").textContent = er.message; }
  }

  // ---------------------------------------------------------------- 시작
  async function init() {
    inited = true;
    shell();
    try { meta = await api("/build/meta"); } catch (e) { $("fv-build").innerHTML = `<div class="panel"><p class="error">${esc(e.message)}</p></div>`; inited = false; return false; }
    return true;
  }

  document.addEventListener("finbuild", async () => {
    if (!inited && !(await init())) return;
    loadSignals();
    setTab(tab);
  });
  window.finBuild = { open: (t) => { cur = String(t || "").toUpperCase(); tab = "pick"; window.finUI?.setView("build"); } };
})();
