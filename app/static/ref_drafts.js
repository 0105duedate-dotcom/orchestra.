// 레퍼런스 탭: 초고(에세이·인스타)와 병철이 고친 글, 부분 메모, 비교, 문체 장부.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/references";
  const STATUSES = ["요청", "초고", "고치는 중", "다 고침", "보관"];
  const FORMS = ["에세이", "인스타"];
  const SLIDE = /^\s*-{3,}\s*$/m;
  const pct = (x) => x == null ? "—" : `${Math.round(x * 100)}%`;

  let fStatus = "", fForm = "", openId = null, piece = null, quote = null, stForm = "", inited = false;

  async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) {
      const d = body?.detail;
      throw new Error(typeof d === "string" ? d : d?.message ?? (Array.isArray(d) ? "입력 칸을 확인해 주세요" : `오류 ${res.status}`));
    }
    return body;
  }

  // ---------------------------------------------------------------- 목록
  async function renderList() {
    $("dr-detail").hidden = true;
    $("dr-list").hidden = false;
    openId = null;
    const all = await api(`${BASE}/pieces`);
    const live = all.filter(p => p.status !== "보관");
    const cnt = (s) => all.filter(p => p.status === s).length;
    $("dr-status").innerHTML = `<span class="lbl">상태</span>` + [["", `모두 ${live.length}`], ...STATUSES.map(s => [s, `${s} ${cnt(s)}`])]
      .map(([v, t]) => `<button type="button" data-v="${v}" aria-pressed="${fStatus === v}">${esc(t)}</button>`).join("");
    $("dr-form").innerHTML = `<span class="lbl">형태</span>` + [["", "둘 다"], ...FORMS.map(f => [f, f])]
      .map(([v, t]) => `<button type="button" data-v="${v}" aria-pressed="${fForm === v}">${esc(t)}</button>`).join("");
    let list = fStatus ? all.filter(p => p.status === fStatus) : live;
    if (fForm) list = list.filter(p => p.form === fForm);
    // 에세이 아래에 그 인스타 판을 붙여 보여 준다
    const byId = Object.fromEntries(all.map(p => [p.id, p]));
    const shown = new Set(list.map(p => p.id));
    const tops = list.filter(p => !(p.parent_id && shown.has(p.parent_id)));
    $("dr-list").innerHTML = tops.length ? tops.map(p => card(p, (p.children || []).map(c => byId[c]).filter(c => c && shown.has(c.id)))).join("")
      : `<div class="panel empty"><b>아직 초고가 없습니다</b>무료 모델 작가들이 하루 한 번 영어 에세이 조합으로 초고를 씁니다('영어 에세이'에서 지금 쓰게 할 수도 있음). 특정 조합은 '저장한 조합'에서 [초고 요청].</div>`;
  }

  function card(p, kids) {
    const line = (x) => `
      <div class="dline" data-piece="${x.id}">
        <span class="badge s-${esc(x.status)}">${esc(x.status)}</span>
        <span class="badge f-${esc(x.form)}">${esc(x.form)}</span>
        <b>${esc(x.title)}</b>
        <span class="tiny">#${x.id}${x.versions ? ` · ${x.versions}판 · ${x.chars.toLocaleString()}자` : ""}${x.last_at ? ` · ${esc(x.last_at.slice(5, 16))}` : ""}</span>
        ${x.edit_ratio != null ? `<span class="tiny">고친 정도 <b>${pct(x.edit_ratio)}</b>${x.reviewed ? " · 장부에 정리됨" : ""}</span>` : ""}
        ${x.open_comments ? `<span class="badge">메모 ${x.open_comments}</span>` : ""}
        ${x.rewrite_requested ? `<span class="badge warn">다시 써 줘</span>` : ""}
        ${x.created_by && x.created_by !== "byeong" ? `<span class="tiny">초고 ${esc(whoLabel(x.created_by))}</span>` : ""}
      </div>`;
    return `<article class="panel dcard">
      ${line(p)}
      ${p.combo_title ? `<div class="tiny">조합 「${esc(p.combo_title)}」${p.request_note ? ` · 요청: ${esc(p.request_note)}` : ""}</div>` : ""}
      ${p.excerpt ? `<p class="dex">${esc(p.excerpt)}…</p>` : `<p class="dex tiny">${p.status === "요청" ? "다음 초고 작업 때 무료 모델 작가가 씁니다." : ""}</p>`}
      ${kids.map(line).join("")}
    </article>`;
  }

  // ---------------------------------------------------------------- 한 편 보기 · 고치기 · 메모 · 비교
  const paras = (t) => t.split(/\n\s*\n/).map(x => x.trim()).filter(Boolean);

  function markQuotes(html, comments) {
    for (const c of comments) {
      if (!c.quote || c.status !== "열림") continue;
      const q = esc(c.quote);
      const i = html.indexOf(q);
      if (i >= 0) html = html.slice(0, i) + `<mark data-c="${c.id}" title="${esc(c.comment)}">${q}</mark>` + html.slice(i + q.length);
    }
    return html;
  }

  function textHtml(body, form, comments) {
    if (form === "인스타") {
      const cards = body.split(SLIDE).map(x => x.trim()).filter(Boolean);
      return cards.map((c, i) => c.startsWith("캡션")
        ? `<div class="icap">${markQuotes(esc(c), comments).replace(/\n/g, "<br>")}</div>`
        : `<div class="icard"><span class="tiny">${i + 1}</span>${markQuotes(esc(c), comments).replace(/\n/g, "<br>")}</div>`).join("");
    }
    return paras(body).map(p => `<p>${markQuotes(esc(p), comments).replace(/\n/g, "<br>")}</p>`).join("");
  }

  async function openPiece(id) {
    openId = id;
    quote = null;
    piece = await api(`${BASE}/pieces/${id}`);
    $("dr-list").hidden = true;
    $("dr-detail").hidden = false;
    drawPiece();
    $("r-drafts").scrollIntoView({ block: "start" });
  }

  function drawPiece() {
    const p = piece, vs = p.version_list || [];
    const last = vs[vs.length - 1];
    const lastIsMine = last && last.author === "byeong";
    const left = lastIsMine ? p.base_version : last;
    const rightBody = last ? last.body : "";
    const sibs = [p.parent, p, ...(p.child_list || [])].filter(Boolean);
    const who = (a) => whoLabel(a);
    const cmp = lastIsMine ? p.compare : null;
    $("dr-detail").innerHTML = `
      <div class="panel">
        <div class="row">
          <button type="button" class="mini" data-act="back">← 목록</button>
          <span class="badge s-${esc(p.status)}">${esc(p.status)}</span>
          <h3 class="sctitle" style="margin:0">${esc(p.title)}</h3>
          <span class="tiny">#${p.id}${p.combo_title ? ` · 조합 「${esc(p.combo_title)}」` : ""}</span>
          <span class="filters" style="margin-left:auto">${sibs.map(s => `<button type="button" data-open="${s.id}" aria-pressed="${s.id === p.id}">${esc(s.form)} #${s.id}</button>`).join("")}</span>
        </div>
        <div class="tiny" style="margin-top:6px">판: ${vs.map(v => `${v.n}판 ${who(v.author)} ${esc((v.updated_at || v.created_at).slice(5, 16))}${v.reviewed_at ? " (장부 정리)" : ""}`).join(" → ") || "아직 없음"}
          ${p.rewrite_requested ? ` · <b>다시 써 달라고 요청함</b> — 다음 초고 작업 때 새 판` : ""}</div>
        ${left?.note ? `<div class="tiny">초고 메모 (${esc(whoLabel(left.author))}): ${esc(left.note)}</div>` : ""}
        ${p.mine_version?.review_note ? `<div class="tiny">Claude 가 이 고침에서 배운 것: ${esc(p.mine_version.review_note)}</div>` : ""}
        ${p.request_note ? `<div class="tiny">요청: ${esc(p.request_note)}</div>` : ""}
        <div class="btns" style="margin-top:8px">
          <button type="button" data-act="done"${p.status === "다 고침" || !vs.some(v => v.author === "byeong") ? " disabled" : ""}>다 고침</button>
          <button type="button" data-act="rewrite"${p.status === "요청" || p.rewrite_requested ? " disabled" : ""}>메모대로 다시 써 줘</button>
          <button type="button" data-act="reopen"${p.status !== "다 고침" && p.status !== "보관" ? " disabled" : ""}>다시 고치기</button>
          <button type="button" data-act="archive"${p.status === "보관" ? " disabled" : ""}>보관</button>
          <button type="button" data-act="docx"${!vs.length ? " disabled" : ""} title="병철이 고친 마지막 판(없으면 마지막 판)을 C:\orchestra\글모음 에 .docx 로">워드로 저장</button>
          <button type="button" class="danger" data-act="del">지우기</button>
          <span class="error" id="dr-err"></span><span class="tiny" id="dr-docx">${p.docx?.path ? `워드 저장: ${esc(p.docx.path)}` : p.docx?.error ? `워드 저장 실패: ${esc(p.docx.error)}` : ""}</span>
        </div>
      </div>
      ${!last ? `<div class="panel empty"><b>초고를 기다리는 중</b>다음 초고 작업 때 무료 모델 작가가 이 조합으로 씁니다.</div>` : `
      <div class="drpanes">
        <div class="panel drpane">
          <div class="row"><b>${esc(left ? whoLabel(left.author) : "AI")} 초고</b><span class="tiny">${left ? `${left.n}판 · 글자를 고르면 아래 메모에 인용이 들어갑니다` : ""}</span></div>
          <div class="drtext ${p.form === "인스타" ? "insta" : ""}" id="dr-claude">${left ? textHtml(left.body, p.form, p.comment_list || []) : ""}</div>
        </div>
        <div class="panel drpane">
          <div class="row"><b>내가 고친 글</b><span class="tiny" id="dr-mine-info">${lastIsMine ? `${last.n}판 · 마지막 저장 ${esc(last.updated_at.slice(5, 16))}` : "초고에서 시작 — 고친 뒤 저장"}</span></div>
          <textarea id="dr-mine" class="drmine" spellcheck="false">${esc(rightBody)}</textarea>
          <div class="row"><input type="text" id="dr-mine-note" placeholder="고친 뜻 (선택: 예 — 설명을 줄이고 장면으로)" style="flex:1;min-width:160px">
            <span class="tiny" id="dr-count"></span>
            <button type="button" class="send" data-act="save">저장</button></div>
        </div>
      </div>
      <div class="panel" id="dr-memo">
        <div class="row"><b class="ptitle">메모 — 고칠 부분과 바라는 것</b><span class="tiny">위 두 칸 어디서든 글자를 고르면 인용으로 들어옵니다. '메모대로 다시 써 줘'를 누르면 다음 판에 반영합니다.</span></div>
        <div id="dr-quote" class="dquote" hidden></div>
        <textarea id="dr-comment" placeholder="무엇을 어떻게 바꾸고 싶은지 (예: 여기는 설명이 길다 — 장면 하나로 보여 주기 / 이 단어는 내 말투가 아님)"></textarea>
        <div class="row"><button type="button" class="send" data-act="comment">메모 달기</button>
          <button type="button" class="mini" data-act="clearquote">인용 지우기</button></div>
        <div id="dr-comments">${commentsHtml(p.comment_list || [])}</div>
      </div>
      ${cmp ? compareHtml(cmp, left, last) : `<div class="panel tiny">고쳐서 저장하면 여기에 초고와 비교(지운 것·보탠 것·고친 것, 버릇 숫자)가 나옵니다.</div>`}`}`;
    countChars();
  }

  function commentsHtml(list) {
    if (!list.length) return `<p class="tiny">아직 메모가 없습니다.</p>`;
    return list.slice().reverse().map(c => `
      <div class="dcomment ${c.status !== "열림" ? "closed" : ""}" data-cid="${c.id}">
        <div class="row"><span class="badge ${c.status === "열림" ? "warn" : c.status === "반영" ? "ok" : ""}">${esc(c.status)}</span>
          <span class="tiny">${esc(c.created_at.slice(5, 16))}</span>
          <span style="margin-left:auto" class="btns">
            ${c.status === "열림" ? `<button type="button" class="mini" data-cst="닫힘">닫기</button>` : `<button type="button" class="mini" data-cst="열림">다시 열기</button>`}
            <button type="button" class="mini" data-cdel="${c.id}">지우기</button></span></div>
        ${c.quote ? `<blockquote>${esc(c.quote)}</blockquote>` : ""}
        <p>${esc(c.comment)}</p>
      </div>`).join("");
  }

  function compareHtml(c, left, mine) {
    const s = c.summary;
    const ops = c.ops.map(o => {
      if (o.op === "same") return `<div class="dop same">${esc(o.a)}</div>`;
      if (o.op === "del") return `<div class="dop"><span class="tag">지움</span><del>${esc(o.a)}</del></div>`;
      if (o.op === "add") return `<div class="dop"><span class="tag">보탬</span><ins>${esc(o.b)}</ins></div>`;
      const w = o.words.map(([t, x]) => t === "eq" ? esc(x) : t === "del" ? `<del>${esc(x)}</del>` : `<ins>${esc(x)}</ins>`).join(" ");
      return `<div class="dop"><span class="tag">${o.split ? "나눔" : o.merge ? "합침" : "고침"}</span>${w}</div>`;
    }).join("");
    return `
      <details class="panel" id="dr-compare" open>
        <summary><b>비교 — ${esc(whoLabel(left.author))} ${left.n}판 → 병철 ${mine.n}판</b>
          <span class="tiny">그대로 둔 문장 ${s.kept_share}% · 고친 정도 ${pct(s.edit_ratio)} · 고침 ${s.edit} · 지움 ${s.del} · 보탬 ${s.add}</span></summary>
        ${c.shifts.length ? `<table class="dnum" data-nofold><thead><tr><th>버릇</th><th>초고</th><th>병철</th><th></th></tr></thead><tbody>
          ${c.shifts.map(x => `<tr><td>${esc(x.label)}</td><td>${x.claude}</td><td><b>${x.byeong}</b></td><td class="tiny">${esc(x.direction)}</td></tr>`).join("")}</tbody></table>` : ""}
        ${c.substitutions.length ? `<div class="chips dsubs">${c.substitutions.slice(0, 30).map(x => `<span class="chip">${esc(x.from || "(보탬)")} → ${esc(x.to || "(지움)")}</span>`).join("")}</div>` : ""}
        <div class="dops">${ops}</div>
      </details>`;
  }

  function countChars() {
    const t = $("dr-mine");
    if (t) $("dr-count").textContent = `${t.value.replace(/\s/g, "").length.toLocaleString()}자`;
  }

  function setQuote(text) {
    text = (text || "").trim();
    if (!text || text.length < 2) return;
    quote = text.slice(0, 1500);
    $("dr-quote").hidden = false;
    $("dr-quote").innerHTML = `<span class="tiny">고른 부분</span><blockquote>${esc(quote)}</blockquote>`;
  }

  async function act(a, btn) {
    const err = $("dr-err");
    try {
      if (a === "back") return renderList();
      if (a === "save") {
        piece = await api(`${BASE}/pieces/${openId}/mine`, { method: "PUT", body: { body: $("dr-mine").value, note: $("dr-mine-note").value || null } });
        drawPiece();
        return;
      }
      if (a === "comment") {
        const text = $("dr-comment").value.trim();
        if (!text) { $("dr-comment").focus(); return; }
        const vs = piece.version_list || [];
        await api(`${BASE}/pieces/${openId}/comments`, { method: "POST", body: { comment: text, quote, version_id: vs.length ? vs[vs.length - 1].id : null } });
        quote = null;
        return openPiece(openId);
      }
      if (a === "clearquote") { quote = null; $("dr-quote").hidden = true; return; }
      if (a === "done" || a === "archive" || a === "reopen") {
        piece = await api(`${BASE}/pieces/${openId}/status`, { method: "POST", body: { status: a === "done" ? "다 고침" : a === "archive" ? "보관" : "고치는 중" } });
        drawPiece();
        return;
      }
      if (a === "rewrite") {
        const dirty = piece.version_list?.length && $("dr-mine") && $("dr-mine").value.trim() !== piece.version_list[piece.version_list.length - 1].body.trim();
        if (dirty) await api(`${BASE}/pieces/${openId}/mine`, { method: "PUT", body: { body: $("dr-mine").value } });
        piece = await api(`${BASE}/pieces/${openId}/rewrite`, { method: "POST", body: { note: $("dr-comment")?.value.trim() || null } });
        drawPiece();
        return;
      }
      if (a === "docx") {
        const r = await api(`${BASE}/pieces/${openId}/docx`, { method: "POST" });
        $("dr-docx").textContent = `워드 저장: ${r.path}${r.by_byeong ? "" : " (아직 고친 판이 없어 초고를 저장)"}`;
        return;
      }
      if (a === "del") {
        if (!confirm(`#${openId} 「${piece.title}」 을 지울까요? 판과 메모가 모두 지워집니다${piece.child_list?.length ? " (인스타 판도 함께)" : ""}.`)) return;
        await api(`${BASE}/pieces/${openId}`, { method: "DELETE" });
        return renderList();
      }
    } catch (e) { if (err) err.textContent = e.message; else console.error(e); }
  }

  // ---------------------------------------------------------------- 문체 장부
  function trendSvg(tr) {
    if (!tr.length) return `<p class="tiny">아직 고친 글이 없습니다. 초고를 고쳐 저장하면 점이 하나씩 생깁니다.</p>`;
    const W = 640, H = 170, L = 34, R = 10, T = 12, B = 26;
    const x = (i) => L + (tr.length === 1 ? (W - L - R) / 2 : i * (W - L - R) / (tr.length - 1));
    const y = (v) => T + (1 - v) * (H - T - B);
    const pts = tr.map((p, i) => `${x(i).toFixed(1)},${y(p.edit_ratio).toFixed(1)}`).join(" ");
    const grid = [0, 0.25, 0.5, 0.75, 1].map(v => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="sgrid"/><text x="${L - 6}" y="${y(v) + 3}" class="saxis" text-anchor="end">${v * 100}%</text>`).join("");
    const dots = tr.map((p, i) => `<circle cx="${x(i)}" cy="${y(p.edit_ratio)}" r="4" class="sdot ${p.form === "인스타" ? "i" : ""}"><title>${esc(`#${p.piece_id} ${p.title} (${p.form}, ${p.versions}) · ${p.date} · 고친 정도 ${pct(p.edit_ratio)}`)}</title></circle>`).join("");
    return `<svg viewBox="0 0 ${W} ${H}" class="strend" role="img" aria-label="고친 정도 추이">${grid}<polyline points="${pts}" class="sline"/>${dots}
      <text x="${L}" y="${H - 6}" class="saxis">오래된 고침</text><text x="${W - R}" y="${H - 6}" class="saxis" text-anchor="end">최근 고침</text></svg>
      <p class="tiny">● 에세이 ○ 인스타 · 점에 올리면 어느 글인지 나옵니다</p>`;
  }

  async function renderStyle() {
    const d = await api(`${BASE}/style${stForm ? `?form=${encodeURIComponent(stForm)}` : ""}`);
    $("st-form").innerHTML = [["", "모두"], ...FORMS.map(f => [f, f])]
      .map(([v, t]) => `<button type="button" data-v="${v}" aria-pressed="${stForm === v}">${esc(t)}</button>`).join("");
    $("st-info").textContent = `고친 글 ${d.pieces_edited}번 · 켜진 규칙 ${d.rules.length}개`;
    $("st-trend").innerHTML = trendSvg(d.trend);
    if (!$("st-add-cat").options.length) $("st-add-cat").innerHTML = d.categories.map(c => `<option>${esc(c)}</option>`).join("");
    const rules = d.all_rules;
    $("st-rules-info").textContent = `${rules.length}개 (켜짐 ${rules.filter(r => r.status === "켜짐").length})`;
    $("st-rules").innerHTML = rules.length ? rules.map(r => `
      <div class="srule ${r.status === "꺼짐" ? "off" : ""}" data-rid="${r.id}">
        <div class="row"><span class="badge">${esc(r.category)}</span>${r.form ? `<span class="badge f-${esc(r.form)}">${esc(r.form)}</span>` : `<span class="badge">공통</span>`}
          <b>${esc(r.rule)}</b>
          <span class="tiny">근거 ${r.evidence} · ${esc(r.source)} · ${esc(whoLabel(r.created_by))}</span>
          <span class="btns" style="margin-left:auto"><button type="button" class="mini" data-rst="${r.status === "켜짐" ? "꺼짐" : "켜짐"}">${r.status === "켜짐" ? "끄기" : "켜기"}</button>
            <button type="button" class="mini" data-rdel="${r.id}">지우기</button></span></div>
        ${r.examples.length ? `<details class="tiny"><summary>예시 ${r.examples.length}</summary>${r.examples.map(e => `<div class="sex"><del>${esc(e.before)}</del> → <ins>${esc(e.after)}</ins></div>`).join("")}</details>` : ""}
        <details class="tiny"><summary>고치기</summary><div class="row"><input type="text" class="rtext" value="${esc(r.rule)}" style="flex:1;min-width:200px">
          <button type="button" class="mini" data-rsave="${r.id}">저장</button><span class="error"></span></div></details>
      </div>`).join("")
      : `<p class="tiny">아직 규칙이 없습니다. 병철이 초고를 고치거나 메모를 달면, Claude 가 검토 작업 때 거기서 규칙을 뽑아 적고 모든 작가가 읽습니다. 아래에서 직접 적어도 됩니다.</p>`;
    $("st-numbers").innerHTML = d.pieces_edited ? `<table class="dnum" data-nofold><thead><tr><th>버릇</th><th>AI 초고 평균</th><th>병철이 고친 글 평균</th><th>다음 초고는</th></tr></thead><tbody>
      ${d.numbers.map(n => `<tr class="${n.direction === "비슷" ? "muted" : ""}"><td>${esc(n.label)}</td><td>${n.claude}</td><td><b>${n.byeong}</b></td><td>${esc(n.direction)}</td></tr>`).join("")}</tbody></table>`
      : `<p class="tiny">고친 글이 생기면 문장 길이·끝맺음·접속어 같은 버릇을 AI 초고와 나란히 보여 줍니다.</p>`;
    $("st-models").innerHTML = (d.by_model || []).length ? `<table class="dnum" data-nofold><thead><tr><th>작가</th><th>고친 글</th><th>병철이 고친 정도 (평균)</th></tr></thead><tbody>
      ${d.by_model.map(b => `<tr><td><span class="name ${esc(whoClass(b.author))}">${esc(whoLabel(b.author))}</span></td><td>${b.pieces}</td><td><b>${pct(b.edit_ratio)}</b></td></tr>`).join("")}</tbody></table>`
      : `<p class="tiny">작가들의 초고를 고쳐 저장하면 모델마다 얼마나 고쳤는지 보입니다.</p>`;
    $("st-subs").innerHTML = d.substitutions.length ? `<div class="chips">${d.substitutions.map(x => `<span class="chip">${esc(x.from || "(보탬)")} → ${esc(x.to || "(지움)")}${x.count > 1 ? ` <b>×${x.count}</b>` : ""}</span>`).join("")}</div>`
      : `<p class="tiny">아직 없습니다.</p>`;
    $("st-examples").innerHTML = d.examples.length ? d.examples.slice().reverse().map(e => `
      <div class="sex"><span class="badge f-${esc(e.form)}">${esc(e.form)}</span> <span class="tiny">#${e.piece_id}</span><div><del>${esc(e.claude)}</del></div><div><ins>${esc(e.byeong)}</ins></div></div>`).join("")
      : `<p class="tiny">아직 없습니다.</p>`;
  }

  async function ruleAct(e) {
    const box = e.target.closest("[data-rid]");
    if (!box) return;
    const id = box.dataset.rid;
    try {
      if (e.target.dataset.rst) await api(`${BASE}/style/rules/${id}`, { method: "PATCH", body: { status: e.target.dataset.rst } });
      else if (e.target.dataset.rdel) { if (!confirm("이 규칙을 지울까요?")) return; await api(`${BASE}/style/rules/${id}`, { method: "DELETE" }); }
      else if (e.target.dataset.rsave) await api(`${BASE}/style/rules/${id}`, { method: "PATCH", body: { rule: box.querySelector(".rtext").value } });
      else return;
      renderStyle();
    } catch (err) { const s = box.querySelector(".error"); if (s) s.textContent = err.message; }
  }

  // ---------------------------------------------------------------- 연결
  function init() {
    if (inited) return;
    inited = true;
    $("dr-status").addEventListener("click", (e) => { const b = e.target.closest("[data-v]"); if (b) { fStatus = b.dataset.v; renderList(); } });
    $("dr-form").addEventListener("click", (e) => { const b = e.target.closest("[data-v]"); if (b) { fForm = b.dataset.v; renderList(); } });
    $("dr-list").addEventListener("click", (e) => { const l = e.target.closest("[data-piece]"); if (l) openPiece(Number(l.dataset.piece)); });
    const det = $("dr-detail");
    det.addEventListener("click", (e) => {
      const o = e.target.closest("[data-open]");
      if (o) return openPiece(Number(o.dataset.open));
      const b = e.target.closest("[data-act]");
      if (b) return act(b.dataset.act, b);
      const cs = e.target.closest("[data-cst]"), cd = e.target.closest("[data-cdel]");
      if (cs) { const cid = cs.closest("[data-cid]").dataset.cid; api(`${BASE}/piece-comments/${cid}/status`, { method: "POST", body: { status: cs.dataset.cst } }).then(() => openPiece(openId)); }
      if (cd) { api(`${BASE}/piece-comments/${cd.dataset.cdel}`, { method: "DELETE" }).then(() => openPiece(openId)); }
    });
    det.addEventListener("input", (e) => { if (e.target.id === "dr-mine") countChars(); });
    // 글자 고르기 → 메모 인용
    det.addEventListener("mouseup", (e) => {
      if (e.target.id === "dr-mine") {
        const t = e.target;
        if (t.selectionEnd > t.selectionStart) setQuote(t.value.slice(t.selectionStart, t.selectionEnd));
      } else if (e.target.closest("#dr-claude")) {
        setQuote(window.getSelection()?.toString());
      }
    });
    det.addEventListener("keyup", (e) => {
      if (e.target.id === "dr-mine" && e.shiftKey) {
        const t = e.target;
        if (t.selectionEnd > t.selectionStart) setQuote(t.value.slice(t.selectionStart, t.selectionEnd));
      }
    });
    document.addEventListener("selectionchange", () => {   // 휴대폰: 길게 눌러 고르기
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed || !$("dr-claude")) return;
      if ($("dr-claude").contains(sel.anchorNode)) setQuote(sel.toString());
    });
    $("st-form").addEventListener("click", (e) => { const b = e.target.closest("[data-v]"); if (b) { stForm = b.dataset.v; renderStyle(); } });
    $("st-rules").addEventListener("click", ruleAct);
    $("st-add").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api(`${BASE}/style/rules`, { method: "POST", body: { category: $("st-add-cat").value, rule: $("st-add-rule").value, form: $("st-add-form").value || null } });
        $("st-add-rule").value = "";
        $("st-add-err").textContent = "";
        renderStyle();
      } catch (err) { $("st-add-err").textContent = err.message; }
    });
  }

  document.addEventListener("refview", (e) => {
    if (e.detail !== "drafts" && e.detail !== "style") return;
    init();
    (e.detail === "drafts" ? (openId ? openPiece(openId) : renderList()) : renderStyle()).catch(err => console.error(err));
  });
  // 저장한 조합 카드의 [초고 보기]
  document.addEventListener("open-piece", (e) => {
    init();
    openId = Number(e.detail);
    window.refUI?.setView("drafts");   // → refview 가 openId 를 연다
  });
})();
