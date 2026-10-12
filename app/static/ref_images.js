// 레퍼런스 탭 '이미지 모음' (v28): 주제(주제 색인에서 고르거나 직접 적기) → 무료 LLM 이 영어 검색어 → Openverse(+키 있으면 Pexels·Unsplash·Pixabay)
// → 미리보기 → Gemini 가 '이 글의 카드뉴스 배경/내용 그림으로 맞나' 0~10점 → 후보 · 채택 · 버림.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/references/images";
  let inited = false, shown = false, timer = null, data = null;
  let fTopic = "", fPurpose = "", fState = "";

  async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) {
      const d = body?.detail;
      throw new Error(typeof d === "string" ? d : d?.message ?? `오류 ${res.status}`);
    }
    return body;
  }

  function skeleton() {
    $("r-images").innerHTML = `
      <div class="panel">
        <div class="row"><b class="ptitle">이미지 모음</b><span class="tiny" id="im-src"></span></div>
        <details class="eshow"><summary class="tiny">어떻게 돌아가나</summary><p class="tiny" style="margin:6px 0 0">
          <b>① 검색어</b> 주제 이름·설명을 무료 LLM(Gemini 등)이 영어 검색어 3개로 바꿈 (배경이면 카드뉴스에 흔한 종이 질감·그라데이션·흐린 자연 같은 모양을 섞음) →
          <b>② 찾기</b> 다시 써도 되는 그림만 주는 곳에서 (Openverse = 상업적 이용·변형 가능한 CC 그림만. Pexels·Unsplash·Pixabay 는 .env 에 무료 키를 넣으면 함께) →
          <b>③ 미리보기</b> 작은 그림만 받아 둠 → <b>④ 맞는지 보기</b> Gemini 가 그림을 직접 보고 주제와 얼마나 맞는지 0~10점 + 이유 + 글자를 얹을 빈 자리.
          그림 안에 글자·로고가 있으면 4점 이하. 한 번 모은 그림(같은 사진이 다른 곳·크기로 올라온 것 포함)은 주제가 달라도 다시 받지 않고, 새 그림이 모자라면 다음 쪽까지 넘겨 찾습니다 → <b>⑤ 고르기</b> [채택]하면 원본까지 받아 둠. 인스타그램·페이스북 게시물 그림은 긁어 오지 않습니다(남의 저작물 · 약관).
          서버가 켜져 있으면 매일 아침 영어 에세이 공장이 돈 뒤 <b>이미지가 적은 주제 2개</b>를 저절로 채웁니다.</p></details>
        <div class="row" style="margin-top:8px;flex-wrap:wrap;gap:8px">
          <label class="field">주제 <select id="im-theme"><option value="">직접 적기</option></select></label>
          <input id="im-topic" type="text" placeholder="주제 또는 글 내용 한 줄 — 예: 혼자 걷는 새벽의 고요" style="flex:1;min-width:220px">
          <label class="field">용도 <select id="im-purpose"><option value="내용">내용 그림</option><option value="배경">배경</option></select></label>
          <label class="field">비율 <select id="im-aspect"></select></label>
          <button type="button" class="send" id="im-go">모으기</button>
        </div>
        <textarea id="im-detail" placeholder="(선택) 글의 내용을 조금 더 — 길수록 Gemini 가 더 정확히 고릅니다" style="margin-top:6px;min-height:44px;width:100%"></textarea>
        <div id="im-job" class="tiny" style="margin-top:6px"></div>
      </div>
      <div class="panel">
        <div class="row" style="flex-wrap:wrap;gap:8px">
          <label class="field">모은 주제 <select id="im-ftopic"><option value="">전부</option></select></label>
          <div class="filters" id="im-fpurpose" role="group" aria-label="용도"></div>
          <div class="filters" id="im-fstate" role="group" aria-label="상태"></div>
          <span class="tiny" id="im-count"></span>
          <button type="button" class="mini" id="im-rejudge" hidden title="그때 Gemini 가 못 본 그림(점수 없음)을 다시 보게">점수 없는 것 다시 보기</button>
        </div>
        <div id="im-grid" class="imgrid"></div>
      </div>`;
  }

  function chips(el, list, cur, attr) {
    el.innerHTML = list.map(([v, lab]) => `<button type="button" data-${attr}="${esc(v)}" aria-pressed="${v === cur}">${esc(lab)}</button>`).join("");
  }

  function init() {
    if (inited) return;
    inited = true;
    skeleton();
    $("im-theme").addEventListener("change", () => {
      const t = (data?.themes || []).find(x => String(x.id) === $("im-theme").value);
      if (t) { $("im-topic").value = t.name; $("im-detail").value = t.description || ""; }
    });
    $("im-go").addEventListener("click", collect);
    $("im-topic").addEventListener("keydown", (e) => { if (e.key === "Enter") collect(); });
    $("im-ftopic").addEventListener("change", () => { fTopic = $("im-ftopic").value; load(); });
    $("im-fpurpose").addEventListener("click", (e) => { const b = e.target.closest("[data-p]"); if (b) { fPurpose = b.dataset.p; load(); } });
    $("im-fstate").addEventListener("click", (e) => { const b = e.target.closest("[data-s]"); if (b) { fState = b.dataset.s; load(); } });
    $("im-grid").addEventListener("click", onGrid);
    $("im-rejudge").addEventListener("click", async () => {
      const it = (data?.items || []).find(x => x.fit == null);
      if (!it) return;
      try { await api(`${BASE}/judge-missing`, { method: "POST", body: { topic: it.topic, purpose: it.purpose } }); poll(); }
      catch (err) { $("im-job").textContent = err.message; }
    });
  }

  async function collect() {
    const topic = $("im-topic").value.trim();
    if (!topic) { $("im-job").textContent = "주제를 적거나 골라 주세요."; return; }
    const themeId = $("im-theme").value ? Number($("im-theme").value) : null;
    try {
      await api(`${BASE}/collect`, { method: "POST", body: { topic, purpose: $("im-purpose").value, aspect: $("im-aspect").value,
                                                              detail: $("im-detail").value.trim(), theme_id: themeId } });
      fTopic = topic; fPurpose = $("im-purpose").value; fState = "";
      poll();
    } catch (err) { $("im-job").textContent = err.message; }
  }

  function jobLine(j) {
    if (!j || (!j.running && !j.result && !j.error)) return "";
    if (j.running && j.kind === "다시 보기") return `⏳ '${esc(j.topic)}' ${esc(j.purpose)} — 점수 없는 그림을 Gemini 가 다시 보는 중 (${esc(j.started)} 시작)`;
    if (!j.running && j.result?.kind === "다시 보기") return `✓ '${esc(j.topic)}' ${esc(j.purpose)} — ${j.result.found}장 중 ${j.result.judged}장 점수 매김 (${esc(j.ended)})${(j.result.errors || []).length ? `<br><span class="error">${j.result.errors.map(esc).join(" / ")}</span>` : ""}`;
    if (j.running) return `⏳ '${esc(j.topic)}' ${esc(j.purpose)} 그림을 모으는 중 (${esc(j.started)} 시작, 2~5분)${j.stage ? `<br>${esc(j.stage)}` : " — 찾기 → 미리보기 → Gemini 가 봅니다"}`;
    if (j.error) return `<span class="error">'${esc(j.topic)}' 모으기 실패: ${esc(j.error)}</span>`;
    const r = j.result;
    const q = r.queries || {};
    return `✓ '${esc(r.topic)}' ${esc(r.purpose)} — 검색어 <b>${(q.queries || []).map(esc).join(" · ")}</b>${q.mood ? ` (분위기 ${esc(q.mood)})` : ""}${q.by ? ` · ${esc(q.by)}` : ""}
      → ${r.found}장 찾음${r.skipped_seen ? ` · 이미 모은 그림·겹치는 그림 ${r.skipped_seen}장 건너뜀` : ""}${r.pages > 1 ? ` · ${r.pages}쪽까지 넘겨 찾음` : ""}, 새로 ${r.saved}장 저장, Gemini 가 ${r.judged}장 봄 (${esc(j.ended)})${q.note ? `<br>${esc(q.note)}` : ""}${q.why ? `<br>${esc(q.why)}` : ""}
      ${(r.errors || []).length ? `<br><span class="error">${r.errors.map(esc).join(" / ")}</span>` : ""}`;
  }

  async function poll() {
    clearTimeout(timer);
    try {
      const j = await api(`${BASE}/job`);
      $("im-job").innerHTML = jobLine(j);
      $("im-go").disabled = !!j.running;
      if (j.running) { if (shown) timer = setTimeout(poll, 4000); }
      else await load();
    } catch (err) { $("im-job").textContent = err.message; }
  }

  const fitCls = (f) => f == null ? "na" : f >= 7 ? "hi" : f >= 4 ? "mid" : "lo";

  function card(it) {
    const ratio = it.width && it.height ? `${it.width}×${it.height}` : "";
    return `<figure class="imcard${it.state === "채택" ? " picked" : ""}" data-id="${it.id}">
      <a href="${esc(it.page_url || it.image_url || "#")}" target="_blank" rel="noopener noreferrer" title="출처 페이지 열기">
        <img loading="lazy" src="${BASE}/${it.id}/thumb" alt="${esc(it.title || it.query || "")}"></a>
      <figcaption>
        <div class="imfit"><span class="fit ${fitCls(it.fit)}">${it.fit == null ? "점수 없음" : `${Math.round(it.fit)}/10`}</span>
          <span class="tiny">${esc(it.purpose)}${it.fit_space && it.purpose === "배경" ? ` · 빈 자리 ${esc(it.fit_space)}` : ""}${ratio ? ` · ${ratio}` : ""}</span></div>
        ${it.fit_reason ? `<div class="tiny imwhy">${esc(it.fit_reason)}</div>` : ""}
        <div class="tiny imlic" title="${esc(it.license_note)}">${esc(it.source)} · ${esc(it.license_note)}</div>
        <div class="btns">
          <button type="button" data-act="${it.state === "채택" ? "후보" : "채택"}">${it.state === "채택" ? "채택 풀기" : "채택"}</button>
          <button type="button" data-act="${it.state === "버림" ? "후보" : "버림"}">${it.state === "버림" ? "되살리기" : "버림"}</button>
          <button type="button" data-act="judge" title="Gemini 에게 다시 보게">다시 보기</button>
          <button type="button" data-act="copy" title="게시할 때 함께 적을 저작자 표시 문구">표시 문구</button>
          ${it.state === "채택" ? `<a class="mini" href="${BASE}/${it.id}/original" download>원본</a>` : ""}
        </div>
      </figcaption></figure>`;
  }

  async function onGrid(e) {
    const b = e.target.closest("[data-act]"); if (!b) return;
    const fig = b.closest("[data-id]"); const id = fig.dataset.id;
    const it = (data?.items || []).find(x => String(x.id) === id);
    const act = b.dataset.act;
    b.disabled = true;
    try {
      if (act === "copy") {
        await navigator.clipboard.writeText(it?.attribution || "").catch(() => prompt("저작자 표시 문구", it?.attribution || ""));
        b.textContent = "복사함";
        return;
      }
      if (act === "judge") b.textContent = "보는 중…";
      const r = act === "judge" ? await api(`${BASE}/${id}/judge`, { method: "POST" })
                                : await api(`${BASE}/${id}`, { method: "PATCH", body: { state: act } });
      const i = data.items.findIndex(x => String(x.id) === id);
      if (i >= 0) data.items[i] = r;
      if (r.state === "버림" && fState !== "버림") { fig.remove(); return; }
      fig.outerHTML = card(r);
    } catch (err) { alert(err.message); b.disabled = false; }
  }

  async function load() {
    const qs = new URLSearchParams({ topic: fTopic, purpose: fPurpose, state: fState });
    data = await api(`${BASE}?${qs}`);
    const src = data.sources || [];
    $("im-src").innerHTML = "찾는 곳: " + src.map(s => s.ready ? esc(s.label) : `<span title=".env 에 ${esc(s.key_env)} 를 넣으면 함께 찾음">${esc(s.label)} (키 없음)</span>`).join(" · ");
    const th = $("im-theme"), cur = th.value;
    th.innerHTML = `<option value="">직접 적기</option>` + (data.themes || []).map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("");
    th.value = cur;
    const asp = $("im-aspect");
    if (!asp.options.length) asp.innerHTML = (data.aspects || []).map(a => `<option value="${esc(a)}">${esc(a)}${a === "4:5" ? " (인스타 세로)" : a === "9:16" ? " (스토리·릴스)" : ""}</option>`).join("");
    const names = [...new Set((data.topics || []).map(t => t.topic))];
    if (fTopic && !names.includes(fTopic)) names.unshift(fTopic);
    $("im-ftopic").innerHTML = `<option value="">전부</option>` + names.map(n => {
      const rows = data.topics.filter(t => t.topic === n);
      const cnt = rows.map(t => `${t.purpose} ${t.n}${t.picked ? `(채택 ${t.picked})` : ""}`).join(", ");
      return `<option value="${esc(n)}"${n === fTopic ? " selected" : ""}>${esc(n)}${cnt ? ` — ${esc(cnt)}` : ""}</option>`;
    }).join("");
    chips($("im-fpurpose"), [["", "용도 전부"], ["내용", "내용"], ["배경", "배경"]], fPurpose, "p");
    chips($("im-fstate"), [["", "후보+채택"], ["채택", "채택만"], ["버림", "버린 것"]], fState, "s");
    const unscored = data.items.filter(x => x.fit == null);
    $("im-count").textContent = `${data.items.length}장${unscored.length ? ` (점수 없음 ${unscored.length})` : ""}`;
    $("im-rejudge").hidden = !(unscored.length && fTopic);
    $("im-grid").innerHTML = data.items.length ? data.items.map(card).join("")
      : `<p class="tiny">아직 모은 그림이 없습니다. 위에서 주제를 고르고 [모으기]를 누르세요.</p>`;
    if (data.job?.running) { $("im-job").innerHTML = jobLine(data.job); $("im-go").disabled = true; clearTimeout(timer); if (shown) timer = setTimeout(poll, 4000); }
  }

  document.addEventListener("refview", (e) => {
    shown = e.detail === "images";
    if (!shown) { clearTimeout(timer); return; }
    init();
    load().catch(err => { $("im-grid").innerHTML = `<p class="error">${esc(err.message)}</p>`; });
  });
})();
