// 금융 ④ 기업 관계 — 고른 회사만 펼쳐 보기 (v22, 병철 요청 2026-10-11).
// 전체 관계도는 너무 빽빽해서 '전체 관계도' 칸에 접어 두고, 여기서는 병철이 끌어 놓은 회사(최대 6)와 직접 얽힌 '유의미한' 관계만 그린다.
// - 유의미 = 병철이 채택했거나 공시 문서가 근거 (store.focus_graph). [약한 관계도]를 켜면 후보·추정까지
// - 한 회사: 역할마다 자리를 정해 둔다 — 공급사 왼쪽, 고객 오른쪽(물건이 왼쪽 → 가운데 → 오른쪽), 경쟁사 아래, 제휴·투자 위.
//   처음엔 모든 회사가 가운데 한 점에 있다가 제자리로 펼쳐진다(애니메이션)
// - 여러 회사: 고른 회사는 가로 한 줄, 한 곳과만 얽힌 회사는 그 둘레 역할 자리, 둘 이상과 얽힌 회사는 그 회사들 한가운데 세로줄 (펼치기 애니메이션)
// - 회사를 누르면 그 회사도 펼침, 선을 누르면 관계 카드(왜·근거) → 맨 아래 '관계 설명'
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const api = (p, o) => window.finUI.api(p, o);
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* 저장 안 돼도 화면은 그대로 */ } },
  };
  const MAX = 6;
  // cytoscape 는 color-mix() 를 모르므로 두 색을 직접 섞는다 (#rrggbb 만)
  const rgb = (h) => { const m = /^#?([0-9a-f]{6})$/i.exec((h || "").trim()); return m ? [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16)) : [128, 128, 128]; };
  const mix = (a, b, t) => { const x = rgb(a), y = rgb(b); return `rgb(${x.map((v, i) => Math.round(v * t + y[i] * (1 - t))).join(",")})`; };
  const SIDE_COLOR = { left: "--indigo", right: "--pine", bottom: "--clay", top: "--gold" };   // 공급사 · 고객 · 경쟁사 · 제휴·투자
  const SIDE_LABEL = { left: "공급사 — 가운데 회사에 판다", right: "고객 — 가운데 회사에서 산다", bottom: "경쟁사", top: "제휴 · 합작 · 투자" };
  const ROLE_ORDER = ["공급사", "고객", "경쟁사", "제휴", "합작", "투자한 곳", "투자자"];

  let centers = store.get("graph:centers", []), pool = null, names = {}, cy = null, last = null, seq = 0, bound = false;
  const nameOf = (t) => names[t] || t;

  // ------------------------------------------------------------ 회사 모음 (왼쪽)
  async function loadPool() {
    try { pool = await api("/graph/pool"); } catch (e) { $("fg-pool").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    for (const c of pool.companies) names[c.ticker] = c.name;
    drawPool();
  }

  function chip(c) {
    const on = centers.includes(c.ticker);
    return `<span class="dchip fgchip${on ? " in" : ""}${c.strong ? "" : " weak"}" draggable="true" tabindex="0" data-fsym="${esc(c.ticker)}"
      title="${esc(`${c.name} (${c.ticker}) — 유의미한 관계 ${c.strong} · 전체 ${c.edges}${c.sector ? " · " + c.sector : ""} — 끌어서 오른쪽 칸으로`)}">${esc(c.name === c.ticker ? c.ticker : c.name)}<span class="tiny"> ${c.name === c.ticker ? "" : esc(c.ticker)}</span>${c.strong ? `<b class="fgn">${c.strong}</b>` : ""}</span>`;
  }

  function drawPool() {
    if (!pool) return;
    const q = $("fg-q").value.trim().toLowerCase();
    const list = pool.companies.filter(c => !q || c.ticker.toLowerCase().includes(q) || (c.name || "").toLowerCase().includes(q));
    const grp = (title, xs) => xs.length ? `<div class="cgrp"><div class="tiny">${title}</div><div class="cchips">${xs.map(chip).join("")}</div></div>` : "";
    const dz = list.filter(c => c.dossier), wt = list.filter(c => !c.dossier && c.watched), rest = list.filter(c => !c.dossier && !c.watched);
    $("fg-pool").innerHTML = (grp("⑤ 심층 분석", dz) + grp("관심 기업 (③)", wt) + grp("관계가 있는 회사 — 숫자 = 유의미한 관계 수", rest.slice(0, q ? 200 : 60)))
      || `<p class="tiny">${q ? "찾는 회사가 없습니다." : "아직 관계가 없습니다."}</p>`;
  }

  // ------------------------------------------------------------ 가운데 회사 (오른쪽 큰 칸 위 칩)
  function setCenters(list, opts = {}) {
    centers = [...new Set(list.map(s => String(s).toUpperCase()))].slice(0, MAX);
    store.set("graph:centers", centers);
    drawCenters(); drawPool();
    load(opts);
  }
  const add = (t) => { if (!centers.includes(t)) setCenters([...centers, t], { grow: t }); };
  const remove = (t) => setCenters(centers.filter(x => x !== t));

  function drawCenters() {
    $("fg-centers").innerHTML = centers.map(t => `<span class="dchip fgcenter" draggable="true" data-fsym="${esc(t)}" data-from="stage" title="끌어서 왼쪽으로 내보내면 빠짐">
      <b>${esc(nameOf(t))}</b>${nameOf(t) !== t ? ` <span class="tiny">${esc(t)}</span>` : ""}<button type="button" class="cx" data-fdel="${esc(t)}" title="빼기">×</button></span>`).join("")
      + (centers.length ? `<span class="tiny">${centers.length}/${MAX} · 회사를 더 끌어 놓으면 함께 펼침</span>` : "");
    $("fg-empty").hidden = centers.length > 0;
    $("fg-graph").classList.toggle("on", centers.length > 0);
  }

  // ------------------------------------------------------------ 받아서 그리기
  async function load(opts = {}) {
    const my = ++seq;
    $("fg-pop").hidden = true;
    if (!centers.length) {
      if (cy) { cy.destroy(); cy = null; }
      $("fg-graph").innerHTML = ""; $("fg-info").textContent = ""; $("fg-roles").innerHTML = "";
      window.finUI?.rel?.loadExplain();
      return;
    }
    $("fg-info").textContent = "불러오는 중…";
    const q = new URLSearchParams({ centers: centers.join(","), strong: !$("fg-weak").checked, per_center: $("fg-per").value });
    let g;
    try { g = await api(`/graph/focus?${q}`); }
    catch (e) { if (my === seq) $("fg-info").textContent = e.message; return; }
    if (my !== seq) return;
    last = g;
    for (const n of g.nodes) names[n.id] = n.name;
    drawCenters();
    const hw = Object.values(g.hidden_weak).reduce((a, b) => a + b, 0), hc = Object.values(g.hidden_cap).reduce((a, b) => a + b, 0);
    $("fg-info").textContent = `관계 ${g.links.length}쌍 · 회사 ${g.nodes.length - g.centers.length}곳`
      + (hw ? ` · 약한 관계 ${hw}쌍 숨김` : "") + (hc ? ` · 회사마다 ${g.per_center}곳 넘는 ${hc}쌍 숨김` : "")
      + (g.shared.length ? ` · 둘 이상과 얽힌 회사 ${g.shared.length}곳` : "");
    await window.finUI.loadScript("cytoscape").catch(() => {});
    draw(g, opts);
    drawRoles(g);
    window.finUI?.rel?.loadExplain();
  }

  // 한 회사일 때: 역할마다 자리 (공급사 왼쪽 세로줄, 고객 오른쪽 세로줄, 경쟁사 아래 가로줄, 제휴·투자 위 가로줄)
  function lanePositions(g, c) {
    const lanes = { left: [], right: [], bottom: [], top: [] };
    for (const n of g.nodes) if (!n.center) (lanes[n.side[c]] || lanes.top).push(n);
    for (const k in lanes) lanes[k].sort((a, b) => b.degree - a.degree || a.name.localeCompare(b.name, "ko"));
    const pos = { [c]: { x: 0, y: 0 } };
    const W = $("fg-graph").clientWidth || 900;
    const RX = Math.max(230, Math.min(380, W * 0.32)), RY = 200, GAPY = 62, GAPX = 130;
    for (const side of ["left", "right"]) {
      const xs = lanes[side], cols = xs.length > 7 ? 2 : 1, per = Math.ceil(xs.length / cols);
      xs.forEach((n, i) => {
        const col = Math.floor(i / per), row = i % per, cnt = Math.min(per, xs.length - col * per);
        pos[n.id] = { x: (side === "left" ? -1 : 1) * (RX + col * 150), y: (row - (cnt - 1) / 2) * GAPY + (col ? GAPY / 2 : 0) };
      });
    }
    for (const side of ["top", "bottom"]) {
      const xs = lanes[side], per = Math.max(4, Math.floor((2 * RX + 160) / GAPX)), rows = Math.ceil(xs.length / per);
      xs.forEach((n, i) => {
        const row = Math.floor(i / per), col = i % per, cnt = Math.min(per, xs.length - row * per);
        const gx = cnt <= 4 ? 210 : GAPX;   // 몇 곳 안 되면 넓게 — 선 가운데 글자(무엇을)가 겹치지 않게
        pos[n.id] = { x: (col - (cnt - 1) / 2) * gx, y: (side === "top" ? -1 : 1) * (RY + row * 70) };
      });
      lanes[side].rows = rows;
    }
    return { pos, lanes, RX, RY };
  }

  // 여러 회사일 때: 고른 회사는 가로 한 줄. 한 곳과만 얽힌 회사는 그 회사 둘레에 역할 자리(작게),
  // 둘 이상과 얽힌 회사는 그 회사들 한가운데 세로줄 — 공통 공급사·공통 고객이 바로 보이게
  function multiPositions(g) {
    const n = g.centers.length, D = n >= 3 ? 470 : 560, x0 = -(n - 1) * D / 2, R = 175, GAPY = 54, GAPX = 118;
    const cx = Object.fromEntries(g.centers.map((c, i) => [c, x0 + i * D]));
    const pos = {};
    for (const c of g.centers) pos[c] = { x: cx[c], y: 0 };
    const own = {}, shared = {};
    for (const nd of g.nodes) {
      if (nd.center) continue;
      const cs = Object.keys(nd.side);
      if (cs.length > 1) { const k = cs.map(c => cx[c]).sort((a, b) => a - b).join(","); (shared[k] ||= []).push(nd); }
      else (own[cs[0]] ||= { left: [], right: [], bottom: [], top: [] })[nd.side[cs[0]]].push(nd);
    }
    for (const [c, lanes] of Object.entries(own)) {
      for (const side of ["left", "right"]) lanes[side].forEach((nd, i, xs) => {
        pos[nd.id] = { x: cx[c] + (side === "left" ? -R : R) * (1 + (i >= 6 ? 0.7 : 0)), y: ((i % 6) - (Math.min(6, xs.length) - 1) / 2) * GAPY + (i >= 6 ? GAPY / 2 : 0) };
      });
      for (const side of ["top", "bottom"]) lanes[side].forEach((nd, i, xs) => {
        const per = 4, row = Math.floor(i / per), col = i % per, cnt = Math.min(per, xs.length - row * per);
        pos[nd.id] = { x: cx[c] + (col - (cnt - 1) / 2) * GAPX, y: (side === "top" ? -1 : 1) * (R + 20 + row * 62) };
      });
    }
    for (const [k, xs] of Object.entries(shared)) {
      const ks = k.split(",").map(Number), mid = ks.reduce((a, b) => a + b, 0) / ks.length;
      const onCenter = g.centers.some(c => Math.abs(cx[c] - mid) < 1);   // 가운데가 다른 고른 회사 자리면 아래로 비킴
      xs.forEach((nd, i) => { pos[nd.id] = { x: mid, y: (onCenter ? 2 * R : 0) + (i - (xs.length - 1) / 2) * GAPY * (onCenter ? 1 : 1.15) + (onCenter ? 0 : (i % 2 ? 12 : -12)) }; });
    }
    return pos;
  }

  function draw(g, opts) {
    const box = $("fg-graph");
    if (!window.cytoscape) { box.innerHTML = `<p class="tiny">그래프 도구를 불러오지 못했습니다.</p>`; return; }
    if (cy) { cy.destroy(); cy = null; }
    box.innerHTML = "";
    const R = window.finUI.rel, one = g.centers.length === 1, c0 = g.centers[0];
    const sideOf = (n) => one ? n.side[c0] : (Object.keys(n.side).length > 1 ? "shared" : Object.values(n.side)[0]);
    const lay = one ? lanePositions(g, c0) : null;
    const lanes = one ? Object.entries(SIDE_LABEL).filter(([k]) => lay.lanes[k].length).map(([k, label]) => {
      const p = k === "left" ? { x: -lay.RX, y: -Math.max(1, lay.lanes.left.length > 7 ? 4 : lay.lanes.left.length / 2) * 62 - 30 }
        : k === "right" ? { x: lay.RX, y: -Math.max(1, lay.lanes.right.length > 7 ? 4 : lay.lanes.right.length / 2) * 62 - 30 }
        : k === "top" ? { x: 0, y: -lay.RY - 46 - (lay.lanes.top.rows - 1) * 70 } : { x: 0, y: lay.RY + 46 + (lay.lanes.bottom.rows - 1) * 70 };
      return { data: { id: "lane-" + k, label, lane: 1, side: k }, position: p, classes: "lane" };
    }) : [];
    const start = (id) => {   // 펼치기 시작점: 한 회사면 가운데, 새로 넣은 회사가 있으면 그 자리
      if (opts.grow && last && cy0pos[opts.grow]) return { ...cy0pos[opts.grow] };
      return { x: 0, y: 0 };
    };
    cy = cytoscape({
      container: box,
      elements: [
        ...lanes,
        ...g.nodes.map(n => ({ data: { id: n.id, label: n.name && n.name !== n.id ? n.name : n.id, center: n.center ? 1 : 0, watched: n.watched ? 1 : 0,
                                       side: n.center ? "center" : sideOf(n), out: n.in_scope === false ? 1 : 0 }, position: start(n.id) })),
        ...g.links.map((p, i) => ({ data: {
          id: "l" + i, idx: i, source: p.flow === "ba" ? p.b : p.a, target: p.flow === "ba" ? p.a : p.b,
          label: R.linkLabel(p), kind: p.mixed ? "mixed" : p.kinds[0], dir: p.flow ? 1 : 0, both: p.flow === "both" ? 1 : 0,
          conf: p.confidence, status: p.status, cc: g.centers.includes(p.a) && g.centers.includes(p.b) ? 1 : 0 } })),
      ],
      style: [
        { selector: "node", style: { label: "data(label)", "font-size": 12, color: css("--ink"), "text-valign": "bottom", "text-margin-y": 5,
                                     "background-color": css("--card"), "border-width": 3, "border-color": css("--muted"), width: 22, height: 22,
                                     "text-background-color": css("--paper"), "text-background-opacity": 0.85, "text-background-padding": 2 } },
        ...Object.entries(SIDE_COLOR).map(([k, v]) => ({ selector: `node[side = "${k}"]`, style: { "border-color": css(v), "background-color": mix(css(v), css("--card"), 0.25) } })),
        { selector: 'node[side = "shared"]', style: { "border-color": css("--ink"), "border-width": 4, width: 30, height: 30, "font-weight": 700 } },
        { selector: "node[watched = 1]", style: { "font-weight": 700 } },
        { selector: "node[out = 1]", style: { "border-style": "dashed" } },
        { selector: "node[center = 1]", style: { width: 46, height: 46, "background-color": css("--ink"), "border-color": css("--gold"), "border-width": 5,
                                                 "font-size": 15, "font-weight": 700, "text-margin-y": 6, "z-index": 10 } },
        { selector: "node.lane", style: { shape: "round-rectangle", width: 10, height: 10, "background-opacity": 0, "border-width": 0, label: "data(label)",
                                          "font-size": 11, "font-weight": 700, color: css("--muted"), "text-valign": "center", "text-margin-y": 0,
                                          "text-background-opacity": 0, events: "no", "z-index": 0 } },
        ...Object.entries(SIDE_COLOR).map(([k, v]) => ({ selector: `node.lane[side = "${k}"]`, style: { color: css(v) } })),
        { selector: "edge", style: { width: 2.2, "curve-style": "bezier", "target-arrow-shape": "none", label: "data(label)", "font-size": 10, color: css("--muted"),
                                     "text-background-color": css("--card"), "text-background-opacity": 1, "text-background-padding": 2, "text-rotation": "none" } },
        { selector: "edge[dir = 1]", style: { "target-arrow-shape": "triangle", "arrow-scale": 1.2 } },
        { selector: "edge[both = 1]", style: { "source-arrow-shape": "triangle" } },
        ...Object.entries(R.KIND_COLOR).map(([k, v]) => ({ selector: `edge[kind = "${k}"]`, style: { "line-color": css(v), "target-arrow-color": css(v), "source-arrow-color": css(v) } })),
        { selector: 'edge[kind = "투자"]', style: { "target-arrow-shape": "diamond" } },
        { selector: 'edge[kind = "mixed"]', style: { width: 4, "line-color": css("--ink"), "target-arrow-color": css("--ink"), "source-arrow-color": css("--ink"), color: css("--ink"), "font-weight": 600 } },
        { selector: "edge[cc = 1]", style: { width: 5 } },
        { selector: 'edge[conf = "추정"]', style: { "line-style": "dashed" } },
        { selector: 'edge[status = "후보"]', style: { opacity: 0.55 } },
        { selector: ".dim", style: { opacity: 0.12 } },
        { selector: "edge.hover", style: { opacity: 1, width: 5 } },
      ],
      layout: { name: "preset" }, wheelSensitivity: 0.3, maxZoom: 1.6, minZoom: 0.25,
    });
    // 펼치기: 한 점에서 제자리로 (한 회사) / 고른 회사는 가로로 고정하고 물리 배치 (여러 회사)
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (one) {
      cy.layout({ name: "preset", positions: (n) => n.hasClass("lane") ? n.position() : lay.pos[n.id()] || { x: 0, y: 0 },
                  animate: !reduce, animationDuration: 650, animationEasing: "ease-out-cubic", fit: true, padding: 36 }).run();
    } else {
      const mp = multiPositions(g);
      cy.nodes().forEach(n => { const c = Object.keys(g.nodes.find(x => x.id === n.id())?.side || {})[0]; if (c && mp[c]) n.position({ ...mp[c] }); else if (mp[n.id()]) n.position({ ...mp[n.id()] }); });
      cy.layout({ name: "preset", positions: (n) => mp[n.id()] || { x: 0, y: 0 },
                  animate: !reduce, animationDuration: 700, animationEasing: "ease-out-cubic", fit: true, padding: 36 }).run();
    }
    cy.on("tap", "node", (ev) => {
      const id = ev.target.id();
      if (ev.target.hasClass("lane")) return;
      if (ev.target.data("center")) { highlight(id); return; }
      add(id);
    });
    cy.on("mouseover", "node", (ev) => { if (!ev.target.hasClass("lane")) highlight(ev.target.id()); });
    cy.on("mouseout", "node", () => cy.elements().removeClass("dim"));
    cy.on("mouseover", "edge", (ev) => ev.target.addClass("hover"));
    cy.on("mouseout", "edge", (ev) => ev.target.removeClass("hover"));
    cy.on("tap", "edge", (ev) => { const p = last.links[ev.target.data("idx")]; if (p) showPop(p, ev.renderedPosition); });
    cy.on("tap", (ev) => { if (ev.target === cy) $("fg-pop").hidden = true; });
    cy.on("position", "node", () => {});   // (자리 기억은 하지 않음 — 다시 그리면 다시 펼침)
    cy0pos = Object.fromEntries(g.nodes.map(n => [n.id, (one ? lay.pos[n.id] : null) || { x: 0, y: 0 }]));
  }
  let cy0pos = {};

  function highlight(id) {
    if (!cy) return;
    const n = cy.$id(id), keep = n.closedNeighborhood();
    cy.elements().not(".lane").not(keep).addClass("dim");
  }

  function showPop(p, pos) {
    const R = window.finUI.rel, pop = $("fg-pop");
    const roles = Object.entries(p.roles || {}).map(([c, rl]) => {
      const other = p.a === c ? p.b : p.a;
      return `<div class="tiny">${esc(nameOf(c))}에게 ${esc(nameOf(other))} = ${rl.map(r => `<span class="badge ${R.ROLE_CLASS[r] || ""}">${esc(r)}</span>`).join("")}</div>`;
    }).join("");
    pop.innerHTML = `
      <div class="row"><b>${esc(p.a_name)} ↔ ${esc(p.b_name)}</b>${p.kinds.map(R.kindBadge).join("")}
        <button type="button" class="mini" data-close style="margin-left:auto">✕</button></div>
      ${roles}
      <p class="relx-sum">${esc(p.summary)}</p>
      <ul>${p.facets.map(f => R.facetHtml(f, false)).join("")}</ul>
      <a class="tiny click" data-goto="${esc(p.key)}">근거와 자세한 설명 — 맨 아래 '관계 설명' ↓</a>`;
    pop.hidden = false;
    const box = $("fg-graph"), narrow = box.clientWidth < 560;
    pop.classList.toggle("below", narrow);
    if (narrow) { pop.style.cssText = ""; pop.scrollIntoView({ behavior: "smooth", block: "nearest" }); return; }
    const w = Math.min(380, box.clientWidth - 16);
    pop.style.width = w + "px";
    pop.style.maxHeight = (box.clientHeight - 16) + "px";
    pop.style.left = Math.max(8, Math.min(pos.x + 12, box.clientWidth - w - 8)) + "px";
    const h = pop.offsetHeight;
    pop.style.top = box.offsetTop + Math.max(8, Math.min(pos.y + 12, box.clientHeight - h - 8)) + "px";
  }

  // 도식 아래: 가운데 회사마다 역할별 목록 (글로도 한눈에)
  function drawRoles(g) {
    const R = window.finUI.rel;
    $("fg-roles").innerHTML = g.centers.map(c => {
      const by = {};
      for (const n of g.nodes) for (const r of (n.roles[c] || [])) (by[r] ||= []).push(n);
      const rows = ROLE_ORDER.filter(r => by[r]?.length).map(r => `<div class="fgrole"><span class="badge ${R.ROLE_CLASS[r] || ""}">${esc(r)}</span>
        ${by[r].map(n => `<a class="click" data-fadd="${esc(n.id)}" title="누르면 이 회사도 펼침">${esc(n.name)}</a>`).join(" · ")}</div>`).join("");
      return `<div class="fgrolebox"><b>${esc(nameOf(c))}</b> 에게${rows || ` <span class="tiny">— 보여 줄 유의미한 관계가 없습니다${$("fg-weak").checked ? "" : " ('약한 관계도'를 켜 보세요)"}</span>`}</div>`;
    }).join("") + (g.shared.length ? `<div class="fgrolebox"><b>둘 이상과 얽힌 회사</b> ${g.shared.map(t => `<a class="click" data-fadd="${esc(t)}">${esc(nameOf(t))}</a>`).join(" · ")}</div>` : "");
  }

  // ------------------------------------------------------------ 끌어 놓기
  function bind() {
    bound = true;
    const stage = $("fg-stage"), poolBox = $("fg-poolbox");
    document.addEventListener("dragstart", (e) => {
      const el = e.target.closest?.("[data-fsym]"); if (!el) return;
      e.dataTransfer.setData("text/plain", JSON.stringify({ fsym: el.dataset.fsym, from: el.dataset.from || "pool" }));
      e.dataTransfer.effectAllowed = "move";
      stage.classList.add("dropready");
    });
    document.addEventListener("dragend", () => { stage.classList.remove("dropready", "over"); poolBox.classList.remove("over"); });
    for (const [el, cls] of [[stage, "over"], [poolBox, "over"]]) {
      el.addEventListener("dragover", (e) => { e.preventDefault(); el.classList.add(cls); });
      el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove(cls); });
    }
    const info = (e) => { try { return JSON.parse(e.dataTransfer.getData("text/plain")); } catch { return null; } };
    stage.addEventListener("drop", (e) => {
      e.preventDefault(); stage.classList.remove("over", "dropready");
      const d = info(e); if (d?.fsym && d.from !== "stage") add(d.fsym);
    });
    poolBox.addEventListener("drop", (e) => {
      e.preventDefault(); poolBox.classList.remove("over");
      const d = info(e); if (d?.fsym && d.from === "stage") remove(d.fsym);
    });
    $("fg-pool").addEventListener("click", (e) => {
      const c = e.target.closest("[data-fsym]"); if (!c) return;
      centers.includes(c.dataset.fsym) ? remove(c.dataset.fsym) : add(c.dataset.fsym);
    });
    $("fg-pool").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.matches?.("[data-fsym]")) e.target.click(); });
    $("fg-centers").addEventListener("click", (e) => { const x = e.target.closest("[data-fdel]"); if (x) remove(x.dataset.fdel); });
    $("fg-roles").addEventListener("click", (e) => { const a = e.target.closest("[data-fadd]"); if (a) add(a.dataset.fadd); });
    $("fg-q").addEventListener("input", drawPool);
    $("fg-weak").addEventListener("change", () => { store.set("graph:weak", $("fg-weak").checked); load(); });
    $("fg-per").addEventListener("change", () => { store.set("graph:per", $("fg-per").value); load(); });
    $("fg-clear").addEventListener("click", () => setCenters([]));
    $("fg-pop").addEventListener("click", (e) => {
      if (e.target.closest("[data-close]")) { $("fg-pop").hidden = true; return; }
      const g = e.target.closest("[data-goto]"); if (g) { $("fg-pop").hidden = true; window.finUI.rel.openExplain(g.dataset.goto); }
    });
    $("fg-weak").checked = !!store.get("graph:weak", false);
    $("fg-per").value = store.get("graph:per", "12");
    if (window.ResizeObserver) {
      let w = 0;
      new ResizeObserver(() => { const nw = $("fg-graph").clientWidth; if (Math.abs(nw - w) > 40 && last && cy) { w = nw; cy.resize(); cy.fit(undefined, 36); } }).observe($("fg-graph"));
    }
  }

  async function show() {
    if (!bound) bind();
    drawCenters();
    await loadPool();
    if (centers.length) await load(); else window.finUI?.rel?.loadExplain();
  }

  window.finGraph = { centers: () => centers.slice(), nameOf, set: (list) => { centers = list.map(s => String(s).toUpperCase()).slice(0, MAX); store.set("graph:centers", centers); } };
  document.addEventListener("fingraph", () => { show().catch(e => { $("fg-info").textContent = e.message; }); });
  document.addEventListener("judgment-changed", (e) => { if (e.detail === "금융" && centers.length && bound) load(); });
  document.addEventListener("click", (e) => { if (e.target.id === "theme" && last && cy) setTimeout(() => draw(last, {}), 60); });
})();
