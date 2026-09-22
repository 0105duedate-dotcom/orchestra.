// 기억 저장소 탭: 입력, 필터·검색, 대화 묶음 펼치기.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };

  let started = false;     // init 을 한 번만 돌리기 위한 표시
  let loaded = false;
  let openId = null;       // 대화 묶음을 펼친 note
  let searchTimer = null;

  function fillSelect(el, values, allLabel) {
    el.innerHTML = (allLabel !== undefined ? `<option value="">${esc(allLabel)}</option>` : "")
      + values.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
  }

  async function loadMeta() {
    const meta = await (await fetch("/api/meta")).json();
    fillSelect($("f-who"), meta.who);
    fillSelect($("f-kind"), meta.kind);
    fillSelect($("f-stage"), meta.stage, "(없음)");
    fillSelect($("q-who"), meta.who, "모든 사람");
    fillSelect($("q-kind"), meta.kind, "모든 종류");
    fillSelect($("q-stage"), meta.stage, "모든 stage");
    $("f-who").value = "byeong";
    $("f-kind").value = "메모";
  }

  function noteHtml(n, { clamp = false, current = false, depth = 0 } = {}) {
    const cls = ["note", `who-${n.who}`, clamp ? "clamp" : "", current ? "current" : ""].join(" ");
    const indent = depth ? ` style="margin-left:${Math.min(depth, 6) * 16}px"` : "";
    return `
      <div class="${cls}" data-id="${n.id}" tabindex="0"${indent}>
        <div class="meta">
          <span>#${n.id}</span>
          <span class="who">${esc(n.who)}</span>
          <span class="tag">${esc(n.kind)}</span>
          ${n.stage ? `<span class="tag">${esc(n.stage)}</span>` : ""}
          ${n.replies_to ? `<span>↳ #${n.replies_to}</span>` : ""}
          <span>${esc(n.created_at)}</span>
          <span class="spacer"></span>
          <button type="button" class="ghost small" data-reply="${n.id}">답글</button>
        </div>
        <div class="body">${esc(n.body)}</div>
        ${n.basis ? `<div class="basis">근거: ${esc(n.basis)}</div>` : ""}
      </div>`;
  }

  function query() {
    const q = new URLSearchParams();
    for (const [key, id] of [["who", "q-who"], ["kind", "q-kind"], ["stage", "q-stage"], ["keyword", "q-keyword"]]) {
      const v = $(id).value.trim();
      if (v) q.set(key, v);
    }
    return q;
  }

  async function loadNotes() {
    const q = query();
    const notes = await (await fetch("/api/notes?" + q)).json();
    $("q-count").textContent = `${notes.length}개`;
    if (!notes.length) {
      $("notes").innerHTML = `<p class="muted">${[...q.keys()].length ? "조건에 맞는 note가 없습니다." : "아직 저장된 note가 없습니다."}</p>`;
      return;
    }
    $("notes").innerHTML = notes.map(n => noteHtml(n, { clamp: true })).join("");
    if (openId !== null && notes.some(n => n.id === openId)) await openThread(openId);
    else openId = null;
  }

  async function openThread(id) {
    const card = $("notes").querySelector(`.note[data-id="${id}"]`);
    if (!card) return;
    const res = await fetch(`/api/notes/${id}/thread`);
    if (!res.ok) return;
    const thread = await res.json();
    const byId = Object.fromEntries(thread.map(n => [n.id, n]));
    const depth = (n) => (n.replies_to in byId ? depth(byId[n.replies_to]) + 1 : 0);

    closeThread();
    openId = id;
    const box = document.createElement("div");
    box.className = "thread";
    if (thread.length === 1) {
      // 이어진 대화가 없으면 카드 자체를 펼쳐 전체 본문을 보여준다.
      card.classList.remove("clamp");
      box.innerHTML = `<div class="title">이어진 대화가 없습니다.</div>`;
    } else {
      // 묶음 안에서 전체 본문을 보여주므로 카드는 접힌 채로 둔다.
      box.innerHTML = `<div class="title">대화 묶음 ${thread.length}개 (오래된 순)</div>`
        + thread.map(n => noteHtml(n, { current: n.id === id, depth: depth(n) })).join("");
    }
    card.after(box);
  }

  function closeThread() {
    document.querySelectorAll("#notes .thread").forEach(el => el.remove());
    document.querySelectorAll("#notes > .note").forEach(el => el.classList.add("clamp"));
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
    const card = e.target.closest("#notes > .note");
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
  }

  async function init() {
    await loadMeta();
    $("note-form").addEventListener("submit", onSubmit);
    // meta는 수집만 할 수 있으니 고르면 종류를 '수집'으로 맞춘다 (서버에서도 막는다).
    $("f-who").addEventListener("change", () => { if ($("f-who").value === "meta") $("f-kind").value = "수집"; });
    for (const id of ["q-who", "q-kind", "q-stage"]) $(id).addEventListener("change", loadNotes);
    $("q-keyword").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadNotes, 250); });
    $("q-reset").addEventListener("click", () => {
      for (const id of ["q-who", "q-kind", "q-stage", "q-keyword"]) $(id).value = "";
      loadNotes();
    });
    $("notes").addEventListener("click", onNoteClick);
    $("notes").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.matches("#notes > .note")) onNoteClick(e);
    });
    await loadNotes();
    loaded = true;
  }

  document.addEventListener("tabshown", (e) => {
    if (e.detail !== "memory") return;
    if (!started) { started = true; init(); } else if (loaded) loadNotes();
  });
})();
