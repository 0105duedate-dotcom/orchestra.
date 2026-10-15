// 레퍼런스 탭 '카드뉴스 자료' (v30 영화 게시물 → v32, 병철 요청 2026-10-14).
// '결국 내가 만들고 싶은 것은 인스타그램 카드뉴스야 … 네가 도와주어야 하는 것은 내가 글을 쓸 수 있도록 영화에 대한 자세한 설명과,
// 그 영화에서 엮어볼 만한 애니들, 책에 대한 구체적인 설명이고, 유명한 인디음악에서 그 음악의 가사와 함께 생각해 볼 만한 시·소설·산문 등의
// 내용을 자세히 설명해 주는 글과 그에 걸맞은 이미지를 찾는 거야 … 초고 같은 것은 필요 없어.'
// 시작점 = 영화 또는 인디음악. 진행: 조사(Gemini+구글 검색, 유튜브 해석·인터뷰 영상 → 유튜브 요약) → 영상 기다림 → 엮기(자세한 설명 +
// 엮을 작품 + 인용 원문 확인) → 음악·이미지(곡·가사 링크·포스터·앨범·인물·책 표지·실제 사진) → 완성. 글은 병철이 '카드뉴스 만들기'에서 직접 쓴다.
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
        <div class="row"><b class="ptitle">카드뉴스 자료</b><span class="tiny" id="fp-info"></span></div>
        <p class="tiny" style="margin:4px 0 0">영화 또는 인디음악에서 시작해, 내가 카드뉴스 글을 쓸 수 있도록 자세한 설명 · 엮을 작품(애니·철학/인문학 책 · 시·소설·산문) · 확인된 인용 · 배경음악 · 실제 이미지를 모읍니다. 글은 내가 씁니다.</p>
        <details class="eshow"><summary class="tiny">규칙 — 모든 AI 가 따름</summary><ol class="fp-rules" id="fp-rules"></ol>
          <p class="tiny" style="margin:4px 0 0">이 규칙은 한 곳(서버)에 있고, 조사·엮기를 하는 Gemini, AI 대화의 다른 회사 모델, Claude 가 모두 같은 글을 읽습니다.</p></details>
        <details class="eshow"><summary class="tiny">어떻게 돌아가나</summary><p class="tiny" style="margin:6px 0 0">
          <b>① 조사</b> Gemini 가 구글 검색으로 작품 정보·평단 반응·생각할 거리 후보·평론과 인터뷰(근거 주소)를 찾고,
          유튜브에서 해석·리뷰(음악은 인터뷰·라이브) 영상을 골라 <b>유튜브 요약</b>에 넣습니다(Gemini 가 영상을 직접 봄) ·
          <b>② 영상 기다림</b> 요약이 끝날 때까지(최대 90분) ·
          <b>③ 엮기</b> 영화는 줄거리·핵심 장면·맥락을, 음악은 가수 소개·가사 풀이(원문 없이)·소리를 자세히 정리하고,
          영화엔 애니메이션과 철학·인문학 책을, 음악엔 시·소설·산문을 엮어 작품마다 설명·맞닿는 곳·다른 곳·인용을 붙입니다 — 인용은 서버가 원문(위키문헌·구텐베르크·웹)으로 확인 ·
          <b>④ 음악·이미지</b> 곡이 실제로 있는지 유튜브·한국 iTunes 로 확인, 공식 가사 페이지 링크, 포스터·예고편 장면 / 앨범 표지·뮤직비디오 장면·가수 사진 /
          애니 포스터·책 표지·작가 사진 / 분위기 사진(실제 사진만, AI 그림은 거름).
          서버가 10분마다 다음 단계를 진행하고, 하루 한 번 후보가 모자라면 Gemini 가 영화·인디음악을 추천해 번갈아 한 편씩 시작합니다.</p></details>
      </div>

      <div class="panel" data-fold="fp-start">
        <div class="row"><b class="ptitle">시작점</b><span class="tiny" id="fp-job"></span></div>
        <div class="row" style="gap:8px;margin-top:6px;flex-wrap:wrap">
          <select id="fp-seed"><option value="영화">영화</option><option value="음악">인디음악</option></select>
          <input id="fp-film" type="text" placeholder="영화 제목 — 예: 어쩔수가없다" style="flex:1;min-width:200px" maxlength="200">
          <input id="fp-artist" type="text" placeholder="가수·밴드" style="width:170px" maxlength="200" hidden>
          <input id="fp-year" type="number" placeholder="연도" style="width:100px" min="1900" max="2100">
        </div>
        <input id="fp-note" type="text" placeholder="(선택) 보고 싶은 생각할 거리 — 예: 일자리를 잃은 가장의 존엄, 떠난 사람을 기억하는 법" style="width:100%;margin-top:6px" maxlength="1000">
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <button type="button" class="send" id="fp-go">이것으로 시작</button>
          <label class="tiny" title="AI 가 자료를 찾지 않고, 내가 올린 이미지와 내 글로만 카드뉴스를 만듭니다"><input type="checkbox" id="fp-manual"> 자료 찾기 없이 (내 이미지·글로만)</label>
          <span class="tiny" style="margin-left:8px">또는</span>
          <select id="fp-kind"><option value="섞어">영화 + 인디음악</option><option value="영화">영화 (최신 + 고전)</option><option value="최신">최근 개봉 영화</option>
            <option value="고전">고전 영화</option><option value="음악">국내 인디음악</option></select>
          <button type="button" class="mini" id="fp-suggest">후보 받기 (Gemini 검색)</button>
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
    const f = p.film ?? {}, music = (p.seed_kind ?? "영화") === "음악";
    return `<div class="row fp-head" data-open="${p.id}" style="cursor:pointer;gap:8px;flex-wrap:wrap">
      ${stateBadge(p)}<span class="badge fp-kind">${p.manual ? "직접" : music ? "음악" : "영화"}</span>
      <b>${esc(music ? `「${p.film_title}」` : p.film_title)}</b><span class="tiny">${esc([music ? p.seed_artist : null, p.film_year, music ? f.album : f.director, p.film_kind].filter(Boolean).join(" · "))}</span>
      ${p.title ? `<span class="tiny">— ${esc(p.title)}</span>` : ""}
      <span class="tiny" style="margin-left:auto">#${p.id}</span></div>`;
  }

  function candidate(p) {
    return `<div class="fp-cand"><div>${cardHead(p)}<p class="tiny" style="margin:2px 0 0">${esc(p.film_why ?? "")}</p>
      ${(p.film?.links_hint ?? p.film?.books_hint ?? []).length ? `<p class="tiny" style="margin:2px 0 0">엮을 작품 실마리: ${esc((p.film.links_hint ?? p.film.books_hint).join(" · "))}</p>` : ""}</div>
      <div class="row" style="gap:6px"><button type="button" class="mini" data-begin="${p.id}">이것으로 시작</button>
      <button type="button" class="mini" data-state="${p.id}" data-to="보관">보관</button></div></div>`;
  }

  function videoRow(v) {
    const st = v.state ?? (v.error ? "오류" : "?");
    return `<li>${v.role ? `<span class="badge${v.role === "흐름" ? " fp-pine" : ""}" title="${v.role === "흐름" ? "이야기를 짜는 방식(여는 법·순서·맺는 법)을 게시물·릴스 흐름의 틀로" : v.role === "비하인드" ? "만든 이가 직접 밝힌 이야기" : "장면·상징·결말·주제 해석"}">${esc(v.role)}</span> ` : ""}<a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title_ko || v.title)}</a>
      <span class="tiny">${esc(v.channel ?? "")} · ${v.minutes ?? "?"}분 · 요약 ${esc(st)}</span>
      ${v.one_line ? `<div class="tiny">${esc(v.one_line)}</div>` : ""}${v.error ? `<div class="tiny error">${esc(v.error)}</div>` : ""}</li>`;
  }

  const LINK_CHECK = (b) => b.check ? `<span class="badge${b.check === "확인됨" ? " fp-pine" : b.check === "대기" ? "" : " fp-clay"}">원문 ${esc(b.check === "확인됨" ? "확인됨" : b.check === "대기" ? "확인 중" : b.check === "요지" ? "확인 못 해 요지로" : "못 찾음")}</span>` : "";
  const para = (t) => t ? `<p class="fp-p">${esc(t)}</p>` : "";
  const lab = (k, t) => t ? `<div class="fp-kv"><span class="fp-k">${esc(k)}</span>${para(t)}</div>` : "";

  function linkItem(b) {   // v32 엮은 작품 (v30 의 books 도 같은 모양으로 보여 줌)
    const who = b.creator ?? b.author ?? "";
    return `<li><div><span class="badge fp-kind">${esc(b.kind ?? "")}</span> <b>${esc(b.title)}</b> <span class="tiny">${esc([who, b.year, b.title_en].filter(Boolean).join(" · "))}</span>
        ${b.confidence ? `<span class="badge${b.confidence === "하" ? " fp-clay" : ""}">인용 확신 ${esc(b.confidence)}</span>` : ""}${LINK_CHECK(b)}</div>
      ${b.where_to_read ? `<div class="tiny">어디서: ${esc(b.where_to_read)}</div>` : ""}
      ${lab("작품 설명", b.about)}${lab("맞닿는 곳", b.meet ?? b.link)}${lab("다른 곳", b.differ)}
      ${b.quote ? `<blockquote class="fp-quote">${esc(b.quote)}<span class="tiny"> — ${esc([b.translator && (/옮김/.test(b.translator) ? b.translator : `${b.translator} 옮김`), b.where].filter(Boolean).join(", "))}</span></blockquote>`
                : b.summary ? `<p class="tiny">요지: ${esc(b.summary)}</p>` : ""}
      ${b.original ? `<details class="tiny"><summary>원문</summary>${esc(b.original)}</details>` : ""}
      ${b.verified_url ? `<div class="tiny"><a href="${esc(b.verified_url)}" target="_blank" rel="noopener">원문 확인한 곳</a> (${esc(b.verified_how ?? "")})</div>` : ""}
      ${b.for_card ? `<div class="tiny">카드 메모: ${esc(b.for_card)}</div>` : ""}
      ${b.source_url ? `<div class="tiny"><a href="${esc(b.source_url)}" target="_blank" rel="noopener">근거</a></div>` : ""}</li>`;
  }

  function lyricsLinks(m) {
    const ls = m.lyrics ?? [];
    return ls.length ? ` · 가사: ${ls.map(l => `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.site)}</a>`).join(" · ")}` : "";
  }

  function chatBlock(p) {   // v32.1 더 알고 싶은 것 — 이 자료 옆 대화창 (답은 줄글)
    const items = (p.chat ?? []).map(c => `<div class="fp-chat-item">
        <div class="fp-chat-q"><b>나</b> ${esc(c.q)} <span class="tiny">${esc((c.created_at ?? "").slice(5, 16))}</span>
          <button type="button" class="mini fp-x" data-chatdel="${p.id}" data-c="${c.id}" title="지우기">✕</button></div>
        ${c.a ? `<div class="fp-chat-a">${c.a.split(/\n\s*\n/).map(x => `<p>${esc(x.trim())}</p>`).join("")}
            <div class="tiny">${esc((c.who ?? "").replace(/^ai:/, ""))}${(c.sources ?? []).length ? " · 근거 " + c.sources.map(s => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc((s.title || "주소").slice(0, 30))}</a>`).join(" · ") : ""}
              ${c.appended ? " · 참고 글에 덧붙임" : ` · <button type="button" class="mini" data-chatapp="${p.id}" data-c="${c.id}">참고 글 끝에 덧붙이기</button>`}</div></div>`
          : c.state === "실패" ? `<div class="tiny error">답하지 못했습니다 — ${esc(c.error ?? "")} <button type="button" class="mini" data-chatretry="${p.id}" data-c="${c.id}">다시</button></div>`
          : `<div class="tiny">${c.state === "도는 중" ? "찾아보는 중… (1~3분)" : `기다리는 중${c.error ? " — Gemini 가 붐벼 10분 안에 다시 해 봅니다" : ""}`}</div>`}
      </div>`).join("");
    return `<div class="fp-sec fp-chat"><div class="fp-st">더 알고 싶은 것 — 자료 대화창</div>
      <p class="tiny" style="margin:0 0 6px">이 자료를 읽고 더 필요한 것을 적으면 Gemini 가 자료 전체와 구글 검색으로 줄글 답을 답니다(예: 이 영화와 엮을 다른 애니가 있을까? · 아렌트의 '악의 평범성'과는 어떻게 이어져? · 결말 장면을 더 자세히).</p>
      ${items}
      <div class="row" style="gap:6px;margin-top:6px;align-items:flex-end">
        <textarea id="fp-chat-q-${p.id}" rows="2" placeholder="더 알고 싶은 것 (Ctrl+Enter 로 보내기)" style="flex:1;min-width:200px"></textarea>
        <button type="button" class="send" data-chatsend="${p.id}">묻기</button></div></div>`;
  }

  function detail(p) {
    const r = p.research ?? {}, f = p.film ?? {}, d = p.dossier ?? {};
    const music_seed = (p.seed_kind ?? "영화") === "음악";
    const imgs = (p.images ?? []).filter(i => i.file);
    const music = p.music ?? [];
    const sec = (t, inner) => inner ? `<div class="fp-sec"><div class="fp-st">${t}</div>${inner}</div>` : "";
    const scenes = (d.scenes ?? []).map(s => `<li><b>${esc(s.scene)}</b> <span class="tiny">${esc(s.when ?? "")}</span>
      <div>${esc(s.what ?? "")}</div><div class="tiny">${esc(s.meaning ?? "")}</div></li>`).join("");
    const seedBlock = music_seed
      ? `<p class="tiny">${esc([p.seed_artist ?? f.artist, f.album && `앨범 「${f.album}」`, f.date ?? p.film_year, f.genre, f.label, f.credits].filter(Boolean).join(" · "))}</p>
         ${lab("개요", d.overview ?? f.logline)}${lab("가수·밴드", d.artist ?? f.artist_info)}${lab("앨범과 맥락", d.album)}
         ${d.lyrics_reading ? `<div class="fp-kv"><span class="fp-k">가사 풀이</span><p class="fp-p">${esc(d.lyrics_reading)}</p>
            <p class="tiny">가사 원문은 옮기지 않습니다 — 아래 음악의 '가사' 링크(음원 사이트 공식 가사)에서 함께 보세요.</p></div>` : ""}
         ${lab("소리와 가사", d.sound)}${lab("가수가 밝힌 이야기", d.intent ?? r.intent)}${lab("반응", d.reception ?? f.reception)}`
      : `<p class="tiny">${esc([f.original_title, f.director && `감독 ${f.director}`, f.country, p.film_year, f.runtime_min && `${f.runtime_min}분`].filter(Boolean).join(" · "))}</p>
         ${lab("개요", d.overview ?? f.logline)}${lab("줄거리 (결말 전)", d.plot)}
         ${d.plot_spoiler ? `<details class="fp-kv"><summary class="fp-k">결말·반전 (스포일러)</summary>${para(d.plot_spoiler)}</details>` : ""}
         ${scenes ? `<div class="fp-kv"><span class="fp-k">핵심 장면</span><ol class="fp-list">${scenes}</ol></div>` : ""}
         ${lab("감독·원작·제작 맥락", d.context)}${lab("평단·관객 반응", d.reception ?? f.reception)}${lab("감독의 의도", d.intent ?? r.intent)}`;
    const qs = (p.questions ?? []).map(q => `<li><b>${esc(q.q)}</b> <span class="badge">${esc(q.kind ?? "")}</span>${q.spoiler ? ' <span class="badge fp-clay">스포일러</span>' : ""}
      <div class="tiny">근거: ${esc(q.evidence ?? "")}</div></li>`).join("");
    const links = (p.links?.length ? p.links : p.books ?? []).map(linkItem).join("");
    const mus = music.map((m, i) => `<li class="fp-mus${m.pick ? " pick" : ""}">
      ${m.art_url ? `<img src="${esc(m.art_url)}" alt="" loading="lazy">` : `<span class="fp-noart">♪</span>`}
      <div><b>${esc(m.artist)} — 「${esc(m.title)}」</b> ${m.pick ? '<span class="badge fp-pine">배경음악</span>' : ""}
        ${m.verified ? (m.korean ? '<span class="badge">확인됨 · 국내</span>' : '<span class="badge">확인됨</span>') : '<span class="badge fp-clay">못 찾음</span>'}
        <div class="tiny">${esc([m.album, m.year, m.genre].filter(Boolean).join(" · "))}</div>
        <div class="tiny">${esc(m.why ?? "")}${m.mood ? ` · 분위기: ${esc(m.mood)}` : ""}</div>
        <div class="tiny">${m.youtube_url ? `<a href="${esc(m.youtube_url)}" target="_blank" rel="noopener">유튜브</a>` : ""}
          ${m.itunes_url ? ` · <a href="${esc(m.itunes_url)}" target="_blank" rel="noopener">Apple Music</a>` : ""}${lyricsLinks(m)}
          ${!m.pick && m.verified ? ` · <button type="button" class="mini" data-pick="${p.id}" data-n="${i}">배경음악으로</button>` : ""}</div></div></li>`).join("");
    const KIND_ORDER = ["포스터", "영화", "앨범", "음악 영상", "인물", "애니", "책", "사진"];
    const rank = (k) => { const n = KIND_ORDER.indexOf(k); return n < 0 ? 99 : n; };
    const gal = imgs.map((im, i) => ({ im, i })).sort((a, b) => rank(a.im.kind) - rank(b.im.kind))
      .map(({ im, i }) => `<figure class="fp-img"><a href="${esc(im.page_url || im.url)}" target="_blank" rel="noopener">
      <img src="${BASE}/${p.id}/image/${i}" alt="${esc(im.title ?? "")}" loading="lazy"></a>
      <figcaption><span class="badge">${esc(im.kind)}</span>${im.link ? ` <span class="tiny">「${esc(im.link)}」</span>` : ""} ${esc(im.title ?? "")}<br><span class="tiny">${esc(im.source ?? "")} · ${esc(im.credit ?? "")}</span></figcaption></figure>`).join("");
    const arts = (r.articles ?? []).map(a => `<li>${a.url ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title || a.url)}</a>` : esc(a.title)}
      <span class="tiny">${esc([a.site, a.author].filter(Boolean).join(" · "))}</span>${a.unverified ? ' <span class="badge fp-clay">검색 확인 안 됨</span>' : ""}${a.read ? ' <span class="badge">본문 읽음</span>' : ""}
      <div class="tiny">${esc(a.point ?? "")}</div></li>`).join("");
    const srcs = (r.sources ?? []).map(s => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title || "근거")}</a>`).join(" · ");
    const warns = (p.warnings ?? []).map(w => `<li><span class="badge">${esc(w.rule)}</span> ${esc(w.msg)}</li>`).join("");
    const models = Object.entries(p.models ?? {}).map(([k, v]) => `${esc(k)}: ${esc(v)}`).join(" · ");
    const ready = ["완성", "채택"].includes(p.state);
    return `<div class="fp-detail">
      ${p.error ? `<p class="error">${esc(p.error)}</p>` : ""}
      ${warns ? sec("규칙 점검", `<ul class="fp-list">${warns}</ul>`) : ""}
      <div class="row" style="gap:6px;flex-wrap:wrap;margin:6px 0">
        ${ready ? `<button type="button" class="send" data-cards="${p.id}">카드뉴스 만들기 (내가 글 쓰기)</button>
          <button type="button" class="mini" data-reels="${p.id}">릴스 영상 만들기</button>` : ""}
        ${p.state === "진행 중" ? `<button type="button" class="mini" data-tick="1">지금 다음 단계</button>` : ""}
        ${p.state === "멈춤" ? `<button type="button" class="mini" data-begin="${p.id}">이어서 다시</button>` : ""}
        ${["완성", "멈춤", "채택"].includes(p.state) && !p.manual ? `<button type="button" class="mini" data-redo="${p.id}" data-step="조사">조사부터 다시</button>
          <button type="button" class="mini" data-redo="${p.id}" data-step="엮기">다시 엮기</button>
          <button type="button" class="mini" data-redo="${p.id}" data-step="음악·이미지">음악·이미지 다시</button>
          <button type="button" class="mini" data-redo="${p.id}" data-step="줄글">줄글 다시</button>` : ""}
        ${p.state === "완성" ? `<button type="button" class="mini" data-state="${p.id}" data-to="채택">채택</button>` : ""}
        ${p.state !== "보관" ? `<button type="button" class="mini" data-state="${p.id}" data-to="보관">보관</button>` : `<button type="button" class="mini" data-state="${p.id}" data-to="후보">후보로 되돌리기</button>`}
        <button type="button" class="mini" data-del="${p.id}" title="두 번 누르면 지움">지우기</button></div>
      ${p.brief ? `<div class="fp-sec fp-brief-wrap"><div class="row"><div class="fp-st">참고 글 — 모든 자료를 이어 쓴 줄글</div>
          <span class="tiny">${esc((p.brief_at ?? "").slice(0, 16))} · ${p.brief.length.toLocaleString()}자</span>
          <button type="button" class="mini" data-copybrief="${p.id}" style="margin-left:auto">복사</button></div>
          <div class="fp-brief">${p.brief.split(/\n\s*\n/).map(x => `<p>${esc(x.trim())}</p>`).join("")}</div>
          <p class="tiny">아래 ①~⑤는 이 글의 바탕이 된 자료입니다. 더 알고 싶은 것은 맨 아래 대화창에.</p></div>`
        : (p.state === "진행 중" || p.manual ? "" : `<p class="tiny">참고 글(줄글)이 아직 없습니다 — '줄글 다시'를 누르면 모은 자료로 씁니다.</p>`)}
      <details class="fp-more"${p.brief ? "" : " open"}><summary class="tiny">바탕 자료 (설명·생각할 거리·엮은 작품·음악·이미지·조사)</summary>
      ${sec(music_seed ? "① 음악 — 자세한 설명" : "① 영화 — 자세한 설명", seedBlock)}
      ${sec("② 생각할 거리", qs && `<ol class="fp-list">${qs}</ol>`)}
      ${sec(music_seed ? "③ 엮을 시·소설·산문" : "③ 엮을 애니·책", links && `<ol class="fp-list fp-links">${links}</ol>`)}
      ${sec("④ 배경음악 (첫 곡 = 배경음악)", mus && `<ul class="fp-list">${mus}</ul><p class="tiny">가사는 옮겨 적지 않고 음원 사이트의 공식 가사 페이지로 잇습니다.</p>`)}
      ${sec("⑤ 이미지 — 포스터·장면·앨범·인물·애니·책 표지·실제 사진·내 이미지", `<div class="row" style="gap:8px;margin-bottom:6px">
          <label class="mini fp-upbtn">내 이미지 올리기<input type="file" accept="image/*" multiple data-fpup="${p.id}" hidden></label>
          <span class="tiny" id="fp-upmsg-${p.id}">내가 따로 저장한 사진을 올리면 카드 배경으로 고를 수 있습니다</span></div>` + (gal ? `<div class="fp-gal">${gal}</div>
          <p class="tiny">'사진'은 Openverse·Wikimedia 의 실제 사진(공개 이용 허락)만, AI 로 만든 그림은 걸러 냈습니다. 나머지는 저작물 — 참고용 사본이니 게시 전에 사용 범위를 확인하세요.
          더 모으려면 <b>이미지 모음</b>에서.</p>` : ""))}
      ${sec("조사 — 유튜브 해석 · 비하인드 · 흐름 영상 (유튜브 요약에 저장)", `${(r.videos ?? []).length ? `<ul class="fp-list">${r.videos.map(videoRow).join("")}</ul>` : `<p class="tiny">아직 영상이 없습니다.</p>`}
        ${!p.manual ? `<div class="row" style="gap:6px;flex-wrap:wrap"><button type="button" class="mini" data-morevid="${p.id}">해석·흐름 영상 더 찾기</button>
          <span class="tiny">해석 = 장면·상징·결말 / 비하인드 = 만든 이의 말 / 흐름 = 이야기를 여는 법·순서·맺는 법 (게시물·릴스 순서의 틀). 요약이 끝나면 [줄글 다시]로 참고 글에 반영.</span></div>` : ""}`)}
      ${sec("조사 — 글", arts && `<ul class="fp-list">${arts}</ul>`)}
      ${sec("근거 주소 (Gemini 구글 검색)", srcs ? `<p class="tiny fp-srcs">${srcs}</p>`
          : (r.at ? `<p class="tiny">이번엔 Gemini 의 구글 검색이 한도에 걸려 근거 주소 없이 정리했습니다 — 인용은 서버가 원문으로 따로 확인합니다.</p>` : ""))}
      </details>
      ${chatBlock(p)}
      ${models ? `<p class="tiny">쓴 모델 — ${models}</p>` : ""}
      ${p.note ? `<p class="tiny">병철의 관심: ${esc(p.note)}</p>` : ""}
    </div>`;
  }

  function post(p) {
    const open = openId === p.id;
    return `<div class="panel fp-card${open ? " open" : ""}" data-card="${p.id}">${cardHead(p)}${stepper(p)}
      ${p.state === "진행 중" && p.step === "영상 기다림" ? `<p class="tiny">유튜브 요약이 끝나면 엮기로 넘어갑니다 (최대 90분).</p>` : ""}
      ${!open && p.error ? `<p class="tiny error">${esc(p.error)}</p>` : ""}
      ${open ? (p._full ? detail(p._full) : `<p class="tiny">불러오는 중…</p>`) : ""}</div>`;
  }

  function render() {
    if (!data) return;
    keepUI($("fp-rules"), data.rules.map(r => `<li><b>${esc(r.title.replace(/^\d+\.\s*/, ""))}</b> — ${esc(r.rule)}</li>`).join(""));
    const c = data.counts ?? {};
    $("fp-info").textContent = `진행 중 ${c["진행 중"] ?? 0} · 완성 ${c["완성"] ?? 0} · 채택 ${c["채택"] ?? 0} · 후보 ${c["후보"] ?? 0}`
      + (data.can?.gemini ? "" : ` — ${data.can?.why ?? "Gemini 키 없음"}`);
    const j = data.job ?? {};
    const last = j.last?.error ? `마지막: ${j.last.what ?? ""} 실패 — ${j.last.error}` : j.last?.what === "후보" ? `후보 ${(j.last.result?.added ?? []).length}개 받음` : "";
    $("fp-job").textContent = j.running ? `도는 중: ${j.stage ?? j.what ?? ""}` : (busyMsg || last);
    const items = data.items ?? [];
    const main = items.filter(p => p.state !== "후보" && p.state !== "보관");
    const cands = items.filter(p => p.state === "후보");
    const kept = items.filter(p => p.state === "보관");
    keepUI($("fp-list"), (main.length ? main.map(post).join("") : `<div class="panel empty"><b>아직 자료가 없습니다</b>영화 제목이나 인디음악(곡·가수)을 적거나 후보를 받아 시작하세요.</div>`)
      + (cands.length ? `<div class="panel" data-fold="fp-cands"><div class="row"><b class="ptitle">후보</b><span class="tiny">${cands.length}개 · Gemini 가 구글 검색으로 추천 (음악은 실제로 있는 곡만)</span></div>${cands.map(candidate).join("")}</div>` : "")
      + (kept.length ? `<details class="panel"><summary class="tiny">보관 ${kept.length}개</summary>${kept.map(post).join("")}</details>` : ""));   // keepUI: 같으면 안 그림, 다르면 펼친 칸·쓰던 글·스크롤 유지 (keepui.js)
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
    const open = (data?.items ?? []).find(p => p.id === openId)?._full;
    const active = data?.job?.running || (data?.items ?? []).some(p => p.state === "진행 중")
      || (open?.chat ?? []).some(c => c.state === "대기" || c.state === "도는 중");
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
  function sendChat(fid) {
    const ta = document.getElementById(`fp-chat-q-${fid}`);
    const q = ta?.value.trim();
    if (!q) return;
    ta.value = "";
    return act(() => api(`${BASE}/${fid}/chat`, { method: "POST", body: { q } }), "물어봄 — 1~3분 안에 답이 붙습니다");
  }

  const readB64 = (file) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(new Error("파일을 읽지 못했습니다")); r.readAsDataURL(file); });

  async function uploadMine(input) {   // v32.3 내 이미지 올리기 (한 장씩)
    const fid = Number(input.dataset.fpup), files = [...input.files];
    input.value = "";
    const msg = (t) => { const m = document.getElementById(`fp-upmsg-${fid}`); if (m) m.textContent = t; };
    const errs = [];
    for (const [k, f] of files.entries()) {
      msg(`올리는 중… ${k + 1}/${files.length} ${f.name}`);
      if (f.size > 25 * 1024 * 1024) { errs.push(`${f.name}: 25MB 를 넘습니다`); continue; }
      try { const r = await api(`${BASE}/${fid}/myimages`, { method: "POST", body: { files: [{ name: f.name, data: await readB64(f) }] } }); errs.push(...(r.errors ?? [])); }
      catch (e) { errs.push(`${f.name}: ${e.message}`); }
    }
    await load().catch(() => {});
    msg(`${files.length - errs.length}장 올림${errs.length ? " · 안 된 것: " + errs.join(" / ") : ""}`);
  }

  function bind() {
    $("fp-list").addEventListener("change", (e) => { if (e.target.dataset?.fpup) uploadMine(e.target); });
    $("fp-list").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && e.target.id?.startsWith("fp-chat-q-")) { e.preventDefault(); sendChat(Number(e.target.id.slice(10))); }
    });

    $("fp-seed").onchange = () => {
      const music = $("fp-seed").value === "음악";
      $("fp-artist").hidden = !music;
      $("fp-film").placeholder = music ? "곡 제목 — 예: 사랑의 이름으로" : "영화 제목 — 예: 어쩔수가없다";
    };
    $("fp-go").onclick = () => {
      const seed_kind = $("fp-seed").value, film = $("fp-film").value.trim(), artist = $("fp-artist").value.trim();
      if (!film) { $("fp-err").textContent = seed_kind === "음악" ? "곡 제목을 적어 주세요" : "영화 제목을 적어 주세요"; return; }
      const manual = $("fp-manual").checked;
      if (seed_kind === "음악" && !artist && !manual) { $("fp-err").textContent = "가수·밴드 이름도 적어 주세요"; return; }
      const year = Number($("fp-year").value) || null;
      act(async () => {
        const p = await api(BASE, { method: "POST", body: { film, year, seed_kind, artist: artist || null, note: $("fp-note").value.trim() || null, manual } });
        openId = p.id; $("fp-film").value = $("fp-artist").value = $("fp-year").value = $("fp-note").value = "";
        $("fp-manual").checked = false;
        if (manual) document.dispatchEvent(new CustomEvent("open-cardnews", { detail: p.id }));   // 바로 작업대로 — 거기서 그림 올리기
      }, manual ? "빈 자료를 만들었습니다 — 작업대에서 내 이미지를 올리세요" : "시작함 — 조사 중");
    };
    $("fp-suggest").onclick = () => act(() => api(`${BASE}/suggest`, { method: "POST", body: { n: 6, kind: $("fp-kind").value, note: $("fp-note").value.trim() || null } }),
                                        "Gemini 가 후보를 찾는 중");
    $("fp-list").addEventListener("click", (e) => {
      const t = e.target;
      const b = t.closest("[data-begin]"), st = t.closest("[data-state]"), rd = t.closest("[data-redo]"), pk = t.closest("[data-pick]"),
            del = t.closest("[data-del]"), tk = t.closest("[data-tick]"), op = t.closest("[data-open]");
      if (b) { openId = Number(b.dataset.begin); return act(() => api(`${BASE}/${b.dataset.begin}/begin`, { method: "POST" })); }
      if (st) {
        const to = st.dataset.to;
        const basis = to === "채택" ? prompt("채택 이유 (한 줄, 선택)") ?? "" : null;
        if (to === "채택" && basis === null) return;
        return act(() => api(`${BASE}/${st.dataset.state}`, { method: "PATCH", body: { state: to, basis } }));
      }
      const mv = t.closest("[data-morevid]");
      if (mv) return act(async () => { const r = await api(`${BASE}/${mv.dataset.morevid}/videos/more`, { method: "POST" });
        return r; }, "유튜브에서 해석·흐름 영상을 찾는 중 (20초쯤) — 찾은 영상은 유튜브 요약 대기열로");
      if (rd) return act(() => api(`${BASE}/${rd.dataset.redo}/redo`, { method: "POST", body: { step: rd.dataset.step } }), `${rd.dataset.step} 다시`);
      if (pk) return act(() => api(`${BASE}/${pk.dataset.pick}`, { method: "PATCH", body: { music_pick: Number(pk.dataset.n) } }));
      const rl = t.closest("[data-reels]");
      if (rl) { document.dispatchEvent(new CustomEvent("open-reels", { detail: Number(rl.dataset.reels) })); return; }
      const cd = t.closest("[data-cards]");
      if (cd) { document.dispatchEvent(new CustomEvent("open-cardnews", { detail: Number(cd.dataset.cards) })); return; }
      if (tk) return act(() => api(`${BASE}/tick`, { method: "POST" }), "다음 단계 진행 중");
      const cs = t.closest("[data-chatsend]");
      if (cs) return sendChat(Number(cs.dataset.chatsend));
      const ca = t.closest("[data-chatapp]"), cr = t.closest("[data-chatretry]"), cx = t.closest("[data-chatdel]");
      if (ca) return act(() => api(`${BASE}/${ca.dataset.chatapp}/chat/${ca.dataset.c}/append`, { method: "POST" }), "참고 글에 덧붙임");
      if (cr) return act(() => api(`${BASE}/${cr.dataset.chatretry}/chat/${cr.dataset.c}/retry`, { method: "POST" }), "다시 묻는 중");
      if (cx) { if (!confirm("이 질문과 답을 지울까요?")) return; return act(() => api(`${BASE}/${cx.dataset.chatdel}/chat/${cx.dataset.c}`, { method: "DELETE" })); }
      const cb = t.closest("[data-copybrief]");
      if (cb) {
        const p = data?.items?.find(x => x.id === Number(cb.dataset.copybrief))?._full;
        if (p?.brief) navigator.clipboard.writeText(p.brief).then(() => { cb.textContent = "복사함"; }).catch(() => {});
        return;
      }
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
