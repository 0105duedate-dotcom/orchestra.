// 레퍼런스 탭: Meta 자료(JSON+이미지·엑셀·inbox) 가져오기, 이미지 올리기(끌어놓기·붙여넣기·파일), 주제·문장 검색, 주제 조합, 상세 편집, 분류축 편집.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const when = (s) => (s && s.length >= 16 ? s.slice(5, 16) : s ?? "");

  let axes = [];
  let status = "";
  let topic = "";
  let batch = "";          // 수집 묶음 거르기
  let medium = "";         // 게시물 / 글
  let view = "essays";     // 처음 들어오면 영어 에세이 공장 (병철 요청 2026-10-11)
  let topicDefaults = ["영화", "철학", "음악", "책"];
  const topicOptions = (cur) => `<option value="">(주제 없음)</option>` + topicDefaults
    .map(t => `<option${t === cur ? " selected" : ""}>${esc(t)}</option>`).join("")
    + (cur && !topicDefaults.includes(cur) ? `<option selected>${esc(cur)}</option>` : "");
  let queue = [];          // 올리기 전 이미지들 {id, dataUrl, name}
  let qid = 0;
  let started = false;
  let timer = null;

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      ...opts,
      headers: opts.body ? { "Content-Type": "application/json" } : undefined,
    });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) {
      const d = body?.detail;
      const msg = typeof d === "string" ? d : d?.message ?? (Array.isArray(d) ? d.map(x => x.msg).join(", ") : res.status);
      const err = new Error(msg);
      err.existingId = d?.existing_id;
      throw err;
    }
    return body;
  }

  // ── 올리기 ─────────────────────────────────────────────
  function readFile(file) {
    return new Promise((ok, bad) => {
      const r = new FileReader();
      r.onload = () => ok(r.result);
      r.onerror = bad;
      r.readAsDataURL(file);
    });
  }

  async function addFiles(files) {
    for (const f of files) {
      if (!f.type.startsWith("image/")) continue;
      queue.push({ id: ++qid, dataUrl: await readFile(f), name: f.name || "붙여넣은 이미지" });
    }
    renderQueue();
  }

  function renderQueue() {
    $("r-queue").innerHTML = queue.map(q => `
      <div class="qrow" data-q="${q.id}">
        <img src="${q.dataUrl}" alt="">
        <div class="qf">
          <div class="row"><select class="q-topic">${topicOptions(topic)}</select>
            <input type="text" class="q-title" placeholder="작품·사상가·곡·책 이름 (선택)" style="flex:1"></div>
          <input type="url" class="q-link" placeholder="인스타그램 게시물 링크 (권장)">
          <input type="text" class="q-author" placeholder="게시자 ID (선택)">
          <textarea class="q-note" placeholder="메모 — 어디가 좋았는지 (선택, 검색에도 쓰임)"></textarea>
          <div class="row"><span class="qs">${esc(q.name)}</span><button type="button" class="mini q-rm">빼기</button></div>
        </div>
      </div>`).join("");
    $("r-queue-actions").hidden = !queue.length;
  }

  async function saveAll() {
    const btn = $("r-save-all");
    btn.disabled = true;
    let saved = 0, failed = 0;
    for (const q of [...queue]) {
      const row = $("r-queue").querySelector(`[data-q="${q.id}"]`);
      const st = row.querySelector(".qs");
      st.className = "qs";
      st.textContent = "저장 중…";
      try {
        await api("/api/references", {
          method: "POST",
          body: JSON.stringify({
            image: q.dataUrl,
            topic: row.querySelector(".q-topic").value || null,
            title: row.querySelector(".q-title").value.trim() || null,
            permalink: row.querySelector(".q-link").value.trim() || null,
            author: row.querySelector(".q-author").value.trim() || null,
            note: row.querySelector(".q-note").value.trim() || null,
          }),
        });
        queue = queue.filter(x => x.id !== q.id);
        row.remove();
        saved++;
      } catch (e) {
        st.className = "qs err";
        st.textContent = "실패: " + e.message;
        failed++;
      }
    }
    btn.disabled = false;
    $("r-queue-actions").hidden = !queue.length;
    $("r-queue-msg").textContent = failed ? `${saved}장 저장, ${failed}장 실패` : "";
    if (saved) {
      status = "";
      $("r-q").value = "";
      await load();
    }
  }

  function initDrop() {
    const drop = $("r-drop");
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); addFiles([...e.dataTransfer.files]); });
    $("r-file").addEventListener("change", (e) => { addFiles([...e.target.files]); e.target.value = ""; });
    // 레퍼런스 탭이 보일 때 어디서든 Ctrl+V 로 이미지를 받는다 (입력칸에 글을 붙여넣을 때는 제외).
    document.addEventListener("paste", (e) => {
      if ($("tab-reference").hidden || $("r-drop").hidden) return;   // 이미지 올리기는 '디자인 모음 · 가져오기' 화면에서만
      const files = [...(e.clipboardData?.files ?? [])].filter(f => f.type.startsWith("image/"));
      if (!files.length) return;
      e.preventDefault();
      addFiles(files);
    });
    $("r-queue").addEventListener("click", (e) => {
      const rm = e.target.closest(".q-rm");
      if (!rm) return;
      const id = Number(rm.closest("[data-q]").dataset.q);
      queue = queue.filter(q => q.id !== id);
      renderQueue();
    });
    $("r-save-all").addEventListener("click", saveAll);
    $("r-clear").addEventListener("click", () => { queue = []; renderQueue(); $("r-queue-msg").textContent = ""; });
  }

  // ── 목록·검색 ──────────────────────────────────────────
  function thumb(r, cls = "") {
    if (r.image_url) return `<img src="${r.image_url}" alt="${esc(r.description ?? r.title ?? "")}" loading="lazy">`;
    if (r.medium === "글") return `<div class="noimg geul ${cls}"><span>${esc(r.title ?? "글")}</span>${r.site ? `<small>${esc(r.site)}</small>` : ""}</div>`;
    return `<div class="noimg ${cls}">${esc(r.title ?? r.topic ?? "이미지 없음")}</div>`;
  }

  const mainText = (r) => r.design_desc || r.content_desc || r.description || r.note;

  function card(r) {
    const chips = [...(r.keywords ?? []).slice(0, 3).map(k => `<span class="chip">#${esc(k)}</span>`),
                   ...Object.entries(r.axes_labeled).slice(0, 2).map(([k, v]) => `<span class="chip" title="${esc(k)}">${esc(v)}</span>`)].join("");
    const txt = mainText(r);
    return `
      <button type="button" class="rcard" data-id="${r.id}">
        ${thumb(r)}
        <div class="rb">
          ${r.title ? `<p class="tt">${esc(r.title)}</p>` : ""}
          <p class="rd${txt ? "" : " wait"}">${esc(txt ?? "설명 대기 — Claude에게 '레퍼런스 설명 붙여줘'라고 요청")}</p>
          ${chips ? `<div class="chips">${chips}</div>` : ""}
          <div class="rm">
            ${r.topic ? `<span class="badge t-${esc(r.topic)}">${esc(r.topic)}</span>` : ""}
            ${r.medium === "글" ? `<span class="badge m-geul" title="Claude가 읽은 웹 글">글</span>` : ""}
            ${r.rank ? `<span class="rank">${r.rank}위</span>` : ""}
            ${r.seen_count > 1 ? `<span class="again" title="여러 묶음에서 인기 게시물로 올라옴">×${r.seen_count}</span>` : ""}
            ${r.status === "완료" ? "" : `<span class="badge r-wait">설명 대기</span>`}
            <span>#${r.id}${r.medium === "글" ? (r.site ? ` · ${esc(r.site)}` : "") : r.source !== "upload" ? " · Meta" : ""}</span>
            ${r.score !== undefined ? `<span class="score" title="문장과 가까운 정도">${Math.round(r.score * 100)}</span>` : ""}
          </div>
        </div>
      </button>`;
  }

  // 작은 썸네일 + 제목 (디자인 모음·내용 연결·조합에서 공통)
  function mini(x, extra = "") {
    return `<button type="button" class="citem" data-id="${x.id}" title="${esc(x.design_desc ?? x.content_desc ?? x.description ?? "")}">
      ${thumb(x)}<span class="t">${esc(x.title ?? `#${x.id}`)}</span>${extra}</button>`;
  }

  async function loadBatches() {
    const list = await api("/api/references/batches");
    $("r-batch").innerHTML = `<option value="">모든 묶음</option>` + list.map(b =>
      `<option value="${esc(b.batch)}"${b.batch === batch ? " selected" : ""}>${esc(b.batch)} · 새 ${b.new}${b.seen_again ? ` · 다시 ${b.seen_again}` : ""}</option>`).join("");
  }

  function setView(v) {
    view = v;
    document.querySelectorAll("#r-views [data-view]").forEach(b => b.setAttribute("aria-selected", b.dataset.view === v));
    $("r-grid").hidden = v !== "posts";
    $("r-design").hidden = v !== "design";
    $("r-links").hidden = v !== "content";
    // Meta 자료 가져오기·이미지 올리기 = 디자인 모음 안 / 찾기·거르기·주제 조합 = 게시물 안 (병철 요청 2026-10-11, 왼쪽 목록)
    $("r-import").hidden = $("r-drop").hidden = v !== "design";
    $("r-filter").hidden = $("r-combo").hidden = v !== "posts";
    for (const k of ["themes", "saved", "map", "essays", "drafts", "style", "judgment", "images"]) $(`r-${k}`).hidden = v !== k;
    if (v === "judgment") window.judgmentUI?.mount($("r-judgment"), "레퍼런스");   // judgment.js (v18)
    if (v === "design") renderDesign();
    if (v === "content") renderLinks();
    // 주제 색인 · 저장한 조합 · 주제 지도는 ref_index.js, 초고 · 문체 장부는 ref_drafts.js 가 그린다
    document.dispatchEvent(new CustomEvent("refview", { detail: v }));
  }

  async function renderDesign() {
    const groups = await api("/api/references/design-groups");
    $("r-design").innerHTML = groups.length ? groups.map((g, i) => `
      <div class="panel dgroup">
        <div class="dh"><b>디자인 모음 ${i + 1}</b><span class="tiny">${esc(g.label)}</span>
          <span class="tiny">${g.size}개 · ${Object.entries(g.topics).map(([t, n]) => `${esc(t)} ${n}`).join(" · ")}</span></div>
        <div class="strip">${g.members.map(m => mini(m)).join("")}</div>
      </div>`).join("")
      : `<div class="panel empty"><b>아직 디자인 모음이 없습니다</b>디자인 설명이 붙은 게시물이 쌓이면 닮은 것끼리 자동으로 묶입니다.</div>`;
  }

  function side(x) {
    return `<div class="side" data-id="${x.id}">${thumb(x)}<div class="tx">
      <span><span class="badge t-${esc(x.topic ?? "")}">${esc(x.topic ?? "")}</span> <b>${esc(x.title ?? `#${x.id}`)}</b></span>
      <span class="tiny">${esc((x.keywords ?? []).map(k => "#" + k).join(" ") || x.content_desc || "")}</span></div></div>`;
  }

  async function renderLinks() {
    const p = new URLSearchParams({ limit: 60 });
    if (batch) p.set("batch", batch);
    const list = await api("/api/references/links?" + p);
    $("r-links").innerHTML = `<div class="panel">
      <p class="tiny" style="margin-top:0">서로 다른 주제끼리 내용이 이어지는 게시물 쌍입니다. <b>insight</b>는 Claude나 병철이 읽고 이유를 단 연결,
      <b>자동</b>은 키워드·글이 겹쳐서 찾은 후보입니다. Claude에게 "이번 묶음 insight 연결 찾아줘"라고 하면 뜻으로 이어지는 쌍을 더 찾습니다.</p>
      ${list.length ? list.map(l => `
        <div class="lrow">
          ${side(l.a)}
          <div class="mid"><span class="badge ${l.kind === "insight" ? "k-insight" : ""}">${l.kind === "insight" ? "insight" : "자동"}</span><br>${Math.round(l.score * 100)}
            ${l.kind === "insight" ? `<br><button type="button" class="mini" data-unlink="${l.link_id}">지우기</button>` : ""}</div>
          ${side(l.b)}
          <div class="why">${esc(l.reason ?? "")}${l.by && l.kind === "insight" ? ` — ${esc(whoLabel(l.by))}` : ""}</div>
        </div>`).join("") : `<p class="tiny">아직 연결이 없습니다.</p>`}</div>`;
  }

  async function load() {
    const q = $("r-q").value.trim();
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (topic) params.set("topic", topic);
    if (batch) params.set("batch", batch);
    if (medium) params.set("medium", medium);
    loadBatches();
    if (view !== "posts") setView(view);
    const [all, tc] = await Promise.all([api("/api/references?" + params), api("/api/references/topics")]);
    topicDefaults = tc.defaults;
    const tcount = Object.values(tc.counts).reduce((a, b) => a + b, 0);
    $("r-topic").innerHTML = `<span class="lbl">주제</span>`
      + [["", `모두 ${tcount}`], ...Object.entries(tc.counts).map(([t, n]) => [t, `${t} ${n}`])]
        .map(([v, t]) => `<button type="button" data-v="${esc(v)}" aria-pressed="${topic === v}">${esc(t)}</button>`).join("");
    const counts = { "설명 대기": 0, "완료": 0 };
    for (const r of all) counts[r.status]++;
    $("r-status").innerHTML = `<span class="lbl">설명</span>`
      + [["", `모두 ${all.length}`], ["설명 대기", `설명 대기 ${counts["설명 대기"]}`], ["완료", `완료 ${counts["완료"]}`]]
        .map(([v, t]) => `<button type="button" data-v="${v}" aria-pressed="${status === v}">${t}</button>`).join("");
    $("r-medium").innerHTML = `<span class="lbl">형태</span>`
      + [["", "모두"], ["게시물", "게시물"], ["글", "글"]]
        .map(([v, t]) => `<button type="button" data-v="${v}" aria-pressed="${medium === v}">${t}</button>`).join("");
    const shown = status ? all.filter(r => r.status === status) : all;
    $("r-count").textContent = q ? `가까운 순 ${shown.length}건` : `${shown.length}건`;
    $("r-grid").innerHTML = shown.length ? shown.map(card).join("") : `
      <div class="panel empty" style="grid-column: 1 / -1"><b>${q ? "비슷한 설명을 가진 레퍼런스가 없습니다" : "아직 레퍼런스가 없습니다"}</b>${
        q ? "설명이 붙은 이미지만 검색됩니다. 설명 대기 중인 것은 Claude에게 설명을 요청하세요." : "위 칸에 인스타그램 게시물 이미지를 끌어다 놓아 보세요."}</div>`;
  }

  // ── 상세 ───────────────────────────────────────────────
  async function openDetail(id) {
    const [r, rel, th] = await Promise.all([api(`/api/references/${id}`), api(`/api/references/${id}/related`),
                                            api(`/api/references/${id}/themes`)]);
    const dlg = $("r-detail");
    const axisInputs = axes.map(a => `
      <label>${esc(a.label)}<input type="text" data-axis="${a.id}" value="${esc(r.axes[String(a.id)] ?? "")}" placeholder="${esc(a.hint ?? "")}"></label>`).join("");
    const relList = (arr, withReason) => arr.length ? arr.map(x => `
      <div><a data-open="${x.ref.id}">${esc(x.ref.topic ?? "")} · ${esc(x.ref.title ?? `#${x.ref.id}`)}</a>
        <span class="tiny">${Math.round(x.score * 100)}${withReason && x.reason ? ` — ${esc(x.reason)}` : ""}</span></div>`).join("")
      : `<span class="tiny">없음</span>`;
    dlg.innerHTML = `
      <div class="rdet">
        <div class="img">${r.image_url ? `<img src="${r.image_url}" alt="">`
          : r.medium === "글" ? `<div class="geulbox"><b>${esc(r.title ?? "")}</b><span>${esc([r.author, r.site].filter(Boolean).join(" · "))}</span>
              ${r.caption ? `<blockquote>${esc(r.caption)}</blockquote>` : ""}
              ${r.permalink ? `<a href="${esc(r.permalink)}" target="_blank" rel="noopener">원문 읽기 ↗</a>` : ""}</div>`
          : `<div class="tiny" style="padding:30px">이미지 사본이 없습니다${r.permalink ? " — 원본 게시물 링크로 확인하세요" : ""}</div>`}</div>
        <form method="dialog" id="d-form">
          <div class="top">
            <span class="badge ${r.status === "완료" ? "r-done" : "r-wait"}">${r.status}</span>
            <span>#${r.id}${r.batch ? ` · 묶음 ${esc(r.batch)}` : ""}${r.rank ? ` · ${r.rank}위` : ""}${r.seen_count > 1 ? ` · ${r.seen_count}번 인기` : ""}${r.popularity ? ` · ♥ ${esc(r.popularity)}` : ""}</span>
            ${r.permalink ? `<a href="${esc(r.permalink)}" target="_blank" rel="noopener">${r.medium === "글" ? "원문" : "원본 게시물"} ↗</a>` : ""}
            <button type="button" class="mini x" id="d-close">닫기</button>
          </div>
          <div class="axes2">
            <label>종류<select id="d-topic">${topicOptions(r.topic)}</select></label>
            <label>제목<input type="text" id="d-title" value="${esc(r.title ?? "")}"></label>
          </div>
          <label ${r.medium === "글" ? "hidden" : ""}>디자인 — 구성·서체·색·여백${r.described_by ? ` · ${esc(whoLabel(r.described_by))}` : ""}
            <textarea id="d-design">${esc(r.design_desc ?? "")}</textarea></label>
          <label>${r.medium === "글" ? `요약 — 무엇을 말하는 글인지${r.described_by ? ` · ${esc(whoLabel(r.described_by))}` : ""}` : "내용 — 무엇을 말하는 게시물인지"}<textarea id="d-content">${esc(r.content_desc ?? "")}</textarea></label>
          <label>키워드 (쉼표로)<input type="text" id="d-kw" value="${esc((r.keywords ?? []).join(", "))}"></label>
          ${r.description ? `<label>전체 설명<textarea id="d-desc">${esc(r.description)}</textarea></label>` : ""}
          <div class="axes2" ${r.medium === "글" ? "hidden" : ""}>${axisInputs}</div>
          <div class="rel">
            <h4>내용 주제</h4>
            <div class="chips">${th.length ? th.map(t => `<span class="chip th${t.weight < 1 ? " side" : ""}" title="${esc(t.reason ?? "")}">${esc(t.name)}
              <button type="button" class="unth" data-unth="${t.id}" title="이 주제 떼기">×</button></span>`).join("") : `<span class="tiny">아직 없음 — Claude에게 "레퍼런스 색인해줘"</span>`}</div>
            <div class="row" style="margin-top:4px"><input type="text" id="d-th" placeholder="주제 이름 (예: 기억과 시간)" style="flex:1">
              <button type="button" class="mini" id="d-th-add">주제 달기</button></div>
            ${r.medium === "글" ? "" : `<h4>디자인이 닮은 게시물</h4><div class="rl">${relList(rel.design, false)}</div>`}
            <h4>내용이 이어지는 다른 주제</h4><div class="rl">${relList([...rel.insight, ...rel.content], true)}</div>
            <h4>insight 연결 달기</h4>
            <div class="row"><input type="number" id="d-link-to" min="1" placeholder="상대 #" style="width:80px">
              <input type="text" id="d-link-why" placeholder="같이 보면 어떤 인사이트가 있는지" style="flex:1">
              <button type="button" class="mini" id="d-link-add">연결</button></div>
          </div>
          <label>메모<textarea id="d-note">${esc(r.note ?? "")}</textarea></label>
          <label>원본 링크<input type="url" id="d-link" value="${esc(r.permalink ?? "")}"></label>
          <label>${r.medium === "글" ? "글쓴이" : "게시자 ID"}<input type="text" id="d-author" value="${esc(r.author ?? "")}"></label>
          <div class="row">
            <button type="submit" class="send">저장</button>
            <button type="button" class="danger" id="d-del">삭제</button>
            <span class="error" id="d-err"></span>
          </div>
        </form>
      </div>`;
    const kwList = (v) => v.split(/[,，#\n]+/).map(x => x.trim()).filter(Boolean);
    const snap = () => JSON.stringify({ g: $("d-design").value.trim(), c: $("d-content").value.trim(),
      k: kwList($("d-kw").value), d: $("d-desc")?.value.trim() ?? "", a: axesNow() });
    const axesNow = () => {
      const out = {};
      dlg.querySelectorAll("[data-axis]").forEach(i => { if (i.value.trim()) out[i.dataset.axis] = i.value.trim(); });
      // 기존 값 중 숨긴 축에 적힌 것은 그대로 둔다.
      for (const [k, v] of Object.entries(r.axes)) if (!axes.some(a => String(a.id) === k)) out[k] = v;
      return out;
    };
    const before = snap();
    $("d-close").onclick = () => dlg.close();
    dlg.querySelectorAll("[data-unth]").forEach(b => b.onclick = async () => {
      await api(`/api/references/${r.id}/themes/${b.dataset.unth}`, { method: "DELETE" });
      openDetail(r.id);
    });
    $("d-th-add").onclick = async () => {
      const name = $("d-th").value.trim();
      if (!name) return;
      try {
        await api(`/api/references/${r.id}/themes`, { method: "POST", body: JSON.stringify({ items: [{ name }] }) });
        openDetail(r.id);
      } catch (err) { $("d-err").textContent = "주제 달기 실패: " + err.message; }
    };
    dlg.querySelectorAll("[data-open]").forEach(a => a.onclick = () => openDetail(Number(a.dataset.open)));
    $("d-link-add").onclick = async () => {
      try {
        await api("/api/references/links", { method: "POST", body: JSON.stringify({
          a: r.id, b: Number($("d-link-to").value), reason: $("d-link-why").value }) });
        openDetail(r.id);
      } catch (err) { $("d-err").textContent = "연결 실패: " + err.message; }
    };
    $("d-form").onsubmit = async (e) => {
      e.preventDefault();
      const body = {
        note: $("d-note").value, permalink: $("d-link").value, author: $("d-author").value,
        topic: $("d-topic").value, title: $("d-title").value,
      };
      // 설명·키워드·분류축을 실제로 고쳤을 때만 보낸다 (작성자가 병철로 바뀌므로).
      if (snap() !== before) {
        Object.assign(body, { design_desc: $("d-design").value, content_desc: $("d-content").value,
                              keywords: kwList($("d-kw").value), axes: axesNow() });
        if ($("d-desc")) body.description = $("d-desc").value;
      }
      try {
        await api(`/api/references/${r.id}`, { method: "PATCH", body: JSON.stringify(body) });
        dlg.close();
        load();
      } catch (err) { $("d-err").textContent = "실패: " + err.message; }
    };
    $("d-del").onclick = async () => {
      if (!confirm(`#${r.id} 레퍼런스와 이미지 사본을 지울까요? 되돌릴 수 없습니다.`)) return;
      try {
        await api(`/api/references/${r.id}`, { method: "DELETE" });
        dlg.close();
        load();
      } catch (err) { $("d-err").textContent = "실패: " + err.message; }
    };
    if (!dlg.open) dlg.showModal();
  }

  // ── 분류축 편집 ────────────────────────────────────────
  function renderAxes(list) {
    $("r-axes").innerHTML = list.map((a, i) => `
      <div class="axrow" data-id="${a.id ?? ""}">
        <span class="n">${i + 1}</span>
        <input type="text" class="label" value="${esc(a.label)}" placeholder="축 이름">
        <input type="text" class="hint" value="${esc(a.hint ?? "")}" placeholder="적는 법 (예: 넓음 / 보통 / 좁음)">
        <button type="button" class="mini ax-rm">빼기</button>
      </div>`).join("") + `
      <div class="row">
        <button type="button" class="mini" id="ax-add">축 더하기</button>
        <button type="button" class="send" id="ax-save">분류축 저장</button>
        <span class="tiny">뺀 축은 숨기기만 하고, 이미 적힌 값은 남습니다.</span>
        <span class="error" id="ax-err"></span>
      </div>`;
  }

  function currentAxes() {
    return [...$("r-axes").querySelectorAll(".axrow")].map(row => ({
      id: row.dataset.id ? Number(row.dataset.id) : null,
      label: row.querySelector(".label").value.trim(),
      hint: row.querySelector(".hint").value.trim() || null,
    }));
  }

  function initAxes() {
    $("r-axes-toggle").onclick = () => {
      const box = $("r-axes");
      box.hidden = !box.hidden;
      if (!box.hidden) renderAxes(axes);
    };
    $("r-axes").addEventListener("click", async (e) => {
      if (e.target.closest(".ax-rm")) { e.target.closest(".axrow").remove(); return; }
      if (e.target.id === "ax-add") { renderAxes([...currentAxes(), { id: null, label: "", hint: "" }]); return; }
      if (e.target.id === "ax-save") {
        try {
          axes = await api("/api/references/axes", { method: "PUT", body: JSON.stringify(currentAxes()) });
          renderAxes(axes);
          $("ax-err").textContent = "";
          load();
        } catch (err) { $("ax-err").textContent = "실패: " + err.message; }
      }
    });
  }

  // ── Meta 자료 가져오기 (JSON + 이미지 / 엑셀 / inbox) ────────────
  function showImportResult(r) {
    const topics = Object.entries(r.by_topic).map(([t, n]) => `${t} ${n}`).join(", ") || "없음";
    const im = r.images;
    const probs = [...r.errors.map(e => `${e.where}: ${e.reason}`), ...(r.warnings ?? []),
                   ...r.sheets.filter(s => s.note).map(s => `시트 '${s.name}': ${s.note}`)];
    $("r-import-result").innerHTML = `<b>${esc(r.file)}</b> — 새로 ${r.added.length}건 (${esc(topics)}) · 이미 있어 건너뜀 ${r.skipped.length}건`
      + ` · 이미지: 파일 ${im.file}, 엑셀 안 그림 ${im.embedded}, 내려받음 ${im.downloaded}, 실패 ${im.failed}, 없음 ${im.none}`
      + (r.note_id ? ` · 기억 저장소 #${r.note_id}` : "")
      + (r.moved_to ? ` · ${esc(r.moved_to)} 로 옮김` : "")
      + (probs.length ? `<br><span class="error">${probs.map(esc).join("<br>")}</span>` : "");
  }

  async function afterImport(r) {
    showImportResult(r);
    topic = ""; status = ""; $("r-q").value = "";
    await load();
    document.dispatchEvent(new Event("notes-changed"));
  }

  async function importFiles(files) {
    const out = $("r-import-result");
    const data = files.find(f => /\.(json|xlsx)$/i.test(f.name));
    if (!data) { out.innerHTML = `<span class="error">.json 또는 .xlsx 파일을 함께 골라 주세요.</span>`; return; }
    const imgs = files.filter(f => f !== data && f.type.startsWith("image/"));
    out.textContent = `${data.name}${imgs.length ? ` + 이미지 ${imgs.length}장` : ""} 가져오는 중…`;
    try {
      const images = {};
      for (const f of imgs) images[f.name] = await readFile(f);
      const r = await api("/api/references/import", {
        method: "POST", body: JSON.stringify({ file: await readFile(data), name: data.name, images }),
      });
      await afterImport(r);
    } catch (e) { out.innerHTML = `<span class="error">실패: ${esc(e.message)}</span>`; }
  }

  const todayStr = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);

  async function fetchLinks() {
    const urls = $("r-fetch-urls").value.split(/\s+/).map(x => x.trim()).filter(Boolean);
    const out = $("r-import-result");
    if (!urls.length) { out.innerHTML = `<span class="error">링크가 없습니다.</span>`; return; }
    out.textContent = `링크 ${urls.length}개 받는 중…`;
    try {
      const r = await api("/api/references/fetch", { method: "POST", body: JSON.stringify({
        urls, batch: $("r-fetch-batch").value.trim() || todayStr() }) });
      const bad = r.failed.map(f => `${esc(f.url)} — ${esc(f.reason)}`).join("<br>");
      if (r.import) {
        await afterImport(r.import);
        if (bad) out.innerHTML += `<br><span class="error">받지 못한 링크:<br>${bad}</span>`;
        $("r-fetch-urls").value = "";
      } else {
        out.innerHTML = `<span class="error">받은 파일이 없습니다.<br>${bad}</span>`;
      }
    } catch (e) { out.innerHTML = `<span class="error">실패: ${esc(e.message)}</span>`; }
  }

  async function showWatcher() {
    try {
      const w = await api("/api/references/watcher");
      const last = w.last_imports?.[0];
      $("r-watch").innerHTML = w.enabled
        ? `inbox 자동 가져오기 <b>켜짐</b> · ${w.interval_min}분마다 확인${w.last_scan ? ` · 마지막 확인 ${esc(w.last_scan.slice(5, 16))}` : ""}`
          + (last ? ` · 최근: ${esc(last.name)} (${last.failed ? "실패" : `새로 ${last.added}건`}, ${esc(last.at)})` : "")
          + (w.last_error ? ` · <span class="error">${esc(w.last_error)}</span>` : "")
          + `<br>Google Drive: ${w.drive_dir ? `<b>${esc(w.drive_dir)}</b> 에서 복사 중 (Drive 에서는 지우지 않음)` : "orchestra_meta 폴더를 못 찾음 — .env 의 ORCHESTRA_DRIVE_DIR 로 지정"}`
          + (w.instagram?.configured
              ? `<br>인스타그램 자동 수집 <b>켜짐</b> · ${w.instagram.every_days}일마다${w.instagram.last_run ? ` · 마지막 ${esc(w.instagram.last_run.slice(5, 16).replace("T", " "))}` : ""}`
                + (w.instagram.last_error ? ` · <span class="error">${esc(w.instagram.last_error)}</span>` : "")
                + ` <button type="button" class="mini" id="ig-check">설정 확인</button> <button type="button" class="mini" id="ig-go">지금 모으기</button>`
              : `<br>인스타그램 자동 수집 꺼짐 — config\\인스타그램_API_설정방법.txt 참고`)
          + (w.watch_dirs?.length ? `<br>받은 파일 옮기기: ${w.watch_dirs.map(esc).join(", ")} 의 Meta JSON → inbox` : "")
          + (w.last_moved?.[0]?.to ? ` · 최근: ${esc(w.last_moved[0].to)} (${esc(w.last_moved[0].at)})` : "")
        : `inbox 자동 가져오기 꺼짐 (.env 의 ORCHESTRA_AUTO_IMPORT)`;
    } catch (e) { /* 무시 */ }
  }

  async function importPasted() {
    const text = $("r-paste-text").value.trim();
    const out = $("r-import-result");
    if (!text) { out.innerHTML = `<span class="error">붙여넣은 JSON 이 없습니다.</span>`; return; }
    try { JSON.parse(text); } catch (e) { out.innerHTML = `<span class="error">JSON 문법 오류: ${esc(e.message)}</span>`; return; }
    const today = todayStr();
    const bytes = new TextEncoder().encode(text);
    let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    const b64 = btoa(bin);
    out.textContent = "가져오는 중…";
    try {
      const r = await api("/api/references/import", { method: "POST", body: JSON.stringify({
        file: b64, name: "붙여넣기.json", batch: $("r-paste-batch").value.trim() || today,
        topic: $("r-paste-topic").value || null }) });
      $("r-paste-text").value = "";
      await afterImport(r);
    } catch (e) { out.innerHTML = `<span class="error">실패: ${esc(e.message)}</span>`; }
  }

  async function showInbox() {
    const box = $("r-inbox");
    try {
      const r = await api("/api/references/inbox");
      box.innerHTML = r.items.length ? `<div class="inbox">${r.items.map(i => `
        <div class="row inrow">
          <span class="badge">${esc(i.kind)}</span><b>${esc(i.name)}</b>
          <span class="tiny">${i.kind === "폴더" ? `${esc(i.json.join(", ") || "json 없음")} · 이미지 ${i.images}장` : ""}</span>
          ${i.ok ? `<button type="button" class="mini" data-inbox="${esc(i.name)}">가져오기</button>` : `<span class="error">${esc(i.note)}</span>`}
          ${i.error_note ? `<span class="error" title="${esc(i.error_note)}">지난번 오류 있음 (마우스를 올려 확인)</span>` : ""}
        </div>`).join("")}</div>`
        : `<p class="tiny">inbox 가 비어 있습니다 — <code>${esc(r.path)}</code></p>`;
    } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; }
  }

  async function importInbox(btn) {
    btn.disabled = true;
    btn.textContent = "가져오는 중…";
    try {
      await afterImport(await api(`/api/references/inbox/${encodeURIComponent(btn.dataset.inbox)}`, { method: "POST" }));
    } catch (e) { $("r-import-result").innerHTML = `<span class="error">실패: ${esc(e.message)}</span>`; }
    showInbox();
  }

  // ── 주제 조합 ──────────────────────────────────────────
  async function makeCombos() {
    const mode = $("c-mode").value;
    const p = new URLSearchParams({ n: 5, min_topics: $("c-min").value, max_per: $("c-max").value, mode });
    if (mode === "random" && $("c-q").value.trim()) p.set("q", $("c-q").value.trim());
    try {
      const r = await api("/api/references/combos?" + p);
      $("c-info").textContent = mode === "linked" ? `내용 연결을 따라 모은 조합 ${r.combinations.length}개`
        : `가능한 조합 ${r.possible.toLocaleString()}가지 중 ${r.combinations.length}개`;
      const titleOf = {};
      r.combinations.forEach(c => c.groups.forEach(g => g.items.forEach(x => { titleOf[x.id] = x.title ?? `#${x.id}`; })));
      $("c-list").innerHTML = r.combinations.map((c, i) => `
        <div class="combo">
          <div class="ch"><b>조합 ${i + 1}</b><span>${c.groups.length}개 주제 · ${c.groups.reduce((n, g) => n + g.items.length, 0)}개</span>
            ${c.linked_ratio !== undefined ? `<span>연결된 비율 ${Math.round(c.linked_ratio * 100)}%</span>` : ""}
            <button type="button" class="mini" data-save='${esc(JSON.stringify({ g: c.groups.map(g => [g.topic, g.items.map(x => x.id)]), w: (c.why ?? []).slice(0, 5).map(w => `#${w.a}↔#${w.b} ${w.reason}`) }))}'>기억 저장소에 남기기</button>
            <button type="button" class="mini" data-keep='${esc(JSON.stringify(c.groups.map(g => [g.topic, g.items.map(x => x.id)])))}'>조합으로 저장</button></div>
          <div class="cg">${c.groups.map(g => `
            <div class="cgroup"><span class="ct">${esc(g.topic)}</span>
              <div class="cis">${g.items.map(x => mini(x)).join("")}</div></div>`).join("")}
            ${c.design_reference?.length ? `<div class="cgroup"><span class="ct">디자인 참고</span>
              <div class="cis">${c.design_reference.map(x => mini(x)).join("")}</div></div>` : ""}
          </div>
          ${c.why?.length ? `<div class="why-list">${c.why.slice(0, 5).map(w =>
            `<span>${esc(titleOf[w.a])} ↔ ${esc(titleOf[w.b])} — ${esc(w.reason)}</span>`).join("")}</div>` : ""}
        </div>`).join("");
    } catch (e) {
      $("c-info").textContent = "";
      $("c-list").innerHTML = `<p class="error">${esc(e.message)}</p>`;
    }
  }

  async function saveCombo(btn) {
    const { g: groups, w: why } = JSON.parse(btn.dataset.save);
    const body = "[레퍼런스 조합] " + groups.map(([t, ids]) => `${t} ${ids.map(i => "#" + i).join(" ")}`).join(" / ")
      + (why.length ? "\n묶인 이유:\n" + why.map(x => "- " + x).join("\n") : "");
    const q = $("c-mode").value === "random" ? $("c-q").value.trim() : "";
    await api("/api/notes", { method: "POST", body: JSON.stringify({
      who: "byeong", kind: "메모", stage: "레퍼런스", body, basis: q ? `원하는 느낌: ${q}` : null }) });
    btn.textContent = "남겼음";
    btn.disabled = true;
    document.dispatchEvent(new Event("notes-changed"));
  }

  async function init() {
    setView(view);   // 기본 화면(영어 에세이)을 바로 보여 줌
    axes = await api("/api/references/axes");
    $("r-xlsx").addEventListener("change", (e) => { if (e.target.files.length) importFiles([...e.target.files]); e.target.value = ""; });
    $("r-inbox-btn").addEventListener("click", showInbox);
    $("r-paste-go").addEventListener("click", importPasted);
    $("r-fetch-go").addEventListener("click", fetchLinks);
    $("r-watch").addEventListener("click", async (e) => {
      const out = $("r-import-result");
      if (e.target.id === "ig-check") {
        try { const r = await api("/api/references/instagram/check", { method: "POST" });
              out.innerHTML = `인스타그램 연결 OK — 계정 <b>${esc(r.username)}</b>`; }
        catch (err) { out.innerHTML = `<span class="error">${esc(err.message)}</span>`; }
      }
      if (e.target.id === "ig-go") {
        e.target.disabled = true; out.textContent = "인스타그램에서 모으는 중… (1~2분)";
        try { const r = await api("/api/references/instagram/collect", { method: "POST" });
              out.innerHTML = `인스타그램 ${esc(r.batch)} — ${Object.entries(r.topics).map(([t, n]) => `${esc(t)} ${n}`).join(", ")}`
                + (r.import ? ` · 새로 ${r.import.added}건, 다시 보인 것 ${r.import.seen_again}건` : "")
                + (r.errors.length ? `<br><span class="error">${r.errors.map(esc).join("<br>")}</span>` : "");
              await load(); showWatcher(); }
        catch (err) { out.innerHTML = `<span class="error">${esc(err.message)}</span>`; e.target.disabled = false; }
      }
    });
    showWatcher();
    $("r-inbox").addEventListener("click", (e) => { const b = e.target.closest("[data-inbox]"); if (b) importInbox(b); });
    $("c-go").addEventListener("click", makeCombos);
    $("r-views").addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) setView(b.dataset.view); });
    $("r-batch").addEventListener("change", () => { batch = $("r-batch").value; load(); });
    $("r-design").addEventListener("click", (e) => { const c = e.target.closest(".citem"); if (c) openDetail(Number(c.dataset.id)); });
    $("r-links").addEventListener("click", async (e) => {
      const un = e.target.closest("[data-unlink]");
      if (un) {
        if (!confirm("이 insight 연결을 지울까요?")) return;
        await api(`/api/references/links/${un.dataset.unlink}`, { method: "DELETE" });
        renderLinks();
        return;
      }
      const sd = e.target.closest(".side");
      if (sd) openDetail(Number(sd.dataset.id));
    });
    $("c-list").addEventListener("click", async (e) => {
      const save = e.target.closest("[data-save]");
      if (save) { saveCombo(save); return; }
      const keep = e.target.closest("[data-keep]");
      if (keep) {
        const groups = JSON.parse(keep.dataset.keep);
        const d = new Date();
        try {
          await api("/api/references/saved-combos", { method: "POST", body: JSON.stringify({
            title: `${groups.map(g => g[0]).join("·")} 조합 (${d.getMonth() + 1}/${d.getDate()})`,
            items: groups.flatMap(g => g[1]).map(id => ({ ref_id: id })) }) });
          keep.textContent = "저장했음 — '저장한 조합'에서 보기";
          keep.disabled = true;
        } catch (err) { keep.textContent = "실패: " + err.message; }
        return;
      }
      const item = e.target.closest(".citem");
      if (item) openDetail(Number(item.dataset.id));
    });
    $("r-topic").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-v]");
      if (!b) return;
      topic = b.dataset.v;
      load();
    });
    initDrop();
    initAxes();
    $("r-q").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 300); });
    $("r-medium").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-v]");
      if (!b) return;
      medium = b.dataset.v;
      load();
    });
    $("r-status").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-v]");
      if (!b) return;
      status = b.dataset.v;
      load();
    });
    $("r-grid").addEventListener("click", (e) => {
      const c = e.target.closest(".rcard");
      if (c) openDetail(Number(c.dataset.id));
    });
    await load();
  }

  // ref_index.js(주제 색인·조합·지도)가 상세 창과 목록 새로 고침을 같이 쓴다
  window.refUI = { openDetail: (id) => openDetail(id), reload: () => load(), setView: (v) => setView(v) };

  document.addEventListener("tabshown", (e) => {
    if (e.detail !== "reference") return;
    if (!started) { started = true; init(); } else load();
  });
})();
