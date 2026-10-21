// 유튜브 장표 → 투자 연결 (v35, 병철 요청 2026-10-19 '특정 영상의 특정 그래프에 대한 설명을, 그 이미지와 내용까지.
// 거시 변수면 거시경제로, 개별 종목·섹터면 그 섹터 안 기업 심층분석에 덧붙이는 식으로').
// 한 장표 카드 = 그림(누르면 크게) · 영상·시각 링크 · 보이는 것 / 영상에서 한 말 / 투자로 잇기(뜻·논리 사슬·유리·불리·확인할 것·반대 논리)
//                · 이은 거시 지표의 영상 날 값 → 지금 값 · 이어진 심층 분석 회사.
// 쓰는 곳: youtube.js 영상 카드(mountNote) · 금융 ⑧ 거시경제(mountMacro) · ⑤ 심층 분석(mountDossier).
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/youtube";
  const SCOPE_CLS = { "거시": "sc-macro", "섹터": "sc-sector", "종목": "sc-stock", "기타": "sc-etc" };

  async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : `오류 ${res.status}`);
    return body;
  }

  const num = (v) => v == null ? "–" : Math.abs(v) >= 1000 ? (+v).toLocaleString(undefined, { maximumFractionDigits: 1 }) : (+v).toLocaleString(undefined, { maximumFractionDigits: 3 });
  function valueHtml(v) {
    if (!v.last) return `<li><b>${esc(v.name)}</b> <span class="tiny">orchestra 에 아직 값이 없음</span></li>`;
    const ch = v.since_video;
    const chTxt = ch ? (ch.rate ? `${ch.diff > 0 ? "+" : ""}${(ch.diff * 100).toFixed(0)}bp` : ch.pct != null ? `${ch.pct > 0 ? "+" : ""}${ch.pct}%` : `${ch.diff > 0 ? "+" : ""}${num(ch.diff)}`) : "";
    return `<li><b>${esc(v.name)}</b> 지금 <b>${num(v.last.value)}</b>${v.unit ? ` ${esc(v.unit)}` : ""} <span class="tiny">(${esc(v.last.date)})</span>`
      + (v.at_video ? ` · 영상 날 ${num(v.at_video.value)} <span class="tiny">(${esc(v.at_video.date)})</span> → <b class="${ch && ch.diff > 0 ? "up" : ch && ch.diff < 0 ? "down" : ""}">${esc(chTxt)}</b>` : "")
      + `</li>`;
  }
  const whoList = (xs) => (xs || []).map(x => `<li><b>${esc(x.who)}</b> — ${esc(x.why || "")}</li>`).join("");

  function cardHtml(c, opts = {}) {
    const inv = c.invest || {};
    const busy = c.state === "대기" || c.state === "도는 중";
    const head = `<div class="chhead">
        <span class="chscope ${SCOPE_CLS[c.scope] || ""}">${esc(c.scope || (busy ? "읽는 중" : c.state))}</span>
        ${c.theme ? `<span class="tiny">${esc(c.theme)}</span>` : ""}
        <b class="chtitle">${esc(c.title || c.hint_title || `${c.hms} 장표`)}</b></div>
      <div class="tiny chsrc"><a href="${esc(c.watch_at)}" target="_blank" rel="noopener">▶ ${esc(c.hms)}</a>
        ${opts.video !== false ? ` · ${esc(c.video_title_ko || c.video_title || "")} · ${esc(c.channel || "")}` : ""}${c.published ? ` · ${esc(String(c.published).slice(0, 10))}` : ""}
        ${c.source ? ` · 장표 출처 ${esc(c.source)}` : ""}${c.as_of ? ` · 자료 ${esc(c.as_of)}까지` : ""}${c.added_by && c.added_by !== "auto" ? ` · ${c.added_by === "byeong" ? "직접 넣음" : "Claude 가 넣음"}` : ""}</div>`;
    if (c.state !== "완료") {
      return `<article class="chcard ${busy ? "busy" : ""}" data-cid="${c.id}">${head}
        <p class="tiny">${busy ? "그림을 받아 읽는 중… (구간 받기 + Gemini, 1~2분)" : c.state === "아님" ? "이 시각에는 장표가 보이지 않았습니다 (얼굴·자막 화면)." : `<span class="error">${esc(c.error || "실패")}</span>`}
          ${c.state === "대기" && c.error ? ` <span class="error">${esc(c.error)}</span>` : ""}</p>
        <div class="row"><button type="button" class="mini" data-chact="redo">다시 읽기</button><button type="button" class="mini danger" data-chact="del">지우기</button></div></article>`;
    }
    const dz = (c.dossiers || []).map(l => `<button type="button" class="ytchip chdz" data-dz="${esc(l.ticker)}" title="${esc(l.why || "")}">${esc(l.ticker)} <span class="tiny">${esc(l.how)}</span></button>`).join("");
    return `<article class="chcard" data-cid="${c.id}">
      ${head}
      <div class="chbody">
        ${c.image_url ? `<a class="chimg" href="${esc(c.image_url)}" target="_blank" rel="noopener" title="크게 보기"><img loading="lazy" alt="${esc(c.title || "장표")}" src="${esc(c.image_url)}"></a>` : ""}
        <div class="chtext">
          ${c.what ? `<p><b class="chk">보이는 것</b> ${esc(c.what)}</p>` : ""}
          ${c.reading ? `<p><b class="chk">읽히는 것</b> ${esc(c.reading)}</p>` : ""}
          ${c.said ? `<p><b class="chk">영상에서 한 말</b> ${esc(c.said)}</p>` : ""}
        </div>
      </div>
      ${inv.meaning ? `<div class="chinv"><b class="chk">투자로 잇기</b> ${esc(inv.meaning)}
        ${(inv.chain || []).length ? `<ol class="chchain">${inv.chain.map(x => `<li>${esc(x)}</li>`).join("")}</ol>` : ""}
        ${(inv.up || []).length || (inv.down || []).length ? `<div class="grid2 chupdown"><div><b class="tiny">맞다면 유리한 쪽</b><ul>${whoList(inv.up)}</ul></div><div><b class="tiny">맞다면 불리한 쪽</b><ul>${whoList(inv.down)}</ul></div></div>` : ""}
        ${(inv.check || []).length ? `<div><b class="tiny">맞았는지 확인할 것</b><ul>${inv.check.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
        ${inv.counter ? `<p class="chcounter"><b class="tiny">반대 논리 · 장표의 함정</b> ${esc(inv.counter)}</p>` : ""}
      </div>` : ""}
      ${(c.values || []).length ? `<div class="chvals"><b class="tiny">orchestra 의 같은 지표 — 영상 날 → 지금</b><ul>${c.values.map(valueHtml).join("")}</ul></div>` : ""}
      ${(c.numbers || []).length ? `<details class="ytsec"><summary>그림에서 읽은 숫자 ${c.numbers.length}</summary><div class="tscroll"><table class="ftable" data-nofold><tbody>${c.numbers.map(n => `<tr><td>${esc(n.what)}</td><td><b>${esc(n.value)}</b></td><td>${esc(n.when || "")}</td></tr>`).join("")}</tbody></table></div></details>` : ""}
      <div class="row chfoot">
        ${(c.tickers || []).map(t => `<span class="ytchip">${esc(t)}</span>`).join("")}${(c.sectors || []).map(s => `<span class="ytchip chsec">${esc(s)}</span>`).join("")}
        ${dz ? `<span class="tiny">심층 분석:</span>${dz}` : ""}
        <span style="margin-left:auto" class="row">
          <select data-chact="scope" title="범위 고치기 (다시 읽어도 그대로)">${["거시", "섹터", "종목", "기타"].map(s => `<option${s === c.scope ? " selected" : ""}>${s}</option>`).join("")}</select>
          <button type="button" class="mini" data-chact="redo" title="그림을 다시 받아 다시 읽음">다시 읽기</button>
          <button type="button" class="mini danger" data-chact="del">지우기</button></span>
      </div>
    </article>`;
  }

  // v37.1 (병철 2026-10-21 '물가를 보는데 주식시장 전체가 켜져 — 누르지 않는 칸이 자꾸 켜짐'): 읽는 중인 장표가 있으면 몇 초마다 새로 그리는데,
  // 통째로 innerHTML 을 바꾸면서 칸을 늘 '열림'으로 그려 병철이 닫은 칸이 다시 열렸다. 이제 keepUI 로 그림(같으면 안 그리고, 다르면
  // 연 칸·스크롤·적던 글을 되살림) + 칸마다 열고 닫은 것을 기억 + 칸 순서 고정 + 보이지 않을 때는 새로 받지 않음.
  const paint = (el, html) => (window.keepUI ? window.keepUI(el, html) : (el.innerHTML = html, true));
  const visible = (el) => el.isConnected && !el.closest("[hidden]") && !el.closest("details:not([open])");
  let openState = {};
  try { openState = JSON.parse(localStorage.getItem("ytcharts:open") || "{}"); } catch (e) { /* 없어도 됨 */ }
  const saveOpen = () => { try { localStorage.setItem("ytcharts:open", JSON.stringify(openState)); } catch (e) { /* 막혀도 됨 */ } };

  function openDossier(t) {
    if (location.hash !== "#finance") location.hash = "#finance";
    setTimeout(() => window.finDossier?.open(t), 300);
  }

  // 카드 버튼 (어느 칸에서든 같은 처리) — 끝나면 reload()
  function wire(el, reload) {
    if (el._chwired) return;
    el._chwired = true;
    el.addEventListener("click", async (e) => {
      const z = e.target.closest("[data-dz]");
      if (z) { openDossier(z.dataset.dz); return; }
      const b = e.target.closest("button[data-chact]");
      if (!b) return;
      const cid = b.closest("[data-cid]")?.dataset.cid;
      if (!cid) return;
      b.disabled = true;
      try {
        if (b.dataset.chact === "redo") await api(`${BASE}/charts/${cid}/redo`, { method: "POST" });
        if (b.dataset.chact === "del") { if (!confirm("이 장표를 지울까요?")) { b.disabled = false; return; } await api(`${BASE}/charts/${cid}`, { method: "DELETE" }); }
        await reload();
      } catch (err) { alert(err.message); b.disabled = false; }
    });
    el.addEventListener("change", async (e) => {
      const s = e.target.closest('select[data-chact="scope"]');
      if (!s) return;
      const cid = s.closest("[data-cid]").dataset.cid;
      try { await api(`${BASE}/charts/${cid}`, { method: "PATCH", body: { scope: s.value } }); await reload(); } catch (err) { alert(err.message); }
    });
  }

  // ---- 영상 카드 안 (youtube.js 가 펼칠 때 부름)
  async function mountNote(el, nid) {
    if (!el) return;
    let poll = null;
    async function reload() {
      let d;
      try { d = await api(`${BASE}/${nid}/charts`); } catch (err) { el.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
      const items = d.items || [], sc = d.scan;
      const done = items.filter(c => c.state === "완료"), busy = items.some(c => c.state === "대기" || c.state === "도는 중") || (sc && (sc.state === "대기" || sc.state === "도는 중"));
      const scanTxt = !sc ? "" : sc.state === "대기" || sc.state === "도는 중" ? "영상을 다시 보며 장표를 찾는 중…"
        : sc.state === "건너뜀" ? "금융 영상이 아니라 장표를 보지 않았습니다" : sc.state === "실패" ? `장표 찾기 실패 — ${sc.error || ""}` : "";
      paint(el, `<div class="row"><b class="tiny">화면의 장표 · 그래프 ${done.length ? `${done.length}개` : ""}</b><span class="tiny">${esc(scanTxt)}</span>
          <span class="row" style="margin-left:auto">
            ${!sc || sc.state === "건너뜀" || sc.state === "실패" ? `<button type="button" class="mini" data-chnote="scan" title="영상을 한 번 더 보고 장표가 나오는 시각을 찾습니다 (그날 금융·보험 몫을 씀)">장표 찾기</button>` : ""}
            <input type="text" data-chnote="t" placeholder="12:34" size="7" aria-label="영상 시각"><input type="text" data-chnote="memo" placeholder="이 장표에서 볼 것 (선택)" size="18">
            <button type="button" class="mini" data-chnote="add">이 시각 장표 읽기</button></span></div>
        <div class="chlist">${items.map(c => cardHtml(c, { video: false })).join("") || `<p class="tiny">아직 읽은 장표가 없습니다.</p>`}</div>`);
      clearTimeout(poll);
      if (busy && visible(el)) poll = setTimeout(reload, 8000);
    }
    if (!el._chnote) {
      el._chnote = true;
      el.addEventListener("click", async (e) => {
        const b = e.target.closest("button[data-chnote]");
        if (!b) return;
        b.disabled = true;
        try {
          if (b.dataset.chnote === "scan") await api(`${BASE}/${nid}/charts/scan`, { method: "POST" });
          if (b.dataset.chnote === "add") {
            const t = el.querySelector('[data-chnote="t"]').value.trim();
            if (!t) { b.disabled = false; return; }
            await api(`${BASE}/${nid}/charts`, { method: "POST", body: { t, note: el.querySelector('[data-chnote="memo"]').value.trim() || null } });
          }
          await reload();
        } catch (err) { alert(err.message); b.disabled = false; }
      });
      wire(el, reload);
    }
    await reload();
  }

  // ---- 금융 ⑧ 거시경제 · 유튜브 장표
  let macroState = { tab: "거시", theme: "", q: "" };
  try { Object.assign(macroState, JSON.parse(localStorage.getItem("ytcharts:macro") || "{}")); } catch (e) { /* 없어도 됨 */ }
  async function mountMacro(root) {
    if (!root) return;
    if (!root._init) {
      root._init = true;
      root.innerHTML = `<div class="panel">
          <div class="row"><b class="ptitle">거시경제 · 주간 정리 · 장표</b>
            <span class="tiny">분야마다 매주 월요일 아침 Claude 가 공식 기관 자료(연준·BLS·BEA·한국은행 등)와 증권사·기관 리포트, 유튜브 장표, orchestra 지표를 모아 '이번 주 정리'를 씁니다. 유튜브 장표는 Gemini 가 그림을 읽은 것(영상 날 → 지금 값).</span></div>
          <div class="row"><span class="seg pseg" data-mtab role="group" aria-label="범위">
              <button type="button" data-t="거시">거시경제</button><button type="button" data-t="섹터">섹터</button><button type="button" data-t="종목">종목</button></span>
            <label class="field">주제 <select data-mtheme><option value="">모두</option></select></label>
            <input type="search" data-mq placeholder="찾기 (장표 제목·해석·영상 제목)" style="width:220px">
            <span class="tiny" data-minfo style="margin-left:auto"></span></div>
          <p class="tiny">섹터·종목 장표는 같은 회사·같은 GICS 섹터의 <b>⑤ 기업 심층 분석</b> 화면 아래 '유튜브 장표' 칸에도 붙습니다. 영상 속 주장이므로 숫자는 원자료로 확인하세요. 장표는 영상 제작자의 저작물 — 개인 공부용으로만.</p>
        </div><div data-mlist></div>`;
      const q = (s) => root.querySelector(s);
      q("[data-mtab]").addEventListener("click", (e) => { const b = e.target.closest("[data-t]"); if (b) { macroState.tab = b.dataset.t; macroState.theme = ""; save(); root._load(); } });
      q("[data-mtheme]").addEventListener("change", (e) => {
        macroState.theme = e.target.value; save();
        if (macroState.theme) openState[`${macroState.tab}|${macroState.theme}`] = true, saveOpen();   // 고른 주제 칸은 열어 둠
        root._load();
      });
      // 칸을 열고 닫으면 기억 (toggle 은 거품이 일지 않아 capture 로)
      root.addEventListener("toggle", (e) => {
        const d = e.target;
        if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("chgroup")) return;
        openState[d.dataset.key] = d.open; saveOpen();
      }, true);
      let qt = null;
      q("[data-mq]").addEventListener("input", (e) => { clearTimeout(qt); qt = setTimeout(() => { macroState.q = e.target.value.trim(); root._load(); }, 300); });
      wire(root, () => root._load());
    }
    const save = () => { try { localStorage.setItem("ytcharts:macro", JSON.stringify(macroState)); } catch (e) { /* 막혀도 됨 */ } };
    root._load = () => load();   // 이벤트·자동 새로 고침은 늘 마지막 load 를 부름 (예전엔 처음 만든 load 를 붙잡고 있었음)
    async function load() {
      const q = (s) => root.querySelector(s);
      for (const b of q("[data-mtab]").querySelectorAll("button")) b.setAttribute("aria-pressed", b.dataset.t === macroState.tab);
      if (document.activeElement !== q("[data-mq]")) q("[data-mq]").value = macroState.q || "";
      let d;
      try {
        d = await api(`${BASE}/charts?scope=${encodeURIComponent(macroState.tab)}&theme=${encodeURIComponent(macroState.theme)}&q=${encodeURIComponent(macroState.q || "")}&limit=120&values=${macroState.tab === "거시" ? 1 : 0}`);
      } catch (err) { q("[data-mlist]").innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
      const th = `<option value="">모두</option>` + d.themes.map(t => `<option${t === macroState.theme ? " selected" : ""}>${esc(t)}</option>`).join("");
      if (q("[data-mtheme]")._h !== th) { q("[data-mtheme]").innerHTML = th; q("[data-mtheme]")._h = th; }   // 고르는 중에 목록이 닫히지 않게
      q("[data-minfo]").textContent = `거시 ${d.counts["거시"] || 0} · 섹터 ${d.counts["섹터"] || 0} · 종목 ${d.counts["종목"] || 0}${d.waiting ? ` · 읽는 중 ${d.waiting}` : ""}${d.scans_waiting ? ` · 장표 찾는 영상 ${d.scans_waiting}` : ""}`;
      const items = d.items;
      clearTimeout(root._poll);
      if (d.waiting && visible(root)) root._poll = setTimeout(() => root._load(), 20000);   // 읽는 중이면 가끔 새로 (보일 때만)
      // v38 거시 탭: 분야마다 주간 정리 · 공식 자료 · 리포트 · 지표 (fin_macro.js) — 장표가 없어도 분야 칸은 보임
      let M = null;
      if (macroState.tab === "거시" && window.finMacro) {
        try { M = await window.finMacro.load(); } catch (err) { M = null; }
        window.finMacro.wire(root, () => root._load());
      }
      const mOf = (k) => M?.themes?.find(t => t.theme === k);
      if (!items.length && !(M && !macroState.q)) {
        const why = macroState.q ? `'${macroState.q}'에 맞는` : macroState.theme ? `주제 '${macroState.theme}'의` : "";
        paint(q("[data-mlist]"), `<div class="panel"><p class="tiny">아직 ${esc(why)} ${esc(macroState.tab)} 장표가 없습니다. 금융 영상을 요약하면 화면의 장표를 저절로 읽고, ⑦ 유튜브 요약의 영상 카드에서 '이 시각 장표 읽기'로 직접 넣을 수도 있습니다.</p></div>`);
        return;
      }
      // 거시 = 주제별, 섹터 = 섹터별, 종목 = 티커별로 묶음
      const key = (c) => macroState.tab === "거시" ? (c.theme || "기타") : macroState.tab === "섹터" ? ((c.sectors || [])[0] || "섹터 모름") : ((c.tickers || [])[0] || "티커 모름");
      const groups = new Map();
      if (M && !macroState.q) for (const t of M.themes) if (!macroState.theme || t.theme === macroState.theme) groups.set(t.theme, []);   // 9분야 칸을 늘 그 순서로
      for (const c of items) { const k = key(c); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(c); }
      // 칸 순서 고정: 거시 = 주제 목록 순서, 섹터·종목 = 가나다 (새 장표가 들어와도 칸이 자리를 바꾸지 않게)
      const order = macroState.tab === "거시" ? (k) => { const i = d.themes.indexOf(k); return i < 0 ? 99 : i; } : null;
      const keys = [...groups.keys()].sort((a, b) => order ? order(a) - order(b) : a.localeCompare(b, "ko"));
      const isOpen = (k, i) => {
        const g = `${macroState.tab}|${k}`;
        if (g in openState) return openState[g];
        return keys.length === 1 || (macroState.theme ? k === macroState.theme : i === 0);   // 처음 보는 칸: 하나뿐이거나 고른 주제·맨 앞 칸만 열림
      };
      const badge = (k, cs) => {
        const t = mOf(k);
        const parts = [];
        if (t?.brief) parts.push(`<span class="mbbadge">${esc(t.brief.week.slice(5))} 주 정리</span> <span class="mbhl">${esc(t.brief.headline)}</span>`);
        const n = (t?.items || []).length;
        parts.push(`<span class="tiny">${[n ? `자료 ${n}` : "", cs.length ? `유튜브 장표 ${cs.length}` : ""].filter(Boolean).join(" · ") || "아직 비어 있음"}</span>`);
        return parts.join(" ");
      };
      paint(q("[data-mlist]"), keys.map((k, i) => { const cs = groups.get(k); const yt = cs.map(c => cardHtml(c)).join("");
        return `<details class="panel chgroup" data-key="${esc(`${macroState.tab}|${k}`)}"${isOpen(k, i) ? " open" : ""}><summary><b class="ptitle">${esc(k)}</b> ${M ? badge(k, cs) : `<span class="tiny">${cs.length}개</span>`}</summary>
        ${M ? window.finMacro.groupInner(mOf(k), yt) : `<div class="chlist">${yt}</div>`}</details>`; }).join(""));
    }
    await load();
  }

  // ---- ⑤ 심층 분석 회사 아래
  async function mountDossier(el, ticker) {
    if (!el) return;
    const reload = async () => {
      let d;
      try { d = await api(`${BASE}/charts/dossier/${encodeURIComponent(ticker)}`); } catch (err) { el.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
      const info = el.closest(".panel")?.querySelector("[data-dzchinfo]");
      if (info) info.textContent = `이 회사 ${d.direct.length} · 같은 섹터(${d.sector || "섹터 모름"}) ${d.sector_charts.length}`;
      paint(el, (d.direct.length ? `<h5 class="chh">이 회사가 나오거나 이 회사에 닿는 장표</h5><div class="chlist">${d.direct.map(c => cardHtml(c)).join("")}</div>` : "")
        + (d.sector_charts.length ? `<details class="chsame"${d.direct.length ? "" : " open"}><summary class="tiny">같은 섹터(${esc(d.sector || "")}) 장표 ${d.sector_charts.length}개</summary><div class="chlist">${d.sector_charts.map(c => cardHtml(c)).join("")}</div></details>` : "")
        || `<p class="tiny">아직 이 회사·이 섹터에 닿는 유튜브 장표가 없습니다.</p>`);
    };
    el._reload = reload;            // 버튼은 늘 지금 열린 회사의 것을 다시 그림 (예전엔 처음 연 회사에 묶여 있었음)
    wire(el, () => el._reload());
    await reload();
  }

  window.ytCharts = { cardHtml, mountNote, mountMacro, mountDossier };
})();
