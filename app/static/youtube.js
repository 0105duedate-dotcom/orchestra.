// 유튜브 요약 (v29): 금융 ⑦ · 레퍼런스 '유튜브 요약' · 문제 정의 · 보험 · 대시보드(모든 분야)에 같은 칸을 붙인다.
// window.ytUI.mount(el, area|null) — area 를 주면 그 분야만, null 이면 모든 분야(고르기 칩).
// 주소를 넣으면 서버 일꾼이 Gemini 로 영상을 '보고' 정리 → 요약 · 개념 · 구간별 내용 · 주장과 근거 · 숫자 · 분야별 칸 → 질문하기.
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/youtube";
  const AREAS = ["금융", "레퍼런스", "보험", "문제 정의", "기타"];
  const EXTRA = {
    views: "회사·업종 견해", macro: "거시 이야기", stage: "상품개발 실무 단계", formulas: "나온 식", practice: "혼자 해 볼 연습",
    media: "매체", works: "언급한 작품·사상가", themes: "다른 매체와 이어질 주제", card_news: "카드뉴스 흐름",
    victim: "누가 피해를 입나", loss: "무엇을 잃나", freq_severity: "얼마나 자주·크게", cost_bearer: "지금 누가 비용을 내나",
    why_unsolved: "왜 아직 못 풀었나", insurable_hint: "보험으로 다룰 단서와 걸림돌",
  };
  const KIND_CLS = { "사실": "fact", "의견": "opin", "전망": "fore" };

  async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) {
      const d = body?.detail;
      throw new Error(typeof d === "string" ? d : Array.isArray(d) ? "입력 칸을 확인해 주세요" : `오류 ${res.status}`);
    }
    return body;
  }

  function inline(s) {   // s 는 이미 esc 된 글
    return s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>")
            .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  }
  function md(text) {
    const out = []; let para = [], list = null;
    const fP = () => { if (para.length) out.push(`<p>${inline(esc(para.join(" ")))}</p>`); para = []; };
    const fL = () => { if (list) out.push(`<${list.tag}>${list.items.map(i => `<li>${inline(esc(i))}</li>`).join("")}</${list.tag}>`); list = null; };
    for (const raw of String(text || "").replace(/\r/g, "").split("\n")) {
      const l = raw.trim(); let m;
      if (!l) { fP(); fL(); continue; }
      if ((m = l.match(/^#{1,4}\s+(.*)$/))) { fP(); fL(); out.push(`<h5>${inline(esc(m[1]))}</h5>`); continue; }
      if ((m = l.match(/^[-*•]\s+(.*)$/))) { fP(); if (list && list.tag !== "ul") fL(); (list ??= { tag: "ul", items: [] }).items.push(m[1]); continue; }
      if ((m = l.match(/^\d+[.)]\s+(.*)$/))) { fP(); if (list && list.tag !== "ol") fL(); (list ??= { tag: "ol", items: [] }).items.push(m[1]); continue; }
      fL(); para.push(l);
    }
    fP(); fL();
    return out.join("");
  }

  const secs = (t) => {
    const p = String(t || "").trim().split(":").map(Number);
    if (!p.length || p.some(isNaN)) return null;
    return p.reduce((a, b) => a * 60 + b, 0);
  };
  const tlink = (vid, t) => {
    const s = secs(t);
    return s == null ? "" : `<a class="ytt" href="https://www.youtube.com/watch?v=${esc(vid)}&t=${s}s" target="_blank" rel="noopener">${esc(t)}</a>`;
  };
  const when = (s) => (s && s.length >= 16 ? s.slice(5, 16) : s ?? "");
  const stateBadge = (s) => `<span class="ytstate s-${{ "대기": "wait", "도는 중": "run", "완료": "done", "실패": "fail" }[s] || "wait"}">${esc(s === "도는 중" ? "Gemini 가 보는 중" : s)}</span>`;

  function extraHtml(x) {
    const val = (v) => {
      if (v == null || v === "") return "";
      if (Array.isArray(v)) {
        if (!v.length) return "";
        if (typeof v[0] === "object") return `<ul>${v.map(o => `<li>${Object.entries(o).map(([k, w]) =>
          k === "stance" ? `<span class="ytk">${esc(w)}</span>` : k === "subject" || k === "name" ? `<b>${esc(w)}</b>` : esc(typeof w === "object" ? JSON.stringify(w) : w)).join(" — ")}</li>`).join("")}</ul>`;
        return `<ul>${v.map(w => `<li>${esc(w)}</li>`).join("")}</ul>`;
      }
      if (typeof v === "object") {
        if (v.cards) return `${v.title ? `<b>${esc(v.title)}</b>` : ""}<ol>${(v.cards || []).map(c => `<li>${esc(c)}</li>`).join("")}</ol>`;
        return `<ul>${Object.entries(v).map(([k, w]) => `<li><b>${esc(EXTRA[k] || k)}</b> ${esc(typeof w === "object" ? JSON.stringify(w) : w)}</li>`).join("")}</ul>`;
      }
      return `<p>${esc(v)}</p>`;
    };
    const rows = Object.entries(x || {}).map(([k, v]) => { const h = val(v); return h ? `<div class="ytex"><h5>${esc(EXTRA[k] || k)}</h5>${h}</div>` : ""; }).join("");
    return rows;
  }

  function detailHtml(r) {
    const d = r.data || {};
    const vid = r.video_id;
    const sec = (title, body, open = true) => body ? `<details class="ytsec"${open ? " open" : ""}><summary>${title}</summary>${body}</details>` : "";
    const concepts = (d.concepts || []).map(c => `<dt>${esc(c.term)}</dt><dd>${esc(c.explain)}</dd>`).join("");
    const sections = (d.sections || []).map(s => `<li><div class="ytsh">${tlink(vid, s.t)} <b>${esc(s.heading)}</b></div><div>${esc(s.detail)}</div></li>`).join("");
    const claims = (d.claims || []).map(c => `<tr><td><span class="ytkind ${KIND_CLS[c.kind] || ""}">${esc(c.kind || "")}</span></td><td>${esc(c.claim)}</td><td>${esc(c.evidence)}</td><td>${tlink(vid, c.t)}</td></tr>`).join("");
    const nums = (d.numbers || []).map(n => `<tr><td>${esc(n.what)}</td><td><b>${esc(n.value)}</b></td><td>${esc(n.when || "")}</td><td>${tlink(vid, n.t)}</td></tr>`).join("");
    const qa = (d.qa || []).map(q => `<div class="ytqa"><div class="q">Q. ${esc(q.q)} <span class="tiny">${esc(when(q.at))}${q.rewatch ? " · 영상 다시 봄" : ""}</span></div><div class="a">${md(q.a)}</div></div>`).join("");
    return `
      <div class="ytbar">
        <a class="mini" href="${esc(r.watch_url)}" target="_blank" rel="noopener">유튜브에서 보기</a>
        <label class="field">분야 <select data-act="area">${AREAS.map(a => `<option${a === r.area ? " selected" : ""}>${a}</option>`).join("")}</select></label>
        <button type="button" class="mini" data-act="redo" title="Gemini 가 영상을 처음부터 다시 봅니다 (하루 영상 한도를 씀)">다시 요약</button>
        <button type="button" class="mini danger" data-act="del">지우기</button>
        <span class="tiny">${esc(r.model || "")}${r.tokens_in ? ` · 읽은 양 ${Math.round(r.tokens_in / 1000)}k 토큰` : ""}${r.chunks > 1 ? ` · ${r.chunks}토막으로 나눠 봄` : ""}</span>
      </div>
      ${r.error && r.state !== "완료" ? `<p class="error">${esc(r.error)}</p>` : ""}
      ${d.speaker ? `<p class="tiny">말하는 사람: ${esc(d.speaker)}</p>` : ""}
      ${r.summary ? `<div class="ytsum">${md(r.summary)}</div>` : ""}
      ${sec("개념 풀이", concepts ? `<dl class="ytdl">${concepts}</dl>` : "")}
      ${sec("구간별 내용", sections ? `<ol class="ytsecs">${sections}</ol>` : "", false)}
      ${sec("주장과 근거", claims ? `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>종류</th><th>주장</th><th>영상이 든 근거</th><th>시각</th></tr></thead><tbody>${claims}</tbody></table></div>` : "")}
      ${sec("나온 숫자", nums ? `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>무엇</th><th>값</th><th>기준</th><th>시각</th></tr></thead><tbody>${nums}</tbody></table></div>` : "", false)}
      ${sec(`${esc(r.area)} 칸`, extraHtml(d.extra))}
      ${sec("더 확인할 것", (d.questions || []).length ? `<ul>${d.questions.map(q => `<li>${esc(q)}</li>`).join("")}</ul>` : "", false)}
      ${d.caution ? `<p class="ytcaution"><b>주의</b> ${esc(d.caution)}</p>` : ""}
      <div class="ytnote"><label class="tiny">내 메모 (다음 요약·질문에도 쓰임)</label>
        <textarea data-act="note" rows="2" placeholder="이 영상에서 특히 볼 것, 생각한 것">${esc(r.note || "")}</textarea>
        <button type="button" class="mini" data-act="savenote">메모 저장</button></div>
      <div class="ytask"><b class="tiny">질문하기</b>${qa}
        <textarea data-act="q" rows="2" placeholder="예) 여기서 말한 손해율이 무엇이고 왜 중요한가요?"></textarea>
        <div class="row"><label class="tiny"><input type="checkbox" data-act="rewatch"> 영상 다시 보고 답하기 (1~3분, 정리본에 없는 것)</label>
          <button type="button" class="send" data-act="ask">물어보기</button><span class="tiny" data-act="askmsg"></span></div></div>`;
  }

  function cardHtml(r, open) {
    const title = r.title_ko && r.title_ko !== r.title ? `${esc(r.title_ko)} <span class="tiny">${esc(r.title || "")}</span>` : esc(r.title || r.url);
    return `<article class="ytcard${open ? " open" : ""}" data-id="${r.id}">
      <div class="ythead" data-act="toggle" role="button" tabindex="0" aria-expanded="${open}">
        <img loading="lazy" alt="" src="${esc(r.thumb_url || `https://i.ytimg.com/vi/${r.video_id}/mqdefault.jpg`)}">
        <div class="ytmeta">
          <div class="ytt1">${title}</div>
          <div class="tiny">${esc(r.channel || "")}${r.duration_min ? ` · ${Math.round(r.duration_min)}분` : ""} · <span class="ytarea">${esc(r.area)}</span> · ${stateBadge(r.state)} · ${esc(when(r.done_at || r.created_at))}${r.n_qa ? ` · 질문 ${r.n_qa}` : ""}${r.channel_ref ? ` · <span class="ytauto" title="구독 채널에서 저절로">채널 자동</span>` : ""}</div>
          ${r.one_line ? `<div class="yt1">${esc(r.one_line)}</div>` : r.state === "실패" ? `<div class="error">${esc(r.error || "")}</div>` : r.state === "대기" && r.error ? `<div class="tiny">다시 할 차례 기다림 — ${esc(r.error)}</div>` : ""}
          ${(r.tickers || []).length ? `<div class="ytchips">${r.tickers.map(t => `<span class="ytchip">${esc(t)}</span>`).join("")}</div>` : ""}
        </div>
      </div>
      <div class="ytbody"${open ? "" : " hidden"}></div>
    </article>`;
  }

  function mount(el, area, opts = {}) {
    if (!el) return;
    if (el._yt) { el._yt.load(); return el._yt; }
    const all = !area;
    let fArea = area || "", q = "", items = [], openId = null, timer = null;
    el.innerHTML = `
      <div class="yt">
        <div class="ytadd">
          <input type="url" class="yturl" placeholder="유튜브 영상 주소 — youtube.com/watch?v=… · youtu.be/… · shorts/…">
          ${all ? `<select class="ytaddarea" aria-label="분야">${AREAS.map(a => `<option${a === "기타" ? " selected" : ""}>${a}</option>`).join("")}</select>` : ""}
          <input type="text" class="ytaddnote" placeholder="(선택) 특히 볼 것 — 예) 손해율 개선 이유">
          <button type="button" class="send ytgo">요약하기</button>
        </div>
        <div class="tiny ytmsg"></div>
        <details class="ythow"><summary class="tiny">어떻게 돌아가나</summary><p class="tiny">
          <b>① 보기</b> Gemini 는 공개 유튜브 영상을 주소만 받아 화면과 소리를 직접 봅니다(자막을 따로 받지 않음, 영상도 저장하지 않음).
          무료 키는 <b>하루 8시간 분량</b>까지, 비공개·일부 공개 영상은 안 됩니다. 영상 1초 ≈ 100토큰이라 2시간 반이 넘는 영상은 1시간씩 나눠 보고 합칩니다.
          <b>② 정리</b> 분야마다 뽑는 칸이 다릅니다 — 금융: 사실·의견·전망을 나누고 숫자·티커(사라·팔라는 영상의 주장으로만) /
          보험: 계리 개념을 기초부터, 실무 단계·식·연습 문제 / 레퍼런스: 사유의 흐름·작품·이어질 주제·카드뉴스 흐름 / 문제 정의: 피해·손실·빈도·심도·보험 단서.
          <b>③ 저장</b> 요약은 orchestra DB(yt_notes)와 기억 저장소에 한 줄. AI 대화의 모든 모델과 Cowork 도 <code>search_youtube_notes</code> 로 찾아 씁니다.
          <b>④ 질문</b> 보통은 저장한 정리본으로 답(몇 초), 정리본에 없으면 '영상 다시 보고'.
          <b>⑤ 채널 구독</b> 채널마다 공개 RSS 피드(키 없음)를 3시간마다 읽어 새 영상만 저절로 ①~③. 구독할 때 이미 있던 영상은 건너뛰고(원하면 최근 몇 편만),
          한 번 확인에 채널당 최대 몇 편·하루 합계 한도·쇼츠 빼기·제목 거르기 말로 무료 한도를 아낍니다.</p></details>
        <details class="ytchan"><summary><b class="tiny">구독 채널</b> <span class="tiny ytchsum"></span></summary>
          <div class="ytchadd">
            <input type="text" class="ytchurl" placeholder="채널 주소(youtube.com/@이름) · @핸들 · 그 채널의 영상 주소">
            ${all ? `<select class="ytcharea" aria-label="분야">${AREAS.map(a => `<option${a === "기타" ? " selected" : ""}>${a}</option>`).join("")}</select>` : ""}
            <input type="text" class="ytchnote" placeholder="(선택) 이 채널에서 특히 볼 것">
            <input type="text" class="ytchkw" placeholder="(선택) 제목 거르기 말 — 쉼표로, 예) 실적, 금리">
            <label class="tiny"><input type="checkbox" class="ytchshorts" checked> 쇼츠 빼기</label>
            <label class="tiny">한 번에 <input type="number" class="ytchper" value="2" min="1" max="5" style="width:46px">편</label>
            <label class="tiny">지금 최근 <input type="number" class="ytchback" value="1" min="0" max="5" style="width:46px">편도</label>
            <button type="button" class="send ytchgo">구독</button>
          </div>
          <div class="tiny ytchmsg"></div>
          <div class="ytchlist"></div>
        </details>
        <div class="row ytfilter">
          ${all ? `<div class="filters ytareas" role="group" aria-label="분야"></div>` : ""}
          <input type="search" class="ytq" placeholder="제목·요약·내용에서 찾기">
          <span class="tiny ytcount"></span>
        </div>
        <div class="ytlist"></div>
      </div>`;
    const $ = (sel) => el.querySelector(sel);

    async function load() {
      clearTimeout(timer);
      let d;
      try { d = await api(`${BASE}?${new URLSearchParams({ area: fArea, q })}`); }
      catch (err) { $(".ytlist").innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
      items = d.items;
      if (!d.ready) $(".ytmsg").innerHTML = `<span class="error">${esc(d.why)}</span>`;
      if (all) {
        const n = d.counts || {};
        const tot = Object.values(n).reduce((a, b) => a + b, 0);
        $(".ytareas").innerHTML = [["", `전체 ${tot}`], ...AREAS.map(a => [a, `${a} ${n[a] || 0}`])]
          .map(([v, l]) => `<button type="button" data-area="${esc(v)}" aria-pressed="${v === fArea}">${esc(l)}</button>`).join("");
      }
      $(".ytcount").textContent = `${items.length}개`;
      const list = $(".ytlist");
      list.innerHTML = items.length ? items.map(r => cardHtml(r, r.id === openId)).join("")
        : `<p class="tiny">아직 저장한 영상 요약이 없습니다. 위에 주소를 넣고 [요약하기].</p>`;
      if (openId && items.some(r => r.id === openId)) openDetail(openId, false);
      if (d.busy && el.offsetParent !== null) timer = setTimeout(load, 6000);
    }

    function chanHtml(c) {
      const n = c.counts || {};
      return `<div class="ytch${c.enabled ? "" : " off"}" data-ch="${c.id}">
        <div class="row"><a href="${esc(c.url)}" target="_blank" rel="noopener"><b>${esc(c.title || c.handle || c.channel_id)}</b></a>
          ${all ? `<span class="ytarea tiny">${esc(c.area)}</span>` : ""}
          <span class="tiny">넣음 ${n["넣음"] || 0} · 요약 ${c.done} · 건너뜀 ${n["건너뜀"] || 0}${c.last_check ? ` · 마지막 확인 ${esc(when(c.last_check))}` : ""}${c.enabled ? "" : " · <b>꺼짐</b>"}</span></div>
        ${c.note || c.keywords ? `<div class="tiny">${c.note ? `볼 것: ${esc(c.note)}` : ""}${c.note && c.keywords ? " · " : ""}${c.keywords ? `거르기 말: ${esc(c.keywords)}` : ""}${c.skip_shorts ? " · 쇼츠 뺌" : ""} · 한 번에 ${c.per_check}편</div>` : `<div class="tiny">${c.skip_shorts ? "쇼츠 뺌 · " : ""}한 번에 ${c.per_check}편</div>`}
        ${c.last_error ? `<div class="tiny error">${esc(c.last_error)}</div>` : ""}
        <div class="btns"><button type="button" class="mini" data-chact="check">지금 확인</button>
          <button type="button" class="mini" data-chact="toggle">${c.enabled ? "끄기" : "켜기"}</button>
          <button type="button" class="mini" data-chact="videos">본 영상</button>
          <button type="button" class="mini danger" data-chact="del" title="구독만 끊음 — 만든 요약은 남음">구독 끊기</button></div>
        <div class="ytchvids" hidden></div>
      </div>`;
    }

    async function loadChannels() {
      try {
        const d = await api(`${BASE}/channels?${new URLSearchParams({ area: area || "" })}`);
        $(".ytchsum").textContent = `${d.items.length}개 · ${d.every_h}시간마다 확인 · 오늘 채널 영상 ${d.today}/${d.daily_max}편`;
        $(".ytchlist").innerHTML = d.items.length ? d.items.map(chanHtml).join("") : `<p class="tiny">아직 구독한 채널이 없습니다.</p>`;
      } catch (err) { $(".ytchlist").innerHTML = `<p class="error">${esc(err.message)}</p>`; }
    }

    async function addChannel() {
      const url = $(".ytchurl").value.trim();
      if (!url) { $(".ytchmsg").textContent = "채널 주소나 @핸들을 적어 주세요."; return; }
      $(".ytchgo").disabled = true; $(".ytchmsg").textContent = "채널을 찾는 중…";
      try {
        const c = await api(`${BASE}/channels`, { method: "POST", body: {
          url, area: all ? $(".ytcharea").value : area, note: $(".ytchnote").value.trim() || null, keywords: $(".ytchkw").value.trim() || null,
          skip_shorts: $(".ytchshorts").checked, per_check: Number($(".ytchper").value) || 2, backfill: Number($(".ytchback").value) || 0 } });
        $(".ytchmsg").innerHTML = c.down
          ? `<b>${esc(c.title || "")}</b> 구독은 됐습니다 — 유튜브가 지금 영상 목록을 안 보여 줘서(잠깐씩 막히는 일이 잦음) 다음 확인 때 기준을 잡습니다.`
          : `<b>${esc(c.title || "")}</b> 구독 — 최근 ${(c.counts || {})["넣음"] || 0}편은 바로 요약 대기열에, 나머지 ${(c.counts || {})["건너뜀"] || 0}편은 이미 있던 영상이라 건너뜀.`;
        for (const k of [".ytchurl", ".ytchnote", ".ytchkw"]) $(k).value = "";
        await loadChannels(); await load();
      } catch (err) { $(".ytchmsg").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
      finally { $(".ytchgo").disabled = false; }
    }

    async function onChannel(e) {
      const b = e.target.closest("[data-chact]"); if (!b) return;
      const box = b.closest("[data-ch]"), id = box.dataset.ch, act = b.dataset.chact;
      try {
        if (act === "check") {
          b.disabled = true; b.textContent = "확인 중…";
          const r = await api(`${BASE}/channels/${id}/check`, { method: "POST" });
          $(".ytchmsg").innerHTML = r.error ? `<span class="error">${esc(r.error)}</span>`
            : r.primed ? `${esc(r.title || "")}: 영상 목록을 처음 읽어 기준을 잡았습니다 (대기열 ${r.queued}편, 구독 전 영상 ${r.skipped}편은 건너뜀)`
            : `${esc(r.title || "")}: 새 영상 ${r.new}편 → 요약 대기열 ${r.queued}편${r.skipped ? ` · 건너뜀 ${r.skipped}` : ""}${r.held ? ` · 오늘 한도로 내일 ${r.held}` : ""}${r.via === "page" ? " · (피드가 막혀 동영상 페이지로 읽음)" : ""}`;
          await loadChannels(); await load();
        } else if (act === "toggle") {
          await api(`${BASE}/channels/${id}`, { method: "PATCH", body: { enabled: b.textContent === "켜기" } }); await loadChannels();
        } else if (act === "del") {
          if (!confirm("이 채널 구독을 끊을까요? (이미 만든 요약은 남습니다)")) return;
          await api(`${BASE}/channels/${id}`, { method: "DELETE" }); await loadChannels();
        } else if (act === "videos") {
          const v = box.querySelector(".ytchvids");
          if (!v.hidden) { v.hidden = true; return; }
          const rows = await api(`${BASE}/channels/${id}/videos`);
          v.innerHTML = rows.length ? `<ul>${rows.map(x => `<li><span class="ytk">${esc(x.state)}</span> <a href="https://www.youtube.com/watch?v=${esc(x.video_id)}" target="_blank" rel="noopener">${esc(x.title || x.video_id)}</a>
            <span class="tiny">${esc((x.published || "").slice(0, 10))}${x.reason ? ` · ${esc(x.reason)}` : ""}${x.note_state ? ` · 요약 ${esc(x.note_state)}` : ""}</span></li>`).join("")}</ul>` : `<p class="tiny">아직 없음</p>`;
          v.hidden = false;
        }
      } catch (err) { $(".ytchmsg").innerHTML = `<span class="error">${esc(err.message)}</span>`; b.disabled = false; }
    }

    async function openDetail(id, toggle = true) {
      const card = el.querySelector(`.ytcard[data-id="${id}"]`);
      if (!card) return;
      const body = card.querySelector(".ytbody");
      if (toggle && !body.hidden) { body.hidden = true; card.classList.remove("open"); openId = null; card.querySelector(".ythead").setAttribute("aria-expanded", "false"); return; }
      openId = id;
      card.classList.add("open");
      card.querySelector(".ythead").setAttribute("aria-expanded", "true");
      body.hidden = false;
      if (!body.innerHTML) body.innerHTML = `<p class="tiny">불러오는 중…</p>`;
      try { body.innerHTML = detailHtml(await api(`${BASE}/${id}`)); }
      catch (err) { body.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
    }

    async function add() {
      const url = $(".yturl").value.trim();
      if (!url) { $(".ytmsg").textContent = "유튜브 주소를 넣어 주세요."; return; }
      const a = all ? $(".ytaddarea").value : area;
      $(".ytgo").disabled = true;
      try {
        const r = await api(BASE, { method: "POST", body: { url, area: a, note: $(".ytaddnote").value.trim() || null } });
        $(".ytmsg").innerHTML = r.existed ? `이미 ${esc(r.area)} 에 있는 영상입니다 — 아래 목록에서 엽니다.` : `대기열에 넣었습니다 — Gemini 가 보는 데 영상 길이에 따라 1~5분.`;
        $(".yturl").value = ""; $(".ytaddnote").value = "";
        if (!all || !fArea || fArea === r.area) openId = r.existed ? r.id : openId;
        await load();
      } catch (err) { $(".ytmsg").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
      finally { $(".ytgo").disabled = false; }
    }

    $(".ytgo").addEventListener("click", add);
    $(".ytchgo").addEventListener("click", addChannel);
    $(".ytchlist").addEventListener("click", onChannel);
    $(".ytchan").addEventListener("toggle", () => { if ($(".ytchan").open) loadChannels(); });
    $(".yturl").addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
    let qt = null;
    $(".ytq").addEventListener("input", () => { clearTimeout(qt); qt = setTimeout(() => { q = $(".ytq").value.trim(); load(); }, 300); });
    if (all) $(".ytareas").addEventListener("click", (e) => { const b = e.target.closest("[data-area]"); if (b) { fArea = b.dataset.area; load(); } });
    el.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && e.target.matches(".ythead")) { e.preventDefault(); e.target.click(); } });
    el.addEventListener("change", async (e) => {
      if (!e.target.matches('[data-act="area"]')) return;
      const id = Number(e.target.closest(".ytcard").dataset.id);
      try { await api(`${BASE}/${id}`, { method: "PATCH", body: { area: e.target.value } }); await load(); }
      catch (err) { alert(err.message); }
    });
    el.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-act]");
      if (!b || b.tagName === "SELECT" || b.tagName === "TEXTAREA" || b.type === "checkbox") return;
      const card = b.closest(".ytcard"); if (!card) return;
      const id = Number(card.dataset.id), act = b.dataset.act;
      if (act === "toggle") { openDetail(id); return; }
      if (act === "redo") {
        b.disabled = true;
        try { await api(`${BASE}/${id}/redo`, { method: "POST" }); await load(); } catch (err) { alert(err.message); b.disabled = false; }
      }
      if (act === "del") {
        if (!confirm("이 영상 요약(질문과 답 포함)을 지울까요?")) return;
        try { await api(`${BASE}/${id}`, { method: "DELETE" }); openId = null; await load(); } catch (err) { alert(err.message); }
      }
      if (act === "savenote") {
        b.disabled = true;
        try { await api(`${BASE}/${id}`, { method: "PATCH", body: { note: card.querySelector('[data-act="note"]').value } }); b.textContent = "저장함"; }
        catch (err) { alert(err.message); } finally { b.disabled = false; }
      }
      if (act === "ask") {
        const ta = card.querySelector('[data-act="q"]'), msg = card.querySelector('[data-act="askmsg"]');
        const question = ta.value.trim(); if (!question) return;
        const rewatch = card.querySelector('[data-act="rewatch"]').checked;
        b.disabled = true; msg.textContent = rewatch ? "Gemini 가 영상을 다시 보는 중… (1~3분)" : "답을 쓰는 중…";
        try {
          const r = await api(`${BASE}/${id}/ask`, { method: "POST", body: { question, rewatch } });
          card.querySelector(".ytbody").innerHTML = detailHtml(r);
        } catch (err) { msg.innerHTML = `<span class="error">${esc(err.message)}</span>`; b.disabled = false; }
      }
    });
    const api_ = { load, el };
    el._yt = api_;
    load();
    loadChannels();
    return api_;
  }

  // data-yt-area 를 단 칸은 저절로: <details> 는 처음 열 때, 나머지는 바로. data-yt-area="" 이면 모든 분야
  function auto() {
    for (const host of document.querySelectorAll("[data-yt-area]")) {
      const area = host.dataset.ytArea || null;
      const target = host.querySelector(".ytmount") || host;
      const det = host.closest("details") || (host.tagName === "DETAILS" ? host : null);
      if (det) {
        if (det.open) mount(target, area);
        det.addEventListener("toggle", () => { if (det.open) mount(target, area); });
      } else mount(target, area);
    }
  }
  window.ytUI = { mount };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", auto); else auto();
})();
