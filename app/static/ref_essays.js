// v32 (병철 2026-10-14): '현재 모아둔 에세이는 남기지만 더 이상 수집하지는 말고, 자료함에만 보관하자' — 작업 버튼·초고 작가는 숨기고 모은 글만 보여 줌.
// 레퍼런스 탭 '영어 에세이' (v21): 모으기 → Jev 분류 → 조합 → 무료 모델 초고. 현황·작업 버튼·초고 작가·모은 글 목록.
// v23: OpenRouter 없이도 — Jev 는 TypeSafe 직접, 초고·분류 예비·주제 짓기는 무료 통로(Gemini·Mistral·Groq·노트북 Ollama). '무료 통로' 표.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/references/essays";
  const STATUSES = ["새로", "분류됨", "건너뜀", "끊김"];
  const pct = (x) => x == null ? "—" : `${Math.round(x * 100)}%`;
  let fStatus = "", inited = false, timer = null, shown = false, catOpen = false;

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
    $("r-essays").innerHTML = `
      <div class="panel">
        <div class="row"><b class="ptitle">영어 에세이 (보관)</b><span class="tiny" id="es-key"></span></div>
        <p class="tiny" style="margin:4px 0 6px">카드뉴스로 방향을 바꾸면서(2026-10-14) 더 모으지 않고 지금까지 모은 글만 자료함에 보관합니다. 매일 아침 저절로 돌던 모으기·분류·초고는 멈췄습니다.</p>
        <div id="es-flow" class="esflow" aria-label="글이 지금 어느 단계에 있나"></div>
        <details class="eshow"><summary class="tiny">어떻게 돌아가나</summary><p class="tiny" style="margin:6px 0 0"><b>① 모으기</b> 사이트들의 새 글 목록에서 링크만 담음(0원) → <b>② Jev 분류</b> 원문을 잠깐 읽어
          담을지·매체·깊이·주제를 고름(한 편 1원 안쪽, <b>저장은 링크 + 분류표만</b>. Jev 키가 없으면 무료 LLM 이 대신) →
          <b>②-1 주제 짓기</b> 어느 주제에도 안 든 글들을 무료 LLM 이 읽고 새 주제를 지은 뒤 다시 분류 → <b>③ 조합</b> 한 주제에 서로 다른 매체 3개 이상이면 자동으로 묶음 →
          <b>④ 초고</b> 무료 모델이 원문을 새로 읽어 씀(주제마다 다른 모델, 모두 같은 문체 장부를 읽음) → '초고'에서 병철이 고침 → [다 고침] 하면 워드 파일.
          서버가 켜져 있으면 <b>매일 아침 한 번</b> 저절로 돕니다. Claude 는 검토(문체 장부 정리·새 주제 제안)만 합니다.</p></details>
        <div id="es-stats" class="tiny esline"></div>
        <div class="btns" id="es-jobs" style="margin-top:8px" hidden>
          <button type="button" data-job="모으기">① 모으기</button>
          <button type="button" data-job="분류">② Jev 분류</button>
          <button type="button" data-job="주제">②-1 주제 짓기</button>
          <button type="button" data-job="조합">③ 조합 만들기</button>
          <button type="button" data-job="초고">④ 초고 쓰기</button>
          <button type="button" class="send" data-job="하루">오늘 몫 전부</button>
          <span class="tiny" id="es-job"></span>
        </div>
      </div>
      <div class="panel" data-fold="essay-writers" hidden>
        <div class="row"><b class="ptitle">초고 작가 (무료 모델)</b><span class="tiny">돌아가며 씀 — 낮은 '고친 정도'일수록 병철 문체에 가까움</span>
          <button type="button" class="mini" id="es-cat-toggle" style="margin-left:auto">무료 모델 찾기</button></div>
        <div id="es-writers"></div>
        <div class="row" style="margin-top:10px"><b>무료 통로</b><span class="tiny">OpenRouter 를 거치지 않는 무료 API · 노트북 Ollama (키는 .env — config\\무료_LLM_설정방법.txt)</span>
          <button type="button" class="mini" id="es-ch-refresh" style="margin-left:auto">모델 목록 새로</button></div>
        <div id="es-channels"></div>
        <div id="es-cat" hidden>
          <div class="row" style="margin-top:8px"><input type="search" id="es-cat-q" placeholder="이름으로 찾기 (예: llama, qwen, gemma, deepseek)" style="flex:1;min-width:180px">
            <button type="button" class="mini" id="es-cat-go">찾기</button></div>
          <div id="es-cat-list"></div>
        </div>
      </div>
      <div class="panel" data-fold="essay-list">
        <div class="row"><b class="ptitle">모은 글</b><div class="filters" id="es-status" role="group" aria-label="상태"></div></div>
        <div id="es-list"></div>
      </div>
      <div class="panel" data-fold="essay-runs"><div class="row"><b class="ptitle">작업 기록</b></div><div id="es-runs"></div></div>`;
  }

  function bar(v, max = 2) {
    if (v == null) return `<span class="tiny">—</span>`;
    return `<span class="esbar" title="${v.toFixed(2)} / ${max}"><i style="width:${Math.max(4, v / max * 100)}%"></i></span>`;
  }

  function runLine(r) {
    const d = r.detail || {};
    const kind = r.kind;
    let txt = "";
    if (kind === "모으기") txt = `새 링크 ${d.added ?? 0}개` + ((d.sources || []).filter(s => s.error).length ? ` · 안 된 사이트 ${(d.sources || []).filter(s => s.error).map(s => esc(s.source)).join(", ")}` : "");
    else if (kind === "분류") txt = `분류 ${d.done ?? 0}편 · 담음 ${d.kept ?? 0} · Jev $${Number(d.cost_usd || 0).toFixed(4)}` + ((d.errors || []).length ? ` · 오류 ${esc(d.errors[0].error)}` : "");
    else if (kind === "주제") txt = d.error ? `<span class="warn">${esc(d.error)}</span>` : `주제 ${(d.made || []).length}개: ${(d.made || []).map(m => `${esc(m.name)}${m.new ? "(새)" : ""} ${(m.essays || []).length}편`).join(" / ")}${d.by ? ` <span class="tiny">— ${esc(d.by)}</span>` : ""}`;
    else if (kind === "조합") txt = `조합 ${(d.made || []).length}개: ${(d.made || []).map(m => esc(m.title)).join(" / ")}`;
    else if (kind === "초고") txt = `초고 ${(d.done || []).length}편 ${(d.done || []).map(x => `「${esc(x.title)}」(${esc(x.writer)})`).join(", ")}` + ((d.errors || []).length ? ` · 안 됨 ${(d.errors || []).map(e => esc(e.error).slice(0, 120)).join(" / ")}` : "");
    else if (kind === "하루") txt = Object.entries(d).map(([k, v]) => `${esc(k)} ${v?.error ? `<span class="warn">오류</span>` : v?.skipped ? esc(v.skipped) : "✓"}`).join(" · ");
    return `<li class="${r.ok ? "" : "bad"}"><b>${esc(kind)}</b> <span class="tiny">${esc((r.finished_at || "").slice(5, 16))}</span> — ${txt}</li>`;
  }

  // ---------------------------------------------------------------- 흐름 도식 (병철 요청 2026-10-11)
  // 위: 모은 글 전체가 지금 어디 있나 (한 줄 막대) · 아래: 단계 6칸 — 큰 숫자 = 지금 그 단계에 머문 수 (다음으로 가면 빠짐)
  const GROUPS = [["글", ["collect", "index"]], ["조합", ["combo"]], ["초고", ["draft", "edit", "done"]]];
  function drawFlow(pl, job) {
    if (!pl) { $("es-flow").innerHTML = ""; return; }
    const total = pl.total || 0;
    const seg = (pl.bar || []).filter(b => b.n > 0);
    const barHtml = total ? `<div class="esflow-top"><b>모은 글 ${total.toLocaleString()}편</b>
        <div class="esflow-bar" role="img" aria-label="${seg.map(b => `${b.label} ${b.n}`).join(", ")}">${seg.map(b => `<i class="fb-${b.key}" style="flex:${b.n}" title="${esc(b.label)} ${b.n}편"></i>`).join("")}</div>
        <div class="esflow-legend">${(pl.bar || []).map(b => `<span class="${b.n ? "" : "zero"}"><i class="fb-${b.key}"></i>${esc(b.label)} <b>${b.n}</b></span>`).join("")}</div></div>`
      : `<div class="esflow-top tiny">아직 모은 글이 없습니다 — [① 모으기]를 누르거나 내일 아침 자동 작업을 기다리세요.</div>`;
    const by = Object.fromEntries((pl.stages || []).map((s, i) => [s.key, { ...s, i }]));
    const node = (s) => {
      const run = !!job?.step && (s.steps || []).includes(job.step);
      return `<button type="button" class="esnode${s.n ? " has" : ""}${run ? " run" : ""}" data-stage="${s.key}" title="${esc(s.what)} ${s.n}${esc(s.unit)}">
          <span class="esn-head"><span class="esn-no">${s.i + 1}</span>${esc(s.name)}</span>
          <span class="esn-num"><b>${s.n}</b>${esc(s.unit)}</span>
          <span class="esn-what">${run ? "지금 하는 중…" : esc(s.what)}</span>
          ${s.sub ? `<span class="esn-sub">${esc(s.sub)}</span>` : ""}</button>`;
    };
    const groups = GROUPS.map(([g, keys], gi) => `<div class="esgroup" style="flex:${keys.length}">
        <div class="esgroup-label">${esc(g)} 단위</div>
        <div class="esgroup-row">${keys.filter(k => by[k]).map((k, j) => (j ? `<span class="esarrow" aria-hidden="true"></span>` : "") + node(by[k])).join("")}</div></div>`
      + (gi < GROUPS.length - 1 ? `<span class="esarrow big" aria-hidden="true"></span>` : "")).join("");
    $("es-flow").innerHTML = barHtml + `<div class="esflow-row">${groups}</div>`;
  }

  async function load() {
    const d = await api(`${BASE}${fStatus ? `?status=${encodeURIComponent(fStatus)}` : ""}`);
    const s = d.stats;
    const can = d.can || {};
    const JEVN = { typesafe: "TypeSafe 직접", openrouter: "OpenRouter" };
    $("es-key").innerHTML = (can.jev || []).length ? `Jev: ${(can.jev).map(j => esc(JEVN[j] || j)).join(" → ")}`
      : can.free?.length ? `<span class="tiny">Jev 키 없음 — 무료 LLM 이 대신 분류</span>`
      : `<span class="warn">Jev 키도 무료 LLM 도 없음 — 모으기만 됩니다 (config\\무료_LLM_설정방법.txt)</span>`;
    const by = s.by_status || {};
    const job = d.job || {};
    drawFlow(d.pipeline, job);
    $("es-stats").innerHTML = [`이번 달 Jev $${Number(s.jev_cost_month || 0).toFixed(4)}`,
      Object.keys(s.media || {}).length ? `담은 글 매체: ${Object.entries(s.media).map(([m, n]) => `<span class="t-${esc(m)}">${esc(m)} ${n}</span>`).join(" · ")}` : "",
      s.no_theme ? `주제 없음 ${s.no_theme}편 — [②-1 주제 짓기]가 무료 LLM 으로 새 주제를 지어 다시 분류합니다` : ""].filter(Boolean).join(" · ");
    $("es-job").innerHTML = job.step ? `<b>${esc(job.step)}</b> 하는 중…` : job.result ? (job.result.error ? `<span class="warn">${esc(job.result.error)}</span>` : "끝") : "";
    for (const b of $("es-jobs").querySelectorAll("[data-job]"))
      b.disabled = !!job.step || (b.dataset.job === "분류" && !can.classify) || (b.dataset.job === "주제" && !can.themes);
    const cnt = (k) => by[k] || 0;
    $("es-status").innerHTML = `<span class="lbl">상태</span>` + [["", "모두"], ...STATUSES.map(k => [k, `${k} ${cnt(k)}`])]
      .map(([v, t]) => `<button type="button" data-v="${v}" aria-pressed="${fStatus === v}">${esc(t)}</button>`).join("");
    $("es-list").innerHTML = d.essays.length ? `<div class="tscroll"><table class="ftable estable"><thead><tr><th>상태</th><th>글</th><th>매체</th><th>주제 (Jev)</th><th>깊이</th><th>글감 적합</th><th></th></tr></thead><tbody>
      ${d.essays.map(e => `<tr data-eid="${e.id}">
        <td><span class="badge es-${esc(e.status)}">${esc(e.status)}</span></td>
        <td><a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.title)}</a><br><span class="tiny">${esc(e.site || "")}${e.author ? ` · ${esc(e.author)}` : ""}${e.words ? ` · ${e.words.toLocaleString()}단어` : ""}${e.keep_p != null ? ` · 담을 만함 ${pct(e.keep_p)}` : ""}${e.error ? ` · <span class="warn">${esc(e.error)}</span>` : ""}</span></td>
        <td>${e.medium ? `<span class="t-${esc(e.medium)}">${esc(e.medium)}</span>` : ""}</td>
        <td>${(e.themes || []).map(t => `<span class="chip">${esc(t.name)} ${pct(t.p)}</span>`).join(" ") || (e.status === "분류됨" ? `<span class="tiny">주제 없음</span>` : "")}</td>
        <td>${bar(e.depth)}</td><td>${bar(e.fit)}</td>
        <td>${e.status === "건너뜀" || e.status === "끊김" ? `<button type="button" class="mini" data-back="${e.id}">다시 분류</button>`
             : e.status !== "건너뜀" ? `<button type="button" class="mini" data-skip="${e.id}">건너뛰기</button>` : ""}</td></tr>`).join("")}
      </tbody></table></div>` : `<p class="tiny">아직 모은 글이 없습니다 — [① 모으기]를 누르거나 내일 아침 자동 작업을 기다리세요.</p>`;
    $("es-runs").innerHTML = (s.runs || []).length ? `<ol class="esruns">${s.runs.map(runLine).join("")}</ol>` : `<p class="tiny">아직 없습니다.</p>`;
    clearTimeout(timer);
    if (shown) timer = setTimeout(() => load().catch(() => {}), job.step ? 2500 : 30000);
    return d;
  }

  async function loadWriters() {
    const d = await api(`${BASE}/writers`);
    const edits = Object.fromEntries((d.by_model || []).map(b => [b.author, b]));
    $("es-writers").innerHTML = d.writers.length ? `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>켜기</th><th>작가</th><th>쓴 초고</th><th>병철이 고친 정도</th><th>최근</th><th></th></tr></thead><tbody>
      ${d.writers.map(w => `<tr data-wk="${esc(w.key)}"><td><input type="checkbox" data-won ${w.enabled ? "checked" : ""} aria-label="${esc(w.label)} 켜기"></td>
        <td><b>${esc(w.label)}</b><br><span class="tiny">${esc(w.key.split(":").slice(1).join(":"))}</span></td>
        <td>${w.drafts}${w.fails ? ` <span class="tiny warn">(안 됨 ${w.fails})</span>` : ""}</td>
        <td>${edits[w.who] ? `<b>${pct(edits[w.who].edit_ratio)}</b> <span class="tiny">${edits[w.who].pieces}편</span>` : `<span class="tiny">아직</span>`}</td>
        <td class="tiny">${esc((w.last_at || "").slice(5, 16))}${w.last_error ? `<br><span class="warn">${esc(w.last_error.slice(0, 120))}</span>` : ""}</td>
        <td><button type="button" class="mini danger" data-wdel>빼기</button></td></tr>`).join("")}</tbody></table></div>`
      : `<p class="tiny">아직 작가가 없습니다. 아래 '무료 통로'에 키를 넣으면(.env) 통로마다 하나씩, OpenRouter 키가 있으면 회사마다 최신 무료 모델이 저절로 들어옵니다.</p>`;
  }

  async function loadChannels(refresh = false) {
    const d = await api(`${BASE}/channels${refresh ? "?refresh=true" : ""}`);
    $("es-channels").innerHTML = `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>통로</th><th>상태</th><th>고른 모델</th><th>한 번에 건네는 양</th></tr></thead><tbody>
      ${d.channels.map(c => `<tr><td><b>${esc(c.label)}</b>${c.local ? ` <span class="tiny">마지막 예비</span>` : ""}</td>
        <td>${c.usable ? "쓸 수 있음" : `<span class="tiny warn">${esc(c.why || "못 씀")}</span>${c.signup ? `<br><a class="tiny" href="${esc(c.signup)}" target="_blank" rel="noopener">${c.local ? "내려받기" : "키 받기"}</a>${c.key_env ? ` <span class="tiny">→ .env ${esc(c.key_env)}</span>` : ""}` : ""}`}</td>
        <td class="tiny">${esc(c.model || "—")}</td>
        <td class="tiny">원문 ${c.budget.source_chars.toLocaleString()}자 · 장부 ${c.budget.style_chars.toLocaleString()}자 · 답 ${c.budget.max_tokens.toLocaleString()}토큰</td></tr>`).join("")}
      <tr><td><b>Jev</b> <span class="tiny">분류</span></td><td colspan="3" class="tiny">${(d.jev || []).length ? esc(d.jev.join(" → ")) : `키 없음 — 무료 LLM 이 대신.${d.jev_direct?.signup ? ` <a href="${esc(d.jev_direct.signup)}" target="_blank" rel="noopener">TypeSafe 가입</a> → .env ${esc(d.jev_direct.key_env || "TYPESAFE_API_KEY")}` : ""}`}</td></tr>
      </tbody></table></div>`;
  }

  async function loadCat() {
    $("es-cat-list").innerHTML = `<p class="tiny">찾는 중…</p>`;
    try {
      const list = await api(`${BASE}/writers/catalog?q=${encodeURIComponent($("es-cat-q").value.trim())}`);
      $("es-cat-list").innerHTML = list.length ? `<div class="tscroll chcat"><table class="ftable" data-nofold><thead><tr><th>모델</th><th>회사</th><th>읽는 양</th><th>나온 날</th><th></th></tr></thead><tbody>
        ${list.map(m => `<tr><td><b>${esc(m.name)}</b><br><span class="tiny">${esc(m.model_id)}</span></td><td>${esc(m.company || "")}</td>
          <td>${m.context_length ? `${Math.round(m.context_length / 1000)}k` : "?"}</td><td class="tiny">${m.created ? new Date(m.created * 1000).toISOString().slice(0, 10) : ""}</td>
          <td>${m.mine ? `<span class="tiny">넣음</span>` : `<button type="button" class="mini" data-wadd="${esc(m.key)}">넣기</button>`}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="tiny">맞는 무료 모델이 없습니다 (읽는 양 3.2만 토큰 이상만 보임).</p>`;
    } catch (e) { $("es-cat-list").innerHTML = `<p class="error">${esc(e.message)}</p>`; }
  }

  const enc = (k) => k.split("/").map(encodeURIComponent).join("/");

  function init() {
    if (inited) return;
    inited = true;
    skeleton();
    $("es-jobs").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-job]"); if (!b) return;
      try { await api(`${BASE}/jobs`, { method: "POST", body: { step: b.dataset.job } }); } catch (err) { $("es-job").innerHTML = `<span class="warn">${esc(err.message)}</span>`; }
      load().catch(() => {});
    });
    $("es-flow").addEventListener("click", (e) => {   // 단계를 누르면 그 글들로
      const b = e.target.closest("[data-stage]"); if (!b) return;
      const k = b.dataset.stage;
      if (k === "collect" || k === "index") {
        fStatus = k === "collect" ? "새로" : "분류됨";
        load().then(() => $("es-list").closest(".panel")?.scrollIntoView({ behavior: "smooth", block: "start" })).catch(() => {});
      } else {
        document.querySelector(`#r-views [data-view="${k === "combo" ? "saved" : "drafts"}"]`)?.click();
      }
    });
    $("es-status").addEventListener("click", (e) => { const b = e.target.closest("[data-v]"); if (b) { fStatus = b.dataset.v; load(); } });
    $("es-list").addEventListener("click", async (e) => {
      const s = e.target.closest("[data-skip]"), k = e.target.closest("[data-back]");
      if (!s && !k) return;
      try { await api(`${BASE}/${(s || k).dataset.skip || (s || k).dataset.back}/skip`, { method: "POST", body: { back: !!k } }); load(); }
      catch (err) { alert(err.message); }
    });
    $("es-ch-refresh").addEventListener("click", () => loadChannels(true).then(loadWriters).catch(err => { $("es-channels").innerHTML = `<p class="error">${esc(err.message)}</p>`; }));
    $("es-cat-toggle").addEventListener("click", () => { catOpen = !catOpen; $("es-cat").hidden = !catOpen; if (catOpen) loadCat(); });
    $("es-cat-go").addEventListener("click", loadCat);
    $("es-cat-q").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); loadCat(); } });
    $("es-cat-list").addEventListener("click", async (e) => {
      const a = e.target.closest("[data-wadd]"); if (!a) return;
      try { await api(`${BASE}/writers`, { method: "POST", body: { key: a.dataset.wadd } }); a.outerHTML = `<span class="tiny">넣음</span>`; loadWriters(); window.loadWhoNames?.(); }
      catch (err) { alert(err.message); }
    });
    $("es-writers").addEventListener("click", async (e) => {
      const d = e.target.closest("[data-wdel]"); if (!d) return;
      try { await api(`${BASE}/writers/${enc(d.closest("tr").dataset.wk)}`, { method: "DELETE" }); loadWriters(); } catch (err) { alert(err.message); }
    });
    $("es-writers").addEventListener("change", async (e) => {
      const c = e.target.closest("[data-won]"); if (!c) return;
      try { await api(`${BASE}/writers/${enc(c.closest("tr").dataset.wk)}`, { method: "PATCH", body: { enabled: c.checked } }); } catch (err) { alert(err.message); }
    });
  }

  document.addEventListener("refview", (e) => {
    shown = e.detail === "essays";
    if (!shown) { clearTimeout(timer); return; }
    init();
    load().catch(err => { $("es-list").innerHTML = `<p class="error">${esc(err.message)}</p>`; });
    loadWriters().catch(err => { $("es-writers").innerHTML = `<p class="error">${esc(err.message)}</p>`; });
    loadChannels().catch(err => { $("es-channels").innerHTML = `<p class="error">${esc(err.message)}</p>`; });
  });
})();
