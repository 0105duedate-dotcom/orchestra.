// 레퍼런스 탭의 세 화면: 주제 색인 · 저장한 조합 · 주제 지도(cytoscape). 그리고 'Claude에게 읽힐 글 주소' 대기열.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const WHO = { byeong: "병철", claude: "Claude", meta: "Meta" };
  const TOPICS = ["영화", "철학", "음악", "책"];
  const TOPIC_VAR = { "영화": "--clay", "철학": "--indigo", "음악": "--gold", "책": "--pine" };
  const CY = "https://cdn.jsdelivr.net/npm/cytoscape@3.30.2/dist/cytoscape.min.js";
  const BASE = "/api/references";

  let themes = [], openTheme = null, comboStatus = "", cy = null, showSet = new Set(["themes", "refs", "combos", "insight"]);
  let lastTap = { id: null, t: 0 };

  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const open = (id) => window.refUI?.openDetail(id);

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

  const topicBadge = (t) => t ? `<span class="badge t-${esc(t)}">${esc(t)}</span>` : "";
  const kindsLine = (topics) => Object.entries(topics ?? {}).map(([t, n]) => `<span class="t-${esc(t)}">${esc(t)} ${n}</span>`).join(" · ");
  const miniRef = (r, extra = "") => `
    <button type="button" class="citem" data-open="${r.id}" title="${esc(r.content_desc ?? r.description ?? "")}">
      ${r.image_url ? `<img src="${r.image_url}" alt="" loading="lazy">`
        : `<div class="noimg${r.medium === "글" ? " geul" : ""}"><span>${esc(r.title ?? `#${r.id}`)}</span>${r.site ? `<small>${esc(r.site)}</small>` : ""}</div>`}
      <span class="t">${esc(r.title ?? `#${r.id}`)}</span>${extra}</button>`;

  // ---------------------------------------------------------------- 주제 색인
  async function renderThemes() {
    let unindexed;
    [themes, unindexed] = await Promise.all([api(`${BASE}/themes`), api(`${BASE}/unindexed?limit=200`)]);
    $("ti-unindexed").innerHTML = unindexed.length
      ? `지금 주제가 없는 것 <b>${unindexed.length}</b>개 — Claude에게 "레퍼런스 색인해줘"라고 하면 읽고 답니다.` : "모든 게시물·글에 주제가 달려 있습니다.";
    $("ti-count").textContent = `${themes.length}개`;
    drawThemeList();
    if (openTheme && themes.some(t => t.id === openTheme)) showTheme(openTheme);
    else if (!themes.length) $("ti-detail").innerHTML = `<div class="panel empty" style="border:none"><b>아직 주제가 없습니다</b>Claude가 글을 읽거나 게시물을 색인하면 여기에 쌓입니다.</div>`;
  }

  function drawThemeList() {
    const q = $("ti-q").value.trim();
    const list = themes.filter(t => !q || t.name.includes(q) || (t.description ?? "").includes(q))
      .sort((a, b) => (b.kinds - a.kinds) || (b.count - a.count) || a.name.localeCompare(b.name));
    const roots = list.filter(t => !t.parent || !list.some(x => x.name === t.parent));
    const row = (t, depth = 0) => `
      <button type="button" class="tirow${t.id === openTheme ? " on" : ""}" data-theme-id="${t.id}" style="padding-left:${8 + depth * 14}px">
        <span class="nm">${esc(t.name)}</span>
        ${t.kinds >= 3 ? `<span class="badge good" title="서로 다른 종류 ${t.kinds}개가 모임 — 엮어 쓰기 좋은 주제">글감</span>` : ""}
        <span class="ct">${t.count}</span>
        <span class="kd">${TOPICS.map(k => `<i class="dot-${k}${t.topics[k] ? "" : " off"}" title="${k} ${t.topics[k] ?? 0}"></i>`).join("")}</span>
      </button>` + list.filter(c => c.parent === t.name).map(c => row(c, depth + 1)).join("");
    $("ti-list").innerHTML = roots.map(t => row(t)).join("") || `<p class="tiny">없음</p>`;
  }

  async function showTheme(id) {
    openTheme = id;
    drawThemeList();
    const t = await api(`${BASE}/themes/${id}`);
    const others = themes.filter(x => x.id !== id);
    const byTopic = {};
    for (const m of t.members) (byTopic[m.topic ?? "?"] ??= []).push(m);
    $("ti-detail").innerHTML = `
      <div class="thead">
        <input type="text" id="th-name" value="${esc(t.name)}" class="thname">
        <span class="tiny">${t.members.length}개 · ${kindsLine(t.topics)} · 만든 이 ${esc(WHO[t.created_by] ?? t.created_by)}</span>
      </div>
      <textarea id="th-desc" placeholder="이 주제가 무엇을 묻는지 (예: 되풀이가 사람을 무너뜨리기도, 다시 세우기도 하는가)">${esc(t.description ?? "")}</textarea>
      <div class="row">
        <label class="field">큰 주제 <select id="th-parent"><option value="">(없음)</option>${others.map(o => `<option${t.parent?.id === o.id ? " selected" : ""}>${esc(o.name)}</option>`).join("")}</select></label>
        <button type="button" class="send" id="th-save">저장</button>
        <button type="button" class="mini" id="th-combo" title="종류마다 1~2개를 골라 조합으로 저장 — 종합 설명은 Claude가 채움">이 주제로 조합 만들기</button>
        <button type="button" class="mini" id="th-map">지도에서 보기</button>
        <span class="error" id="th-err"></span>
      </div>
      ${TOPICS.concat(Object.keys(byTopic).filter(k => !TOPICS.includes(k))).filter(k => byTopic[k]).map(k => `
        <div class="thgroup"><div class="tiny">${topicBadge(k)} ${byTopic[k].length}개</div>
          <div class="thmembers">${byTopic[k].map(m => `
            <div class="thm">${miniRef(m)}
              <div class="why"><span class="${m.weight < 1 ? "side" : ""}">${m.weight < 1 ? "곁가지 · " : ""}${esc(m.reason ?? "이유 없음")}</span>
                <button type="button" class="unth" data-un="${m.id}" title="이 주제에서 빼기">×</button></div></div>`).join("")}</div></div>`).join("")
        || `<p class="tiny">속한 게시물·글이 없습니다.</p>`}
      ${t.related.length ? `<div class="tiny" style="margin-top:10px">같이 자주 붙는 주제: ${t.related.map(r => `<a data-theme-id="${r.id}">${esc(r.name)}</a> ${r.n}`).join(" · ")}</div>` : ""}
      ${t.combos.length ? `<div class="tiny">이 주제로 만든 조합: ${t.combos.map(c => `<a data-combo="${c.id}">#${c.id} ${esc(c.title)}</a> (${esc(c.status)})`).join(" · ")}</div>` : ""}
      <details class="thdanger"><summary class="tiny">합치기 · 지우기</summary>
        <div class="row"><label class="field">이 주제를 <select id="th-into">${others.map(o => `<option value="${o.id}">${esc(o.name)}</option>`).join("")}</select> 에</label>
          <button type="button" class="mini" id="th-merge"${others.length ? "" : " disabled"}>합치기</button>
          <button type="button" class="danger" id="th-del">주제 지우기</button></div>
        <p class="tiny">합치면 속한 게시물·글과 조합이 옮겨 가고 이 주제는 없어집니다. 지우면 게시물·글은 그대로, 주제 표시만 사라집니다.</p>
      </details>`;
    const err = (e) => { $("th-err").textContent = e.message; };
    $("th-save").onclick = async () => {
      try {
        await api(`${BASE}/themes/${id}`, { method: "PUT", body: {
          name: $("th-name").value, description: $("th-desc").value,
          parent: $("th-parent").value || null, clear_parent: !$("th-parent").value } });
        $("th-err").textContent = "저장했습니다.";
        renderThemes();
      } catch (e) { err(e); }
    };
    $("th-combo").onclick = async () => {
      // 종류마다 중심 주제(weight 1) 먼저 최대 2개
      const items = Object.values(byTopic).flatMap(arr => [...arr].sort((a, b) => b.weight - a.weight).slice(0, 2)).map(m => ({ ref_id: m.id, role: null }));
      if (items.length < 2) { $("th-err").textContent = "조합하려면 2개 이상 있어야 합니다."; return; }
      try {
        const c = await api(`${BASE}/saved-combos`, { method: "POST", body: { title: `${t.name} — 글감`, items, themes: [t.name] } });
        window.refUI?.setView("saved");
        setTimeout(() => document.querySelector(`[data-combo-card="${c.id}"]`)?.scrollIntoView({ block: "center" }), 300);
      } catch (e) { err(e); }
    };
    $("th-map").onclick = () => { window.refUI?.setView("map"); setTimeout(() => drawMap(`t:${id}`), 50); };
    $("th-merge").onclick = async () => {
      const into = Number($("th-into").value);
      try { await api(`${BASE}/themes/${id}/merge`, { method: "POST", body: { into } }); openTheme = into; renderThemes(); }
      catch (e) { err(e); }
    };
    $("th-del").onclick = async () => {
      if (!confirm(`'${t.name}' 주제를 지울까요? 게시물·글은 그대로 남습니다.`)) return;
      await api(`${BASE}/themes/${id}`, { method: "DELETE" });
      openTheme = null;
      renderThemes();
    };
  }

  // ---------------------------------------------------------------- 저장한 조합
  let pieceOf = {};   // 조합 id → 그 조합으로 쓴 에세이 (보관 빼고)
  async function renderSaved() {
    const [all, pieces] = await Promise.all([api(`${BASE}/saved-combos`), api(`${BASE}/pieces?form=에세이`).catch(() => [])]);
    pieceOf = {};
    for (const p of pieces) if (p.combo_id && p.status !== "보관" && !pieceOf[p.combo_id]) pieceOf[p.combo_id] = p;
    const counts = { "후보": 0, "채택": 0, "보관": 0 };
    all.forEach(c => counts[c.status]++);
    $("sc-status").innerHTML = `<span class="lbl">상태</span>` + [["", `모두 ${all.length}`], ...Object.entries(counts).map(([k, n]) => [k, `${k} ${n}`])]
      .map(([v, t]) => `<button type="button" data-v="${v}" aria-pressed="${comboStatus === v}">${t}</button>`).join("");
    const list = comboStatus ? all.filter(c => c.status === comboStatus) : all;
    $("sc-list").innerHTML = list.length ? list.map(comboCard).join("")
      : `<div class="panel empty"><b>저장한 조합이 없습니다</b>위 '주제 조합'에서 [조합으로 저장]을 누르거나, 주제 색인에서 [이 주제로 조합 만들기], 또는 Claude에게 "글감 조합 만들어줘".</div>`;
  }

  function comboCard(c) {
    const title = (id) => c.items.find(i => i.id === id)?.title ?? `#${id}`;
    return `
      <article class="panel scard" data-combo-card="${c.id}">
        <div class="row">
          <span class="badge s-${esc(c.status)}">${esc(c.status)}</span>
          <h3 class="sctitle">${esc(c.title)}</h3>
          <span class="tiny">#${c.id} · ${esc(WHO[c.created_by] ?? c.created_by)} · ${esc(c.created_at.slice(5, 16))}</span>
        </div>
        <div class="chips">${c.themes.map(t => `<span class="chip th" data-theme-id="${t.id}">${esc(t.name)}</span>`).join("")}
          <span class="tiny">${kindsLine(c.topics)}</span></div>
        <div class="synth${c.synthesis ? "" : " wait"}"><b>종합</b> ${c.synthesis ? esc(c.synthesis) : "종합 설명 대기 — Claude에게 \"저장한 조합 설명 채워줘\""}</div>
        ${c.angle ? `<div class="angle"><b>글쓰기 방향</b> ${esc(c.angle)}</div>` : ""}
        <div class="parts">${c.items.map(i => `
          <div class="part">${miniRef(i)}
            <div class="pr">${topicBadge(i.topic)}${i.medium === "글" ? ` <span class="badge m-geul">글</span>` : ""}
              <p class="${i.role ? "" : "wait"}">${esc(i.role ?? "역할 설명 대기")}</p>
              ${i.themes?.length ? `<span class="tiny">${i.themes.map(esc).join(" · ")}</span>` : ""}</div></div>`).join("")}</div>
        ${c.links.length ? `<div class="why-list">${c.links.slice(0, 6).map(l => `<span>${esc(title(l.a))} ↔ ${esc(title(l.b))} — ${esc(l.reason ?? "")}</span>`).join("")}</div>` : ""}
        <details class="scedit"><summary class="tiny">고치기</summary>
          <input type="text" data-f="title" value="${esc(c.title)}">
          <textarea data-f="synthesis" placeholder="종합 설명">${esc(c.synthesis ?? "")}</textarea>
          <textarea data-f="angle" placeholder="글쓰기 방향 (첫 문장·구성)">${esc(c.angle ?? "")}</textarea>
          ${c.items.map(i => `<label class="tiny">${esc(i.title ?? `#${i.id}`)} 의 역할<input type="text" data-role="${i.id}" value="${esc(i.role ?? "")}"></label>`).join("")}
          <input type="text" data-f="themes" value="${esc(c.themes.map(t => t.name).join(", "))}" placeholder="내용 주제 (쉼표로)">
          <div class="row"><button type="button" class="send" data-act="save">저장</button></div>
        </details>
        <div class="decide">
          <textarea placeholder="채택 이유 (선택) — 채택하면 기억 저장소에 병철의 결정으로 남습니다"></textarea>
          <div class="btns">
            <button type="button" data-act="채택"${c.status === "채택" ? " disabled" : ""}>채택</button>
            <button type="button" data-act="보관"${c.status === "보관" ? " disabled" : ""}>보관</button>
            <button type="button" data-act="후보"${c.status === "후보" ? " disabled" : ""}>후보로</button>
            <button type="button" class="mini" data-act="map">지도에서 보기</button>
            ${pieceOf[c.id] ? `<button type="button" class="mini" data-act="piece" data-pid="${pieceOf[c.id].id}">초고 보기 (#${pieceOf[c.id].id} · ${esc(pieceOf[c.id].status)})</button>`
              : `<button type="button" class="mini" data-act="draft" title="다음 아침 작업 때 Claude 가 이 조합으로 에세이와 인스타 판을 씁니다">초고 요청</button>`}
            <button type="button" class="danger" data-act="del">지우기</button>
            <span class="error"></span>
          </div>
        </div>
      </article>`;
  }

  async function comboAction(card, act) {
    const id = Number(card.dataset.comboCard), err = card.querySelector(".error");
    try {
      if (act === "map") { window.refUI?.setView("map"); setTimeout(() => drawMap(`c:${id}`), 50); return; }
      if (act === "piece") { document.dispatchEvent(new CustomEvent("open-piece", { detail: card.querySelector("[data-pid]").dataset.pid })); return; }
      if (act === "draft") {
        await api(`${BASE}/pieces`, { method: "POST", body: { combo_id: id } });
        await renderSaved();
        const e2 = document.querySelector(`[data-combo-card="${id}"] .error`);
        if (e2) e2.textContent = "요청했습니다 — 다음 아침 작업 때 Claude 가 에세이와 인스타 판을 씁니다.";
        return;
      }
      if (act === "del") {
        if (!confirm(`조합 #${id} 을 지울까요? 게시물·글은 그대로 남습니다.`)) return;
        await api(`${BASE}/saved-combos/${id}`, { method: "DELETE" });
      } else if (act === "save") {
        const roles = {};
        card.querySelectorAll("[data-role]").forEach(i => { roles[i.dataset.role] = i.value; });
        const f = (k) => card.querySelector(`[data-f="${k}"]`).value;
        await api(`${BASE}/saved-combos/${id}`, { method: "PUT", body: {
          title: f("title"), synthesis: f("synthesis"), angle: f("angle"), roles,
          themes: f("themes").split(/[,，]/).map(x => x.trim()).filter(Boolean) } });
      } else {
        await api(`${BASE}/saved-combos/${id}/status`, { method: "POST", body: {
          status: act, basis: card.querySelector(".decide textarea").value || null } });
        if (act === "채택") document.dispatchEvent(new Event("notes-changed"));
      }
      renderSaved();
    } catch (e) { err.textContent = e.message; }
  }

  // ---------------------------------------------------------------- 주제 지도
  function loadCy() {
    if (window.cytoscape) return Promise.resolve();
    return new Promise((ok, bad) => {
      const s = document.createElement("script");
      s.src = CY; s.onload = ok; s.onerror = () => bad(new Error("그래프 도구(cytoscape)를 불러오지 못했습니다 — 인터넷 연결 확인"));
      document.head.appendChild(s);
    });
  }

  const SHOW = [["themes", "주제"], ["refs", "게시물·글"], ["combos", "조합"], ["insight", "뜻 연결"], ["content", "자동 연결"]];

  async function drawMap(center) {
    if (center !== undefined) $("mp-center").dataset.want = center;
    const box = $("mp-graph");
    try { await loadCy(); } catch (e) { box.innerHTML = `<p class="error" style="padding:12px">${esc(e.message)}</p>`; return; }
    const [themesNow, combos] = await Promise.all([api(`${BASE}/themes`), api(`${BASE}/saved-combos`)]);
    const want = $("mp-center").dataset.want ?? $("mp-center").value;
    $("mp-center").innerHTML = `<option value="">전체</option>`
      + (combos.length ? `<optgroup label="조합">${combos.map(c => `<option value="c:${c.id}">◆ ${esc(c.title)}</option>`).join("")}</optgroup>` : "")
      + (themesNow.length ? `<optgroup label="주제">${themesNow.map(t => `<option value="t:${t.id}">● ${esc(t.name)} (${t.count})</option>`).join("")}</optgroup>` : "");
    $("mp-center").value = [...$("mp-center").options].some(o => o.value === want) ? want : "";
    delete $("mp-center").dataset.want;
    const q = new URLSearchParams({ hops: $("mp-hops").value, show: [...showSet].join(",") });
    if ($("mp-center").value) q.set("center", $("mp-center").value);
    const g = await api(`${BASE}/map?${q}`);
    if (!g.nodes.length) {
      if (cy) { cy.destroy(); cy = null; }
      box.innerHTML = `<div class="panel empty" style="border:none"><b>아직 그릴 것이 없습니다</b>게시물·글에 내용 주제가 달리거나 조합을 저장하면 지도가 생깁니다.</div>`;
      return;
    }
    box.innerHTML = "";
    if (cy) cy.destroy();
    const col = (t) => css(TOPIC_VAR[t] ?? "--muted");
    cy = cytoscape({
      container: box, wheelSensitivity: 0.3, maxZoom: 2.2, minZoom: 0.2,
      elements: [
        ...g.nodes.map(n => ({ data: { ...n, color: n.type === "ref" ? col(n.topic) : "",
                                       size: n.type === "theme" ? Math.min(70, 26 + (n.count ?? 0) * 4) : n.type === "combo" ? 38 : 24,
                                       label: n.label.length > 22 ? n.label.slice(0, 21) + "…" : n.label },
                               classes: [n.type, n.medium === "글" ? "geul" : "", n.image ? "img" : "", n.center ? "center" : ""].join(" ") })),
        ...g.edges.map(e => ({ data: { ...e }, classes: [e.kind, e.weight < 1 ? "side" : ""].join(" ") })),
      ],
      style: [
        { selector: "node", style: { label: "data(label)", "font-size": 10, color: css("--ink"), "text-valign": "bottom", "text-margin-y": 3,
                                     "text-wrap": "ellipsis", "text-max-width": 110, "min-zoomed-font-size": 7,
                                     "text-background-color": css("--paper"), "text-background-opacity": 0.8, "text-background-padding": 1 } },
        { selector: "node.theme", style: { shape: "ellipse", width: "data(size)", height: "data(size)", "background-color": css("--pine"),
                                           "background-opacity": 0.18, "border-width": 2, "border-color": css("--pine"), "font-size": 12,
                                           "font-weight": 700, "text-valign": "center", "text-margin-y": 0 } },
        { selector: "node.combo", style: { shape: "diamond", width: 38, height: 38, "background-color": css("--gold"), "font-size": 11,
                                           "font-weight": 700, color: css("--gold") } },
        { selector: "node.ref", style: { shape: "round-rectangle", width: 24, height: 30, "background-color": "data(color)",
                                         "border-width": 2, "border-color": "data(color)" } },
        { selector: "node.ref.img", style: { "background-image": "data(image)", "background-fit": "cover", "background-opacity": 1 } },
        { selector: "node.ref.geul", style: { "background-opacity": 0.25, "border-style": "dashed", shape: "tag" } },
        { selector: "node.center", style: { "border-width": 4, "border-color": css("--ink") } },
        { selector: "node:selected", style: { "overlay-color": css("--ink"), "overlay-opacity": 0.12 } },
        { selector: "edge", style: { width: 1, "curve-style": "bezier", "line-color": css("--line"), opacity: 0.9 } },
        { selector: "edge.member", style: { width: 1.2, "line-color": css("--muted"), opacity: 0.55 } },
        { selector: "edge.member.side", style: { "line-style": "dashed" } },
        { selector: "edge.part", style: { width: 3, "line-color": css("--gold") } },
        { selector: "edge.combo_theme", style: { width: 1.5, "line-color": css("--gold"), "line-style": "dashed" } },
        { selector: "edge.insight", style: { width: 2.2, "line-color": css("--indigo") } },
        { selector: "edge.content", style: { width: 1, "line-style": "dotted", opacity: 0.5 } },
        { selector: "edge.parent", style: { width: 2.5, "line-color": css("--pine"), "target-arrow-shape": "triangle", "target-arrow-color": css("--pine") } },
        { selector: "edge:selected", style: { label: "data(reason)", "font-size": 9, "text-wrap": "wrap", "text-max-width": 160,
                                              "text-background-color": css("--card"), "text-background-opacity": 1, color: css("--ink") } },
      ],
      layout: { name: "preset" },
    });
    window.refMap = cy;  // 확인용
    // 중심을 고르면 금융 관계도처럼 동심원: 가운데 = 중심, 첫 고리 = 바로 이어진 것, 바깥 고리 = 두 단계 건너
    const ctr = $("mp-center").value;
    if (ctr && cy.getElementById(ctr).length) {
      const dist = { [ctr]: 0 };
      let frontier = [ctr];
      while (frontier.length) {
        const next = [];
        for (const id of frontier) cy.getElementById(id).neighborhood("node").forEach(n => {
          if (dist[n.id()] === undefined) { dist[n.id()] = dist[id] + 1; next.push(n.id()); }
        });
        frontier = next;
      }
      const maxD = Math.max(...Object.values(dist));
      cy.layout({ name: "concentric", animate: false, padding: 30, minNodeSpacing: 34, startAngle: -Math.PI / 2,
                  concentric: (n) => maxD - (dist[n.id()] ?? maxD), levelWidth: () => 1 }).run();
    } else {
      cy.layout({ name: "cose", animate: false, padding: 30, nodeRepulsion: () => 14000, nodeOverlap: 20,
                  idealEdgeLength: (e) => e.hasClass("member") ? 80 : 100, randomize: true, componentSpacing: 80 }).run();
    }
    cy.on("tap", "node", (ev) => {
      const n = ev.target, now = Date.now();
      if (lastTap.id === n.id() && now - lastTap.t < 450 && n.data("type") !== "ref") { drawMap(n.id()); return; }
      lastTap = { id: n.id(), t: now };
      side(n.data());
    });
    cy.on("tap", "edge", (ev) => {
      const d = ev.target.data();
      const lbl = { member: "주제에 속함", part: "조합의 구성품 — 역할", insight: "뜻으로 이은 연결", content: "자동 내용 연결", combo_theme: "조합이 다루는 주제", parent: "큰 주제 → 작은 주제" };
      $("mp-side").innerHTML = `<p class="tiny">${esc(lbl[d.kind] ?? d.kind)}</p><p>${esc(d.reason ?? "(설명 없음)")}</p>`;
    });
    if (g.truncated) $("mp-side").innerHTML = `<p class="tiny">너무 많아서 연결이 많은 것부터 일부만 그렸습니다. 중심을 골라 좁혀 보세요.</p>`;
  }

  async function side(d) {
    const el = $("mp-side");
    if (d.type === "theme") {
      const t = await api(`${BASE}/themes/${d.theme_id}`);
      el.innerHTML = `<p class="tiny">주제 · ${t.members.length}개 · ${kindsLine(t.topics)}</p><h4>${esc(t.name)}</h4>
        <p>${esc(t.description ?? "설명 없음")}</p>
        <div class="sidelist">${t.members.slice(0, 12).map(m => `<a data-open="${m.id}">${topicBadge(m.topic)} ${esc(m.title ?? `#${m.id}`)}</a><span class="tiny">${esc(m.reason ?? "")}</span>`).join("")}</div>
        <div class="row"><button type="button" class="mini" data-center="t:${t.id}">여기를 중심으로</button>
          <button type="button" class="mini" data-goto-theme="${t.id}">주제 색인에서 열기</button></div>`;
    } else if (d.type === "combo") {
      const c = await api(`${BASE}/saved-combos/${d.combo_id}`);
      el.innerHTML = `<p class="tiny">조합 · ${esc(c.status)} · ${kindsLine(c.topics)}</p><h4>${esc(c.title)}</h4>
        <p class="${c.synthesis ? "" : "wait"}">${esc(c.synthesis ?? "종합 설명 대기")}</p>
        ${c.angle ? `<p class="tiny"><b>글쓰기 방향</b> ${esc(c.angle)}</p>` : ""}
        <div class="sidelist">${c.items.map(i => `<a data-open="${i.id}">${topicBadge(i.topic)} ${esc(i.title ?? `#${i.id}`)}</a><span class="tiny">${esc(i.role ?? "역할 대기")}</span>`).join("")}</div>
        <div class="row"><button type="button" class="mini" data-center="c:${c.id}">여기를 중심으로</button></div>`;
    } else {
      const [r, th] = await Promise.all([api(`${BASE}/${d.ref_id}`), api(`${BASE}/${d.ref_id}/themes`)]);
      el.innerHTML = `<p class="tiny">${topicBadge(r.topic)} ${r.medium === "글" ? `글${r.site ? " · " + esc(r.site) : ""}` : "게시물"} · #${r.id}</p>
        <h4>${esc(r.title ?? "")}</h4>
        ${r.image_url ? `<img src="${r.image_url}" alt="" class="sideimg">` : ""}
        <p>${esc(r.content_desc ?? r.description ?? "")}</p>
        ${r.caption && r.medium === "글" ? `<blockquote class="tiny">${esc(r.caption)}</blockquote>` : ""}
        <div class="chips">${th.map(t => `<span class="chip th" title="${esc(t.reason ?? "")}">${esc(t.name)}</span>`).join("")}</div>
        <div class="row"><button type="button" class="mini" data-open="${r.id}">자세히</button>
          <button type="button" class="mini" data-center="r:${r.id}">여기를 중심으로</button>
          ${r.permalink ? `<a class="tiny" href="${esc(r.permalink)}" target="_blank" rel="noopener">원본 ↗</a>` : ""}</div>`;
    }
  }

  // ---------------------------------------------------------------- 읽을 글 대기열
  async function renderQueue() {
    const { queue } = await api(`${BASE}/reading`);
    $("rq-list").innerHTML = queue.length ? queue.map(q => `<div class="rqrow"><a href="${esc(q.url)}" target="_blank" rel="noopener">${esc(q.url)}</a>
        ${q.note ? ` — ${esc(q.note)}` : ""} <span>${esc(q.added_at)}</span>
        <button type="button" class="mini" data-unq="${esc(q.url)}">빼기</button></div>`).join("")
      + `<p>Claude에게 "읽을 글 읽어줘"라고 하면 요약·주제를 달아 '글'로 저장하고, 여기서 빠집니다.</p>`
      : "대기 중인 글이 없습니다.";
  }

  // ---------------------------------------------------------------- 연결
  let inited = false;
  function init() {
    if (inited) return;
    inited = true;
    $("ti-q").addEventListener("input", drawThemeList);
    for (const el of [$("ti-list"), $("ti-detail"), $("sc-list"), $("mp-side")]) {
      el.addEventListener("click", (e) => {
        // 이 목록 안의 요소만 (예전: <html data-theme="dark"> 명암 설정까지 잡혀서, 채택 이유 칸을 누르면 주제 색인으로 넘어갔음)
        const pick = (sel) => { const x = e.target.closest(sel); return x && el.contains(x) ? x : null; };
        const o = pick("[data-open]");
        if (o) { open(Number(o.dataset.open)); return; }
        const th = pick("[data-theme-id]");
        if (th && el !== $("sc-list")) { showTheme(Number(th.dataset.themeId)); return; }
        if (th) { openTheme = Number(th.dataset.themeId); window.refUI?.setView("themes"); return; }
        const cb = pick("[data-combo]");
        if (cb) { window.refUI?.setView("saved"); return; }
        const ce = pick("[data-center]");
        if (ce) { drawMap(ce.dataset.center); return; }
        const gt = pick("[data-goto-theme]");
        if (gt) { openTheme = Number(gt.dataset.gotoTheme); window.refUI?.setView("themes"); return; }
      });
    }
    $("ti-detail").addEventListener("click", async (e) => {
      const un = e.target.closest("[data-un]");
      if (un) { await api(`${BASE}/${un.dataset.un}/themes/${openTheme}`, { method: "DELETE" }); renderThemes(); }
    });
    $("sc-status").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-v]");
      if (b) { comboStatus = b.dataset.v; renderSaved(); }
    });
    $("sc-list").addEventListener("click", (e) => {
      const b = e.target.closest("[data-act]");
      if (b && !b.disabled) comboAction(b.closest(".scard"), b.dataset.act);
    });
    $("mp-show").innerHTML = SHOW.map(([k, l]) => `<button type="button" data-k="${k}" aria-pressed="${showSet.has(k)}">${l}</button>`).join("");
    $("mp-show").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-k]");
      if (!b) return;
      showSet.has(b.dataset.k) ? showSet.delete(b.dataset.k) : showSet.add(b.dataset.k);
      b.setAttribute("aria-pressed", showSet.has(b.dataset.k));
      drawMap();
    });
    for (const id of ["mp-center", "mp-hops"]) $(id).addEventListener("change", () => drawMap());
    $("rq-add").addEventListener("click", async () => {
      try {
        await api(`${BASE}/reading/queue`, { method: "POST", body: { url: $("rq-url").value.trim(), note: $("rq-note").value || null } });
        $("rq-url").value = ""; $("rq-note").value = "";
        renderQueue();
      } catch (e) { $("rq-list").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
    });
    $("rq-list").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-unq]");
      if (b) { await api(`${BASE}/reading/queue?url=${encodeURIComponent(b.dataset.unq)}`, { method: "DELETE" }); renderQueue(); }
    });
    $("r-readq").addEventListener("toggle", () => { if ($("r-readq").open) renderQueue(); });
  }

  document.addEventListener("refview", (e) => {
    init();
    const v = e.detail;
    const run = v === "themes" ? renderThemes : v === "saved" ? renderSaved : v === "map" ? () => drawMap() : null;
    if (run) run().catch(err => console.error(err));
  });
  document.addEventListener("tabshown", (e) => { if (e.detail === "reference") init(); });
  document.addEventListener("click", (e) => {  // 명암을 바꾸면 지도 색도 다시
    if (e.target.id === "theme" && cy && !$("r-map").hidden) setTimeout(() => drawMap(), 50);
  });
})();
