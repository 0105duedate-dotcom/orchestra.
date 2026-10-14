// 레퍼런스 탭 '영화 게시물' (v30, 병철 요청 2026-10-14): 영화로 시작 → 생각할 거리 → 고전 문학·철학 인용 → 국내 음악(배경음악) → 이미지.
// 규칙은 서버(filmpost.RULES) 한 곳에 있고, Gemini·무료 작가·AI 대화 모델·Claude 가 모두 같은 글을 읽는다.
// 진행: 조사(Gemini+구글 검색, 유튜브 해석 영상 → 유튜브 요약) → 영상 기다림 → 구성 → 음악·이미지 확인 → 초고(초고 화면으로).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/references/filmposts";
  let inited = false, shown = false, timer = null, data = null, openId = null, busyMsg = "";

  async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) { const d = body?.detail; throw new Error(typeof d === "string" ? d : d?.message ?? `오류 ${res.status}`); }
    return body;
  }

  function skeleton() {
    $("r-filmposts").innerHTML = `
      <div class="panel">
        <div class="row"><b class="ptitle">영화 게시물</b><span class="tiny" id="fp-info"></span></div>
        <details class="eshow"><summary class="tiny">규칙 — 모든 AI 가 따름</summary><ol class="fp-rules" id="fp-rules"></ol>
          <p class="tiny" style="margin:4px 0 0">이 규칙은 한 곳(서버)에 있고, 조사·구성을 하는 Gemini, 초고를 쓰는 무료 작가, AI 대화의 다른 회사 모델, Claude 가 모두 같은 글을 읽습니다.</p></details>
        <details class="eshow"><summary class="tiny">어떻게 돌아가나</summary><p class="tiny" style="margin:6px 0 0">
          <b>① 조사</b> Gemini 가 구글 검색으로 영화 정보·평단 반응·생각할 거리 후보·평론과 해설 글(근거 주소)을 찾고,
          유튜브 검색에서 해석·리뷰 영상 3편을 골라 <b>유튜브 요약</b>에 넣습니다(Gemini 가 영상을 직접 봄) ·
          <b>② 영상 기다림</b> 요약이 끝날 때까지(최대 90분) ·
          <b>③ 구성</b> 생각할 거리 → 고전 문학·철학 인용(300자 이하, 출처) → 국내 음악 4곡 → 카드 6~9장·캡션 ·
          <b>④ 음악·이미지</b> 곡이 실제로 있는지 유튜브·한국 iTunes 로 확인, 앨범 표지 / 영화 포스터(위키백과)·예고편 장면 / 책 표지(Google Books·Open Library) ·
          <b>⑤ 초고</b> 무료 작가가 병철 문체 장부로 카드 게시물을 써서 <b>초고</b> 화면에 넣습니다.
          서버가 10분마다 다음 단계를 진행하고, 하루 한 번 후보가 모자라면 Gemini 가 영화를 추천해 한 편을 시작합니다.
          영화·앨범·책 그림은 저작물이라 참고용 사본만 두고 출처를 남깁니다 — 게시 전에 사용 범위를 확인하세요.</p></details>
      </div>

      <div class="panel" data-fold="fp-start">
        <div class="row"><b class="ptitle">영화로 시작</b><span class="tiny" id="fp-job"></span></div>
        <div class="row" style="gap:8px;margin-top:6px;flex-wrap:wrap">
          <input id="fp-film" type="text" placeholder="영화 제목 — 예: 어쩔수가없다" style="flex:1;min-width:200px" maxlength="200">
          <input id="fp-year" type="number" placeholder="개봉 연도" style="width:110px" min="1900" max="2100">
        </div>
        <input id="fp-note" type="text" placeholder="(선택) 보고 싶은 생각할 거리 — 예: 일자리를 잃은 가장의 존엄, 자본주의의 경쟁" style="width:100%;margin-top:6px" maxlength="1000">
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <button type="button" class="send" id="fp-go">이 영화로 시작</button>
          <span class="tiny" style="margin-left:8px">또는</span>
          <select id="fp-kind"><option value="섞어">최신 + 고전</option><option value="최신">최근 개봉작</option><option value="고전">고전</option></select>
          <button type="button" class="mini" id="fp-suggest">영화 후보 받기 (Gemini 검색)</button>
          <span class="error" id="fp-err"></span>
        </div>
      </div>

      <div id="fp-list"></div>`;
  }

  const STEP_DONE = (p, s) => {
    const steps = data?.steps ?? [];
    if (p.state === "완성" || p.state === "채택") return true;
    return steps.indexOf(s) < steps.indexOf(p.step ?? "조사");
  };

  function stepper(p) {
    const steps = (data?.steps ?? []).filter(s => s !== "끝");
    return `<div class="fp-steps">${steps.map(s => {
      const cur = p.state === "진행 중" && p.step === s, done = STEP_DONE(p, s);
      return `<span class="fp-step${done ? " done" : ""}${cur ? " cur" : ""}">${esc(s)}</span>`; }).join("")}</div>`;
  }

  function stateBadge(p) {
    const cls = { "진행 중": "pine", "완성": "gold", "채택": "pine", "멈춤": "clay", "보관": "", "후보": "" }[p.state] ?? "";
    return `<span class="badge fp-${cls}">${esc(p.state)}</span>`;
  }

  function cardHead(p) {
    const f = p.film ?? {};
    return `<div class="row fp-head" data-open="${p.id}" style="cursor:pointer;gap:8px;flex-wrap:wrap">
      ${stateBadge(p)}<b>${esc(p.film_title)}</b><span class="tiny">${esc([p.film_year, f.director, p.film_kind].filter(Boolean).join(" · "))}</span>
      ${p.title ? `<span class="tiny">— ${esc(p.title)}</span>` : ""}
      <span class="tiny" style="margin-left:auto">#${p.id}</span></div>`;
  }

  function candidate(p) {
    return `<div class="fp-cand"><div>${cardHead(p)}<p class="tiny" style="margin:2px 0 0">${esc(p.film_why ?? "")}</p>
      ${(p.film?.books_hint ?? []).length ? `<p class="tiny" style="margin:2px 0 0">엮을 책 후보: ${esc(p.film.books_hint.join(" · "))}</p>` : ""}</div>
      <div class="row" style="gap:6px"><button type="button" class="mini" data-begin="${p.id}">이 영화로 시작</button>
      <button type="button" class="mini" data-state="${p.id}" data-to="보관">보관</button></div></div>`;
  }

  function videoRow(v) {
    const st = v.state ?? (v.error ? "오류" : "?");
    return `<li><a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title_ko || v.title)}</a>
      <span class="tiny">${esc(v.channel ?? "")} · ${v.minutes ?? "?"}분 · 요약 ${esc(st)}</span>
      ${v.one_line ? `<div class="tiny">${esc(v.one_line)}</div>` : ""}${v.error ? `<div class="tiny error">${esc(v.error)}</div>` : ""}</li>`;
  }

  function detail(p) {
    const r = p.research ?? {}, f = p.film ?? {};
    const imgs = (p.images ?? []).filter(i => i.file);
    const wish = (p.images ?? []).filter(i => i.wish);
    const music = p.music ?? [];
    const sec = (t, inner) => inner ? `<div class="fp-sec"><div class="fp-st">${t}</div>${inner}</div>` : "";
    const filmBlock = `${f.logline ? `<p>${esc(f.logline)}</p>` : ""}
      <p class="tiny">${esc([f.original_title, f.director && `감독 ${f.director}`, f.country, f.runtime_min && `${f.runtime_min}분`].filter(Boolean).join(" · "))}</p>
      ${f.reception ? `<p class="tiny">평단: ${esc(f.reception)}</p>` : ""}${r.intent ? `<p class="tiny">감독의 의도: ${esc(r.intent)}</p>` : ""}`;
    const qs = (p.questions ?? []).map(q => `<li><b>${esc(q.q)}</b> <span class="badge">${esc(q.kind ?? "")}</span>${q.spoiler ? ' <span class="badge fp-clay">스포일러</span>' : ""}
      <div class="tiny">근거: ${esc(q.evidence ?? "")}</div></li>`).join("");
    const books = (p.books ?? []).map(b => `<li><b>${esc(b.author)} 『${esc(b.title)}』</b> <span class="badge">${esc(b.kind ?? "")}</span>
      ${b.confidence ? `<span class="badge${b.confidence === "하" ? " fp-clay" : ""}">인용 확신 ${esc(b.confidence)}</span>` : ""}
      ${b.check ? `<span class="badge${b.check === "확인됨" ? " fp-pine" : b.check === "대기" ? "" : " fp-clay"}">원문 ${esc(b.check === "확인됨" ? "확인됨" : b.check === "대기" ? "확인 중" : b.check === "요지" ? "확인 못 해 요지로" : "못 찾음")}</span>` : ""}
      ${b.quote ? `<blockquote class="fp-quote">${esc(b.quote)}<span class="tiny"> — ${esc([b.translator && (/옮김/.test(b.translator) ? b.translator : `${b.translator} 옮김`), b.where].filter(Boolean).join(", "))}</span></blockquote>`
                : `<p class="tiny">요지: ${esc(b.summary ?? "")}</p>`}
      ${b.original ? `<details class="tiny"><summary>원문</summary>${esc(b.original)}</details>` : ""}
      ${b.verified_url ? `<div class="tiny"><a href="${esc(b.verified_url)}" target="_blank" rel="noopener">원문 확인한 곳</a> (${esc(b.verified_how ?? "")})</div>` : ""}
      <div class="tiny">연결: ${esc(b.link ?? "")}</div>${b.source_url ? `<div class="tiny"><a href="${esc(b.source_url)}" target="_blank" rel="noopener">근거</a></div>` : ""}</li>`).join("");
    const mus = music.map((m, i) => `<li class="fp-mus${m.pick ? " pick" : ""}">
      ${m.art_url ? `<img src="${esc(m.art_url)}" alt="" loading="lazy">` : `<span class="fp-noart">♪</span>`}
      <div><b>${esc(m.artist)} — 「${esc(m.title)}」</b> ${m.pick ? '<span class="badge fp-pine">배경음악</span>' : ""}
        ${m.verified ? (m.korean ? '<span class="badge">확인됨 · 국내</span>' : '<span class="badge fp-clay">국내 곡인지 불확실</span>') : '<span class="badge fp-clay">못 찾음</span>'}
        <div class="tiny">${esc([m.album, m.year, m.genre].filter(Boolean).join(" · "))}</div>
        <div class="tiny">${esc(m.why ?? "")}${m.mood ? ` · 분위기: ${esc(m.mood)}` : ""}</div>
        <div class="tiny">${m.youtube_url ? `<a href="${esc(m.youtube_url)}" target="_blank" rel="noopener">유튜브</a>` : ""}
          ${m.itunes_url ? ` · <a href="${esc(m.itunes_url)}" target="_blank" rel="noopener">Apple Music</a>` : ""}
          ${!m.pick && m.verified ? ` · <button type="button" class="mini" data-pick="${p.id}" data-n="${i}">배경음악으로</button>` : ""}</div></div></li>`).join("");
    const gal = imgs.map((im, i) => `<figure class="fp-img"><a href="${esc(im.page_url || im.url)}" target="_blank" rel="noopener">
      <img src="${BASE}/${p.id}/image/${i}" alt="${esc(im.title ?? "")}" loading="lazy"></a>
      <figcaption><span class="badge">${esc(im.kind)}</span> ${esc(im.title ?? "")}<br><span class="tiny">${esc(im.source ?? "")} · ${esc(im.credit ?? "")}</span></figcaption></figure>`).join("");
    const cards = (p.outline ?? []).map(c => `<li><span class="badge">${esc(c.role ?? "")}</span> <b>${esc(c.head ?? "")}</b>
      <div class="tiny">${esc(c.body ?? "")}</div>${c.image && c.image !== "없음" ? `<div class="tiny">그림: ${esc(c.image)}</div>` : ""}</li>`).join("");
    const arts = (r.articles ?? []).map(a => `<li>${a.url ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title || a.url)}</a>` : esc(a.title)}
      <span class="tiny">${esc([a.site, a.author].filter(Boolean).join(" · "))}</span>${a.unverified ? ' <span class="badge fp-clay">검색 확인 안 됨</span>' : ""}${a.read ? ' <span class="badge">본문 읽음</span>' : ""}
      <div class="tiny">${esc(a.point ?? "")}</div></li>`).join("");
    const srcs = (r.sources ?? []).map(s => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title || "근거")}</a>`).join(" · ");
    const warns = (p.warnings ?? []).map(w => `<li><span class="badge">${esc(w.rule)}</span> ${esc(w.msg)}</li>`).join("");
    const models = Object.entries(p.models ?? {}).map(([k, v]) => `${esc(k)}: ${esc(v)}`).join(" · ");
    const piece = p.piece ? `<button type="button" class="send" data-cards="${p.id}">카드뉴스 만들기</button>
      <button type="button" class="mini" data-piece="${p.piece.id}">초고 #${p.piece.id} 열기</button>
      <span class="tiny">${esc(p.piece.status)}${p.piece.rewrite_requested ? " · 다시 써 줘 대기" : ""}</span>` : "";
    return `<div class="fp-detail">
      ${p.error ? `<p class="error">${esc(p.error)}</p>` : ""}
      ${warns ? sec("규칙 점검", `<ul class="fp-list">${warns}</ul>`) : ""}
      <div class="row" style="gap:6px;flex-wrap:wrap;margin:6px 0">${piece}
        ${p.state === "진행 중" ? `<button type="button" class="mini" data-tick="1">지금 다음 단계</button>` : ""}
        ${p.state === "멈춤" ? `<button type="button" class="mini" data-begin="${p.id}">이어서 다시</button>` : ""}
        ${["완성", "멈춤", "채택"].includes(p.state) ? `<button type="button" class="mini" data-redo="${p.id}" data-step="구성">다시 구성</button>
          <button type="button" class="mini" data-redo="${p.id}" data-step="음악·이미지">음악·이미지 다시</button>` : ""}
        ${p.state === "완성" ? `<button type="button" class="mini" data-state="${p.id}" data-to="채택">채택</button>` : ""}
        ${p.state !== "보관" ? `<button type="button" class="mini" data-state="${p.id}" data-to="보관">보관</button>` : `<button type="button" class="mini" data-state="${p.id}" data-to="후보">후보로 되돌리기</button>`}
        <button type="button" class="mini" data-del="${p.id}" title="두 번 누르면 지움">지우기</button></div>
      ${sec("① 영화", filmBlock)}
      ${sec("② 생각할 거리", qs && `<ol class="fp-list">${qs}</ol>`)}
      ${sec("③ 책·철학", books && `<ol class="fp-list">${books}</ol>`)}
      ${sec("④ 음악 (첫 곡 = 배경음악)", mus && `<ul class="fp-list">${mus}</ul>`)}
      ${sec("⑤ 이미지", (gal ? `<div class="fp-gal">${gal}</div>` : "") + (wish.length ? `<p class="tiny">구성이 바란 그림: ${esc(wish.map(w => `${w.kind}: ${w.what}`).join(" / "))}</p>` : "")
            + (gal ? `<p class="tiny">저작물 — 참고용 사본입니다. 게시 전에 사용 범위를 확인하세요.</p>` : ""))}
      ${sec("카드 구성", cards && `<ol class="fp-list">${cards}</ol>`)}
      ${sec("캡션", p.caption && `<p>${esc(p.caption)}</p><p class="tiny">${esc((p.hashtags ?? []).join(" "))}</p>`)}
      ${sec("조사 — 유튜브 해석·리뷰 (유튜브 요약에 저장)", (r.videos ?? []).length && `<ul class="fp-list">${r.videos.map(videoRow).join("")}</ul>`)}
      ${sec("조사 — 글", arts && `<ul class="fp-list">${arts}</ul>`)}
      ${sec("근거 주소 (Gemini 구글 검색)", srcs ? `<p class="tiny fp-srcs">${srcs}</p>`
          : (r.at ? `<p class="tiny">이번엔 Gemini 의 구글 검색이 한도에 걸려 근거 주소 없이 정리했습니다 — 글 목록의 주소는 빼 두었고, 인용은 원문 확인이 필요합니다.</p>` : ""))}
      ${models ? `<p class="tiny">쓴 모델 — ${models}</p>` : ""}
      ${p.note ? `<p class="tiny">병철의 관심: ${esc(p.note)}</p>` : ""}
    </div>`;
  }

  function post(p) {
    const open = openId === p.id;
    return `<div class="panel fp-card${open ? " open" : ""}" data-card="${p.id}">${cardHead(p)}${stepper(p)}
      ${p.state === "진행 중" && p.step === "영상 기다림" ? `<p class="tiny">유튜브 요약이 끝나면 구성으로 넘어갑니다 (최대 90분).</p>` : ""}
      ${!open && p.error ? `<p class="tiny error">${esc(p.error)}</p>` : ""}
      ${open ? (p._full ? detail(p._full) : `<p class="tiny">불러오는 중…</p>`) : ""}</div>`;
  }

  function render() {
    if (!data) return;
    $("fp-rules").innerHTML = data.rules.map(r => `<li><b>${esc(r.title.replace(/^\d+\.\s*/, ""))}</b> — ${esc(r.rule)}</li>`).join("");
    const c = data.counts ?? {};
    $("fp-info").textContent = `진행 중 ${c["진행 중"] ?? 0} · 완성 ${c["완성"] ?? 0} · 채택 ${c["채택"] ?? 0} · 후보 ${c["후보"] ?? 0}`
      + (data.can?.gemini ? "" : ` — ${data.can?.why ?? "Gemini 키 없음"}`);
    const j = data.job ?? {};
    const last = j.last?.error ? `마지막: ${j.last.what ?? ""} 실패 — ${j.last.error}` : j.last?.what === "영화 후보" ? `후보 ${(j.last.result?.added ?? []).length}편 받음` : "";
    $("fp-job").textContent = j.running ? `도는 중: ${j.stage ?? j.what ?? ""}` : (busyMsg || last);
    const items = data.items ?? [];
    const main = items.filter(p => p.state !== "후보" && p.state !== "보관");
    const cands = items.filter(p => p.state === "후보");
    const kept = items.filter(p => p.state === "보관");
    $("fp-list").innerHTML = (main.length ? main.map(post).join("") : `<div class="panel empty"><b>아직 게시물이 없습니다</b>영화 제목을 적거나 후보를 받아 시작하세요.</div>`)
      + (cands.length ? `<div class="panel" data-fold="fp-cands"><div class="row"><b class="ptitle">영화 후보</b><span class="tiny">${cands.length}편 · Gemini 가 구글 검색으로 추천</span></div>${cands.map(candidate).join("")}</div>` : "")
      + (kept.length ? `<details class="panel"><summary class="tiny">보관 ${kept.length}편</summary>${kept.map(post).join("")}</details>` : "");
  }

  async function load() {
    data = await api(BASE);
    if (openId) {
      const p = data.items.find(x => x.id === openId);
      if (p) p._full = await api(`${BASE}/${openId}`).catch(() => null);
    }
    render();
    schedule();
  }

  function schedule() {
    clearTimeout(timer);
    if (!shown) return;
    const active = data?.job?.running || (data?.items ?? []).some(p => p.state === "진행 중");
    timer = setTimeout(() => load().catch(() => schedule()), active ? 5000 : 30000);
  }

  async function act(fn, msg) {
    $("fp-err").textContent = "";
    busyMsg = msg ?? "";
    try { await fn(); } catch (e) { $("fp-err").textContent = e.message; }
    await load().catch(() => {});
    busyMsg = "";
  }

  let delArm = null;
  function bind() {
    $("fp-go").onclick = () => {
      const film = $("fp-film").value.trim();
      if (!film) { $("fp-err").textContent = "영화 제목을 적어 주세요"; return; }
      const year = Number($("fp-year").value) || null;
      act(async () => {
        const p = await api(BASE, { method: "POST", body: { film, year, note: $("fp-note").value.trim() || null } });
        openId = p.id; $("fp-film").value = $("fp-year").value = $("fp-note").value = "";
      }, "시작함 — 조사 중");
    };
    $("fp-suggest").onclick = () => act(() => api(`${BASE}/suggest`, { method: "POST", body: { n: 6, kind: $("fp-kind").value, note: $("fp-note").value.trim() || null } }),
                                        "Gemini 가 영화 후보를 찾는 중");
    $("fp-list").addEventListener("click", (e) => {
      const t = e.target;
      const b = t.closest("[data-begin]"), st = t.closest("[data-state]"), rd = t.closest("[data-redo]"), pk = t.closest("[data-pick]"),
            pc = t.closest("[data-piece]"), del = t.closest("[data-del]"), tk = t.closest("[data-tick]"), op = t.closest("[data-open]");
      if (b) { openId = Number(b.dataset.begin); return act(() => api(`${BASE}/${b.dataset.begin}/begin`, { method: "POST" })); }
      if (st) {
        const to = st.dataset.to;
        const basis = to === "채택" ? prompt("채택 이유 (한 줄, 선택)") ?? "" : null;
        if (to === "채택" && basis === null) return;
        return act(() => api(`${BASE}/${st.dataset.state}`, { method: "PATCH", body: { state: to, basis } }));
      }
      if (rd) return act(() => api(`${BASE}/${rd.dataset.redo}/redo`, { method: "POST", body: { step: rd.dataset.step } }), `${rd.dataset.step} 다시`);
      if (pk) return act(() => api(`${BASE}/${pk.dataset.pick}`, { method: "PATCH", body: { music_pick: Number(pk.dataset.n) } }));
      if (pc) { document.dispatchEvent(new CustomEvent("open-piece", { detail: Number(pc.dataset.piece) })); return; }
      const cd = t.closest("[data-cards]");
      if (cd) { document.dispatchEvent(new CustomEvent("open-cardnews", { detail: Number(cd.dataset.cards) })); return; }
      if (tk) return act(() => api(`${BASE}/tick`, { method: "POST" }), "다음 단계 진행 중");
      if (del) {
        if (delArm !== del.dataset.del) { delArm = del.dataset.del; del.textContent = "한 번 더 누르면 지움"; return; }
        delArm = null; if (openId === Number(del.dataset.del)) openId = null;
        return act(() => api(`${BASE}/${del.dataset.del}`, { method: "DELETE" }));
      }
      if (op && !t.closest("a,button")) { const id = Number(op.dataset.open); openId = openId === id ? null : id; load(); }
    });
  }

  function init() {
    if (inited) return;
    inited = true;
    skeleton();
    bind();
  }

  document.addEventListener("refview", (e) => {
    shown = e.detail === "filmposts";
    if (!shown) { clearTimeout(timer); return; }
    init();
    load().catch(err => { $("fp-err").textContent = err.message; });
  });
})();
