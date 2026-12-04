// AI 대화 (v17 Claude 대화 → v19 여러 회사 모델 → v22 대시보드 아래 대화창, Claude 화면처럼 입력 칸이 맨 아래): 대화 목록 · 모델 고르기(한 모델 / 여럿 함께) · 메시지(1초마다 새로 받음) ·
// 여럿에게 물으면 모델마다 칸을 나란히 · '이 답이 낫다' · 허락 카드 · Cowork 우편함 · 모델 관리(키·비용·내 모델·모델 찾기) · 업데이트 적용.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const LAST_KEY = "orchestra-chat-last", PICK_KEY = "orchestra-chat-models";
  const CLAUDE = "claude";
  let cur = null, msgs = [], byId = new Map(), approvals = [], thread = null, mailbox = [], auto = null;
  let runs = new Map(), active = [], picks = {};
  let timer = null, busyPoll = false, inited = false, sig = "", openGroups = new Set(), delArm = null, shown = false;
  let ov = null, mode = "one", selected = ["auto"], maxPar = 4;
  const mdCache = new Map();
  const EXAMPLES = "";   // v50: 빈 대화는 Claude 화면처럼 가운데 인사 + 입력 칸 (#cl-hello · #cl-sugg)

  // 회사마다 색 (hue) — 다크/라이트는 CSS 가 밝기를 바꿈
  const HUE = { anthropic: 225, openai: 160, google: 210, "x-ai": 0, deepseek: 235, qwen: 265, moonshotai: 30, "z-ai": 195, mistralai: 20, meta: 205, "meta-llama": 205 };
  const AUTO = "auto";
  const hueOf = (key) => {
    if (key === AUTO) return 42;
    if (key === CLAUDE) return HUE.anthropic;
    const v = (String(key).split(":")[1] || "").split("/")[0];
    if (v in HUE) return HUE[v];
    let h = 0; for (const c of v) h = (h * 31 + c.charCodeAt(0)) % 360;
    return h;
  };

  async function api(path, opts = {}) {
    const res = await fetch(`/api/chat${path}`, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                                  body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) {
      const d = body?.detail;
      throw new Error(typeof d === "string" ? d : Array.isArray(d) ? "입력을 확인해 주세요" : `오류 ${res.status}`);
    }
    return body;
  }
  const enc = (k) => k.split("/").map(encodeURIComponent).join("/");

  // ---------------------------------------------------------------- 마크다운 (모델 답)
  function inline(s) {   // s 는 esc 된 글
    return s.replace(/`([^`]+)`/g, "<code>$1</code>")
            .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
            .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
            .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
  }

  function md(text) {
    const out = [];
    let para = [], list = null, table = null, code = null;
    const fPara = () => { if (para.length) out.push(`<p>${para.map(l => inline(esc(l))).join("<br>")}</p>`); para = []; };
    const fList = () => { if (list) out.push(`<${list.tag}>${list.items.map(i => `<li>${inline(esc(i))}</li>`).join("")}</${list.tag}>`); list = null; };
    const fTable = () => {
      if (!table) return;
      const [h, ...rows] = table;
      out.push(`<div class="tscroll"><table class="ftable mdt" data-nofold><thead><tr>${h.map(c => `<th>${inline(esc(c))}</th>`).join("")}</tr></thead>`
        + `<tbody>${rows.map(r => `<tr>${r.map(c => `<td>${inline(esc(c))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
      table = null;
    };
    for (const raw of (text || "").replace(/\r/g, "").split("\n")) {
      if (code) {
        if (/^\s*```/.test(raw)) { out.push(`<pre class="chcode"${code.lang ? ` data-lang="${esc(code.lang)}"` : ""}><code>${esc(code.lines.join("\n"))}</code></pre>`); code = null; }
        else code.lines.push(raw);
        continue;
      }
      const l = raw.trim();
      let m;
      if ((m = raw.match(/^\s*```\s*([\w+-]*)/))) { fPara(); fList(); fTable(); code = { lang: m[1], lines: [] }; continue; }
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
    if (code) out.push(`<pre class="chcode"><code>${esc(code.lines.join("\n"))}</code></pre>`);
    fPara(); fList(); fTable();
    return out.join("");
  }

  function mdc(m) {
    const k = `${m.id}:${m.body.length}`;
    if (!mdCache.has(k)) mdCache.set(k, md(m.body));
    return mdCache.get(k);
  }

  // ---------------------------------------------------------------- 모델 (칩 · 고르기)
  // v69.3 통로가 막힌 까닭 (Gemini 는 키가 아니라 하루 상한·로그인 때문일 때가 많음)
  const provWhy = (name) => ((ov?.providers || []).find(p => p.name === name) || {}).why || "";
  const isKeyless = (p) => !p.key_env;   // Gemini 통로 (Vertex 로그인·유료 키·CLI)
  function modelList() {   // 칩으로 보일 모델: Claude + 켜 둔 내 모델
    const keyOK = Object.fromEntries((ov?.providers || []).map(p => [p.name, p.has_key]));
    const out = [
      { key: AUTO, label: "자동", company: "Jev가 고름", ok: !!keyOK.openrouter,
        title: keyOK.openrouter ? `Jev 가 부탁마다 고릅니다 (기본): ${routeTable()}, 노력 정도(${(ov?.router?.efforts || []).map(e => e.label).join("·") || "낮음~최대"}). 글에 'Opus 로 답해줘'처럼 콕 집으면 그 모델로. 한 번에 0.01원 안쪽.`
          : "OpenRouter 키가 있어야 Jev 가 고를 수 있습니다" },
      { key: CLAUDE, label: "Claude", company: "Anthropic · 구독", ok: true, title: "노트북의 Claude Code 엔진 (구독). 코드 수정도 할 수 있습니다." }];
    for (const m of ov?.models || []) {
      if (!m.enabled) continue;
      const ok = !!keyOK[m.provider];
      const via = m.provider === "openrouter" ? "" : ` · ${(ov?.providers || []).find(p => p.name === m.provider)?.label || m.provider}`;   // v50: NVIDIA 등 다른 통로
      out.push({ key: m.key, label: m.label, company: (m.company || "") + via, ok, price: m,
                 title: ok ? `${m.model_id} · 100만 토큰당 ${price(m.price_in)} / ${price(m.price_out)}`
                   : (provWhy(m.provider) ? `지금 못 씀 — ${provWhy(m.provider)}` : `${m.provider} 키가 아직 없습니다 — 모델 관리를 보세요`) });
    }
    return out;
  }
  // 자동 고르기 칸 표 (config ai_providers.json router.levels — 칸이 늘면 여기도 저절로)
  const routeTable = () => (ov?.router?.levels || []).filter(l => l.allowed).map(l => `${l.name} → ${l.label}`).join(" · ") || "기초 → 무료 모델 · 보통 → Haiku · 어려움 → Sonnet · 아주 어려움 → Opus";
  const defaultSel = () => (!ov || (ov.router?.default_auto !== false && ov.router?.usable !== false && (ov.providers || []).some(p => p.name === "openrouter" && p.has_key))) ? [AUTO] : [CLAUDE];
  // 100만 토큰당 달러 — 0 = 무료, 1 달러 아래는 유효숫자 2~3자리까지 (전에는 소수 둘째 자리에서 잘려 $0.042 가 0.04, $0.004 가 0.00 으로 보였음)
  const fmtP = (v) => v == null ? "?" : v === 0 ? "무료" : v < 0.01 ? v.toPrecision(2) : v < 1 ? (+v.toFixed(3)).toString() : v < 10 ? (+v.toFixed(2)).toString() : Math.round(v);
  const labelOf = (key) => key === AUTO ? "자동(Jev)" : key === CLAUDE ? "Claude" : (ov?.models || []).find(m => m.key === key)?.label || key.split("/").pop();

  function drawPicker() {
    const list = modelList();
    if (ov) {   // 모델 목록을 받은 뒤에만 고른 것을 거른다 (받기 전엔 대화에 저장된 고른 모델을 그대로)
      const okKeys = new Set(list.filter(m => m.ok).map(m => m.key));
      selected = selected.filter(k => okKeys.has(k));
    }
    if (!selected.length) selected = defaultSel();
    if (mode === "one" && selected.length > 1) selected = [selected[0]];
    for (const b of document.querySelectorAll(".chpick [data-mode]")) b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
    $("ch-models").innerHTML = list.map(m => `<button type="button" class="mchip${selected.includes(m.key) ? " on" : ""}" data-k="${esc(m.key)}"
        style="--h:${hueOf(m.key)}" aria-pressed="${selected.includes(m.key)}" ${m.ok ? "" : "disabled"} title="${esc(m.title || "")}">
        <i class="dot"></i><span>${esc(m.label)}</span><small>${esc(m.company)}</small></button>`).join("")
      + (list.length === 1 ? `<span class="tiny chnokey">다른 회사 모델은 OpenRouter 키를 넣으면 여기 나타납니다 — <a href="#" data-openmgr>모델 관리</a></span>` : "");
    $("ch-model-wrap").hidden = !selected.includes(CLAUDE);
    const ml = $("cl-mlabel");
    if (ml) ml.textContent = selected.length > 1 ? `${selected.length}개 모델 함께` : selected[0] === CLAUDE && $("ch-model").value ? `Claude ${$("ch-model").selectedOptions[0]?.textContent || ""}` : labelOf(selected[0] || AUTO);
    $("ch-pickhint").textContent = selected.includes(AUTO) ? `자동(기본): Jev 가 부탁을 읽고 고릅니다 — ${routeTable()} · 노력 정도도. 칩을 직접 고르면 그 모델로`
      : mode === "many" ? `같은 질문에 ${selected.length}개 모델이 나란히 답합니다 (최대 ${maxPar})` : "고른 모델 하나가 답합니다";
  }

  function choose(key) {
    if (mode === "one") selected = [key];
    else if (selected.includes(key)) { if (selected.length > 1) selected = selected.filter(k => k !== key); }
    else if (selected.length < maxPar) selected = [...selected, key];
    else { $("ch-err").textContent = `한 번에 ${maxPar}개까지 함께 물을 수 있습니다.`; return; }
    $("ch-err").textContent = "";
    remember();
    drawPicker();
    if (mode === "one") $("cl-mpick").open = false;
  }

  function remember() {
    try { localStorage.setItem(PICK_KEY, JSON.stringify({ mode, selected })); } catch (e) { /* 무시 */ }
  }

  function fromThread(t) {
    const p = (t?.participants || []).filter(Boolean);
    if (p.length) { selected = p; mode = p.length > 1 ? "many" : "one"; }
    else { selected = defaultSel(); mode = "one"; }   // 따로 고른 적 없는 대화 = 자동(Jev)
    drawPicker();
  }

  async function loadModels() {
    try { ov = await api("/models"); maxPar = ov.max_parallel || 4; } catch (e) { ov = ov || { providers: [], models: [] }; }
    drawPicker();
    drawMgr();
  }

  // ---------------------------------------------------------------- 대화 목록
  async function loadThreads() {
    let list;
    try { list = await api(`/threads?archived=${$("ch-archived").checked}`); } catch (e) { return; }
    const waiting = list.reduce((a, t) => a + (t.waiting || 0), 0);
    const b = $("chat-badge");
    b.hidden = !waiting; b.textContent = waiting ? `허락 ${waiting}` : "";
    $("ch-threads").innerHTML = list.length ? list.map(t => {
      let parts = [];
      try { parts = JSON.parse(t.participants || "null") || []; } catch (e) { parts = []; }
      const dots = parts.length > 1 || (parts[0] && parts[0] !== CLAUDE) ? `<span class="tdots">${parts.map(k => `<i style="--h:${hueOf(k)}" title="${esc(labelOf(k))}"></i>`).join("")}</span>` : "";
      return `<button type="button" class="chthread${t.id === cur ? " on" : ""}${t.archived ? " arch" : ""}" data-t="${t.id}">
        <span class="cht">${dots}${esc(t.title)}</span>
        ${t.run_state === "도는 중" || t.waiting || t.mailbox ? `<span class="tiny">${[t.run_state === "도는 중" ? "<b>답하는 중</b>" : "", t.waiting ? `<b class="warn">허락 ${t.waiting}</b>` : "", t.mailbox ? `Cowork 대기 ${t.mailbox}` : ""].filter(Boolean).join(" · ")}</span>` : ""}
      </button>`;
    }).join("") : `<p class="tiny">아직 대화가 없습니다.</p>`;
  }

  async function loadStatus() {
    try {
      const s = await api("/status");
      const lines = [];
      lines.push(`Claude 엔진 ${s.sdk ? `claude-agent-sdk ${esc(s.sdk)}` : "<b class='warn'>없음</b>"} · ${s.auth === "api" ? "API 키(종량제)" : "구독 로그인"}`
        + (s.auth === "subscription" && s.logged_in ? " · 로그인됨" : ""));
      for (const p of s.ai?.providers || []) lines.push(`${esc(p.label)} ${p.has_key ? "키 있음" : isKeyless(p) ? `<span class="warn">지금 못 씀</span> (${esc(p.why || "준비 안 됨")})` : `<span class="warn">키 없음</span> (.env ${esc(p.key_env)})`}`);
      for (const h of s.hints || []) lines.push(`<span class="warn">${esc(h)}</span>`);
      $("ch-status").innerHTML = lines.join("<br>");
    } catch (e) { $("ch-status").textContent = e.message; }
  }

  // ---------------------------------------------------------------- 한 대화
  async function openThread(tid) {
    cur = tid; msgs = []; byId = new Map(); approvals = []; runs = new Map(); active = []; picks = {}; sig = ""; openGroups = new Set(); thread = null;
    try { localStorage.setItem(LAST_KEY, String(tid)); } catch (e) { /* 무시 */ }
    $("ch-log").innerHTML = "";
    await poll(true);
    fromThread(thread);
    loadThreads();
    $("ch-input").focus({ preventScroll: true });
  }

  function afterId() {
    const streaming = msgs.filter(m => m.meta?.streaming).map(m => m.id);
    if (streaming.length) return Math.min(...streaming) - 1;
    return msgs.length ? msgs[msgs.length - 1].id : 0;
  }

  async function poll(force = false) {
    if (!cur || busyPoll) return;
    busyPoll = true;
    try {
      const d = await api(`/threads/${cur}?after=${afterId()}`);
      thread = d.thread; approvals = d.approvals; mailbox = d.mailbox || []; auto = d.autoallow || null; drawAuto();
      active = d.active || []; picks = d.picks || {};
      for (const r of d.runs || []) runs.set(r.id, r);
      if (d.run && !runs.has(d.run.id)) runs.set(d.run.id, d.run);
      for (const m of d.messages) {
        if (byId.has(m.id)) Object.assign(byId.get(m.id), m);
        else { byId.set(m.id, m); msgs.push(m); }
      }
      draw(force);
      $("ch-err").textContent = "";
    } catch (e) {
      if (/없습니다/.test(e.message)) { cur = null; try { localStorage.removeItem(LAST_KEY); } catch (_) { /* 무시 */ } drawEmpty(); loadThreads(); }
      else $("ch-err").textContent = `서버에 닿지 않습니다 (${e.message}) — 다시 켜는 중이면 잠시 뒤 저절로 이어집니다.`;
    } finally { busyPoll = false; }
    schedule();
  }

  const busy = () => active.length > 0;

  function schedule() {
    clearTimeout(timer);
    if (!shown) return;
    timer = setTimeout(() => poll(), busy() || approvals.length ? 900 : 5000);
  }

  function drawEmpty() {
    $("ch-title").textContent = "새 대화";
    setEmpty(true);
    $("ch-sub").textContent = "";
    for (const id of ["ch-rename", "ch-archive", "ch-delete", "ch-stop"]) $(id).hidden = true;
    $("ch-log").innerHTML = EXAMPLES;
    selected = defaultSel(); mode = "one"; drawPicker();   // 새 대화 = 자동(Jev)
    $("ch-approvals").innerHTML = "";
    auto = null; drawAuto();
    $("ch-run").textContent = "";
    $("ch-send").disabled = false; $("ch-send").hidden = false;
  }

  // v50: 빈 대화 = 가운데 인사 · 입력 칸 (Claude 첫 화면처럼)
  function greet() {
    const h = new Date().getHours();
    return h < 5 ? "늦은 밤이에요, 병철님" : h < 12 ? "좋은 아침이에요, 병철님" : h < 18 ? "좋은 오후예요, 병철님" : "좋은 저녁이에요, 병철님";
  }
  function setEmpty(on) {
    $("cl-main").classList.toggle("empty", on);
    if (on) $("cl-greet").textContent = greet();
  }

  function nearBottom() {
    const el = $("ch-log");
    return el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  }

  const secs = (r) => Math.max(0, Math.round((Date.now() - new Date(String(r.started_at).replace(" ", "T")).getTime()) / 1000));
  const isClaudeRun = (r) => (r?.engine || "claude") === "claude";
  const runKey = (r) => isClaudeRun(r) ? CLAUDE : r?.model;

  function runFoot(r) {
    if (!r) return "";
    if (r.state === "도는 중") return `답하는 중 · ${secs(r)}초`;
    const x = r.result || {};
    const bits = [];
    if (x.duration_s != null) bits.push(`${x.duration_s}초`);
    if (isClaudeRun(r)) { if (x.turns) bits.push(`${x.turns}번 오감`); if (x.tokens_in) bits.push(`읽음 ${(x.tokens_in / 1000).toFixed(0)}k(캐시 ${Math.round(100 * (x.tokens_cached || 0) / x.tokens_in)}%) · 씀 ${((x.tokens_out || 0) / 1000).toFixed(1)}k`); if (x.auth === "api" && x.cost_usd != null) bits.push(`$${Number(x.cost_usd).toFixed(3)}`); }
    else {
      if (x.tool_calls) bits.push(`도구 ${x.tool_calls}번`);
      if (x.writes) bits.push(`<b>저장 ${x.writes}</b>`);
      if (x.cost_usd != null) bits.push(`$${Number(x.cost_usd).toFixed(4)}${x.estimated ? "(추정)" : ""}`);
      if (x.tokens_in || x.tokens_out) bits.push(`${((x.tokens_in || 0) / 1000).toFixed(1)}k→${((x.tokens_out || 0) / 1000).toFixed(1)}k 토큰`);
    }
    if (r.state !== "끝") bits.push(`<span class="warn">${esc(r.state)}</span>`);
    return bits.join(" · ");
  }

  function whoHead(r) {
    const k = runKey(r);
    const m = (ov?.models || []).find(x => x.key === k);
    return `<div class="chwho" style="--h:${hueOf(k)}"><i class="dot"></i><b>${esc(r?.label || labelOf(k))}</b>${m?.company ? ` <span class="tiny">${esc(m.company)}</span>` : isClaudeRun(r) ? ` <span class="tiny">Anthropic · 구독</span>` : ""}</div>`;
  }

  // 메시지 묶음 → HTML (도구 줄은 접어서)
  function renderMsgs(list, opts = {}) {
    const parts = [];
    let group = [];
    const flush = () => {
      if (!group.length) return;
      const key = group[0].id;
      const errs = group.filter(g => g.meta?.error).length, wrote = group.filter(g => g.meta?.write).length;
      parts.push(`<details class="chtools" data-g="${key}"${openGroups.has(key) ? " open" : ""}><summary>도구 ${group.length}번 사용${wrote ? ` · 저장 ${wrote}` : ""}${errs ? ` · 안 된 것 ${errs}` : ""} — ${esc(group[group.length - 1].body.slice(0, 90))}</summary>`
        + `<ol>${group.map(g => `<li class="${g.meta?.error ? "bad" : g.meta?.write ? "wr" : ""}">${esc(g.body)}</li>`).join("")}</ol></details>`);
      group = [];
    };
    for (const m of list) {
      if (m.role === "tool") { group.push(m); continue; }
      flush();
      if (m.role === "assistant") {
        if (!m.body && !m.meta?.streaming) continue;
        parts.push(`<div class="chmsg ai${opts.col ? " col" : ""}"><div class="md">${mdc(m)}${m.meta?.streaming ? `<span class="caret">▍</span>` : ""}${m.meta?.cut ? ` <span class="tiny">(끊김)</span>` : ""}</div>`
          + (m.meta?.streaming || !m.body ? "" : `<div class="clacts"><button type="button" class="clact" data-copy="${m.id}" title="복사" aria-label="복사"><svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true"><rect x="7" y="7" width="9.5" height="9.5" rx="2" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M13 4.5H5.5A1.5 1.5 0 0 0 4 6v7.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg></button></div>`)
          + `</div>`);
      } else if (m.role === "error") parts.push(`<div class="chmsg err"><b>안 됐습니다</b><div class="md">${mdc(m)}</div></div>`);
      else if (m.role === "cowork") {
        const src = m.meta?.sources || [];
        parts.push(`<div class="chmsg cw"><div class="cwhead"><span class="badge ok">Cowork 답</span> <span class="tiny">우편함 #${m.meta?.mailbox ?? ""} · ${esc(m.created_at.slice(5, 16))}</span></div>`
          + `<div class="md">${mdc(m)}</div>`
          + (src.length ? `<details class="dzsrc"><summary class="tiny">자료 ${src.length}개</summary><ol>${src.map(r => `<li>${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title || r.url)}</a>` : esc(r.title)}${r.date ? ` <span class="tiny">${esc(r.date)}</span>` : ""}</li>`).join("")}</ol></details>` : "")
          + `</div>`);
      } else parts.push(`<div class="chmsg sys"><div class="md">${mdc(m)}</div></div>`);
    }
    flush();
    return parts.join("");
  }

  function thinking() { return `<div class="chmsg ai thinking"><span class="clspark live" aria-hidden="true"></span> <span class="tiny">생각하는 중</span></div>`; }

  function columns(turn, rs, by) {
    const picked = picks[turn];
    const done = rs.filter(r => r.state === "끝").length;
    return `<div class="chcols" style="--n:${rs.length}">${rs.map(r => {
      const list = by[r.id] || [];
      const live = r.state === "도는 중";
      const isPick = picked === r.id;
      const streaming = list.some(m => m.meta?.streaming);
      return `<div class="chcol${isPick ? " picked" : ""}" style="--h:${hueOf(runKey(r))}">
        <div class="chcolhead">${whoHead(r)}${isPick ? `<span class="badge ok">고른 답</span>` : ""}</div>
        <div class="chcolbody">${renderMsgs(list, { col: true })}${live && !streaming ? thinking() : ""}${!live && !list.some(m => m.role === "assistant" && m.body) && !list.some(m => m.role === "error") ? `<p class="tiny">답이 없습니다.</p>` : ""}</div>
        <div class="chcolfoot"><span class="tiny">${runFoot(r)}</span>
          ${live ? `<button type="button" class="mini danger" data-stoprun="${r.id}">멈춤</button>`
                 : r.state === "끝" && done > 1 ? `<button type="button" class="mini${isPick ? " on" : ""}" data-pick="${r.id}" data-turn="${turn}" title="${isPick ? "다시 누르면 고른 것을 지웁니다" : "같은 질문의 답 중 이 답이 가장 낫다고 표시 — 모델 관리에서 모델마다 몇 번 골랐는지 보입니다"}">${isPick ? "✓ 이 답이 낫다" : "이 답이 낫다"}</button>` : ""}
        </div></div>`;
    }).join("")}</div>`;
  }

  function draw(force) {
    if (!thread) return;
    $("ch-title").textContent = thread.title;
    const cowork = mailbox.filter(b => b.state === "대기" || b.state === "처리 중");
    $("ch-sub").innerHTML = [`#${thread.id}`,
      cowork.length ? `Cowork 우편함 ${cowork.map(b => `#${b.id} ${esc(b.state)} <a data-mcancel="${b.id}" title="취소">×</a>`).join(", ")}` : ""].filter(Boolean).join(" · ");
    for (const id of ["ch-rename", "ch-archive", "ch-delete"]) $(id).hidden = false;
    $("ch-archive").textContent = thread.archived ? "보관 풀기" : "보관";
    if (document.activeElement !== $("ch-model")) $("ch-model").value = thread.model || "";
    const b = busy();
    $("ch-stop").hidden = !b;
    $("ch-send").hidden = b;
    $("ch-send").disabled = b;
    setEmpty(!msgs.length && !b);
    const allRuns = [...runs.values()];
    const live = allRuns.filter(r => active.includes(r.id));
    if (b) $("ch-run").textContent = `답하는 중 · ${live.map(r => `${r.label || labelOf(runKey(r))} ${secs(r)}초`).join(", ")}`;
    else {
      const last = allRuns.length ? allRuns[allRuns.length - 1] : null;
      const lastTurn = last?.turn_id;
      const group = lastTurn ? allRuns.filter(r => r.turn_id === lastTurn) : last ? [last] : [];
      const cost = group.reduce((a, r) => a + (isClaudeRun(r) ? 0 : Number(r.result?.cost_usd || 0)), 0);
      $("ch-run").innerHTML = group.length ? `지난 답 · ${group.map(r => `${esc(r.label || labelOf(runKey(r)))} ${r.result?.duration_s ?? "?"}초${r.state !== "끝" ? `(${esc(r.state)})` : ""}`).join(", ")}${cost ? ` · $${cost.toFixed(4)}` : ""}` : "";
    }

    const s = msgs.map(m => `${m.id}:${m.body.length}:${m.meta?.streaming ? 1 : 0}`).join(",") + "|" + approvals.map(a => a.id).join(",") + "|" + b
      + "|" + allRuns.map(r => `${r.id}${r.state}${r.result?.steps ?? ""}`).join(",") + "|" + JSON.stringify(picks) + "|" + (b ? Math.floor(Date.now() / 5000) : 0);
    if (s === sig && !force) return;
    sig = s;
    const stick = force || nearBottom();
    const byTurn = {};
    for (const r of allRuns) if (r.turn_id) (byTurn[r.turn_id] ??= []).push(r);
    const mixed = allRuns.some(r => !isClaudeRun(r)) || (thread.participants || []).some(k => k !== CLAUDE);
    const out = [];
    let multi = null, lin = [], linRun = null;
    const flushLin = () => {
      if (!lin.length) return;
      out.push(renderMsgs(lin));
      lin = [];
    };
    const endRun = () => {   // 한 모델 답이 끝나면 아래에 작은 요약
      if (linRun && mixed) { const r = runs.get(linRun); if (r && r.state !== "도는 중") { flushLin(); out.push(`<div class="chfoot tiny">${runFoot(r)}</div>`); } }
      linRun = null;
    };
    const closeMulti = () => { if (multi) { out[multi.idx] = columns(multi.turn, multi.rs, multi.by); multi = null; } };
    for (const m of msgs) {
      if (m.role === "user") {
        flushLin(); endRun(); closeMulti();
        const asked = (m.meta?.models || []);
        const rt = m.meta?.route;
        out.push(`<div class="chmsg me"><div class="bub">${esc(m.body)}</div>${m.meta?.to_cowork ? `<span class="tiny">Cowork 에 맡김</span>`
          : asked.length > 1 ? `<span class="tiny">→ ${asked.map(k => esc(labelOf(k))).join(", ")}</span>` : ""}`
          + (rt ? `<div class="chroute${rt.fallback ? " warn" : ""}" title="${esc(rt.why || "")}">Jev: ${rt.level_label ? `${esc(rt.level_label)} → ` : ""}<b>${esc(rt.label || "")}</b>`
            + `${rt.cost_usd ? ` · $${Number(rt.cost_usd).toFixed(5)}` : ""}${rt.note ? ` · ${esc(rt.note)}` : ""}<span class="tiny"> — ${esc(rt.why || "")}</span></div>` : "")
          + `</div>`);
        const rs = byTurn[m.id] || [];
        if (rs.length > 1) { multi = { turn: m.id, rs, by: {}, idx: out.length }; out.push(""); }
        continue;
      }
      if (multi && m.run_id && multi.rs.some(r => r.id === m.run_id)) { (multi.by[m.run_id] ??= []).push(m); continue; }
      if (m.run_id && m.run_id !== linRun && (m.role === "assistant" || m.role === "tool")) {
        flushLin(); endRun();
        linRun = m.run_id;
        if (mixed) out.push(whoHead(runs.get(m.run_id) || { engine: "claude" }));
      }
      lin.push(m);
    }
    flushLin(); endRun(); closeMulti();
    const liveSingle = live.filter(r => !(byTurn[r.turn_id]?.length > 1));
    for (const r of liveSingle) if (!msgs.some(m => m.run_id === r.id && m.meta?.streaming)) { if (mixed && !msgs.some(m => m.run_id === r.id)) out.push(whoHead(r)); out.push(thinking()); }
    keepUI($("ch-log"), out.join("") || EXAMPLES);   // 답이 흐르는 동안에도 펼친 도구 칸·선택 유지
    if (stick) $("ch-log").scrollTop = $("ch-log").scrollHeight;
    drawApprovals();
  }

  function detail(a) {
    const i = a.input || {};
    if (a.tool === "Edit" || a.tool === "MultiEdit") {
      const edits = i.edits || [{ old_string: i.old_string, new_string: i.new_string }];
      return edits.slice(0, 6).map(e => `<div class="diff"><pre class="del">${esc((e.old_string || "").slice(0, 3000))}</pre><pre class="add">${esc((e.new_string || "").slice(0, 3000))}</pre></div>`).join("");
    }
    if (a.tool === "Write") return `<pre class="add">${esc((i.content || "").slice(0, 4000))}${(i.content || "").length > 4000 ? "\n…" : ""}</pre>`;
    if (a.tool === "Bash" || a.tool === "PowerShell") return `<pre class="chcode"><code>${esc(i.command || "")}</code></pre>`;
    return `<pre class="chcode"><code>${esc(JSON.stringify(i, null, 2).slice(0, 3000))}</code></pre>`;
  }

  // ---------------------------------------------------------------- 자동 허락 (v27): 켠 종류는 묻지 않고 허락 — 위험한 명령·비밀값·결정 기록은 그래도 물음/막음
  const AUTO_KIND = { Edit: "edit", Write: "edit", MultiEdit: "edit", NotebookEdit: "edit", Bash: "bash", PowerShell: "bash", Read: "read", Glob: "read", Grep: "read", LS: "read" };
  function drawAuto() {
    const el = $("ch-auto"); if (!el) return;
    if (!cur || !auto) { el.hidden = true; el.innerHTML = ""; return; }
    el.hidden = false;
    const n = auto.now || {};
    const box = (k, label) => `<label class="field" title="${esc(auto.kinds?.[k] || "")}"><input type="checkbox" data-auto="${k}" ${n[k] ? "checked" : ""}> ${label}</label>`;
    el.innerHTML = `<b class="tiny">자동 허락</b>${box("edit", "파일 고치기")}${box("bash", "명령 실행")}${box("read", "밖 파일 읽기")}
      <span class="tiny">${n.scope === "thread" ? "이 대화에 따로 정함" : "새 대화 기본값을 따름"}${auto.count ? ` · 묻지 않고 허락한 것 ${auto.count}건` : ""}</span>
      <button type="button" class="mini" data-autodef="1" title="지금 고른 것을 앞으로 새로 여는 대화의 기본값으로">새 대화 기본값으로</button>
      ${n.scope === "thread" ? `<button type="button" class="mini" data-autoreset="1">기본값 따르기</button>` : ""}
      <span class="tiny" title="지우기·git push/reset/commit·패키지 설치·프로세스 끄기, DB 를 읽기 전용(mode=ro)이 아니게 여는 명령, 결정 기록은 켜 두어도 묻습니다. 비밀값(.env)·C:\\orchestra 밖 고치기·data 폴더 고치기는 늘 막습니다.">ⓘ 그래도 묻는 것</span>`;
  }
  async function setAuto(scope) {
    const el = $("ch-auto"); if (!el || !cur) return;
    const v = Object.fromEntries([...el.querySelectorAll("input[data-auto]")].map(c => [c.dataset.auto, c.checked]));
    try { const r = await api("/autoallow", { method: "PUT", body: { thread_id: cur, scope, ...v } }); auto = { ...auto, ...r }; drawAuto(); poll(); }
    catch (e) { $("ch-err").textContent = e.message; }
  }

  function drawApprovals() {
    const keep = {};
    for (const t of $("ch-approvals").querySelectorAll("textarea[data-r]")) keep[t.dataset.r] = t.value;
    $("ch-approvals").innerHTML = approvals.map(a => `
      <div class="panel chappr" data-a="${a.id}">
        <div class="row"><span class="badge s-후보">허락이 필요합니다</span><b>${esc(a.summary || a.tool)}</b></div>
        ${detail(a)}
        <textarea data-r="${a.id}" rows="1" placeholder="거절 이유나 바라는 점 (선택) — Claude 에게 전달됩니다">${esc(keep[a.id] || "")}</textarea>
        ${a.reason ? `<p class="tiny">${esc(a.reason)}</p>` : ""}
        <div class="row"><button type="button" class="send" data-allow="${a.id}">허락</button>${AUTO_KIND[a.tool] && !(a.reason || "").includes("자동으로 허락하지 않음") ? `<button type="button" class="mini" data-always="${a.id}" title="허락하고, 이 대화에서는 같은 종류(${esc(auto?.kinds?.[AUTO_KIND[a.tool]] || "")})를 다시 묻지 않음">허락 + 이 대화에서 계속</button>` : ""}<button type="button" class="mini danger" data-deny="${a.id}">거절</button>
          <span class="tiny">15분 동안 답하지 않으면 하지 않고 넘어갑니다.</span></div>
      </div>`).join("");
  }

  // ---------------------------------------------------------------- 보내기 · 멈추기 · 허락 · 고르기
  async function send() {
    const text = $("ch-input").value.trim();
    if (!text) return;
    $("ch-err").textContent = "";
    try {
      if (!cur) { const t = await api("/threads", { method: "POST", body: { model: $("ch-model").value || null } }); cur = t.id; try { localStorage.setItem(LAST_KEY, String(cur)); } catch (e) { /* 무시 */ } }
      const toCowork = $("ch-cowork").checked;
      const r = await api(`/threads/${cur}/send`, { method: "POST", body: { text, model: $("ch-model").value, models: selected, to_cowork: toCowork } });
      $("ch-input").value = ""; $("ch-input").style.height = "";
      $("ch-cowork").checked = false;
      if (r?.errors && Object.keys(r.errors).length) $("ch-err").textContent = Object.values(r.errors).join(" / ");
      await poll(true);
      loadThreads();
    } catch (e) { $("ch-err").textContent = e.message; }
  }

  async function decide(aid, allow, always = false) {
    const reason = $("ch-approvals").querySelector(`textarea[data-r="${aid}"]`)?.value || null;
    try { await api(`/approvals/${aid}`, { method: "POST", body: { allow, reason, always } }); }
    catch (e) { $("ch-err").textContent = e.message; }
    approvals = approvals.filter(a => a.id !== aid);
    drawApprovals();
    poll();
    loadThreads();
  }

  async function pickRun(turn, rid) {
    const unpick = picks[turn] === rid;
    try { await api(`/turns/${turn}/pick`, { method: "POST", body: { run_id: unpick ? null : rid } }); } catch (e) { $("ch-err").textContent = e.message; return; }
    if (unpick) delete picks[turn]; else picks[turn] = rid;
    sig = ""; draw(false);
  }

  // ---------------------------------------------------------------- 모델 관리
  const money = (v, d = 2) => v == null ? "?" : `$${Number(v).toFixed(d)}`;
  const price = (v) => v == null ? "?" : v === 0 ? "무료" : `$${fmtP(v)}`;   // 100만 토큰당 가격 칸

  function drawMgr() {
    if (!ov) return;
    const u = ov.usage || { total_usd: 0, limit_usd: 10, by_model: [] };
    const keys = ov.providers || [];
    const has = keys.some(p => p.has_key);
    const ps = $("ch-cat-prov"), pv = ps.value;   // v50: 모델 찾기 통로 (키 있는 것)
    ps.innerHTML = keys.filter(p => p.has_key).map(p => `<option value="${esc(p.name)}">${esc(p.label)}</option>`).join("") || `<option value="openrouter">OpenRouter</option>`;
    if ([...ps.options].some(o => o.value === pv)) ps.value = pv;
    $("ch-mgr-sum").textContent = has ? `이번 달 ${money(u.total_usd)} / 한도 ${money(u.limit_usd)} · 내 모델 ${(ov.models || []).filter(m => m.enabled).length}개`
      : "OpenRouter 키를 넣으면 다른 회사 모델을 쓸 수 있습니다";
    $("ch-mgr-keys").innerHTML = keys.map(p => {
      const k = p.key_info || {};
      const bal = k.error ? `<span class="warn">${esc(k.error)}</span>`
        : p.has_key ? [k.limit != null ? `키 한도 ${money(k.limit)} 중 남은 것 ${money(k.limit_remaining)}${k.limit_reset ? ` (${esc(k.limit_reset)}마다 새로)` : ""}` : "키 한도 없음",
                       k.usage != null ? `지금까지 ${money(k.usage, 3)}` : "", k.usage_monthly != null ? `이번 달 ${money(k.usage_monthly, 3)}` : ""].filter(Boolean).join(" · ") : "";
      return `<div class="row"><b>${esc(p.label)}</b> ${p.has_key ? `<span class="badge ok">키 있음</span>` : `<span class="badge s-후보">${isKeyless(p) ? "지금 못 씀" : "키 없음"}</span>`}
        <span class="tiny">${p.has_key ? bal : isKeyless(p) ? esc(p.why || "준비 안 됨") : `.env 에 <code>${esc(p.key_env)}=…</code> 를 넣고 서버를 다시 켜세요 — 방법: C:\\orchestra\\config\\${p.name === "openrouter" ? "OpenRouter_설정방법.txt" : "무료_LLM_설정방법.txt"}`}</span></div>`;
    }).join("");
    const pct = Math.min(100, (u.total_usd / (u.limit_usd || 1)) * 100);
    $("ch-mgr-usage").innerHTML = `<div class="chusage"><span class="tiny">${esc(u.month)} 다른 모델 비용 ${money(u.total_usd, 4)} / 한도 ${money(u.limit_usd)}
        <span title="한도에 닿으면 새 답을 시작하지 않습니다. .env ORCHESTRA_AI_MONTHLY_USD 로 바꿈">ⓘ</span></span>
        <span class="ubar"><i style="width:${pct.toFixed(1)}%"></i></span></div>`
      + (u.by_model?.length ? `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>모델</th><th>답</th><th>토큰(읽기→쓰기)</th><th>비용</th></tr></thead><tbody>
        ${u.by_model.map(b => `<tr><td>${esc(b.label || labelOf(b.model))}</td><td>${b.runs}</td><td>${b.jev ? "–" : `${(b.tokens_in / 1000).toFixed(1)}k → ${(b.tokens_out / 1000).toFixed(1)}k`}</td><td>${money(b.cost_usd, b.jev ? 5 : 4)}</td></tr>`).join("")}</tbody></table></div>` : "")
      + (u.note ? `<p class="tiny">${esc(u.note)}</p>` : "")
      + (ov.picks?.length ? `<p class="tiny">여럿에게 물었을 때 고른 답: ${ov.picks.map(p => `${esc(p.engine === "claude" ? "Claude" : labelOf(p.model))} ${p.picked}/${p.answered}`).join(" · ")}</p>` : "");
    const mine = ov.models || [];
    const seedBtn = has ? `<p class="tiny"><button type="button" class="mini" data-seed>대표 모델 다시 넣기</button> 회사마다 도구를 지원하는 최신 모델 하나씩 (모두 빼도 다시 저절로 들어오지 않습니다)</p>` : "";
    $("ch-mgr-mine").innerHTML = seedBtn + (mine.length ? `<div class="tscroll"><table class="ftable chmine" data-nofold><thead><tr><th>켜기</th><th>이름</th><th>회사</th><th>100만 토큰당</th><th>한 번에 읽는 양</th><th></th></tr></thead><tbody>
      ${mine.map(m => `<tr data-k="${esc(m.key)}"><td><input type="checkbox" data-on ${m.enabled ? "checked" : ""} aria-label="${esc(m.label)} 켜기"></td>
        <td><span class="mdot" style="--h:${hueOf(m.key)}"></span><b>${esc(m.label)}</b> <a href="#" data-rename class="tiny">이름</a><br><span class="tiny">${esc(m.model_id)}</span></td>
        <td>${esc(m.company || "")}</td><td>${price(m.price_in)} / ${price(m.price_out)}</td><td>${m.context_length ? `${Math.round(m.context_length / 1000)}k` : "?"}</td>
        <td><button type="button" class="mini danger" data-del>빼기</button></td></tr>`).join("")}</tbody></table></div>`
      : `<p class="tiny">${has ? "아래 '모델 찾기'에서 넣거나 [대표 모델 다시 넣기]." : "키를 넣고 서버를 다시 켜면 대표 회사(OpenAI·Google·xAI·DeepSeek 등)의 최신 모델이 하나씩 저절로 들어옵니다."}</p>`);
  }

  async function loadCatalog(refresh = false) {
    const q = $("ch-cat-q").value.trim(), co = $("ch-cat-co").value, prov = $("ch-cat-prov").value || "openrouter";
    $("ch-cat").innerHTML = `<p class="tiny">${refresh ? "OpenRouter 에서 받는 중…" : "찾는 중…"}</p>`;
    let d;
    try { d = await api(`/models/catalog?provider=${encodeURIComponent(prov)}&q=${encodeURIComponent(q)}&company=${encodeURIComponent(co)}&limit=80${refresh ? "&refresh=true" : ""}`); }
    catch (e) { $("ch-cat").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    const sel = $("ch-cat-co");
    if (sel.dataset.prov !== prov) { sel.innerHTML = `<option value="">모든 회사</option>`; sel.dataset.prov = prov; }
    if (sel.options.length <= 1 && d.vendors?.length) sel.innerHTML = `<option value="">모든 회사</option>` + d.vendors.map(v => `<option value="${esc(v.vendor)}">${esc(v.company || v.vendor)}</option>`).join("");
    if (co) sel.value = co;
    const when = d.fetched_at ? new Date(d.fetched_at * 1000).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : null;
    $("ch-cat").innerHTML = (d.error ? `<p class="error">${esc(d.error)}</p>` : "")
      + (d.models.length ? `<p class="tiny">${d.total}개 중 ${d.models.length}개 (최근 나온 순)${when ? ` · 목록 받은 때 ${esc(when)}` : ""}</p>
      <div class="tscroll chcat"><table class="ftable" data-nofold><thead><tr><th>모델</th><th>회사</th><th>100만 토큰당</th><th>읽는 양</th><th>나온 날</th><th></th></tr></thead><tbody>
      ${d.models.map(m => `<tr><td><b>${esc(m.name)}</b><br><span class="tiny" title="${esc(m.description || "")}">${esc(m.model_id)}</span></td><td>${esc(m.company || "")}</td>
        <td>${price(m.price_in)} / ${price(m.price_out)}</td><td>${m.context_length ? `${Math.round(m.context_length / 1000)}k` : "?"}</td>
        <td class="tiny">${m.created ? new Date(m.created * 1000).toISOString().slice(0, 10) : ""}</td>
        <td>${m.app_only ? `<span class="tiny warn" title="OpenRouter 가 특정 코딩 에이전트 앱에서만 쓰게 막아 둔 모델">앱 전용 — 못 씀</span>` : m.mine ? `<span class="tiny">넣음</span>` : `<button type="button" class="mini" data-add="${esc(m.key)}">넣기</button>`}</td></tr>`).join("")}</tbody></table></div>`
      : `<p class="tiny">${d.fetched_at ? "맞는 모델이 없습니다." : "아직 목록이 없습니다 — 서버가 인터넷에 닿으면 [목록 새로 받기]."}</p>`);
  }

  async function loadWrites() {
    try {
      const rows = await api("/ai-writes?limit=30");
      $("ch-writes").innerHTML = rows.length ? `<ol class="chwrites">${rows.map(r => `<li class="${r.ok ? "" : "bad"}"><span class="mdot" style="--h:${hueOf("x:" + String(r.who).slice(3))}"></span>
          <b>${esc(r.label)}</b> · ${esc(r.tool)} ${r.ok ? "" : "<span class='warn'>(안 됨)</span>"} <span class="tiny">${esc((r.created_at || "").slice(5, 16))}${r.thread_id ? ` · 대화 #${r.thread_id}` : ""}</span>
          <div class="tiny">${esc((r.result || "").slice(0, 160))}</div></li>`).join("")}</ol>` : `<p class="tiny">아직 없습니다.</p>`;
    } catch (e) { $("ch-writes").innerHTML = `<p class="error">${esc(e.message)}</p>`; }
  }

  async function openMgr() {   // v50: 설정 창(dialog) 안의 모델 관리
    $("cl-mpick").open = false;
    const dlg = $("cl-settings");
    if (!dlg.open) dlg.showModal();
    const d = $("ch-mgr");
    if (d.open) { loadModels(); loadCatalog(); loadWrites(); } else d.open = true;
  }

  // v50: Claude 화면 조각 — 사이드바 접기, 펼침 메뉴 닫기, 설정 창, 제안, 복사, 실제 머리 높이
  function initShell() {
    const SIDE_KEY = "orchestra-chat-side";
    const setSide = (open) => {
      $("cl-app").classList.toggle("noside", !open);
      $("cl-expand").hidden = open;
      try { localStorage.setItem(SIDE_KEY, open ? "1" : "0"); } catch (e) { /* 무시 */ }
    };
    let sideOpen = true;
    try { sideOpen = localStorage.getItem(SIDE_KEY) !== "0"; } catch (e) { /* 무시 */ }
    if (matchMedia("(max-width: 820px)").matches) sideOpen = false;
    setSide(sideOpen);
    $("cl-collapse").addEventListener("click", () => setSide(false));
    $("cl-expand").addEventListener("click", () => setSide(true));
    document.addEventListener("click", (e) => {
      for (const d of document.querySelectorAll("#tab-dashboard details.clmenu[open]")) if (!d.contains(e.target)) d.open = false;
    });
    for (const d of document.querySelectorAll("#tab-dashboard details.clmenu")) d.addEventListener("toggle", () => {
      if (d.open) for (const o of document.querySelectorAll("#tab-dashboard details.clmenu[open]")) if (o !== d) o.open = false;
    });
    $("cl-tmenu").addEventListener("click", (e) => { if (e.target.closest(".clitem") && e.target.id !== "ch-delete") $("cl-tmenu").open = false; });
    $("cl-settings-open").addEventListener("click", () => { $("cl-settings").showModal(); loadStatus(); loadCond(); });
    $("cl-cond-forget").addEventListener("click", async () => { try { await api("/conductor/forget", { method: "POST" }); } catch (e) { /* 무시 */ } loadCond(); });
    $("cl-cond-tasks").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-cforget]"); if (!b) return;
      try { await api(`/conductor/forget?task=${encodeURIComponent(b.dataset.cforget)}`, { method: "POST" }); } catch (err) { /* 무시 */ } loadCond();
    });
    $("cl-settings-close").addEventListener("click", () => $("cl-settings").close());
    $("cl-settings").addEventListener("click", (e) => { if (e.target === $("cl-settings")) $("cl-settings").close(); });
    $("cl-sugg").addEventListener("click", (e) => {
      const b = e.target.closest("[data-sugg]"); if (!b) return;
      const t = $("ch-input"); t.value = b.dataset.sugg; t.focus(); t.dispatchEvent(new Event("input"));
    });
    $("ch-model").addEventListener("change", drawPicker);
    const fit = () => { const h = document.querySelector("header")?.offsetHeight || 96; $("cl-app").style.setProperty("--hdr", h + "px"); };
    fit(); addEventListener("resize", fit);
  }
  // v51 Jev 배차 — 일마다 고른 순서 · 모델 실적
  async function loadCond() {
    let d;
    try { d = await api("/conductor"); } catch (e) { $("cl-cond-sum").textContent = e.message; return; }
    const pct = (p) => p == null ? "" : ` <span class="tiny">${Math.round(p * 100)}%</span>`;
    $("cl-cond-sum").innerHTML = d.enabled ? `켜짐 · 결정한 일 ${d.tasks.length}개 · 대화 수준 칸 체급 ${Object.entries(d.bands || {}).map(([k, v]) => `${esc(k)} ${v[0]}~${v[1]}`).join(" · ")}`
      : `<span class="warn">꺼짐</span> — config ai_providers.json conductor.enabled`;
    $("cl-cond-tasks").innerHTML = d.tasks.length ? `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>일</th><th>고른 때</th><th>방법</th><th>순서 (1등이 막히면 다음)</th><th></th></tr></thead><tbody>
      ${d.tasks.map(t => `<tr><td><b>${esc(t.ko)}</b><br><span class="tiny">${esc(t.task)}</span></td><td class="tiny">${esc(t.at || "")}</td><td class="tiny">${esc(t.via || "")}${t.probs?.error ? `<br><span class="warn">${esc(t.probs.error)}</span>` : ""}</td>
        <td>${(t.labels || []).map((l, i) => `${i + 1}. ${esc(l)}`).join("<br>")}</td>
        <td><button type="button" class="mini" data-cforget="${esc(t.task)}">다시</button></td></tr>`).join("")}</tbody></table></div>`
      : `<p class="tiny">아직 결정이 없습니다 — 호재·악재·신문·렌즈 같은 일이 한 번 돌면 여기에 Jev 의 선택이 쌓입니다.</p>`;
    $("cl-cond-models").innerHTML = d.models.length ? `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>모델</th><th>체급</th><th>부른 수</th><th>쓸 만한 답</th><th>걸린 시간(가운데)</th><th>최근 실패</th></tr></thead><tbody>
      ${d.models.map(m => `<tr${m.broken ? ' class="warn" title="안 되는 모델 — 모든 일에서 순서 맨 뒤"' : ""}><td>${esc(m.id)}${m.broken ? `<br><span class="tiny warn">맨 뒤로: ${esc(m.broken)}</span>` : ""}</td><td>${m.tier}</td><td>${m.n}</td><td>${m.n ? Math.round(100 * m.ok / m.n) : 0}%</td><td>${m.secs != null ? `${Math.round(m.secs)}초` : "–"}</td><td class="tiny">${esc(m.last_why || "")}</td></tr>`).join("")}</tbody></table></div>`
      : `<p class="tiny">아직 실적이 없습니다.</p>`;
  }

  async function copyMsg(id, btn) {
    const m = byId.get(id); if (!m) return;
    try { await navigator.clipboard.writeText(m.body); } catch (e) {
      const t = document.createElement("textarea"); t.value = m.body; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove();
    }
    btn.classList.add("done"); setTimeout(() => btn.classList.remove("done"), 1400);
  }

  // ---------------------------------------------------------------- 업데이트 적용
  async function applyUpdate() {
    const out = $("ch-apply-out");
    out.textContent = "시작하는 중…";
    let job;
    try { job = (await api("/apply-update", { method: "POST", body: { thread_id: cur, title: $("ch-apply-title").value || null, restart_app: $("ch-apply-app").checked } })).job; }
    catch (e) { out.innerHTML = `<span class="error">${esc(e.message)}</span>`; return; }
    const t0 = Date.now();
    const tick = async () => {
      let r = null;
      try { r = await api("/update-status"); } catch (e) { out.textContent = `서버 다시 켜는 중… (${Math.round((Date.now() - t0) / 1000)}초)`; }
      if (r && r.job === job) {
        const st = Object.entries(r.steps || {}).map(([k, v]) => `${{ commit: "커밋", deps: "패키지", server: "서버", app: "앱" }[k] || k} ${v.state === "도는 중" ? "…" : v.ok ? "✓" : "✗"}${v.commit ? ` (${esc(v.commit)})` : v.skipped ? ` (${esc(v.skipped)})` : ""}${v.error ? ` — ${esc(v.error)}` : ""}`);
        out.innerHTML = st.join(" · ") + (r.state === "끝" ? (r.ok ? " — <b>끝</b>. 화면을 새로고침(F5)하면 새 코드가 보입니다." : " — <b class='warn'>일부 실패</b> (logs\\update.log)") : "");
        if (r.state === "끝") { loadStatus(); return; }
      }
      if (Date.now() - t0 < 5 * 60 * 1000) setTimeout(tick, 2000);
      else out.innerHTML += " <span class='warn'>5분이 지나도 끝나지 않았습니다 — logs\\update.log 를 확인하세요.</span>";
    };
    setTimeout(tick, 1500);
  }

  // ---------------------------------------------------------------- 연결
  function init() {
    inited = true;
    initShell();
    // v21 보완: 브라우저에 기억한 예전 고르기는 쓰지 않음 — 따로 고르지 않으면 늘 자동(Jev), 고른 모델은 대화마다 기억(participants)
    $("ch-new").addEventListener("click", () => {   // v50: Claude 처럼 첫 말을 보낼 때 대화가 생김 (빈 대화가 쌓이지 않게)
      $("ch-model").value = "";
      cur = null; msgs = []; byId = new Map(); runs = new Map(); active = []; thread = null; sig = "";
      try { localStorage.removeItem(LAST_KEY); } catch (e) { /* 무시 */ }
      drawEmpty(); loadThreads();
      if (matchMedia("(max-width: 820px)").matches) $("cl-app").classList.add("noside");
      $("ch-input").focus();
    });
    $("ch-threads").addEventListener("click", (e) => {
      const b = e.target.closest("[data-t]"); if (!b) return;
      openThread(+b.dataset.t);
      if (matchMedia("(max-width: 820px)").matches) { $("cl-app").classList.add("noside"); $("cl-expand").hidden = false; }
    });
    $("ch-archived").addEventListener("change", loadThreads);
    $("ch-send").addEventListener("click", send);
    // v50: Claude 처럼 Enter = 보내기, Shift+Enter = 줄바꿈 (한글 조합 중 Enter 는 글자 확정이라 보내지 않음)
    $("ch-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); if (!busy()) send(); } });
    const grow = () => { const t = $("ch-input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight + 2, 320) + "px"; };
    $("ch-input").addEventListener("input", grow);   // 쓰는 만큼 늘어남 (Claude 입력 칸처럼, 최대 260px)
    $("ch-stop").addEventListener("click", async () => { try { await api(`/threads/${cur}/stop`, { method: "POST" }); } catch (e) { $("ch-err").textContent = e.message; } poll(); });
    $("ch-model").addEventListener("change", async () => {
      if (!cur) return;
      try { await api(`/threads/${cur}`, { method: "PATCH", body: { model: $("ch-model").value } }); } catch (e) { $("ch-err").textContent = e.message; }
    });
    for (const b of document.querySelectorAll(".chpick [data-mode]")) b.addEventListener("click", () => {
      mode = b.dataset.mode;
      if (mode === "one") selected = selected.slice(0, 1);
      remember(); drawPicker();
    });
    $("ch-models").addEventListener("click", (e) => {
      if (e.target.closest("[data-openmgr]")) { e.preventDefault(); openMgr(); return; }
      const c = e.target.closest("[data-k]"); if (c && !c.disabled) choose(c.dataset.k);
    });
    $("ch-mgr-open").addEventListener("click", openMgr);
    $("ch-mgr").addEventListener("toggle", () => { if ($("ch-mgr").open) { loadModels(); loadCatalog(); loadWrites(); } });
    $("ch-cat-go").addEventListener("click", () => loadCatalog());
    $("ch-cat-q").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); loadCatalog(); } });
    $("ch-cat-co").addEventListener("change", () => loadCatalog());
    $("ch-cat-prov").addEventListener("change", () => { $("ch-cat-co").value = ""; loadCatalog(); });
    $("ch-cat-refresh").addEventListener("click", () => loadCatalog(true));
    $("ch-cat").addEventListener("click", async (e) => {
      const a = e.target.closest("[data-add]"); if (!a) return;
      a.disabled = true;
      try { await api("/models", { method: "POST", body: { key: a.dataset.add } }); a.outerHTML = `<span class="tiny">넣음</span>`; await loadModels(); window.loadWhoNames?.(); }
      catch (err) { a.disabled = false; $("ch-err").textContent = err.message; }
    });
    $("ch-mgr-mine").addEventListener("click", async (e) => {
      if (e.target.closest("[data-seed]")) {
        try { ov = await api("/models-seed", { method: "POST" }); drawPicker(); drawMgr(); window.loadWhoNames?.(); } catch (err) { $("ch-err").textContent = err.message; }
        return;
      }
      const tr = e.target.closest("tr[data-k]"); if (!tr) return;
      const k = tr.dataset.k;
      try {
        if (e.target.closest("[data-del]")) { await api(`/models/${enc(k)}`, { method: "DELETE" }); }
        else if (e.target.closest("[data-rename]")) {
          e.preventDefault();
          const m = (ov?.models || []).find(x => x.key === k);
          const t = prompt("화면에 보일 이름", m?.label || "");
          if (!t || !t.trim()) return;
          await api(`/models/${enc(k)}`, { method: "PATCH", body: { label: t.trim().slice(0, 60) } });
        } else return;
        await loadModels(); window.loadWhoNames?.();
      } catch (err) { $("ch-err").textContent = err.message; }
    });
    $("ch-mgr-mine").addEventListener("change", async (e) => {
      const cb = e.target.closest("[data-on]"); if (!cb) return;
      const k = cb.closest("tr").dataset.k;
      try { await api(`/models/${enc(k)}`, { method: "PATCH", body: { enabled: cb.checked } }); await loadModels(); }
      catch (err) { $("ch-err").textContent = err.message; }
    });
    $("ch-auto")?.addEventListener("change", (e) => { if (e.target.dataset.auto) setAuto("thread"); });
    $("ch-auto")?.addEventListener("click", (e) => {
      if (e.target.closest("[data-autodef]")) setAuto("default");
      if (e.target.closest("[data-autoreset]")) setAuto("reset");
    });
    $("ch-approvals").addEventListener("click", (e) => {
      const y = e.target.closest("[data-allow]"); if (y) decide(+y.dataset.allow, true);
      const w = e.target.closest("[data-always]"); if (w) decide(+w.dataset.always, true, true);
      const n = e.target.closest("[data-deny]"); if (n) decide(+n.dataset.deny, false);
    });
    $("ch-log").addEventListener("click", async (e) => {
      const cp = e.target.closest("[data-copy]"); if (cp) { copyMsg(+cp.dataset.copy, cp); return; }
      const p = e.target.closest("[data-pick]"); if (p) { pickRun(+p.dataset.turn, +p.dataset.pick); return; }
      const s = e.target.closest("[data-stoprun]");
      if (s) { try { await api(`/runs/${s.dataset.stoprun}/stop`, { method: "POST" }); } catch (err) { $("ch-err").textContent = err.message; } poll(); }
    });
    $("ch-log").addEventListener("toggle", (e) => {
      const d = e.target; if (!d.matches?.("details[data-g]")) return;
      const k = +d.dataset.g; d.open ? openGroups.add(k) : openGroups.delete(k);
    }, true);
    $("ch-sub").addEventListener("click", async (e) => {
      const c = e.target.closest("[data-mcancel]"); if (!c) return;
      try { await api(`/mailbox/${c.dataset.mcancel}/cancel`, { method: "POST" }); poll(true); } catch (err) { $("ch-err").textContent = err.message; }
    });
    $("ch-rename").addEventListener("click", async () => {
      const t = prompt("대화 이름", thread?.title || "");
      if (!t || !t.trim()) return;
      try { await api(`/threads/${cur}`, { method: "PATCH", body: { title: t.trim().slice(0, 80) } }); await poll(true); loadThreads(); } catch (e) { $("ch-err").textContent = e.message; }
    });
    $("ch-archive").addEventListener("click", async () => {
      try { await api(`/threads/${cur}`, { method: "PATCH", body: { archived: !thread.archived } }); await poll(true); loadThreads(); } catch (e) { $("ch-err").textContent = e.message; }
    });
    $("ch-delete").addEventListener("click", async () => {
      if (!delArm) { $("ch-delete").textContent = "한 번 더 누르면 지워집니다"; delArm = setTimeout(() => { delArm = null; $("ch-delete").textContent = "지우기"; }, 4000); return; }
      clearTimeout(delArm); delArm = null; $("ch-delete").textContent = "지우기";
      try { await api(`/threads/${cur}`, { method: "DELETE" }); cur = null; try { localStorage.removeItem(LAST_KEY); } catch (e) { /* 무시 */ } drawEmpty(); loadThreads(); }
      catch (e) { $("ch-err").textContent = e.message; }
    });
    $("ch-apply-go").addEventListener("click", applyUpdate);
    drawPicker();
  }

  document.addEventListener("tabshown", async (e) => {
    shown = e.detail === "dashboard";   // v22: AI 대화는 대시보드 아래 대화창 (따로 탭 없음)
    if (!shown) { clearTimeout(timer); return; }
    if (!inited) init();
    loadStatus();
    loadModels();   // 잔액 확인이 느릴 수 있어 기다리지 않음
    await loadThreads();
    if (!cur) {
      let last = null;
      try { last = +localStorage.getItem(LAST_KEY) || null; } catch (err) { /* 무시 */ }
      if (last && $("ch-threads").querySelector(`[data-t="${last}"]`)) await openThread(last);
      else drawEmpty();
    } else poll(true);
  });

  // 다른 탭에 있어도 허락을 기다리는 대화가 있으면 머리 메뉴에 표시
  setInterval(() => { if (!shown) loadThreads(); }, 20000);
  document.addEventListener("DOMContentLoaded", () => setTimeout(loadThreads, 1500));
})();
