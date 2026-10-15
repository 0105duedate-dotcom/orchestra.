// 카드뉴스 작업대 (v31 → v32, 병철 요청 2026-10-14).
// v31 '레퍼런스 칸에서 실제로 인스타그램 카드뉴스를 만들도록 — 이미지, 이미지 위의 글, 하단의 설명, 음악 삽입까지'.
// v32 '초고 같은 것은 필요없어' — 글은 병철이 직접 쓴다. 이 창은 자료(설명·엮은 작품·인용·음악·그림)를 옆에 띄워 두고
// 카드마다 틀·배경·글 위치·어둡게·머리말·본문을 정한 뒤, 노트북 서버가 1080×1350 그림으로 그린다(cardnews.py).
// 처음 열면 자료로 만든 뼈대(표지 → 생각 → 엮은 작품마다 한 장 → 음악 → 마무리, 글은 빈칸)가 나온다. 카드는 더하고·빼고·옮길 수 있다.
// 목록 화면은 몇 초마다 새로 그려지므로, 고치는 칸이 지워지지 않게 따로 띄운 창(오버레이)으로 만든다.
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/references/filmposts";
  let fid = null, st = null, cards = [], meta = {}, busy = false, dirty = false, stamp = Date.now();
  const shots = {};   // v32.3 카드 한 장 미리 보기 (카드 번호 → 그림 주소)
  const STYLED = ["글", "사진 글", "마무리"];   // 글꼴·크기·정렬·색을 고를 수 있는 틀

  async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) { const d = body?.detail; throw new Error(typeof d === "string" ? d : d?.message ?? `오류 ${res.status}`); }
    return body;
  }

  function shell() {
    let el = document.getElementById("cn-overlay");
    if (el) return el;
    el = document.createElement("div");
    el.id = "cn-overlay";
    el.className = "cn-overlay";
    el.hidden = true;
    el.innerHTML = `<div class="cn-box" role="dialog" aria-label="카드뉴스 작업대"><div id="cn-body"></div></div>`;
    document.body.appendChild(el);
    el.addEventListener("click", onClick);
    el.addEventListener("change", onChange);
    el.addEventListener("input", onInput);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !el.hidden) close(); });
    return el;
  }

  function close() {
    if (dirty && !window.confirm("저장하지 않은 글이 있습니다. 닫을까요?")) return;
    const el = shell(); el.hidden = true; document.body.classList.remove("cn-lock"); fid = null; dirty = false;
  }

  async function open(id) {
    fid = id; dirty = false;
    const el = shell();
    el.hidden = false;
    document.body.classList.add("cn-lock");
    document.getElementById("cn-body").innerHTML = `<p class="tiny">불러오는 중…</p>`;
    await reload();
  }

  function take(r) {
    st = r;
    const pl = st.plan ?? {};
    cards = (pl.cards ?? []).map(c => ({ ...c }));
    meta = { caption: pl.caption ?? "", hashtags: (pl.hashtags ?? []).join(" "), handle: pl.settings?.handle ?? "",
             credits: pl.settings?.credits !== false, font: pl.settings?.font ?? "" };
    for (const k of Object.keys(shots)) { URL.revokeObjectURL(shots[k]); delete shots[k]; }
  }

  async function reload() {
    try { take(await api(`${BASE}/${fid}/cards`)); }
    catch (e) {
      document.getElementById("cn-body").innerHTML = `<p class="error">${esc(e.message)}</p><button type="button" class="mini" data-cn="close">닫기</button>`;
      return;
    }
    draw();
  }

  const opt = (v, label, cur) => `<option value="${esc(String(v))}"${String(cur) === String(v) ? " selected" : ""}>${esc(label)}</option>`;
  const short = (s, n = 28) => { s = (s ?? "").replace(/\s*[(（].*?[)）]/g, ""); return s.length > n ? s.slice(0, n) + "…" : s; };
  const isEmpty = (c) => (c.tpl === "글" || c.tpl === "마무리") && !(c.head ?? "").trim() && !(c.body ?? "").trim();

  function shotFor(i) {
    const r = st.rendered;
    if (!r || dirty) return null;
    const k = (r.index ?? []).indexOf(i);
    return k >= 0 ? r.files[k] : null;
  }

  // v32.4 사진 글: 상단·중단·하단마다 머리글·본문 (병철 2026-10-15)
  const SLOTS = [["top", "상단"], ["mid", "중단"], ["bot", "하단"]];
  const SLOT_KEYS = SLOTS.flatMap(([e]) => [`${e}_head`, `${e}_body`]);
  function slotFields(c, i) {
    if ((c.head || c.body) && !SLOT_KEYS.some(k => c[k])) {   // 예전 머리말·본문은 '글 위치' 칸으로 옮김
      const e = { "위": "top", "아래": "bot" }[c.pos] ?? "mid";
      c[`${e}_head`] = c.head; c[`${e}_body`] = c.body; c.head = ""; c.body = "";
    }
    return SLOTS.map(([e, name]) => `<div class="cn-slot"><span class="tiny cn-slotname">${name}</span>
        <input type="text" data-k="${e}_head" data-i="${i}" value="${esc(c[`${e}_head`] ?? "")}" maxlength="160" placeholder="${name} 머리글">
        <textarea rows="2" data-k="${e}_body" data-i="${i}" placeholder="${name} 본문">${esc(c[`${e}_body`] ?? "")}</textarea></div>`).join("")
      + `<p class="tiny" style="margin:0">칸마다 비워 두면 그 자리는 비고, 모두 비우면 사진만 나갑니다.</p>`;
  }

  function placeholder(c) {
    if (c.tpl === "표지") return ["한 줄 제목 (예: 이 영화가 묻는 것)", "비워 두면 작품 이름만"];
    if (c.tpl === "인용") return ["머리말 (예: 철학 — 책 이름)", "인용 아래에 붙일 내 해설 (인용은 확인된 원문 번역이 자동으로 들어감)"];
    if (c.tpl === "음악") return ["(비워 두면 곡 이름)", "이 곡을 고른 이유, 가사 풀이 한두 줄 (가사는 옮겨 적지 않기)"];
    if (c.tpl === "마무리") return ["마무리 한 줄", "맺는 글"];
    if (c.tpl === "사진 글") return ["사진 위 큰 글 (비워도 됨)", "사진 위 작은 글 (비워도 됨 — 둘 다 비우면 사진만)"];
    return ["머리말", "본문"];
  }

  function fontOpts(cur) {
    const fs = st.plan.fonts ?? [];
    const mine = fs.filter(f => f.mine), rest = fs.filter(f => !f.mine);
    const o = (f) => opt(f.id, f.name, cur ?? "");
    return (mine.length ? `<optgroup label="내가 올린 글꼴">${mine.map(o).join("")}</optgroup>` : "")
      + `<optgroup label="이 컴퓨터의 글꼴">${rest.map(o).join("")}</optgroup>`;
  }

  function myImagesPanel() {   // v32.3 내가 따로 저장한 그림 올리기
    const imgs = st.plan.images ?? [];
    const mine = imgs.filter(m => m.kind === "내 이미지");
    return `<div class="panel cn-mine"><div class="row" style="gap:8px;flex-wrap:wrap"><b>내 이미지</b>
        <span class="tiny">내가 따로 저장해 둔 사진·그림을 올리면 카드 배경으로 고를 수 있습니다 (틀 '사진 글'로 그 위에 글을 자유롭게).</span>
        <label class="mini cn-upbtn">그림 올리기<input type="file" accept="image/*" multiple data-cn-up="img" hidden></label>
        <span class="tiny" id="cn-upmsg"></span></div>
      ${mine.length ? `<div class="cn-mgrid">${mine.map(m => `<figure><img src="${BASE}/${fid}/image/${m.n}" alt="" loading="lazy">
          <figcaption><input type="text" data-mycredit="${m.n}" value="${esc(m.credit ?? "")}" placeholder="출처·찍은 사람 (선택)" maxlength="120">
          <button type="button" class="mini" data-cn="usebg" data-n="${m.n}" title="이 그림으로 '사진 글' 카드 한 장 더">카드로</button>
          <button type="button" class="mini" data-cn="unmine" data-n="${m.n}" title="이 자료에서 빼기">빼기</button></figcaption></figure>`).join("")}</div>`
        : `<p class="tiny" style="margin:4px 0 0">아직 올린 그림이 없습니다. jpg·png·webp 등, 한 장 25MB 까지, 휴대폰 사진도 됩니다.</p>`}
    </div>`;
  }

  function cardTile(c, i) {
    const pl = st.plan, imgs = pl.images ?? [], links = pl.links ?? [];
    const f = shotFor(i), pv = shots[i];
    const imgName = (n) => { const m = imgs[n]; return m ? `${m.kind} · ${short(m.title)}` : "?"; };
    const [ph, pb] = placeholder(c);
    const link = c.link != null ? links[c.link] : null;
    return `<div class="cn-tile${isEmpty(c) ? " cn-skip" : ""}">
      <div class="cn-shot">${pv ? `<img src="${pv}" alt="카드 ${i + 1} 미리 보기"><span class="cn-pvtag tiny">미리 보기</span>` : f ? `<a href="${BASE}/${fid}/cards/file/${f}?t=${stamp}" target="_blank" rel="noopener">
          <img src="${BASE}/${fid}/cards/file/${f}?t=${stamp}" alt="카드 ${i + 1}" loading="lazy"></a>`
        : `<div class="cn-empty">${i + 1}<br><span class="tiny">${isEmpty(c) ? "글이 비어 그리지 않음" : dirty ? "고친 뒤 아직 안 그림" : "아직 안 그림"}</span></div>`}</div>
      <div class="cn-ctl">
        <div class="row" style="gap:6px;flex-wrap:wrap">
          <b>${i + 1}</b>
          <select data-k="tpl" data-i="${i}">${pl.templates.map(t => opt(t, t, c.tpl)).join("")}</select>
          ${f ? `<a class="mini" href="${BASE}/${fid}/cards/file/${f}?dl=1" download>받기</a>` : ""}
          <span style="margin-left:auto"></span>
          <button type="button" class="mini" data-cn="up" data-i="${i}" title="앞으로"${i === 0 ? " disabled" : ""}>↑</button>
          <button type="button" class="mini" data-cn="down" data-i="${i}" title="뒤로"${i === cards.length - 1 ? " disabled" : ""}>↓</button>
          <button type="button" class="mini" data-cn="dup" data-i="${i}" title="이 카드 아래에 한 장 더">＋</button>
          <button type="button" class="mini" data-cn="del" data-i="${i}" title="이 카드 빼기">✕</button>
        </div>
        <button type="button" class="mini" data-cn="preview" data-i="${i}">이 카드만 미리 보기</button>
        ${c.tpl === "인용" ? `<label class="tiny">인용할 작품 <select data-k="link" data-i="${i}">${opt("", "고르기", c.link ?? "")}
            ${links.map(b => opt(b.n, `${b.kind} · ${short(b.title, 22)}${b.quote ? "" : " (인용 없음)"}`, c.link ?? "")).join("")}</select></label>
          ${link?.quote ? `<p class="tiny cn-q">“${esc(link.quote)}” <span class="badge">${esc(link.check ?? "")}</span></p>` : ""}` : ""}
        ${c.tpl === "사진 글" ? slotFields(c, i) : `<input type="text" data-k="head" data-i="${i}" value="${esc(c.head)}" maxlength="120" placeholder="${esc(ph)}">
        <textarea rows="5" data-k="body" data-i="${i}" placeholder="${esc(pb)}">${esc(c.body)}</textarea>`}
        ${c.hint ? `<details><summary class="tiny">쓸 거리 (자료에서)</summary><p class="tiny cn-hint">${esc(c.hint)}</p></details>` : ""}
        <label class="tiny">배경 <select data-k="img" data-i="${i}">
          ${opt("", "자동 (자료 그림 하나)", c.img ?? "")}${imgs.map(m => opt(m.n, imgName(m.n), c.img ?? "")).join("")}${opt("없음", "그림 없이 (어두운 바탕)", c.img ?? "")}</select></label>
        <div class="row" style="gap:10px;flex-wrap:wrap">
          ${c.tpl === "사진 글" ? "" : `<label class="tiny">글 위치 <select data-k="pos" data-i="${i}">${opt("", "자동", c.pos ?? "")}${pl.positions.map(p => opt(p, p, c.pos ?? "")).join("")}</select></label>`}
          <label class="tiny">어둡게 <input type="range" min="0" max="0.85" step="0.05" value="${c.dim ?? 0.35}" data-k="dim" data-i="${i}">
            <span>${c.dim == null ? "자동" : Math.round(c.dim * 100) + "%"}</span></label>
          <label class="tiny"><input type="checkbox" data-k="spoiler" data-i="${i}"${c.spoiler ? " checked" : ""}> 스포일러</label>
        </div>
        ${STYLED.includes(c.tpl) ? `<div class="cn-style">
          <label class="tiny">글꼴 <select data-k="font" data-i="${i}">${opt("", meta.font ? "모든 카드 글꼴 따름" : "기본", c.font ?? "")}${fontOpts(c.font)}</select></label>
          ${c.font && !["고딕", "명조"].includes(c.font) ? `<img class="cn-fontsample" src="/api/references/cardfonts/${encodeURIComponent(c.font)}/sample?text=${encodeURIComponent((c.head || "가나다 글꼴").slice(0, 20))}" alt="">` : ""}
          <div class="row" style="gap:8px;flex-wrap:wrap">
            <label class="tiny">머리글 크기 <select data-k="head_size" data-i="${i}">${opt("", "기본", c.head_size ?? c.size ?? "")}${pl.sizes.map(x => opt(x, x, c.head_size ?? c.size ?? "")).join("")}</select></label>
            <label class="tiny">본문 크기 <select data-k="body_size" data-i="${i}">${opt("", "기본", c.body_size ?? c.size ?? "")}${pl.sizes.map(x => opt(x, x, c.body_size ?? c.size ?? "")).join("")}</select></label>
            <label class="tiny">정렬 <select data-k="align" data-i="${i}">${opt("", "기본", c.align ?? "")}${pl.aligns.map(x => opt(x, x, c.align ?? "")).join("")}</select></label>
            <label class="tiny">색 <select data-k="color" data-i="${i}">${opt("", "기본", c.color ?? "")}${pl.colors.map(x => opt(x, x, c.color ?? "")).join("")}</select></label>
          </div></div>` : ""}
      </div></div>`;
  }

  function draw() {
    const pl = st.plan;
    const body = document.getElementById("cn-body");
    const r = st.rendered;
    const music = r?.music ?? (pl.music ? { title: pl.music.title, artist: pl.music.artist, search: `${pl.music.title} ${pl.music.artist ?? ""}`, youtube_url: pl.music.youtube_url } : null);
    const seed = pl.seed_kind === "음악" ? `「${pl.film}」${pl.artist ? " · " + pl.artist : ""}` : `<${pl.film}>`;
    body.innerHTML = `
      <div class="row cn-top" style="gap:8px;flex-wrap:wrap">
        <b class="ptitle">카드뉴스 — ${esc(seed)}</b>
        <span class="tiny">계정 표시 <input type="text" data-m="handle" value="${esc(meta.handle)}" placeholder="@계정 (비우면 '영화 · 책 · 음악')" maxlength="40" style="width:170px"></span>
        <label class="tiny"><input type="checkbox" data-m="credits"${meta.credits ? " checked" : ""}> 그림 출처 표시</label>
        <label class="tiny">모든 카드 글꼴 <select data-m="font">${opt("", "기본 (고딕)", meta.font)}${fontOpts(meta.font)}</select></label>
        <label class="mini cn-upbtn" title=".ttf · .otf · .ttc — 눈누 같은 곳에서 받은 한글 글꼴">글꼴 올리기<input type="file" accept=".ttf,.otf,.ttc" data-cn-up="font" hidden></label>
        <button type="button" class="mini" data-cn="close" style="margin-left:auto">닫기 (Esc)</button>
      </div>
      <div class="row" style="gap:8px;flex-wrap:wrap;margin:8px 0">
        <button type="button" class="mini" data-cn="save"${busy ? " disabled" : ""}>글 저장</button>
        <button type="button" class="send" data-cn="render"${busy ? " disabled" : ""}>${busy ? "그리는 중…" : "저장하고 카드 그리기"}</button>
        ${r && !dirty ? `<a class="mini" href="${BASE}/${fid}/cards/file/cards.zip?dl=1" download>그림 모두 받기 (zip)</a>
          <button type="button" class="mini" data-cn="export">${st.drive ? "구글 드라이브 폴더로 보내기" : "폴더로 내보내기"}</button>` : ""}
        <button type="button" class="mini" data-cn="add">카드 한 장 더 (끝에)</button>
        <button type="button" class="mini" data-cn="skeleton">자료로 뼈대 다시 만들기</button>
        <span class="tiny" id="cn-msg">${dirty ? "고친 것이 아직 저장되지 않았습니다" : r ? `마지막으로 그린 때 ${esc(r.at)} · ${r.files.length}장${r.export_dir ? ` · 보낸 곳 ${esc(r.export_dir)}` : ""}` : pl.saved ? "저장됨 · 아직 그리지 않음" : "자료로 만든 뼈대입니다 — 글을 써 넣고 저장하세요"}</span>
      </div>
      <p class="tiny">글이 빈 '글'·'마무리' 카드는 그리지 않습니다. 인용 카드에는 서버가 원문으로 확인한 번역 인용이 크게 들어가고, 내가 쓴 본문은 그 아래 해설이 됩니다.</p>
      ${myImagesPanel()}
      <div class="cn-grid">${cards.map(cardTile).join("")}</div>
      <div class="cn-side">
        <div class="panel"><b>아래 설명 (캡션) — 내가 쓰는 글</b>
          <textarea data-m="caption" rows="7" placeholder="인스타 게시물 아래에 붙일 글">${esc(meta.caption)}</textarea>
          <label class="tiny">해시태그 <input type="text" data-m="hashtags" value="${esc(meta.hashtags)}" placeholder="#영화 #책 …" style="width:100%"></label>
          ${r?.caption && !dirty ? `<div class="row" style="margin-top:6px"><b class="tiny">붙여 넣을 캡션 (캡션 + 배경음악 + 해시태그 + 그림 출처)</b>
            <button type="button" class="mini" data-cn="copycap" style="margin-left:auto">복사</button></div>
            <pre class="cn-cap" id="cn-cap">${esc(r.caption)}</pre>` : `<p class="tiny">카드를 그리면 배경음악 줄·해시태그·그림 출처가 붙은 완성 캡션이 여기에 나옵니다.</p>`}</div>
        <div class="panel"><b>음악</b>
          ${music ? `<p style="margin:4px 0"><b>${esc(music.artist)} 「${esc(music.title)}」</b>
            ${music.youtube_url ? `<a class="tiny" href="${esc(music.youtube_url)}" target="_blank" rel="noopener">유튜브로 듣기</a>` : ""}</p>
            <div class="row" style="gap:6px"><code class="cn-code">${esc(music.search)}</code><button type="button" class="mini" data-cn="copymusic">검색어 복사</button></div>
            <ol class="tiny cn-steps">${(music.steps ?? ["휴대폰 인스타그램 앱 → + → 게시물 → 카드 그림 여러 장 선택(1번부터 차례로)",
              "다음 → 아래 '음악 추가'(♪) → 검색에 이 곡 이름 입력", "들려줄 구간을 고르고 완료 → 캡션 붙여 넣기 → 공유",
              "인스타 음악 목록에 이 곡이 없으면 대안곡으로, 또는 음악 없이"]).map(x => `<li>${esc(x)}</li>`).join("")}</ol>`
            : `<p class="tiny">확인된 배경음악이 없습니다 — 자료 화면에서 '음악·이미지 다시'를 눌러 주세요.</p>`}
          <p class="tiny">인스타그램의 음악은 앱 안의 허가된 음원 목록에서만 붙일 수 있습니다(웹·공식 게시 API 에는 음악 넣기가 없고,
            다른 곳의 음원을 영상에 넣으면 저작권으로 막힙니다). 그래서 그림·캡션은 여기서 만들고, 음악은 올릴 때 앱에서 고릅니다.</p></div>
        <div class="panel"><b>올리는 법</b>
          <ol class="tiny cn-steps">
            <li>${st.drive ? `'구글 드라이브 폴더로 보내기' → 휴대폰 구글 드라이브 앱의 <b>orchestra_cards</b> 폴더에서 그림을 모두 골라 '기기에 저장'`
                           : `'그림 모두 받기 (zip)'를 받아 휴대폰으로 옮기기(카카오톡 나에게 보내기·메일 등) — 구글 드라이브 데스크톱 앱이 깔려 있으면 '드라이브 폴더로 보내기'가 생깁니다`}</li>
            <li>인스타 앱 → + → 게시물 → 여러 장 선택 → card_01 부터 차례로</li>
            <li>음악 추가(위 안내) → 다음 → 캡션 붙여 넣기 → 공유</li>
            <li>컴퓨터의 instagram.com 에서도 여러 장 올릴 수 있지만, 음악은 넣을 수 없습니다</li></ol>
          <p class="tiny">영화 포스터·장면·책·앨범 표지·인물 사진은 저작물입니다. 출처 줄을 남겨 두고, 올리기 전에 쓸 수 있는 범위인지 확인하세요.</p></div>
      </div>`;
  }

  function settingsNow() {
    return { cards: cards.map(c => {
               const o = { tpl: c.tpl, head: c.head ?? "", body: c.body ?? "", spoiler: !!c.spoiler };
               if (c.img !== null && c.img !== undefined && c.img !== "") o.img = c.img === "없음" ? "없음" : Number(c.img);
               if (c.link !== null && c.link !== undefined && c.link !== "") o.link = Number(c.link);
               if (c.pos) o.pos = c.pos;
               if (c.dim != null) o.dim = Number(c.dim);
               if (c.hint) o.hint = c.hint;
               for (const k of ["font", "size", "head_size", "body_size", "align", "color", ...SLOT_KEYS]) if (c[k]) o[k] = c[k];
               return o; }),
             caption: meta.caption, hashtags: meta.hashtags, handle: meta.handle.trim(), credits: meta.credits, font: meta.font || null };
  }

  function say(t) { const m = document.getElementById("cn-msg"); if (m) m.textContent = t; }
  function touch() { if (!dirty) { dirty = true; say("고친 것이 아직 저장되지 않았습니다"); } }

  async function copy(text, what) {
    try { await navigator.clipboard.writeText(text); say(`${what} 복사함`); }
    catch { const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
            document.execCommand("copy"); ta.remove(); say(`${what} 복사함`); }
  }

  async function onClick(e) {
    const t = e.target;
    if (t.id === "cn-overlay") return close();
    const b = t.closest("[data-cn]");
    if (!b) return;
    const what = b.dataset.cn, i = Number(b.dataset.i);
    if (what === "close") return close();
    if (what === "copycap") return copy(document.getElementById("cn-cap").textContent, "캡션");
    if (what === "copymusic") return copy(b.previousElementSibling.textContent, "음악 검색어");
    if (["up", "down", "dup", "del"].includes(what)) for (const k of Object.keys(shots)) { URL.revokeObjectURL(shots[k]); delete shots[k]; }
    if (what === "up" && i > 0) { [cards[i - 1], cards[i]] = [cards[i], cards[i - 1]]; dirty = true; return draw(); }
    if (what === "down" && i < cards.length - 1) { [cards[i + 1], cards[i]] = [cards[i], cards[i + 1]]; dirty = true; return draw(); }
    if (what === "dup") { cards.splice(i + 1, 0, { tpl: "글", head: "", body: "", img: cards[i].img ?? null }); dirty = true; return draw(); }
    if (what === "del") {
      if ((cards[i].head || cards[i].body) && !window.confirm(`${i + 1}번 카드를 뺄까요? (쓴 글도 사라짐)`)) return;
      cards.splice(i, 1); dirty = true; return draw();
    }
    if (what === "add") { cards.push({ tpl: (st.plan.images ?? []).some(m => m.kind === "내 이미지") ? "사진 글" : "글", head: "", body: "", img: null }); dirty = true; return draw(); }
    if (what === "usebg") { cards.push({ tpl: "사진 글", head: "", body: "", img: Number(b.dataset.n) }); dirty = true; draw();
      document.querySelector(".cn-grid .cn-tile:last-child")?.scrollIntoView({ behavior: "smooth", block: "center" }); return; }
    if (what === "unmine") {
      if (!window.confirm("이 그림을 자료에서 뺄까요? (이 그림을 배경으로 쓰던 카드는 '자동'으로 바뀝니다)")) return;
      try { await saveQuiet(); take(await api(`${BASE}/${fid}/myimages/${b.dataset.n}`, { method: "DELETE" }).then(() => api(`${BASE}/${fid}/cards`))); draw(); say("뺐습니다"); }
      catch (err) { say(err.message); }
      return;
    }
    if (what === "preview") {
      const i2 = Number(b.dataset.i);
      b.disabled = true; b.textContent = "그리는 중…";
      try {
        const res = await fetch(`${BASE}/${fid}/cards/preview`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ card: settingsNow().cards[i2], n: i2, total: cards.length, settings: { handle: meta.handle, credits: meta.credits, font: meta.font || null } }) });
        if (!res.ok) { const j = await res.json().catch(() => null); throw new Error(j?.detail ?? `오류 ${res.status}`); }
        if (shots[i2]) URL.revokeObjectURL(shots[i2]);
        shots[i2] = URL.createObjectURL(await res.blob());
        draw();
      } catch (err) { say(err.message); b.disabled = false; b.textContent = "이 카드만 미리 보기"; }
      return;
    }
    if (what === "skeleton") {
      if (!window.confirm("카드를 모두 지우고 자료로 뼈대를 다시 만들까요? (쓴 글이 사라짐)")) return;
      try { take(await api(`${BASE}/${fid}/cards`, { method: "PUT", body: { settings: { cards: [] } } })); dirty = false; draw(); say("뼈대를 다시 만들었습니다"); }
      catch (err) { say(err.message); }
      return;
    }
    if (what === "save") {
      try { take(await api(`${BASE}/${fid}/cards`, { method: "PUT", body: { settings: settingsNow() } })); dirty = false; draw(); say("저장함"); }
      catch (err) { say(err.message); }
      return;
    }
    if (what === "render") {
      busy = true; draw(); say("그리는 중 — 처음엔 원본 그림을 받느라 30초쯤 걸릴 수 있습니다");
      try {
        const r = await api(`${BASE}/${fid}/cards/render`, { method: "POST", body: { settings: settingsNow() } });
        stamp = Date.now(); dirty = false;
        busy = false; await reload(); say(`${r.files.length}장 그림 · 캡션 채움`);
      } catch (err) { busy = false; draw(); say(err.message); }
      return;
    }
    if (what === "export") {
      say("보내는 중…");
      try { const r = await api(`${BASE}/${fid}/cards/export`, { method: "POST" });
            await reload(); say(`${r.files}장을 ${r.dir} 에 보냄${r.drive ? " — 휴대폰 구글 드라이브 앱에서 보입니다(동기화에 잠깐 걸림)" : ""}${r.opened ? " · 탐색기 창을 열었습니다" : ""}`); }
      catch (err) { say(err.message); }
    }
  }

  function setCard(t) {
    const i = Number(t.dataset.i), k = t.dataset.k, c = cards[i];
    if (!c) return false;
    if (k === "spoiler") c.spoiler = t.checked;
    else if (k === "dim") { c.dim = Number(t.value); if (t.nextElementSibling) t.nextElementSibling.textContent = Math.round(t.value * 100) + "%"; }
    else if (k === "img") c.img = t.value === "" ? null : (t.value === "없음" ? "없음" : Number(t.value));
    else if (k === "link") c.link = t.value === "" ? null : Number(t.value);
    else if (k === "pos") c.pos = t.value || null;
    else if (["font", "size", "head_size", "body_size", "align", "color"].includes(k)) { c[k] = t.value || null; touch(); return k === "font"; }
    else c[k] = t.value;
    touch();
    return k === "tpl" || k === "link";   // 틀·인용 작품이 바뀌면 칸 모양이 달라지므로 다시 그림
  }

  async function saveQuiet() {   // 올리기 전에 지금까지 쓴 카드를 저장 (다시 불러와도 글이 남게)
    if (!dirty) return;
    take(await api(`${BASE}/${fid}/cards`, { method: "PUT", body: { settings: settingsNow() } }));
    dirty = false;
  }

  const readB64 = (file) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(new Error("파일을 읽지 못했습니다")); r.readAsDataURL(file); });

  async function upload(input) {
    const kind = input.dataset.cnUp, files = [...input.files];
    input.value = "";
    if (!files.length) return;
    const msg = (t) => { const m = document.getElementById("cn-upmsg"); if (m) m.textContent = t; say(t); };
    try {
      await saveQuiet();
      if (kind === "font") {
        msg(`글꼴 올리는 중… ${files[0].name}`);
        const r = await api("/api/references/cardfonts", { method: "POST", body: { name: files[0].name, data: await readB64(files[0]) } });
        take(await api(`${BASE}/${fid}/cards`)); draw(); say(`글꼴을 올렸습니다 — ${r.added}`);
        return;
      }
      const errs = [];
      for (const [k, f] of files.entries()) {   // 한 장씩 (큰 사진도 끊기지 않게)
        msg(`그림 올리는 중… ${k + 1}/${files.length} ${f.name}`);
        if (f.size > 25 * 1024 * 1024) { errs.push(`${f.name}: 25MB 를 넘습니다`); continue; }
        const r = await api(`${BASE}/${fid}/myimages`, { method: "POST", body: { files: [{ name: f.name, data: await readB64(f) }] } });
        errs.push(...(r.errors ?? []));
      }
      take(await api(`${BASE}/${fid}/cards`)); draw();
      say(`${files.length - errs.length}장 올림${errs.length ? " · 안 된 것: " + errs.join(" / ") : ""}`);
    } catch (err) { say(err.message); }
  }

  function onChange(e) {
    const t = e.target;
    if (t.dataset.cnUp) { upload(t); return; }
    if (t.dataset.mycredit !== undefined) {
      api(`${BASE}/${fid}/myimages/${t.dataset.mycredit}`, { method: "PATCH", body: { credit: t.value } }).then(() => say("출처를 적었습니다")).catch(err => say(err.message));
      return;
    }
    if (t.dataset.k && t.dataset.i !== undefined) { if (setCard(t)) draw(); return; }
    if (t.dataset.m) { meta[t.dataset.m] = t.type === "checkbox" ? t.checked : t.value; touch(); if (t.dataset.m === "font") draw(); }
  }

  function onInput(e) {
    const t = e.target;
    if (t.dataset.k && t.dataset.i !== undefined && ["head", "body", "dim", ...SLOT_KEYS].includes(t.dataset.k)) { setCard(t); return; }
    if (t.dataset.m && t.type !== "checkbox") { meta[t.dataset.m] = t.value; touch(); }
  }

  document.addEventListener("open-cardnews", (e) => open(Number(e.detail)));
})();
