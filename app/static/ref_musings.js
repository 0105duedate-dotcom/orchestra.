// 레퍼런스 탭 '단상' (v29.5, 병철 요청 2026-10-12): 병철이 따로 쓴 짧은 글을 모으고 → 문체를 배우고 → 그 문체로 초안.
// 문체 = ① 버릇 숫자(계산) ② 자주 쓰는 말(계산) ③ 규칙(무료 LLM 이 단상을 읽고 적음, 켜기·끄기·고치기·직접 적기).
// 초안은 '초고' 화면으로 들어가 병철이 고치고 워드로 저장한다 (고친 내용은 문체 장부로 또 배움).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/references/musings";
  let inited = false, shown = false, timer = null, list = null, sty = null, sel = new Set(), editing = null, q = "", tag = "";

  async function api(url, opts = {}) {
    const isForm = opts.body instanceof FormData;
    const res = await fetch(url, { ...opts, headers: opts.body && !isForm ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? (isForm ? opts.body : JSON.stringify(opts.body)) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) { const d = body?.detail; throw new Error(typeof d === "string" ? d : d?.message ?? `오류 ${res.status}`); }
    return body;
  }

  function skeleton() {
    $("r-musings").innerHTML = `
      <div class="panel">
        <div class="row"><b class="ptitle">단상</b><span class="tiny" id="mu-info"></span></div>
        <details class="eshow"><summary class="tiny">어떻게 돌아가나</summary><p class="tiny" style="margin:6px 0 0">
          병철이 따로 쓴 짧은 글을 여기에 모읍니다. 그 글들에서 문체를 세 겹으로 붙잡아 둡니다 —
          <b>① 버릇 숫자</b> 문장 길이·끝맺음·접속어·1인칭·쉼표 같은 버릇을 센 평균(계산) ·
          <b>② 자주 쓰는 말</b> 단상 둘 이상에 나오는 두 어절 묶음(계산) ·
          <b>③ 문체 규칙</b> 무료 LLM(Gemini 등)이 단상을 읽고 '이렇게 쓴다'를 규칙과 실제 문장 예로 적음 (새 단상이 3편 쌓이면 저절로 다시 배움, 켜기·끄기·고치기 가능).
          머신러닝으로 모델을 훈련하는 것이 아니라, 초안을 쓸 때마다 작가 모델이 이 세 가지와 <b>부탁과 가장 닮은 단상 몇 편(원문)</b>을 견본으로 읽고 그 말투로 씁니다.
          초안은 <b>초고</b> 화면으로 들어가고, 병철이 고친 내용은 문체 장부로 또 배웁니다. 단상에서 배운 규칙은 영어 에세이 초고·AI 대화에도 함께 들어갑니다.
          AI 는 단상을 대신 쓰거나 저장하지 않습니다.</p></details>
      </div>

      <div class="panel" data-fold="mu-write">
        <div class="row"><b class="ptitle" id="mu-wtitle">단상 쓰기</b><span class="tiny">Ctrl+Enter 저장</span>
          <button type="button" class="mini" id="mu-cancel" hidden style="margin-left:auto">고치기 그만</button></div>
        <div class="row" style="gap:8px;margin-top:6px;flex-wrap:wrap">
          <input id="mu-title" type="text" placeholder="제목 (선택)" style="flex:1;min-width:180px" maxlength="120">
          <input id="mu-date" type="date" title="쓴 날 (선택)">
          <input id="mu-tags" type="text" placeholder="꼬리표 (쉼표로, 선택)" style="width:200px">
        </div>
        <textarea id="mu-body" placeholder="떠오른 생각을 그대로 적어 두세요." style="width:100%;min-height:150px;margin-top:6px"></textarea>
        <div class="row"><button type="button" class="send" id="mu-save">저장</button><span class="error" id="mu-err"></span></div>
        <details style="margin-top:8px"><summary class="tiny">여러 편 한꺼번에 넣기 · 파일 올리기</summary>
          <p class="tiny" style="margin:6px 0">여러 편이면 사이에 <code>---</code> 한 줄. 각 편 첫 줄에 <code>제목: …</code> · <code>날짜: 2026-10-01</code> 을 쓰면 제목·쓴 날로 들어갑니다.
            파일은 .txt · .md · .docx (파일 하나에 여러 편이면 역시 <code>---</code> 로 나눔, 아니면 파일 하나 = 한 편, 파일 이름이 제목).</p>
          <textarea id="mu-bulk" placeholder="제목: 새벽&#10;날짜: 2026-10-01&#10;…&#10;---&#10;제목: 걷기&#10;…" style="width:100%;min-height:110px"></textarea>
          <div class="row" style="gap:8px;flex-wrap:wrap">
            <button type="button" class="mini" id="mu-bulk-go">붙여 넣은 글 넣기</button>
            <input type="file" id="mu-file" accept=".txt,.md,.docx" multiple>
            <span class="tiny" id="mu-bulk-out"></span>
          </div>
        </details>
      </div>

      <div class="panel" data-fold="mu-draft">
        <div class="row"><b class="ptitle">이 문체로 초안 쓰기</b><span class="tiny" id="mu-dinfo"></span></div>
        <textarea id="mu-prompt" placeholder="무엇을 쓸지 한두 줄 — 예: 새벽 근무를 서며 느낀, 아무도 보지 않는 성실함에 대하여" style="width:100%;min-height:60px;margin-top:6px"></textarea>
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <label class="field">형식 <select id="mu-form"></select></label>
          <label class="field">작가 <select id="mu-writer"><option value="">자동 (덜 쓴 무료 작가부터, 막히면 다음)</option></select></label>
          <span class="tiny" id="mu-sel"></span>
          <button type="button" class="send" id="mu-draft-go" style="margin-left:auto">초안 쓰기</button>
        </div>
        <div class="tiny" id="mu-job" style="margin-top:6px"></div>
      </div>

      <div class="panel" data-fold="mu-style">
        <div class="row"><b class="ptitle">단상에서 배운 문체</b><span class="tiny" id="mu-linfo"></span>
          <button type="button" class="mini" id="mu-learn" style="margin-left:auto">문체 다시 배우기</button></div>
        <div id="mu-summary" class="tiny" style="margin:6px 0"></div>
        <div class="grid2">
          <div><div class="tiny"><b>버릇 숫자</b> (단상 평균)</div><div id="mu-nums"></div></div>
          <div><div class="tiny"><b>자주 쓰는 말</b> (단상 둘 이상에 나옴)</div><div id="mu-phr" class="tiny"></div>
               <div class="tiny" style="margin-top:6px"><b>끝맺음</b></div><div id="mu-end" class="tiny"></div></div>
        </div>
        <div class="tiny" style="margin-top:10px"><b>문체 규칙</b> — 끄면 초안에 쓰지 않고, 고치면 병철 규칙이 되어 다시 배워도 그대로 남습니다</div>
        <div id="mu-rules"></div>
        <form class="row" id="mu-rform" style="gap:6px;margin-top:6px;flex-wrap:wrap">
          <select id="mu-rcat"></select>
          <input id="mu-rtext" type="text" placeholder="규칙 직접 적기 — 예: 결론을 말하지 않고 장면 하나로 끝낸다" style="flex:1;min-width:220px">
          <button type="submit" class="mini">더하기</button>
        </form>
      </div>

      <div class="panel" data-fold="mu-list">
        <div class="row"><b class="ptitle">모은 단상</b><span class="tiny" id="mu-count"></span>
          <input id="mu-q" type="search" placeholder="찾기" style="margin-left:auto;width:180px"></div>
        <div id="mu-tagbar" class="filters" style="margin:6px 0"></div>
        <p class="tiny" style="margin:0 0 6px">☑ 를 고르면 초안이 그 단상의 생각을 <b>이어 받아</b> 씁니다.</p>
        <div id="mu-list"></div>
      </div>`;
  }

  function draw() {
    if (!list) return;
    $("mu-info").textContent = `${list.total}편 · ${list.chars.toLocaleString()}자`;
    $("mu-count").textContent = q || tag ? `${list.items.length}편 찾음` : `${list.total}편`;
    $("mu-tagbar").innerHTML = (list.tags || []).map(([t, n]) => `<button type="button" data-tag="${esc(t)}" aria-pressed="${t === tag}">#${esc(t)} <span class="tiny">${n}</span></button>`).join("");
    $("mu-list").innerHTML = list.items.length ? list.items.map(m => `
      <div class="mucard${sel.has(m.id) ? " on" : ""}" data-id="${m.id}">
        <div class="row">
          <label class="tiny"><input type="checkbox" data-sel="${m.id}"${sel.has(m.id) ? " checked" : ""}> 이어 쓰기</label>
          <b>${esc(m.title || "")}</b>
          <span class="tiny">#${m.id} · ${esc(m.written_on || m.created_at.slice(0, 10))} · ${m.chars}자${m.source !== "직접" ? " · " + esc(m.source) : ""}</span>
          ${(m.tags || []).map(t => `<span class="badge">#${esc(t)}</span>`).join("")}
          <span style="margin-left:auto" class="row"><button type="button" class="mini" data-edit="${m.id}">고치기</button>
            <button type="button" class="mini danger" data-del="${m.id}">지우기</button></span>
        </div>
        <div class="mubody">${esc(m.body)}</div>
      </div>`).join("") : `<p class="tiny">${q || tag ? "찾는 단상이 없습니다." : "아직 단상이 없습니다 — 위에 써 보세요."}</p>`;
    const n = sel.size;
    $("mu-sel").textContent = n ? `이어 쓸 단상 ${n}편: ${[...sel].map(i => "#" + i).join(" ")}` : "";
  }

  function drawStyle() {
    if (!sty) return;
    const p = sty.profile, L = sty.learn;
    $("mu-linfo").textContent = L ? `마지막으로 배움 ${L.at.slice(5, 16)} · 단상 ${L.n_musings}편${L.model ? " · " + whoLabel(L.model) : ""}${L.error ? " · 실패" : ""}` : "아직 배우지 않음 (3편 이상이면 저절로)";
    $("mu-summary").innerHTML = L?.error ? `<span class="error">${esc(L.error)}</span>` : esc(L?.summary || "");
    $("mu-nums").innerHTML = p.n ? `<table class="ftable" data-nofold><tbody>`
      + (p.length ? `<tr><td>단상 길이 (빈칸 뺀 글자)</td><td class="num">평균 ${p.length.mean} · ${p.length.min}~${p.length.max}</td></tr>` : "")
      + p.numbers.map(x => `<tr><td>${esc(x.label)}</td><td class="num">${x.value}</td></tr>`).join("") + `</tbody></table>` : `<p class="tiny">단상이 쌓이면 보입니다.</p>`;
    $("mu-phr").innerHTML = (p.phrases || []).map(x => `<span class="badge" title="단상 ${x.musings}편 · ${x.times}번">${esc(x.phrase)}</span>`).join(" ") || "—";
    $("mu-end").innerHTML = Object.entries(p.endings || {}).map(([k, v]) => `${esc(k)} ${v}%`).join(" · ")
      + ((p.connectives || []).length ? `<br>문장 앞 접속어: ${p.connectives.map(([k, v]) => `${esc(k)} ${v}`).join(" · ")}` : "");
    $("mu-rules").innerHTML = sty.rules.length ? sty.rules.map(r => `
      <div class="murule${r.status === "꺼짐" ? " off" : ""}" data-rid="${r.id}">
        <span class="badge">${esc(r.category)}</span>
        <span class="mutext" contenteditable="true" spellcheck="false" data-rtext="${r.id}">${esc(r.rule)}</span>
        ${r.example ? `<span class="tiny">「${esc(r.example)}」</span>` : ""}
        <span class="tiny">${r.created_by === "byeong" ? "병철" : esc(whoLabel(r.created_by))}</span>
        <button type="button" class="mini" data-rtog="${r.id}" data-st="${r.status === "켜짐" ? "꺼짐" : "켜짐"}">${r.status === "켜짐" ? "끄기" : "켜기"}</button>
        <button type="button" class="mini danger" data-rdel="${r.id}">×</button>
      </div>`).join("") : `<p class="tiny">아직 규칙이 없습니다 — 단상이 3편 이상이면 [문체 다시 배우기].</p>`;
    $("mu-rcat").innerHTML = sty.categories.map(c => `<option>${esc(c)}</option>`).join("");
    const f = $("mu-form").value;
    $("mu-form").innerHTML = Object.entries(sty.forms).map(([k, v]) => `<option value="${esc(k)}" title="${esc(v)}">${esc(k)}</option>`).join("");
    if (f) $("mu-form").value = f;
    const w = $("mu-writer").value;
    $("mu-writer").innerHTML = `<option value="">자동 (덜 쓴 무료 작가부터, 막히면 다음)</option>`
      + sty.writers.map(x => `<option value="${esc(x.key)}"${x.ready ? "" : " disabled"}>${esc(x.label)}${x.ready ? "" : " (지금 못 씀)"}</option>`).join("");
    $("mu-writer").value = w;
    $("mu-dinfo").textContent = `작가 ${sty.writers.filter(x => x.ready).length}곳 준비 · 견본은 부탁과 가장 닮은 단상 4편`;
    drawJob(sty.job);
  }

  function drawJob(j) {
    if (!j || !j.kind) { $("mu-job").innerHTML = ""; return; }
    if (j.running) { $("mu-job").innerHTML = `<b>${esc(j.kind)}</b> 중… (${esc(j.started)} 시작 — 초안은 30초~2분)`; return; }
    if (j.error) { $("mu-job").innerHTML = `<span class="error">${esc(j.kind)} 실패: ${esc(j.error)}</span>`; return; }
    const r = j.result || {};
    $("mu-job").innerHTML = j.kind === "초안 쓰기"
      ? `✓ 초안 《${esc(r.title)}》 — ${esc(r.writer)} · 견본 ${(r.samples || []).map(i => "#" + i).join(" ")} (${esc(j.ended)})
         <button type="button" class="mini" data-open="${r.piece_id}">초고에서 열기 →</button>${(r.errors || []).length ? `<br><span class="tiny">먼저 시도한 작가: ${r.errors.map(esc).join(" / ")}</span>` : ""}`
      : `✓ 문체 규칙 ${r.rules}개를 다시 적음 — 단상 ${r.musings}편 · ${esc(whoLabel(r.model || ""))} (${esc(j.ended)})`;
  }

  async function load() {
    const p = new URLSearchParams({ q, tag });
    [list, sty] = await Promise.all([api(`${BASE}?${p}`), api(`${BASE}/style`)]);
    draw(); drawStyle();
    poll(list.job?.running || sty.job?.running);
  }

  function poll(on) {
    clearTimeout(timer);
    if (!on || !shown) return;
    timer = setTimeout(async () => {
      const j = await api(`${BASE}/job`).catch(() => null);
      drawJob(j);
      if (j?.running) poll(true); else load();
    }, 2500);
  }

  function resetForm() {
    editing = null;
    for (const id of ["mu-title", "mu-date", "mu-tags", "mu-body"]) $(id).value = "";
    $("mu-wtitle").textContent = "단상 쓰기"; $("mu-cancel").hidden = true; $("mu-save").textContent = "저장";
  }

  async function save() {
    $("mu-err").textContent = "";
    const body = { body: $("mu-body").value, title: $("mu-title").value || null, written_on: $("mu-date").value || null,
                   tags: $("mu-tags").value.split(/[,#\s]+/).filter(Boolean) };
    try {
      if (editing) await api(`${BASE}/${editing}`, { method: "PATCH", body });
      else await api(BASE, { method: "POST", body });
      resetForm(); await load();
    } catch (e) { $("mu-err").textContent = e.message; }
  }

  function init() {
    if (inited) return;
    inited = true;
    skeleton();
    $("mu-save").addEventListener("click", save);
    $("mu-body").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); } });
    $("mu-cancel").addEventListener("click", resetForm);
    $("mu-bulk-go").addEventListener("click", async () => {
      $("mu-bulk-out").textContent = "넣는 중…";
      try {
        const r = await api(`${BASE}/bulk`, { method: "POST", body: { text: $("mu-bulk").value } });
        $("mu-bulk-out").textContent = `${r.added.length}편 넣음${r.skipped.length ? ` · 건너뜀 ${r.skipped.length} (${r.skipped.slice(0, 2).join(" / ")})` : ""}`;
        if (r.added.length) $("mu-bulk").value = "";
        await load();
      } catch (e) { $("mu-bulk-out").textContent = e.message; }
    });
    $("mu-file").addEventListener("change", async (e) => {
      const files = [...e.target.files]; let n = 0; const errs = [];
      $("mu-bulk-out").textContent = "올리는 중…";
      for (const f of files) {
        const fd = new FormData(); fd.append("file", f);
        try { const r = await api(`${BASE}/file`, { method: "POST", body: fd }); n += r.added.length; if (r.skipped.length) errs.push(...r.skipped); }
        catch (err) { errs.push(`${f.name}: ${err.message}`); }
      }
      e.target.value = "";
      $("mu-bulk-out").textContent = `${n}편 넣음${errs.length ? ` · ${errs.slice(0, 3).join(" / ")}` : ""}`;
      await load();
    });
    $("mu-learn").addEventListener("click", async () => {
      try { drawJob(await api(`${BASE}/learn`, { method: "POST" })); poll(true); } catch (e) { $("mu-summary").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
    });
    $("mu-draft-go").addEventListener("click", async () => {
      try {
        drawJob(await api(`${BASE}/draft`, { method: "POST", body: { prompt: $("mu-prompt").value, form: $("mu-form").value,
                                                                     continue_ids: [...sel], writer: $("mu-writer").value || null } }));
        poll(true);
      } catch (e) { $("mu-job").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
    });
    $("mu-q").addEventListener("input", () => { clearTimeout(init.t); init.t = setTimeout(() => { q = $("mu-q").value.trim(); load(); }, 300); });
    $("mu-rform").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!$("mu-rtext").value.trim()) return;
      try { await api(`${BASE}/rules`, { method: "POST", body: { category: $("mu-rcat").value, rule: $("mu-rtext").value } }); $("mu-rtext").value = ""; await load(); }
      catch (err) { $("mu-summary").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
    });
    $("r-musings").addEventListener("click", async (e) => {
      const t = e.target;
      if (t.dataset.tag !== undefined) { tag = tag === t.dataset.tag ? "" : t.dataset.tag; return load(); }
      const tb = t.closest("[data-tag]"); if (tb) { tag = tag === tb.dataset.tag ? "" : tb.dataset.tag; return load(); }
      if (t.dataset.sel) { const id = +t.dataset.sel; t.checked ? sel.add(id) : sel.delete(id); return draw(); }
      if (t.dataset.edit) {
        const m = list.items.find(x => x.id === +t.dataset.edit); if (!m) return;
        editing = m.id; $("mu-title").value = m.title || ""; $("mu-date").value = m.written_on || ""; $("mu-tags").value = (m.tags || []).join(", ");
        $("mu-body").value = m.body; $("mu-wtitle").textContent = `단상 #${m.id} 고치기`; $("mu-cancel").hidden = false; $("mu-save").textContent = "고친 내용 저장";
        $("mu-body").scrollIntoView({ behavior: "smooth", block: "center" }); return;
      }
      if (t.dataset.del) {
        if (t.dataset.arm !== "1") { t.dataset.arm = "1"; t.textContent = "한 번 더 누르면 지움"; setTimeout(() => { t.dataset.arm = ""; t.textContent = "지우기"; }, 3500); return; }
        await api(`${BASE}/${t.dataset.del}`, { method: "DELETE" }).catch(() => {}); sel.delete(+t.dataset.del); return load();
      }
      if (t.dataset.rtog) { await api(`${BASE}/rules/${t.dataset.rtog}`, { method: "PATCH", body: { status: t.dataset.st } }).catch(() => {}); return load(); }
      if (t.dataset.rdel) { await api(`${BASE}/rules/${t.dataset.rdel}`, { method: "DELETE" }).catch(() => {}); return load(); }
      if (t.dataset.open) document.dispatchEvent(new CustomEvent("open-piece", { detail: +t.dataset.open }));
    });
    $("r-musings").addEventListener("focusout", async (e) => {   // 규칙 글자를 고치고 나가면 저장
      const id = e.target.dataset?.rtext; if (!id) return;
      const r = sty?.rules.find(x => x.id === +id); const v = e.target.textContent.trim();
      if (r && v && v !== r.rule) { await api(`${BASE}/rules/${id}`, { method: "PATCH", body: { rule: v } }).catch(() => {}); load(); }
    });
  }

  document.addEventListener("refview", (e) => {
    shown = e.detail === "musings";
    if (!shown) { clearTimeout(timer); return; }
    init();
    load().catch(err => { $("mu-info").textContent = err.message; });
  });
})();
