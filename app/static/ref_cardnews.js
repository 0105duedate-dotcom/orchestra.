// 카드뉴스 작업대 (v31, 병철 요청 2026-10-14 '레퍼런스 칸에서 실제로 인스타그램 카드뉴스를 만들도록 — 이미지, 이미지 위의 글,
// 하단의 설명, 음악 삽입까지. 안 되면 복사나 약간의 수정으로 간단하게 업로드할 수 있을 정도로').
// 영화 게시물의 초고(카드 '---')를 노트북 서버가 1080×1350 그림으로 그린다(cardnews.py). 여기서 카드마다 틀·배경·글 위치·어둡게·글을 고치고
// 다시 그린 뒤, 캡션 복사 · 그림 내려받기(zip) · 구글 드라이브 폴더로 보내기 → 휴대폰 인스타 앱에서 여러 장 올리고 '음악 추가'.
// 영화 게시물 목록은 몇 초마다 새로 그려지므로, 고치는 칸이 지워지지 않게 따로 띄운 창(오버레이)으로 만든다.
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/references/filmposts";
  let fid = null, st = null, edits = [], busy = false, stamp = Date.now(), capDraft = null;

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

  function close() { const el = shell(); el.hidden = true; document.body.classList.remove("cn-lock"); fid = null; }

  async function open(id) {
    fid = id; capDraft = null;
    const el = shell();
    el.hidden = false;
    document.body.classList.add("cn-lock");
    document.getElementById("cn-body").innerHTML = `<p class="tiny">불러오는 중…</p>`;
    await reload();
  }

  async function reload() {
    try {
      st = await api(`${BASE}/${fid}/cards`);
    } catch (e) {
      document.getElementById("cn-body").innerHTML = `<p class="error">${esc(e.message)}</p><button type="button" class="mini" data-cn="close">닫기</button>`;
      return;
    }
    const saved = st.settings?.cards ?? [];
    edits = (st.plan?.cards ?? []).map((c, i) => ({ ...(saved[i] ?? {}) }));
    draw();
  }

  const opt = (v, label, cur) => `<option value="${esc(String(v))}"${String(cur) === String(v) ? " selected" : ""}>${esc(label)}</option>`;

  function cardTile(c, i) {
    const e = edits[i] ?? {}, pl = st.plan, r = st.rendered;
    const imgs = pl.images ?? [];
    const has = r && (r.files ?? [])[i] && r.version === pl.version;
    const tpl = e.tpl ?? "자동", img = e.img ?? "자동", pos = e.pos ?? "자동";
    const dim = e.dim ?? "";
    const imgName = (n) => { const m = imgs[n]; return m ? `${m.kind} · ${(m.title ?? "").slice(0, 28)}` : "?"; };
    return `<div class="cn-tile">
      <div class="cn-shot">${has ? `<a href="${BASE}/${fid}/cards/file/${r.files[i]}?t=${stamp}" target="_blank" rel="noopener">
          <img src="${BASE}/${fid}/cards/file/${r.files[i]}?t=${stamp}" alt="카드 ${i + 1}" loading="lazy"></a>`
        : `<div class="cn-empty">${i + 1}<br><span class="tiny">아직 안 그림</span></div>`}</div>
      <div class="cn-ctl">
        <div class="row" style="gap:6px;flex-wrap:wrap">
          <b>${i + 1}</b><span class="tiny">${esc(c.auto_tpl)}${c.spoiler ? " · 스포일러" : ""}${c.book ? ` · 『${esc(c.book)}』` : ""}</span>
          ${has ? `<a class="mini" href="${BASE}/${fid}/cards/file/${r.files[i]}?dl=1" download>받기</a>` : ""}
        </div>
        <label class="tiny">틀 <select data-k="tpl" data-i="${i}">${["자동", ...pl.templates.filter(t => t !== "자동")].map(t => opt(t, t === "자동" ? `자동 (${c.auto_tpl})` : t, tpl)).join("")}</select></label>
        <label class="tiny">배경 <select data-k="img" data-i="${i}">
          ${opt("자동", `자동 (${c.auto_img == null ? "없음" : imgName(c.auto_img)})`, img)}${imgs.map(m => opt(m.n, imgName(m.n), img)).join("")}${opt("없음", "그림 없이 (어두운 바탕)", img)}</select></label>
        <label class="tiny">글 위치 <select data-k="pos" data-i="${i}">${["자동", ...pl.positions].map(p => opt(p, p, pos)).join("")}</select></label>
        <label class="tiny">어둡게 <input type="range" min="0" max="0.85" step="0.05" value="${dim === "" ? 0.35 : dim}" data-k="dim" data-i="${i}">
          <span>${dim === "" ? "자동" : Math.round(dim * 100) + "%"}</span></label>
        <details${e.head || e.body != null ? " open" : ""}><summary class="tiny">글 고치기</summary>
          <input type="text" data-k="head" data-i="${i}" value="${esc(e.head ?? c.head)}" maxlength="120">
          <textarea rows="5" data-k="body" data-i="${i}">${esc(e.body ?? c.body)}</textarea>
          <button type="button" class="mini" data-cn="reset" data-i="${i}">초고 글로 되돌리기</button>
        </details>
      </div></div>`;
  }

  function draw() {
    const pl = st.plan;
    const body = document.getElementById("cn-body");
    if (!pl) {
      body.innerHTML = `<div class="row"><b class="ptitle">카드뉴스</b><button type="button" class="mini" data-cn="close" style="margin-left:auto">닫기 (Esc)</button></div>
        <p class="error">${esc(st.plan_error ?? "초고가 없습니다")}</p>`;
      return;
    }
    const r = st.rendered, s = st.settings ?? {};
    const fresh = r && r.version === pl.version;
    const music = (r?.music) ?? (pl.music ? { title: pl.music.title, artist: pl.music.artist, search: `${pl.music.title} ${pl.music.artist ?? ""}`, youtube_url: pl.music.youtube_url } : null);
    const cap = capDraft ?? (r?.caption ?? "");
    body.innerHTML = `
      <div class="row cn-top" style="gap:8px;flex-wrap:wrap">
        <b class="ptitle">카드뉴스 — ${esc(pl.film)}</b>
        <span class="tiny">초고 <select data-cn-set="version">${pl.versions.map(v => opt(v.n, `${v.n}판 · ${v.author === "byeong" ? "내가 고친 판" : v.author.replace(/^ai:/, "")}`, s.version ?? pl.version)).join("")}</select></span>
        <span class="tiny">계정 표시 <input type="text" data-cn-set="handle" value="${esc(s.handle ?? "")}" placeholder="@계정 (비우면 '영화 · 책 · 음악')" maxlength="40" style="width:170px"></span>
        <label class="tiny"><input type="checkbox" data-cn-set="credits"${s.credits === false ? "" : " checked"}> 그림 출처 표시</label>
        <button type="button" class="mini" data-cn="close" style="margin-left:auto">닫기 (Esc)</button>
      </div>
      <div class="row" style="gap:8px;flex-wrap:wrap;margin:8px 0">
        <button type="button" class="send" data-cn="render"${busy ? " disabled" : ""}>${busy ? "그리는 중…" : r ? "고친 대로 다시 그리기" : "카드 그리기"}</button>
        ${fresh ? `<a class="mini" href="${BASE}/${fid}/cards/file/cards.zip?dl=1" download>그림 모두 받기 (zip)</a>
          <button type="button" class="mini" data-cn="export">${st.drive ? "구글 드라이브 폴더로 보내기" : "폴더로 내보내기"}</button>` : ""}
        <span class="tiny" id="cn-msg">${r ? `마지막으로 그린 때 ${esc(r.at)} · ${esc(String(r.version))}판${r.version !== pl.version ? " (지금 고른 판과 다름 — 다시 그리세요)" : ""}${r.export_dir ? ` · 보낸 곳 ${esc(r.export_dir)}` : ""}` : "아직 그리지 않았습니다"}</span>
      </div>
      <div class="cn-grid">${pl.cards.map(cardTile).join("")}</div>
      <div class="cn-side">
        <div class="panel"><div class="row"><b>아래 설명 (캡션)</b>
          <button type="button" class="mini" data-cn="copycap" style="margin-left:auto"${cap ? "" : " disabled"}>복사</button></div>
          <textarea id="cn-cap" rows="9" placeholder="카드를 그리면 캡션·배경음악·해시태그·그림 출처가 여기에 채워집니다">${esc(cap)}</textarea>
          <p class="tiny">여기서 고친 글은 복사에만 쓰입니다(초고는 그대로). 초고의 캡션을 바꾸려면 초고 화면에서.</p></div>
        <div class="panel"><b>음악</b>
          ${music ? `<p style="margin:4px 0"><b>${esc(music.artist)} 「${esc(music.title)}」</b>
            ${music.youtube_url ? `<a class="tiny" href="${esc(music.youtube_url)}" target="_blank" rel="noopener">유튜브로 듣기</a>` : ""}</p>
            <div class="row" style="gap:6px"><code class="cn-code">${esc(music.search)}</code><button type="button" class="mini" data-cn="copymusic">검색어 복사</button></div>
            <ol class="tiny cn-steps">${(music.steps ?? ["휴대폰 인스타그램 앱 → + → 게시물 → 카드 그림 여러 장 선택(1번부터 차례로)",
              "다음 → 아래 '음악 추가'(♪) → 검색에 이 곡 이름 입력", "들려줄 구간을 고르고 완료 → 캡션 붙여 넣기 → 공유",
              "인스타 음악 목록에 이 곡이 없으면 대안곡으로, 또는 음악 없이"]).map(x => `<li>${esc(x)}</li>`).join("")}</ol>`
            : `<p class="tiny">확인된 배경음악이 없습니다 — 영화 게시물에서 '음악·이미지 다시'를 눌러 주세요.</p>`}
          <p class="tiny">인스타그램의 음악은 앱 안의 허가된 음원 목록에서만 붙일 수 있습니다(웹·공식 게시 API 에는 음악 넣기가 없고,
            다른 곳의 음원을 영상에 넣으면 저작권으로 막힙니다). 그래서 그림·캡션은 여기서 만들고, 음악은 올릴 때 앱에서 고릅니다.</p></div>
        <div class="panel"><b>올리는 법</b>
          <ol class="tiny cn-steps">
            <li>${st.drive ? `'구글 드라이브 폴더로 보내기' → 휴대폰 구글 드라이브 앱의 <b>orchestra_cards</b> 폴더에서 그림을 모두 골라 '기기에 저장'`
                           : `'그림 모두 받기 (zip)'를 받아 휴대폰으로 옮기기(카카오톡 나에게 보내기·메일 등) — 구글 드라이브 데스크톱 앱이 깔려 있으면 '드라이브 폴더로 보내기'가 생깁니다`}</li>
            <li>인스타 앱 → + → 게시물 → 여러 장 선택 → card_01 부터 차례로</li>
            <li>음악 추가(위 안내) → 다음 → 캡션 붙여 넣기 → 공유</li>
            <li>컴퓨터의 instagram.com 에서도 여러 장 올릴 수 있지만, 음악은 넣을 수 없습니다</li></ol>
          <p class="tiny">영화 포스터·장면·책·앨범 표지는 저작물입니다. 출처 줄을 남겨 두고, 올리기 전에 쓸 수 있는 범위인지 확인하세요.</p></div>
      </div>`;
  }

  function collectEdits() {
    const pl = st.plan;
    return edits.map((e, i) => {
      const c = pl.cards[i], o = {};
      if (e.tpl && e.tpl !== "자동") o.tpl = e.tpl;
      if (e.img !== undefined && e.img !== "자동") o.img = e.img === "없음" ? "없음" : Number(e.img);
      if (e.pos && e.pos !== "자동") o.pos = e.pos;
      if (e.dim !== undefined && e.dim !== "") o.dim = Number(e.dim);
      if (e.head != null && e.head.trim() !== c.head) o.head = e.head.trim();
      if (e.body != null && e.body.trim() !== c.body) o.body = e.body.trim();
      return o;
    });
  }

  function settingsNow() {
    const box = document.getElementById("cn-body");
    const v = box.querySelector("[data-cn-set=version]")?.value;
    return { version: v ? Number(v) : null, handle: box.querySelector("[data-cn-set=handle]")?.value.trim() ?? "",
             credits: box.querySelector("[data-cn-set=credits]")?.checked ?? true, cards: collectEdits() };
  }

  function say(t) { const m = document.getElementById("cn-msg"); if (m) m.textContent = t; }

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
    const what = b.dataset.cn;
    if (what === "close") return close();
    if (what === "reset") { const i = Number(b.dataset.i); delete edits[i].head; delete edits[i].body; return draw(); }
    if (what === "copycap") return copy(document.getElementById("cn-cap").value, "캡션");
    if (what === "copymusic") return copy(b.previousElementSibling.textContent, "음악 검색어");
    if (what === "render") {
      busy = true; draw(); say("그리는 중 — 처음엔 원본 그림을 받느라 30초쯤 걸릴 수 있습니다");
      try {
        const r = await api(`${BASE}/${fid}/cards/render`, { method: "POST", body: { settings: settingsNow() } });
        stamp = Date.now(); capDraft = null;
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

  function onChange(e) {
    const t = e.target;
    if (t.dataset.k && t.dataset.i !== undefined) {
      const i = Number(t.dataset.i);
      edits[i] = edits[i] ?? {};
      edits[i][t.dataset.k] = t.value;
      if (t.dataset.k === "dim" && t.nextElementSibling) t.nextElementSibling.textContent = Math.round(t.value * 100) + "%";
      return;
    }
    if (t.dataset.cnSet === "version") {   // 다른 판을 고르면 그 판의 카드로 다시 계획
      api(`${BASE}/${fid}/cards`, { method: "PUT", body: { settings: { version: Number(t.value), cards: [] } } })
        .then(r => { st = r; edits = (st.plan?.cards ?? []).map(() => ({})); draw(); }).catch(err => say(err.message));
    }
  }

  function onInput(e) {
    const t = e.target;
    if (t.id === "cn-cap") { capDraft = t.value; return; }
    if ((t.dataset.k === "head" || t.dataset.k === "body") && t.dataset.i !== undefined) {
      const i = Number(t.dataset.i);
      edits[i] = edits[i] ?? {};
      edits[i][t.dataset.k] = t.value;
    }
    if (t.dataset.k === "dim" && t.nextElementSibling) t.nextElementSibling.textContent = Math.round(t.value * 100) + "%";
  }

  document.addEventListener("open-cardnews", (e) => open(Number(e.detail)));
})();
