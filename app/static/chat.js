// 'Claude 와 대화' 탭 (v17): 대화 목록 · 메시지(1초마다 새로 받음, 답이 쓰이는 대로 보임) · 허락 카드 · Cowork 우편함 · 업데이트 적용.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const LAST_KEY = "orchestra-chat-last";
  let cur = null, msgs = [], byId = new Map(), approvals = [], run = null, thread = null, mailbox = [];
  let timer = null, busyPoll = false, inited = false, sig = "", openGroups = new Set(), delArm = null, shown = false;
  const mdCache = new Map();
  const EXAMPLES = `<div class="chempty"><p><b>이렇게 쓸 수 있어요</b></p><ul>
      <li>“기억 저장소에서 지난주 금융 노트만 요약해줘”</li>
      <li>“엔비디아 FY27 Q2 재고일수가 왜 늘었는지 숫자로 설명해줘”</li>
      <li>“레퍼런스 초고 화면에 글자 수 표시를 넣어줘” — 코드를 고치기 전에 [허락]을 물어봅니다</li>
      <li>“AMD 심층 분석해줘” — 오래 걸리는 조사는 Cowork 우편함으로 넘어가 한 시간 안에 답이 달립니다</li></ul></div>`;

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

  // ---------------------------------------------------------------- 마크다운 (Claude 답)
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

  // ---------------------------------------------------------------- 대화 목록
  async function loadThreads() {
    let list;
    try { list = await api(`/threads?archived=${$("ch-archived").checked}`); } catch (e) { return; }
    const waiting = list.reduce((a, t) => a + (t.waiting || 0), 0);
    const b = $("chat-badge");
    b.hidden = !waiting; b.textContent = waiting ? `허락 ${waiting}` : "";
    $("ch-threads").innerHTML = list.length ? list.map(t => `
      <button type="button" class="chthread${t.id === cur ? " on" : ""}${t.archived ? " arch" : ""}" data-t="${t.id}">
        <span class="cht">${esc(t.title)}</span>
        <span class="tiny">${esc((t.updated_at || "").slice(5, 16))}${t.run_state === "도는 중" ? " · <b>답하는 중</b>" : ""}${t.waiting ? ` · <b class="warn">허락 ${t.waiting}</b>` : ""}${t.mailbox ? ` · Cowork 대기 ${t.mailbox}` : ""}</span>
      </button>`).join("") : `<p class="tiny">아직 대화가 없습니다.</p>`;
  }

  async function loadStatus() {
    try {
      const s = await api("/status");
      const lines = [];
      lines.push(`엔진 ${s.sdk ? `claude-agent-sdk ${esc(s.sdk)}` : "<b class='warn'>없음</b>"} · ${s.auth === "api" ? "API 키(종량제)" : "구독 로그인"}`
        + (s.auth === "subscription" && s.logged_in ? " · 로그인됨" : ""));
      for (const h of s.hints || []) lines.push(`<span class="warn">${esc(h)}</span>`);
      $("ch-status").innerHTML = lines.join("<br>");
    } catch (e) { $("ch-status").textContent = e.message; }
  }

  // ---------------------------------------------------------------- 한 대화
  async function openThread(tid) {
    cur = tid; msgs = []; byId = new Map(); approvals = []; run = null; sig = ""; openGroups = new Set();
    try { localStorage.setItem(LAST_KEY, String(tid)); } catch (e) { /* 무시 */ }
    $("ch-log").innerHTML = "";
    await poll(true);
    loadThreads();
    $("ch-input").focus();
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
      thread = d.thread; run = d.run; approvals = d.approvals; mailbox = d.mailbox || [];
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

  function running() { return run && run.state === "도는 중"; }

  function schedule() {
    clearTimeout(timer);
    if (!shown) return;
    const fast = running() || approvals.length;
    timer = setTimeout(() => poll(), fast ? 900 : 5000);
  }

  function drawEmpty() {
    $("ch-title").textContent = "대화를 고르거나 새로 시작하세요";
    $("ch-sub").textContent = "";
    for (const id of ["ch-rename", "ch-archive", "ch-delete", "ch-stop"]) $(id).hidden = true;
    $("ch-log").innerHTML = EXAMPLES;
    $("ch-approvals").innerHTML = "";
    $("ch-run").textContent = "";
    $("ch-send").disabled = false;
    $("ch-send").textContent = "보내기";
  }

  function nearBottom() {
    const el = $("ch-log");
    return el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  }

  function draw(force) {
    if (!thread) return;
    $("ch-title").textContent = thread.title;
    const cowork = mailbox.filter(b => b.state === "대기" || b.state === "처리 중");
    $("ch-sub").innerHTML = [`#${thread.id}`, thread.model ? `모델 ${esc(thread.model)}` : "",
      cowork.length ? `Cowork 우편함 ${cowork.map(b => `#${b.id} ${esc(b.state)} <a data-mcancel="${b.id}" title="취소">×</a>`).join(", ")}` : ""].filter(Boolean).join(" · ");
    for (const id of ["ch-rename", "ch-archive", "ch-delete"]) $(id).hidden = false;
    $("ch-archive").textContent = thread.archived ? "보관 풀기" : "보관";
    if (document.activeElement !== $("ch-model")) $("ch-model").value = thread.model || "";
    const busy = running();
    $("ch-stop").hidden = !busy;
    $("ch-send").disabled = busy;
    $("ch-send").textContent = busy ? "답하는 중…" : "보내기";
    if (busy) {
      const sec = Math.max(0, Math.round((Date.now() - new Date(run.started_at.replace(" ", "T")).getTime()) / 1000));
      $("ch-run").textContent = `답하는 중 · ${sec}초`;
    } else if (run?.result) {
      const r = run.result;
      $("ch-run").textContent = [`지난 답 ${r.duration_s ?? "?"}초`, r.turns ? `${r.turns}번 오감` : "", r.model ? r.model : "",
        r.auth === "api" && r.cost_usd != null ? `$${r.cost_usd.toFixed(3)}` : ""].filter(Boolean).join(" · ");
    } else $("ch-run").textContent = run?.state === "실패" ? "지난 답이 실패했습니다" : "";

    const s = msgs.map(m => `${m.id}:${m.body.length}:${m.meta?.streaming ? 1 : 0}`).join(",") + "|" + approvals.map(a => a.id).join(",") + "|" + busy;
    if (s === sig && !force) return;
    sig = s;
    const stick = force || nearBottom();
    const parts = [];
    let group = [];
    const flush = () => {
      if (!group.length) return;
      const key = group[0].id;
      const errs = group.filter(g => g.meta?.error).length;
      parts.push(`<details class="chtools" data-g="${key}"${openGroups.has(key) ? " open" : ""}><summary>도구 ${group.length}번 사용${errs ? ` · 안 된 것 ${errs}` : ""} — ${esc(group[group.length - 1].body.slice(0, 90))}</summary>`
        + `<ol>${group.map(g => `<li class="${g.meta?.error ? "bad" : ""}">${esc(g.body)}</li>`).join("")}</ol></details>`);
      group = [];
    };
    for (const m of msgs) {
      if (m.role === "tool") { group.push(m); continue; }
      flush();
      if (m.role === "user") parts.push(`<div class="chmsg me"><div class="bub">${esc(m.body)}</div>${m.meta?.to_cowork ? `<span class="tiny">Cowork 에 맡김</span>` : ""}</div>`);
      else if (m.role === "assistant") {
        if (!m.body && !m.meta?.streaming) continue;
        parts.push(`<div class="chmsg ai"><div class="md">${mdc(m)}${m.meta?.streaming ? `<span class="caret">▍</span>` : ""}${m.meta?.cut ? ` <span class="tiny">(끊김)</span>` : ""}</div></div>`);
      } else if (m.role === "cowork") {
        const src = m.meta?.sources || [];
        parts.push(`<div class="chmsg cw"><div class="cwhead"><span class="badge ok">Cowork 답</span> <span class="tiny">우편함 #${m.meta?.mailbox ?? ""} · ${esc(m.created_at.slice(5, 16))}</span></div>`
          + `<div class="md">${mdc(m)}</div>`
          + (src.length ? `<details class="dzsrc"><summary class="tiny">자료 ${src.length}개</summary><ol>${src.map(r => `<li>${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title || r.url)}</a>` : esc(r.title)}${r.date ? ` <span class="tiny">${esc(r.date)}</span>` : ""}</li>`).join("")}</ol></details>` : "")
          + `</div>`);
      } else if (m.role === "error") parts.push(`<div class="chmsg err"><b>안 됐습니다</b><div class="md">${mdc(m)}</div></div>`);
      else parts.push(`<div class="chmsg sys"><div class="md">${mdc(m)}</div></div>`);
    }
    flush();
    if (busy && !msgs.some(m => m.meta?.streaming)) parts.push(`<div class="chmsg ai thinking"><span class="dots"><i></i><i></i><i></i></span> <span class="tiny">생각하는 중</span></div>`);
    $("ch-log").innerHTML = parts.join("") || EXAMPLES;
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

  function drawApprovals() {
    const keep = {};
    for (const t of $("ch-approvals").querySelectorAll("textarea[data-r]")) keep[t.dataset.r] = t.value;
    $("ch-approvals").innerHTML = approvals.map(a => `
      <div class="panel chappr" data-a="${a.id}">
        <div class="row"><span class="badge s-후보">허락이 필요합니다</span><b>${esc(a.summary || a.tool)}</b></div>
        ${detail(a)}
        <textarea data-r="${a.id}" rows="1" placeholder="거절 이유나 바라는 점 (선택) — Claude 에게 전달됩니다">${esc(keep[a.id] || "")}</textarea>
        <div class="row"><button type="button" class="send" data-allow="${a.id}">허락</button><button type="button" class="mini danger" data-deny="${a.id}">거절</button>
          <span class="tiny">15분 동안 답하지 않으면 하지 않고 넘어갑니다.</span></div>
      </div>`).join("");
  }

  // ---------------------------------------------------------------- 보내기 · 멈추기 · 허락
  async function send() {
    const text = $("ch-input").value.trim();
    if (!text) return;
    $("ch-err").textContent = "";
    try {
      if (!cur) { const t = await api("/threads", { method: "POST", body: { model: $("ch-model").value || null } }); cur = t.id; try { localStorage.setItem(LAST_KEY, String(cur)); } catch (e) { /* 무시 */ } }
      const toCowork = $("ch-cowork").checked;
      await api(`/threads/${cur}/send`, { method: "POST", body: { text, model: $("ch-model").value, to_cowork: toCowork } });
      $("ch-input").value = "";
      $("ch-cowork").checked = false;
      await poll(true);
      loadThreads();
    } catch (e) { $("ch-err").textContent = e.message; }
  }

  async function decide(aid, allow) {
    const reason = $("ch-approvals").querySelector(`textarea[data-r="${aid}"]`)?.value || null;
    try { await api(`/approvals/${aid}`, { method: "POST", body: { allow, reason } }); }
    catch (e) { $("ch-err").textContent = e.message; }
    approvals = approvals.filter(a => a.id !== aid);
    drawApprovals();
    poll();
    loadThreads();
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
    $("ch-new").addEventListener("click", async () => {
      $("ch-model").value = "";
      try { const t = await api("/threads", { method: "POST", body: {} }); await openThread(t.id); }
      catch (e) { $("ch-err").textContent = e.message; }
    });
    $("ch-threads").addEventListener("click", (e) => { const b = e.target.closest("[data-t]"); if (b) openThread(+b.dataset.t); });
    $("ch-archived").addEventListener("change", loadThreads);
    $("ch-send").addEventListener("click", send);
    $("ch-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } });
    $("ch-stop").addEventListener("click", async () => { try { await api(`/threads/${cur}/stop`, { method: "POST" }); } catch (e) { $("ch-err").textContent = e.message; } poll(); });
    $("ch-model").addEventListener("change", async () => {
      if (!cur) return;
      try { await api(`/threads/${cur}`, { method: "PATCH", body: { model: $("ch-model").value } }); } catch (e) { $("ch-err").textContent = e.message; }
    });
    $("ch-approvals").addEventListener("click", (e) => {
      const y = e.target.closest("[data-allow]"); if (y) decide(+y.dataset.allow, true);
      const n = e.target.closest("[data-deny]"); if (n) decide(+n.dataset.deny, false);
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
  }

  document.addEventListener("tabshown", async (e) => {
    shown = e.detail === "chat";
    if (!shown) { clearTimeout(timer); return; }
    if (!inited) init();
    loadStatus();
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
