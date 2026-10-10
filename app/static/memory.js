// 기억 저장소 탭: 입력, 필터·검색, 대화 묶음 펼치기.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const whoLabel = (w) => (w === "ai" ? "다른 모델" : window.whoLabel(w));   // 이름표 글자는 app.js (v19 'ai:회사/모델')
  // "2026-09-22 14:43:29" → "09-22 14:43"
  const when = (s) => (s && s.length >= 16 ? s.slice(5, 16) : s ?? "");

  const filter = { who: "", kind: "", stage: "" };
  let started = false;     // init 을 한 번만 돌리기 위한 표시
  let loaded = false;
  let openId = null;       // 펼친 note
  let searchTimer = null;

  function fillSelect(el, values, { blank, label = (v) => v } = {}) {
    el.innerHTML = (blank !== undefined ? `<option value="">${esc(blank)}</option>` : "")
      + values.map(v => `<option value="${esc(v)}">${esc(label(v))}</option>`).join("");
  }

  function fillPills(el, key, values, label = (v) => v) {
    el.innerHTML = `<span class="lbl">${esc(el.getAttribute("aria-label"))}</span>`
      + [["", "모두"], ...values.map(v => [v, label(v)])]
        .map(([v, t]) => `<button type="button" data-v="${esc(v)}" aria-pressed="${filter[key] === v}">${esc(t)}</button>`)
        .join("");
    el.onclick = (e) => {
      const b = e.target.closest("button[data-v]");
      if (!b) return;
      filter[key] = b.dataset.v;
      el.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", x === b));
      loadNotes();
    };
  }

  async function loadMeta() {
    const meta = await (await fetch("/api/meta")).json();
    fillSelect($("f-who"), meta.who, { label: whoLabel });
    fillSelect($("f-kind"), meta.kind);
    fillSelect($("f-stage"), meta.stage, { blank: "(없음)" });
    fillPills($("q-who"), "who", meta.who_filter ?? meta.who, whoLabel);
    fillPills($("q-kind"), "kind", meta.kind);
    fillPills($("q-stage"), "stage", meta.stage);
    $("f-who").value = "byeong";
    $("f-kind").value = "메모";
  }

  function noteHtml(n, { clamp = false, inThread = false } = {}) {
    return `
      <div class="utt${clamp ? " clamp" : ""}" data-id="${n.id}"${inThread ? "" : ' tabindex="0"'}>
        <span class="who ${esc(whoClass(n.who))}"></span>
        <div class="bd">
          <div class="hd">
            <span class="name ${esc(whoClass(n.who))}">${esc(whoLabel(n.who))}</span>
            <span class="kind">${esc(n.kind)}</span>
            ${n.stage ? `<span class="kind">${esc(n.stage)}</span>` : ""}
            <span class="ref">#${n.id}${n.replies_to ? ` ↳ #${n.replies_to}` : ""}</span>
            <span class="when" title="${esc(n.created_at)}">${esc(when(n.created_at))}</span>
            <button type="button" class="mini" data-reply="${n.id}">답글</button>
          </div>
          <p class="text">${esc(n.body)}</p>
          ${n.basis ? `<p class="basis">근거 — ${esc(n.basis)}</p>` : ""}
        </div>
      </div>`;
  }

  function query() {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(filter)) if (v) q.set(k, v);
    const kw = $("q-keyword").value.trim();
    if (kw) q.set("keyword", kw);
    return q;
  }

  async function loadNotes() {
    const q = query();
    const notes = await (await fetch("/api/notes?" + q)).json();
    $("q-count").textContent = `${notes.length}건`;
    if (!notes.length) {
      $("notes").innerHTML = `<p class="tiny">${[...q.keys()].length ? "조건에 맞는 기록이 없습니다." : "아직 저장된 기록이 없습니다."}</p>`;
      openId = null;
      return;
    }
    $("notes").innerHTML = notes.map(n => noteHtml(n, { clamp: true })).join("");
    if (openId !== null && notes.some(n => n.id === openId)) await openThread(openId, { scroll: false });
    else openId = null;
  }

  // 누른 note를 전체 본문으로 펼쳐 맨 위에 두고, 이어진 대화는 그 아래 최신순으로 보여준다.
  async function openThread(id, { scroll = true } = {}) {
    const card = $("notes").querySelector(`:scope > .utt[data-id="${id}"]`);
    if (!card) return;
    const res = await fetch(`/api/notes/${id}/thread`);
    if (!res.ok) return;
    const others = (await res.json()).filter(n => n.id !== id).sort((a, b) => b.id - a.id);

    closeThread();
    openId = id;
    card.classList.remove("clamp");
    card.classList.add("open");
    if (others.length) {
      const box = document.createElement("div");
      box.className = "thread";
      box.innerHTML = `<div class="ttl">이어진 대화 ${others.length}건 · 최신순</div>`
        + others.map(n => noteHtml(n, { inThread: true })).join("");
      card.after(box);
    }
    if (scroll) card.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function closeThread() {
    $("notes").querySelectorAll(":scope > .thread").forEach(el => el.remove());
    $("notes").querySelectorAll(":scope > .utt").forEach(el => { el.classList.remove("open"); el.classList.add("clamp"); });
    openId = null;
  }

  function onNoteClick(e) {
    const reply = e.target.closest("[data-reply]");
    if (reply) {
      $("f-replies").value = reply.dataset.reply;
      $("f-body").focus();
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    const card = e.target.closest("#notes > .utt");
    if (!card) return;
    const id = Number(card.dataset.id);
    if (openId === id) closeThread(); else openThread(id);
  }

  async function onSubmit(e) {
    e.preventDefault();
    $("f-error").textContent = "";
    const payload = {
      who: $("f-who").value,
      kind: $("f-kind").value,
      body: $("f-body").value,
      stage: $("f-stage").value || null,
      basis: $("f-basis").value.trim() || null,
      replies_to: $("f-replies").value ? Number($("f-replies").value) : null,
    };
    const res = await fetch("/api/notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      const detail = Array.isArray(err.detail) ? err.detail.map(d => d.msg).join(", ") : err.detail;
      $("f-error").textContent = "저장 실패: " + (detail ?? res.status);
      return;
    }
    const saved = await res.json();
    $("f-body").value = "";
    $("f-basis").value = "";
    $("f-replies").value = "";
    // 답글이면 저장 뒤 그 대화 묶음을 펼쳐 보여준다.
    if (saved.replies_to) openId = saved.id;
    await loadNotes();
    document.dispatchEvent(new Event("notes-changed"));
  }

  async function init() {
    await loadMeta();
    $("note-form").addEventListener("submit", onSubmit);
    // Meta는 수집만 할 수 있으니 고르면 종류를 '수집'으로 맞춘다 (서버에서도 막는다).
    $("f-who").addEventListener("change", () => { if ($("f-who").value === "meta") $("f-kind").value = "수집"; });
    $("q-keyword").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadNotes, 250); });
    $("q-reset").addEventListener("click", () => {
      filter.who = filter.kind = filter.stage = "";
      $("q-keyword").value = "";
      document.querySelectorAll(".filters button").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === ""));
      loadNotes();
    });
    $("notes").addEventListener("click", onNoteClick);
    $("notes").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.matches("#notes > .utt")) onNoteClick(e);
    });
    await loadNotes();
    loaded = true;
  }

  document.addEventListener("tabshown", (e) => {
    if (e.detail !== "memory") return;
    if (!started) { started = true; init(); } else if (loaded) loadNotes();
  });
})();
