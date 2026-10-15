// 릴스·게시물 영상 작업대 (v32.5 → v32.6, 병철 요청 2026-10-15).
// v32.5 '릴스도 만들 수 있도록 영화를 대표할 짧은 영상도 준비해줘'.
// v32.7 '소리가 onoff가 무의미해 … mp3다운로드하면 mp4가 나오고' — 소리 켬/끔 하나로(미리 보기·결과 같이), 기본 켬, mp3 따로 받기.
// v32.6 '4:5 규격에 맞게 해야지, 영상 해상도도 좋지 못하고, 옆에 다른 영상들이 같이 나오는게 이상해. 동영상으로 릴스겸, 게시물겸 만들려는거야.
//        화질과 규격, 특정 구간의 영상만 뽑을 수 있게끔 수정해.'
// 흐름: 재료 영상(공식 예고편·곡 영상) → (Gemini 대표 장면 추천) → [구간 불러오기] = 노트북이 그 구간(앞뒤 여유 포함)을 가장 좋은 화질로 받아 둠
//   → 여기서 직접 재생하며 정확한 시작·끝을 찍고, 4:5 로 잘라 낼 자리(가로·세로)와 확대를 고름 — 오른쪽 작은 화면이 4:5 결과를 그대로 보여 줌
//   → [만들기] = 1080×1350 (피드 게시물 그대로, 릴스에서도 가운데 4:5). 유튜브 미리 보기(끝나면 다른 영상이 뜸)와 흐린 배경은 뺐다.
// 목록은 몇 초마다 새로 받아도 영상 보는 칸(#rl-viewer)은 다시 그리지 않는다 (재생이 끊기지 않게).
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/references/filmposts";
  const SIZES = ["아주 작게", "작게", "조금 작게", "보통", "조금 크게", "크게", "아주 크게", "가장 크게"];
  const SLOTS = [["top", "상단"], ["mid", "중단"], ["bot", "하단"]];
  const RW = 1080, RH = 1350;
  let fid = null, data = null, fonts = [], sel = null, form = {}, timer = null, msg = "", clip = null, raf = 0;

  async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) { const d = body?.detail; throw new Error(typeof d === "string" ? d : d?.message ?? `오류 ${res.status}`); }
    return body;
  }

  const fmt = (s) => { s = Math.max(0, Number(s) || 0); const m = Math.floor(s / 60), r = s - m * 60; return `${m}:${r < 10 ? "0" : ""}${r.toFixed(1)}`; };
  const toSec = (t) => String(t ?? "").trim().split(":").reduce((a, x) => a * 60 + Number(x || 0), 0);
  const opt = (v, label, cur) => `<option value="${esc(String(v))}"${String(cur ?? "") === String(v) ? " selected" : ""}>${esc(label)}</option>`;
  const $ = (id) => document.getElementById(id);

  function shell() {
    let el = $("rl-overlay");
    if (el) return el;
    el = document.createElement("div");
    el.id = "rl-overlay";
    el.className = "cn-overlay";
    el.hidden = true;
    el.innerHTML = `<div class="cn-box" role="dialog" aria-label="릴스·게시물 영상 작업대">
      <div class="row cn-top" style="gap:8px;flex-wrap:wrap"><b class="ptitle">릴스·게시물 영상 — 4:5 (1080×1350)</b>
        <span class="tiny" id="rl-msg"></span><button type="button" class="mini" data-rl="close" style="margin-left:auto">닫기 (Esc)</button></div>
      <div id="rl-sources"></div>
      <div class="panel rl-edit"><div id="rl-range"></div><div id="rl-viewer"></div><div id="rl-form"></div></div>
      <div id="rl-reels"></div></div>`;
    document.body.appendChild(el);
    el.addEventListener("click", onClick);
    el.addEventListener("input", onInput);
    el.addEventListener("change", onInput);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !el.hidden) close(); });
    return el;
  }

  function close() {
    const el = shell(); el.hidden = true; document.body.classList.remove("cn-lock"); fid = null; clearTimeout(timer);
    cancelAnimationFrame(raf); $("rl-viewer").innerHTML = ""; clip = null;
  }

  async function open(id) {
    fid = id; sel = null; msg = ""; clip = null;
    form = { mode: "꽉", mute: false, fade: true, credit: true, band: true, speed: "1", start: "", end: "", crop_x: 0.5, crop_y: 0.5, zoom: 1 };
    const el = shell();
    el.hidden = false;
    document.body.classList.add("cn-lock");
    $("rl-sources").innerHTML = `<p class="tiny">불러오는 중…</p>`;
    $("rl-viewer").innerHTML = ""; $("rl-range").innerHTML = ""; $("rl-form").innerHTML = ""; $("rl-reels").innerHTML = "";
    fonts = await api("/api/references/cardfonts").catch(() => []);
    await reload(true);
  }

  async function reload(full = false) {
    if (!fid) return;
    try { data = await api(`${BASE}/${fid}/reels`); }
    catch (e) { $("rl-sources").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    if (!sel && data.sources.length) sel = data.sources[0].video_id;
    if (clip) {   // 받는 중이던 조각의 상태
      const c = (data.clips ?? []).find(x => x.id === clip.id);
      if (c && (c.state !== clip.state)) { clip = c; drawViewer(); }
    }
    drawSources(); drawReels();
    if (full) { drawRange(); drawViewer(); drawForm(); }
    clearTimeout(timer);
    const busy = data.reels.some(r => r.state === "대기" || r.state === "만드는 중") || data.sources.some(s => s.hints?.state === "찾는 중")
      || (clip && clip.state === "받는 중");
    if (busy) timer = setTimeout(() => reload(false), 3000);
  }

  // ---------------------------------------------------------------- 재료 영상
  function drawSources() {
    $("rl-sources").innerHTML = `<div class="panel"><div class="row" style="gap:8px;flex-wrap:wrap"><b>① 재료 영상</b>
        <span class="tiny">이 자료의 공식 예고편·곡 영상입니다. 없으면 더 찾거나 유튜브 주소를 붙여 넣으세요.</span>
        <button type="button" class="mini" data-rl="find">예고편·영상 더 찾기</button>
        <input type="url" id="rl-url" placeholder="유튜브 주소 붙여 넣기" style="flex:1;min-width:200px">
        <button type="button" class="mini" data-rl="addurl">넣기</button></div>
      ${data.sources.length ? data.sources.map(source).join("") : `<p class="tiny">아직 재료 영상이 없습니다.</p>`}</div>`;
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
            <button type="button" class="mini" data-rl="use" data-v="${esc(s.video_id)}" data-a="${x.start}" data-b="${x.end}">이 구간 불러오기</button></li>`).join("")}</ol>` : ""}
      </div></div>`;
  }

  // ---------------------------------------------------------------- ② 구간
  function drawRange() {
    const dur = form.start !== "" && form.end !== "" ? toSec(form.end) - toSec(form.start) : null;
    $("rl-range").innerHTML = `<b>② 구간</b> <span class="tiny">대략의 시작·끝을 적고 [구간 불러오기] — 노트북이 그 앞뒤 ${data.margin ?? 4}초까지 가장 좋은 화질로 받아 옵니다.
        받은 뒤 아래 화면에서 재생하며 '지금 = 시작/끝' 으로 정확히 찍으세요.</span>
      <div class="row" style="gap:8px;flex-wrap:wrap;align-items:flex-end;margin-top:4px">
        <label class="tiny">시작 <input type="text" data-f="start" value="${esc(form.start)}" placeholder="0:51" style="width:84px"></label>
        <label class="tiny">끝 <input type="text" data-f="end" value="${esc(form.end)}" placeholder="1:04" style="width:84px"></label>
        <span class="tiny" id="rl-dur">${dur != null ? (dur > 0 ? `${dur.toFixed(1)}초` : "끝이 시작보다 뒤여야 합니다") : `최대 ${data.max_sec}초`}</span>
        <button type="button" class="send" data-rl="clip"${sel ? "" : " disabled"}>구간 불러오기</button>
      </div>`;
  }

  // ---------------------------------------------------------------- ③ 화면 (받은 조각 재생 + 4:5 자리)
  function cropBox(w, h) {   // 원본 좌표의 4:5 자리 (reels._crop_filter 와 같은 셈)
    const z = Math.min(3, Math.max(1, Number(form.zoom) || 1));
    let cw, ch;
    if (w / h >= RW / RH) { ch = h / z; cw = ch * RW / RH; } else { cw = w / z; ch = cw * RH / RW; }
    const x = (w - cw) * Number(form.crop_x ?? 0.5), y = (h - ch) * Number(form.crop_y ?? 0.5);
    return { x, y, cw, ch };
  }

  function drawViewer() {
    cancelAnimationFrame(raf);
    const box = $("rl-viewer");
    if (!clip) { box.innerHTML = ""; return; }
    if (clip.state === "받는 중") { box.innerHTML = `<p class="tiny rl-loading">고화질로 받는 중… (구간 길이에 따라 10초~1분)</p>`; return; }
    if (clip.state === "실패") { box.innerHTML = `<p class="tiny error">구간을 받지 못했습니다 — ${esc(clip.error ?? "")}</p>`; return; }
    box.innerHTML = `<div class="rl-stage">
        <div class="rl-main"><div class="rl-vwrap"><video id="rl-video" src="${BASE}/${fid}/reels/clips/${clip.id}/file" playsinline preload="auto"${form.mute ? " muted" : ""} controls></video>
          <div class="rl-frame" id="rl-frame"></div></div>
          <div class="tiny">받은 화질 ${esc(clip.fmt || `${clip.w}×${clip.h}`)} · 이 조각은 원래 영상의 ${fmt(clip.lo)}–${fmt(clip.hi)}</div>
          <div class="row" style="gap:6px;flex-wrap:wrap;margin-top:4px">
            <span class="tiny">지금 <b id="rl-now">${fmt(clip.lo)}</b></span>
            <button type="button" class="mini" data-rl="mark-a">지금 = 시작</button>
            <button type="button" class="mini" data-rl="mark-b">지금 = 끝</button>
            <button type="button" class="mini" data-rl="play-range">구간만 재생</button>
            <button type="button" class="mini" data-rl="nudge" data-d="-0.1">◀ 0.1초</button>
            <button type="button" class="mini" data-rl="nudge" data-d="0.1">0.1초 ▶</button>
            <label class="tiny"><input type="checkbox" data-f="sound"${form.mute ? "" : " checked"}> 소리 켬</label>
          </div></div>
        <div class="rl-side"><canvas id="rl-pv" width="324" height="405"></canvas><div class="tiny">4:5 결과 (글 없이)</div></div>
      </div>
      <div class="row" style="gap:10px;flex-wrap:wrap;margin-top:6px">
        <label class="tiny">화면 <select data-f="mode">${opt("꽉", "꽉 채우기 (4:5 로 자름)", form.mode)}${opt("검은 바탕", "원래 비율 그대로 (위아래 검은 띠)", form.mode)}</select></label>
        <label class="tiny rl-slider">가로 자리 <input type="range" min="0" max="1" step="0.01" data-f="crop_x" value="${form.crop_x}"></label>
        <label class="tiny rl-slider">세로 자리 <input type="range" min="0" max="1" step="0.01" data-f="crop_y" value="${form.crop_y}"></label>
        <label class="tiny rl-slider">확대 <input type="range" min="1" max="2.5" step="0.05" data-f="zoom" value="${form.zoom}"> <span id="rl-zoomv">${Number(form.zoom).toFixed(2)}배</span></label>
      </div>
      <p class="tiny">원본 화면 위 밝은 네모가 4:5 로 잘라 낼 자리입니다. 원본이 1080p 이면 확대할수록 흐려집니다(받은 화질을 보세요).</p>`;
    const v = $("rl-video");
    v.addEventListener("loadedmetadata", () => { frame(); if (form.start) v.currentTime = Math.max(0, toSec(form.start) - clip.lo); });
    v.addEventListener("timeupdate", () => {
      const n = $("rl-now"); if (n) n.textContent = fmt(v.currentTime + clip.lo);
      if (v._stopAt != null && v.currentTime >= v._stopAt) { v.pause(); v._stopAt = null; }
    });
    window.addEventListener("resize", frame);
    v.addEventListener("volumechange", () => {   // 재생 막대의 스피커 단추로 켜고 꺼도 같은 설정으로
      if (form.mute === v.muted) return;
      form.mute = v.muted;
      for (const c of document.querySelectorAll('#rl-overlay [data-f="sound"]')) c.checked = !v.muted;
    });
    const pv = $("rl-pv").getContext("2d");
    const loop = () => {   // 4:5 결과를 그대로 그려 보여 줌
      if (v.readyState >= 2 && clip?.w) {
        pv.fillStyle = "#000"; pv.fillRect(0, 0, 324, 405);
        if (form.mode === "검은 바탕") {
          const s = Math.min(324 / clip.w, 405 / clip.h), dw = clip.w * s, dh = clip.h * s;
          pv.drawImage(v, (324 - dw) / 2, (405 - dh) / 2, dw, dh);
        } else {
          const b = cropBox(v.videoWidth || clip.w, v.videoHeight || clip.h);
          pv.drawImage(v, b.x, b.y, b.cw, b.ch, 0, 0, 324, 405);
        }
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
  }

  function frame() {
    const v = $("rl-video"), f = $("rl-frame");
    if (!v || !f || !clip?.w) return;
    if (form.mode === "검은 바탕") { f.hidden = true; return; }
    f.hidden = false;
    const s = v.clientWidth / clip.w;   // 화면 위 크기 비율
    const b = cropBox(clip.w, clip.h);
    Object.assign(f.style, { left: `${b.x * s}px`, top: `${b.y * s}px`, width: `${b.cw * s}px`, height: `${b.ch * s}px` });
  }

  // ---------------------------------------------------------------- ④ 글·소리
  function drawForm() {
    const fontOpts = `${opt("", "기본 고딕", form.font)}${opt("명조", "기본 명조", form.font)}` + fonts.map(f => opt(f.id, f.name + (f.mine ? " (내 글꼴)" : ""), form.font)).join("");
    $("rl-form").innerHTML = `
      <div class="row" style="gap:10px;flex-wrap:wrap;margin-top:10px">
        <label class="tiny">빠르기 <select data-f="speed">${["0.5", "0.75", "1", "1.25", "1.5"].map(x => opt(x, x === "1" ? "보통" : `${x}배`, form.speed)).join("")}</select></label>
        <label class="tiny"><input type="checkbox" data-f="sound"${form.mute ? "" : " checked"}> 원본 소리 넣기 (끄면 소리 없는 영상 — 인스타 앱에서 음악을 붙일 때)</label>
        <label class="tiny"><input type="checkbox" data-f="fade"${form.fade ? " checked" : ""}> 서서히 나타나고 사라지기</label>
        <label class="tiny"><input type="checkbox" data-f="credit"${form.credit ? " checked" : ""}> 아래 출처 줄</label>
      </div>
      <div class="rl-text"><b class="tiny">영상 위 글</b> <span class="tiny">— 칸을 비우면 그 자리는 비고, 모두 비우면 영상만.</span>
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
      <div class="row" style="gap:8px;margin-top:8px"><button type="button" class="send" data-rl="make"${sel ? "" : " disabled"}>4:5 영상 만들기</button>
        <span class="tiny">1080×1350 · 30fps · 고화질(H.264). 피드 게시물로도, 릴스로도 그대로 올립니다.</span></div>`;
  }

  // ---------------------------------------------------------------- 만든 영상
  function drawReels() {
    $("rl-reels").innerHTML = `<div class="panel"><b>만든 영상</b>
      ${data.reels.length ? `<div class="rl-grid">${data.reels.map(reel).join("")}</div>` : `<p class="tiny">아직 없습니다.</p>`}
      <p class="tiny">예고편·뮤직비디오는 배급사·음반사 저작물입니다. 출처 줄을 남겨 두고, 올리기 전에 쓸 수 있는 범위인지 확인하세요.
        인스타 앱 → + → 게시물(또는 릴스) → 이 영상 → 음악 추가 → 공유.</p></div>`;
  }

  function reel(r) {
    const o = r.opts ?? {};
    const text = SLOTS.map(([e]) => [o[`${e}_head`], o[`${e}_body`]].filter(Boolean).join(" ")).filter(Boolean).join(" / ");
    const old = !("crop_x" in o) && o.mode !== "검은 바탕" && o.mode !== "꽉";
    return `<div class="rl-reel">
      ${r.state === "완료" ? `<video src="${BASE}/${fid}/reels/${r.id}/file?t=${encodeURIComponent(r.done_at ?? "")}" controls playsinline preload="metadata"${old ? ' class="old"' : ""}></video>`
        : `<div class="rl-wait">${r.state === "실패" ? "만들지 못함" : r.state === "만드는 중" ? "만드는 중…" : "기다리는 중…"}</div>`}
      <div class="tiny"><b>#${r.id}</b> ${esc(r.title ?? "")} · ${fmt(r.start_s)}–${fmt(r.end_s)}${old ? " · 예전 세로 9:16" : ""}${o.mute ? " · 소리 끔" : ""}</div>
      ${text ? `<div class="tiny">글: ${esc(text.slice(0, 80))}</div>` : ""}
      ${r.state === "실패" ? `<div class="tiny error">${esc(r.error ?? "")}</div>` : ""}
      <div class="row" style="gap:6px;flex-wrap:wrap">
        ${r.state === "완료" ? `<a class="mini" href="${BASE}/${fid}/reels/${r.id}/file?dl=1" download>영상 받기 (mp4)</a>
          <a class="mini" href="${BASE}/${fid}/reels/${r.id}/audio" download title="이 구간의 원본 소리만 — 소리 끄고 만든 영상이어도 원본에서 뽑음">소리만 받기 (mp3)</a>` : ""}
        <button type="button" class="mini" data-rl="again" data-r="${r.id}">이 설정 불러오기</button>
        ${r.state === "실패" ? `<button type="button" class="mini" data-rl="retry" data-r="${r.id}">다시</button>` : ""}
        <button type="button" class="mini" data-rl="del" data-r="${r.id}">지우기</button></div></div>`;
  }

  function say(t) { msg = t; const m = $("rl-msg"); if (m) m.textContent = t; }

  async function loadClip() {
    if (!form.start || !form.end) { say("시작과 끝을 적어 주세요 (예: 0:51, 1:04)"); return; }
    clip = await api(`${BASE}/${fid}/reels/clips`, { method: "POST", body: { video_id: sel, start: String(form.start), end: String(form.end) } });
    drawViewer();
    say(clip.state === "완료" ? "받아 둔 조각을 엽니다" : "고화질로 받는 중…");
    await reload(false);
  }

  async function onClick(e) {
    const t = e.target;
    if (t.id === "rl-overlay") return close();
    const b = t.closest("[data-rl]");
    if (!b) return;
    const what = b.dataset.rl, v = $("rl-video");
    if (what === "close") return close();
    if (what === "pick") { if (sel !== b.dataset.v) { sel = b.dataset.v; clip = null; drawViewer(); } drawSources(); drawRange(); drawForm(); return; }
    if (what === "mark-a" && v && clip) { form.start = fmt(v.currentTime + clip.lo); drawRange(); return; }
    if (what === "mark-b" && v && clip) { form.end = fmt(v.currentTime + clip.lo); drawRange(); return; }
    if (what === "nudge" && v) { v.pause(); v.currentTime = Math.max(0, v.currentTime + Number(b.dataset.d)); return; }
    if (what === "play-range" && v && clip) {
      const a = toSec(form.start) - clip.lo, z = toSec(form.end) - clip.lo;
      if (!(z > a)) { say("시작·끝을 먼저 찍어 주세요"); return; }
      v.currentTime = Math.max(0, a); v._stopAt = z; v.muted = !!form.mute; v.play(); return;
    }
    try {
      if (what === "use") { sel = b.dataset.v; form.start = fmt(b.dataset.a); form.end = fmt(b.dataset.b); drawSources(); drawRange(); await loadClip(); return; }
      if (what === "clip") { await loadClip(); return; }
      if (what === "hint") { await api(`${BASE}/${fid}/reels/hints`, { method: "POST", body: { video_id: b.dataset.v } }); say("Gemini 가 영상을 보는 중 — 1~2분"); }
      if (what === "find") { say("유튜브에서 찾는 중…"); await api(`${BASE}/${fid}/reels/find`, { method: "POST" }); say("찾았습니다"); }
      if (what === "addurl") {
        const u = $("rl-url").value.trim();
        if (!u) return;
        await api(`${BASE}/${fid}/reels/sources`, { method: "POST", body: { url: u } }); say("넣었습니다");
      }
      if (what === "make") {
        if (!form.start || !form.end) { say("시작과 끝을 적어 주세요"); return; }
        const o = { ...form, speed: Number(form.speed) || 1, crop_x: Number(form.crop_x), crop_y: Number(form.crop_y), zoom: Number(form.zoom) };
        if (clip?.state === "완료") o.clip_id = clip.id;
        delete o.start; delete o.end;
        await api(`${BASE}/${fid}/reels`, { method: "POST", body: { video_id: sel, start: String(form.start), end: String(form.end), opts: o } });
        say("만드는 중 — 아래 '만든 영상'에 나옵니다");
      }
      if (what === "again") {
        const r = data.reels.find(x => x.id === Number(b.dataset.r));
        if (r) {
          sel = r.video_id;
          form = { ...form, ...r.opts, speed: String(r.opts.speed ?? 1), start: fmt(r.start_s), end: fmt(r.end_s) };
          if (!["꽉", "검은 바탕"].includes(form.mode)) form.mode = "꽉";
          drawSources(); drawRange(); drawForm(); await loadClip(); return;
        }
      }
      if (what === "retry") await api(`${BASE}/${fid}/reels/${b.dataset.r}/retry`, { method: "POST" });
      if (what === "del") { if (!confirm("이 영상을 지울까요?")) return; await api(`${BASE}/${fid}/reels/${b.dataset.r}`, { method: "DELETE" }); }
      await reload(false);
    } catch (err) { say(err.message); }
  }

  function onInput(e) {
    const t = e.target, k = t.dataset?.f;
    if (!k) return;
    form[k] = t.type === "checkbox" ? t.checked : t.value;
    if (k === "sound") {   // 소리 켬/끔 하나로: 미리 보기와 만들 영상이 같이 따름 (v32.7)
      form.mute = !t.checked; delete form.sound;
      for (const c of document.querySelectorAll('#rl-overlay [data-f="sound"]')) c.checked = t.checked;
      const v = $("rl-video"); if (v) v.muted = form.mute;
      return;
    }
    if (k === "start" || k === "end") {
      const a = form.start !== "" ? toSec(form.start) : null, b2 = form.end !== "" ? toSec(form.end) : null;
      const d = $("rl-dur");
      if (d && a != null && b2 != null) d.textContent = b2 > a ? `${(b2 - a).toFixed(1)}초` : "끝이 시작보다 뒤여야 합니다";
    }
    if (["crop_x", "crop_y", "zoom", "mode"].includes(k)) {
      if (k === "zoom") { const z = $("rl-zoomv"); if (z) z.textContent = `${Number(form.zoom).toFixed(2)}배`; }
      frame();
    }
  }

  document.addEventListener("open-reels", (e) => open(Number(e.detail)));
})();
