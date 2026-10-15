// 릴스 작업대 (v32.5, 병철 요청 2026-10-15 '릴스도 만들 수 있도록 영화를 대표할 짧은 영상도 준비해줘').
// 재료 = 그 자료의 공식 예고편·곡 영상. Gemini 가 예고편을 직접 보고 대표 구간(5~15초)을 고르면, 유튜브 미리 보기로 확인하고
// 시작·끝을 고쳐 [릴스 만들기] → 노트북 서버가 그 구간만 받아 세로 1080×1920 영상으로(흐린 배경 위 원래 비율 또는 꽉 채우기) +
// 상단·중단·하단 글(카드뉴스와 같은 글꼴·크기·정렬·색) + 출처 줄. 소리는 끄면 인스타 앱에서 음악을 붙이기 좋음.
// 목록 화면은 몇 초마다 다시 그려지므로 따로 띄운 창(오버레이)으로 — 카드뉴스 작업대와 같은 모양(ref_cardnews.css 의 cn-* 를 같이 씀).
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/references/filmposts";
  const SIZES = ["아주 작게", "작게", "조금 작게", "보통", "조금 크게", "크게", "아주 크게", "가장 크게"];
  const SLOTS = [["top", "상단"], ["mid", "중단"], ["bot", "하단"]];
  let fid = null, data = null, fonts = [], sel = null, form = {}, timer = null, msg = "";

  async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) { const d = body?.detail; throw new Error(typeof d === "string" ? d : d?.message ?? `오류 ${res.status}`); }
    return body;
  }

  const fmt = (s) => { s = Number(s) || 0; const m = Math.floor(s / 60), r = s - m * 60; return `${m}:${r < 10 ? "0" : ""}${(Math.round(r * 10) / 10).toString()}`; };
  const toSec = (t) => String(t ?? "").trim().split(":").reduce((a, x) => a * 60 + Number(x || 0), 0);
  const opt = (v, label, cur) => `<option value="${esc(String(v))}"${String(cur ?? "") === String(v) ? " selected" : ""}>${esc(label)}</option>`;

  function shell() {
    let el = document.getElementById("rl-overlay");
    if (el) return el;
    el = document.createElement("div");
    el.id = "rl-overlay";
    el.className = "cn-overlay";
    el.hidden = true;
    el.innerHTML = `<div class="cn-box" role="dialog" aria-label="릴스 작업대"><div id="rl-body"></div></div>`;
    document.body.appendChild(el);
    el.addEventListener("click", onClick);
    el.addEventListener("input", onInput);
    el.addEventListener("change", onInput);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !el.hidden) close(); });
    return el;
  }

  function close() { const el = shell(); el.hidden = true; document.body.classList.remove("cn-lock"); fid = null; clearTimeout(timer); }

  async function open(id) {
    fid = id; sel = null; msg = "";
    form = { mode: "전체", mute: true, fade: true, credit: true, band: true, speed: "1", start: "", end: "" };
    const el = shell();
    el.hidden = false;
    document.body.classList.add("cn-lock");
    document.getElementById("rl-body").innerHTML = `<p class="tiny">불러오는 중…</p>`;
    fonts = await api("/api/references/cardfonts").catch(() => []);
    await reload();
  }

  async function reload() {
    if (!fid) return;
    try { data = await api(`${BASE}/${fid}/reels`); }
    catch (e) { document.getElementById("rl-body").innerHTML = `<p class="error">${esc(e.message)}</p><button type="button" class="mini" data-rl="close">닫기</button>`; return; }
    if (!sel && data.sources.length) sel = data.sources[0].video_id;
    draw();
    clearTimeout(timer);
    const busy = data.reels.some(r => r.state === "대기" || r.state === "만드는 중") || data.sources.some(s => s.hints?.state === "찾는 중");
    if (busy) timer = setTimeout(reload, 4000);
  }

  function source(s) {
    const h = s.hints ?? {};
    const on = s.video_id === sel;
    return `<div class="rl-src${on ? " on" : ""}">
      <img src="${esc(s.thumb)}" alt="" loading="lazy" data-rl="pick" data-v="${esc(s.video_id)}">
      <div class="rl-srcbody">
        <div><b>${esc(s.title)}</b> <span class="tiny">${esc([s.channel, s.kind, s.minutes ? `${s.minutes}분` : ""].filter(Boolean).join(" · "))}</span></div>
        <div class="row" style="gap:6px;flex-wrap:wrap;margin-top:4px">
          <button type="button" class="mini" data-rl="pick" data-v="${esc(s.video_id)}">${on ? "고름" : "이 영상으로"}</button>
          <button type="button" class="mini" data-rl="hint" data-v="${esc(s.video_id)}"${h.state === "찾는 중" ? " disabled" : ""}>${h.state === "찾는 중" ? "Gemini 가 보는 중… (1~2분)" : h.hints?.length ? "대표 장면 다시 찾기" : "대표 장면 찾기 (Gemini 가 영상을 봄)"}</button>
          <a class="mini" href="${esc(s.url)}" target="_blank" rel="noopener">유튜브에서 보기</a>
        </div>
        ${h.state === "실패" ? `<div class="tiny error">${esc(h.error ?? "")}</div>` : ""}
        ${(h.hints ?? []).length ? `<ol class="rl-hints">${h.hints.map(x => `<li>
            <b>${fmt(x.start)}–${fmt(x.end)}</b> <span class="tiny">(${Math.round(x.end - x.start)}초${x.spoiler ? " · 스포일러" : ""}${x.mood ? " · " + esc(x.mood) : ""})</span>
            <div>${esc(x.what)}</div><div class="tiny">${esc(x.why)}</div>
            <button type="button" class="mini" data-rl="use" data-v="${esc(s.video_id)}" data-a="${x.start}" data-b="${x.end}">이 구간으로</button></li>`).join("")}</ol>` : ""}
      </div></div>`;
  }

  function preview() {
    if (!sel) return `<p class="tiny">위에서 영상을 고르세요.</p>`;
    const a = Math.floor(toSec(form.start)), b = Math.ceil(toSec(form.end));
    const q = new URLSearchParams({ rel: "0", modestbranding: "1", playsinline: "1" });
    if (form.start) q.set("start", String(a));
    if (form.end && b > a) q.set("end", String(b));
    return `<div class="rl-pv"><iframe src="https://www.youtube-nocookie.com/embed/${encodeURIComponent(sel)}?${q}" title="구간 미리 보기"
      allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen></iframe></div>
      <p class="tiny">미리 보기는 유튜브 화면(가로)입니다. 시작·끝을 바꾸면 그 구간부터 다시 재생됩니다.</p>`;
  }

  function editor() {
    const fontOpts = `${opt("", "기본 고딕", form.font)}${opt("명조", "기본 명조", form.font)}` + fonts.map(f => opt(f.id, f.name + (f.mine ? " (내 글꼴)" : ""), form.font)).join("");
    const dur = form.start !== "" && form.end !== "" ? toSec(form.end) - toSec(form.start) : null;
    return `<div class="panel rl-edit">
      <div class="row" style="gap:8px;flex-wrap:wrap;align-items:flex-end">
        <label class="tiny">시작 <input type="text" data-f="start" value="${esc(form.start)}" placeholder="0:42" style="width:80px"></label>
        <label class="tiny">끝 <input type="text" data-f="end" value="${esc(form.end)}" placeholder="0:51" style="width:80px"></label>
        <span class="tiny" id="rl-dur">${dur != null ? (dur > 0 ? `${Math.round(dur * 10) / 10}초` : "끝이 시작보다 뒤여야 합니다") : `최대 ${data.max_sec}초`}</span>
        <label class="tiny">화면 <select data-f="mode">${opt("전체", "전체 보이기 (흐린 배경 + 원래 비율)", form.mode)}${opt("꽉", "꽉 채우기 (가운데 자르기)", form.mode)}</select></label>
        <label class="tiny">빠르기 <select data-f="speed">${["0.5", "0.75", "1", "1.25", "1.5"].map(x => opt(x, x === "1" ? "보통" : `${x}배`, form.speed)).join("")}</select></label>
        <label class="tiny"><input type="checkbox" data-f="mute"${form.mute ? " checked" : ""}> 소리 끄기 (인스타 앱에서 음악 붙임)</label>
        <label class="tiny"><input type="checkbox" data-f="fade"${form.fade ? " checked" : ""}> 서서히 나타나고 사라지기</label>
        <label class="tiny"><input type="checkbox" data-f="credit"${form.credit ? " checked" : ""}> 아래 출처 줄</label>
      </div>
      ${preview()}
      <div class="rl-text"><b class="tiny">영상 위 글</b> <span class="tiny">— 칸을 비우면 그 자리는 비고, 모두 비우면 영상만. 인스타 화면의 위·아래 버튼 자리는 피해서 얹습니다.</span>
        ${SLOTS.map(([e, n]) => `<div class="cn-slot"><span class="tiny cn-slotname">${n}</span>
          <input type="text" data-f="${e}_head" value="${esc(form[`${e}_head`] ?? "")}" placeholder="${n} 머리글" maxlength="160">
          <textarea rows="2" data-f="${e}_body" placeholder="${n} 본문">${esc(form[`${e}_body`] ?? "")}</textarea></div>`).join("")}
        <div class="row" style="gap:8px;flex-wrap:wrap;margin-top:6px">
          <label class="tiny">글꼴 <select data-f="font">${fontOpts}</select></label>
          <label class="tiny">머리글 크기 <select data-f="head_size">${opt("", "기본", form.head_size)}${SIZES.map(x => opt(x, x, form.head_size)).join("")}</select></label>
          <label class="tiny">본문 크기 <select data-f="body_size">${opt("", "기본", form.body_size)}${SIZES.map(x => opt(x, x, form.body_size)).join("")}</select></label>
          <label class="tiny">정렬 <select data-f="align">${["가운데", "왼쪽", "오른쪽"].map(x => opt(x, x, form.align ?? "가운데")).join("")}</select></label>
          <label class="tiny">색 <select data-f="color">${["흰색", "노랑", "검정"].map(x => opt(x, x, form.color ?? "흰색")).join("")}</select></label>
          <label class="tiny"><input type="checkbox" data-f="band"${form.band ? " checked" : ""}> 글 뒤를 살짝 어둡게</label>
        </div></div>
      <div class="row" style="gap:8px;margin-top:8px"><button type="button" class="send" data-rl="make"${sel ? "" : " disabled"}>릴스 만들기</button>
        <span class="tiny">노트북이 그 구간만 받아 세로 영상으로 만듭니다 (보통 20초~1분).</span></div>
    </div>`;
  }

  function reel(r) {
    const o = r.opts ?? {};
    const text = SLOTS.map(([e]) => [o[`${e}_head`], o[`${e}_body`]].filter(Boolean).join(" ")).filter(Boolean).join(" / ");
    return `<div class="rl-reel">
      ${r.state === "완료" ? `<video src="${BASE}/${fid}/reels/${r.id}/file?t=${encodeURIComponent(r.done_at ?? "")}" controls playsinline preload="metadata"></video>`
        : `<div class="rl-wait">${r.state === "실패" ? "만들지 못함" : r.state === "만드는 중" ? "만드는 중…" : "기다리는 중…"}</div>`}
      <div class="tiny"><b>#${r.id}</b> ${esc(r.title ?? "")} · ${fmt(r.start_s)}–${fmt(r.end_s)} · ${o.mode === "꽉" ? "꽉 채우기" : "전체 보이기"}${o.mute ? " · 소리 끔" : ""}</div>
      ${text ? `<div class="tiny">글: ${esc(text.slice(0, 80))}</div>` : ""}
      ${r.state === "실패" ? `<div class="tiny error">${esc(r.error ?? "")}</div>` : ""}
      <div class="row" style="gap:6px;flex-wrap:wrap">
        ${r.state === "완료" ? `<a class="mini" href="${BASE}/${fid}/reels/${r.id}/file?dl=1" download>받기 (mp4)</a>` : ""}
        <button type="button" class="mini" data-rl="again" data-r="${r.id}">이 설정 불러오기</button>
        ${r.state === "실패" ? `<button type="button" class="mini" data-rl="retry" data-r="${r.id}">다시</button>` : ""}
        <button type="button" class="mini" data-rl="del" data-r="${r.id}">지우기</button></div></div>`;
  }

  function draw() {
    const body = document.getElementById("rl-body");
    if (!body || !data) return;
    const focus = document.activeElement?.dataset?.f, pos = document.activeElement?.selectionStart;
    body.innerHTML = `
      <div class="row cn-top" style="gap:8px;flex-wrap:wrap"><b class="ptitle">릴스 — 대표 장면 짧은 영상</b>
        <span class="tiny" id="rl-msg">${esc(msg)}</span>
        <button type="button" class="mini" data-rl="close" style="margin-left:auto">닫기 (Esc)</button></div>
      <div class="panel"><div class="row" style="gap:8px;flex-wrap:wrap"><b>재료 영상</b>
          <span class="tiny">이 자료의 공식 예고편·곡 영상입니다. 없으면 더 찾거나 유튜브 주소를 붙여 넣으세요.</span>
          <button type="button" class="mini" data-rl="find">예고편·영상 더 찾기</button>
          <input type="url" id="rl-url" placeholder="유튜브 주소 붙여 넣기" style="flex:1;min-width:200px">
          <button type="button" class="mini" data-rl="addurl">넣기</button></div>
        ${data.sources.length ? data.sources.map(source).join("") : `<p class="tiny">아직 재료 영상이 없습니다.</p>`}</div>
      ${editor()}
      <div class="panel"><b>만든 릴스</b>
        ${data.reels.length ? `<div class="rl-grid">${data.reels.map(reel).join("")}</div>` : `<p class="tiny">아직 없습니다.</p>`}
        <p class="tiny">예고편·뮤직비디오는 배급사·음반사 저작물입니다. 출처 줄을 남겨 두고, 올리기 전에 쓸 수 있는 범위인지 확인하세요.
          인스타 앱에서 릴스 → 이 영상 선택 → 음악 추가 → 공유.</p></div>`;
    if (focus) { const t = body.querySelector(`[data-f="${focus}"]`); if (t) { t.focus(); try { t.setSelectionRange(pos, pos); } catch { /* */ } } }
  }

  function say(t) { msg = t; const m = document.getElementById("rl-msg"); if (m) m.textContent = t; }

  async function onClick(e) {
    const t = e.target;
    if (t.id === "rl-overlay") return close();
    const b = t.closest("[data-rl]");
    if (!b) return;
    const what = b.dataset.rl;
    if (what === "close") return close();
    if (what === "pick") { sel = b.dataset.v; return draw(); }
    if (what === "use") { sel = b.dataset.v; form.start = fmt(b.dataset.a); form.end = fmt(b.dataset.b); return draw(); }
    try {
      if (what === "hint") { await api(`${BASE}/${fid}/reels/hints`, { method: "POST", body: { video_id: b.dataset.v } }); say("Gemini 가 영상을 보는 중 — 1~2분"); }
      if (what === "find") { say("유튜브에서 찾는 중…"); await api(`${BASE}/${fid}/reels/find`, { method: "POST" }); say("찾았습니다"); }
      if (what === "addurl") {
        const u = document.getElementById("rl-url").value.trim();
        if (!u) return;
        await api(`${BASE}/${fid}/reels/sources`, { method: "POST", body: { url: u } }); say("넣었습니다");
      }
      if (what === "make") {
        if (!form.start || !form.end) { say("시작과 끝을 적어 주세요 (예: 0:42, 0:51)"); return; }
        const o = { ...form, speed: Number(form.speed) || 1 };
        delete o.start; delete o.end;
        await api(`${BASE}/${fid}/reels`, { method: "POST", body: { video_id: sel, start: String(form.start), end: String(form.end), opts: o } });
        say("만드는 중 — 아래 '만든 릴스'에 나옵니다");
      }
      if (what === "again") {
        const r = data.reels.find(x => x.id === Number(b.dataset.r));
        if (r) { sel = r.video_id; form = { ...form, ...r.opts, speed: String(r.opts.speed ?? 1), start: fmt(r.start_s), end: fmt(r.end_s) }; return draw(); }
      }
      if (what === "retry") await api(`${BASE}/${fid}/reels/${b.dataset.r}/retry`, { method: "POST" });
      if (what === "del") { if (!confirm("이 릴스 영상을 지울까요?")) return; await api(`${BASE}/${fid}/reels/${b.dataset.r}`, { method: "DELETE" }); }
      await reload();
    } catch (err) { say(err.message); }
  }

  function onInput(e) {
    const t = e.target, k = t.dataset?.f;
    if (!k) return;
    form[k] = t.type === "checkbox" ? t.checked : t.value;
    if (k === "start" || k === "end") {   // 구간이 바뀌면 미리 보기·길이만 다시 (입력 중 깜빡임 없게 change 때만)
      const a = form.start !== "" ? toSec(form.start) : null, b2 = form.end !== "" ? toSec(form.end) : null;
      const d = document.getElementById("rl-dur");
      if (d && a != null && b2 != null) d.textContent = b2 > a ? `${Math.round((b2 - a) * 10) / 10}초` : "끝이 시작보다 뒤여야 합니다";
      if (e.type === "change") draw();
    }
  }

  document.addEventListener("open-reels", (e) => open(Number(e.detail)));
})();
