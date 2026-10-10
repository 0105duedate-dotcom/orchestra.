// 판단 사슬 (v18): Claude 판(권고·확신·이유 단계) ↔ 병철 판(결정·근거) ↔ 배운 것. 탭마다 두 줄 타임라인 + 사슬 + 판단 장부.
// window.judgmentUI.mount(el, domain, {types, compact})  — compact = '확인할 판단' 카드만 (④ 관계 검토 등)
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const API = "/api/judgment";
  const STEP_ORDER = ["전제", "근거", "추론", "반론", "결론", "확인할 것"];
  const ACT_CLASS = { "채택": "ok", "확정": "ok", "기각": "bad", "수정": "mid", "보류": "", "다시 생각": "mid", "메모": "", "제안": "c", "다시 판단": "c" };
  const ACT_HELP = { "다시 생각": "이 판단을 다시 해 달라 — 이유를 적으면 Claude 가 반영해 새 판을 씀", "메모": "결정 없이 생각만 남김 — Claude 가 읽고 배움",
                     "수정": "방향은 맞지만 고쳐서 — 무엇을 고칠지 적기", "보류": "지금은 결정하지 않음" };
  const mounts = [];

  async function api(path, opts = {}) {
    const res = await fetch(`${API}${path}`, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                               body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) {
      const d = body?.detail;
      throw new Error(typeof d === "string" ? d : Array.isArray(d) ? "입력을 확인해 주세요" : `오류 ${res.status}`);
    }
    return body;
  }

  const confB = (c) => c ? `<span class="badge jdconf c-${esc(c)}" title="확신">확신 ${esc(c)}</span>` : "";
  const recB = (r) => r ? `<span class="badge jdrec ${ACT_CLASS[r] ?? ""}">권고: ${esc(r)}</span>` : "";
  const actB = (a) => `<span class="badge jdact ${ACT_CLASS[a] ?? ""}">${esc(a)}</span>`;
  const when = (s) => esc((s || "").slice(5, 16));

  function steps(list) {
    if (!list?.length) return "";
    const sorted = [...list].sort((a, b) => STEP_ORDER.indexOf(a.kind) - STEP_ORDER.indexOf(b.kind));
    return `<ol class="jdsteps">${sorted.map(s => `<li><span class="jdk k-${esc(s.kind)}">${esc(s.kind)}</span> ${esc(s.text)}`
      + (s.source ? ` <span class="tiny">${/^https?:/.test(s.source) ? `<a href="${esc(s.source)}" target="_blank" rel="noopener">근거</a>` : esc(s.source)}</span>` : "")
      + `</li>`).join("")}</ol>`;
  }

  function evid(ev) {
    return (ev || []).map(e => e.url ? `<a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.title || "근거")}</a>` : esc(e.title)).join(" · ");
  }

  // ---------------------------------------------------------------- 관계 7칸
  function slotTable(r, editable) {
    const b = r.body || {};
    return `<div class="tscroll"><table class="ftable jdslots" data-nofold><thead><tr><th>칸</th><th>Claude 판단</th><th>이유 · 무엇을 · 근거</th>${editable ? "<th>병철</th>" : ""}</tr></thead><tbody>`
      + (b.slots || []).map(s => `<tr data-slot="${esc(s.slot)}" class="v-${esc(s.verdict)}">
          <td><b>${esc(s.label)}</b></td>
          <td><span class="badge jdv v-${esc(s.verdict)}">${esc(s.verdict)}</span> ${confB(s.confidence)}${s.basis_type ? ` <span class="badge ${s.basis_type === "공시" ? "ok" : ""}">${esc(s.basis_type)}</span>` : ""}</td>
          <td class="wrap">${esc(s.reason)}${s.item ? `<div><b>무엇을</b> ${esc(s.item)}</div>` : ""}${s.why ? `<div><b>왜</b> ${esc(s.why)}</div>` : ""}
            ${s.evidence?.length ? `<div class="tiny">${evid(s.evidence)}</div>` : ""}${s.existing?.length ? `<div class="tiny">관계도: ${s.existing.map(esc).join(" / ")}</div>` : ""}</td>
          ${editable ? `<td class="jdpick"><div class="seg" role="group">${["채택", "기각", "수정"].map(d => `<button type="button" data-d="${d}" aria-pressed="false"
              title="${d === "채택" ? "Claude 판단이 맞음" : d === "기각" ? "Claude 판단이 틀림 (반대가 맞음)" : "고쳐서 받아들임"}">${d}</button>`).join("")}</div>
            <div class="jdfix" hidden><input type="text" data-f="item" placeholder="무엇을 (예: 맞춤형 AI 칩)" value="${esc(s.item || "")}"><input type="text" data-f="why" placeholder="왜 (한 문장)" value="${esc(s.why || "")}"></div></td>` : ""}
        </tr>`).join("") + `</tbody></table></div>`;
  }

  function decisionsTable(b) {
    return `<div class="tscroll"><table class="ftable jdslots" data-nofold><thead><tr><th>칸</th><th>Claude</th><th>병철</th><th>결과</th></tr></thead><tbody>`
      + (b?.decisions || []).map(d => `<tr><td>${esc(d.label)}</td><td>${esc(d.claude)}</td><td>${actB(d.decision)}</td><td class="wrap">${esc(d.result || "")}${d.item ? ` — ${esc(d.item)}` : ""}</td></tr>`).join("")
      + `</tbody></table></div>`;
  }

  function amended(r) {
    const a = r?.body?.amended;
    return a?.length ? `<p class="tiny jdamend" title="Claude 가 병철이 답하기 전에 스스로 고친 기록">✎ 고침 ${a.map(x => `${esc(x.at)} — ${esc(x.note)}`).join(" / ")}</p>` : "";
  }

  // ---------------------------------------------------------------- 확인할 판단 (카드)
  function card(p) {
    const r = p.round, isRel = p.subject_type === "관계";
    const acts = p.actions.filter(a => a !== "확정");
    return `<article class="panel jdcard" data-type="${esc(p.subject_type)}" data-key="${esc(p.subject_key)}">
      <div class="row"><span class="badge jdtype">${esc(p.subject_type)}</span><b class="jdlabel">${esc(p.label)}</b>
        <span class="tiny">Claude ${r.n}판 · ${esc(r.action)} · ${when(r.created_at)}${p.history > 1 ? ` · 사슬 ${p.history}판` : ""}</span>
        <button type="button" class="mini" data-chain style="margin-left:auto">사슬 보기</button></div>
      <div class="row">${recB(r.recommendation)} ${confB(r.confidence)}</div>
      <p class="jdsum">${esc(r.summary)}</p>
      ${steps(r.steps)}
      ${amended(r)}
      ${isRel ? slotTable(r, true) : ""}
      ${p.memos?.length ? `<div class="tiny jdmemo">병철 메모: ${p.memos.map(m => esc(m.basis)).join(" / ")}</div>` : ""}
      <textarea data-basis rows="2" placeholder="${isRel ? "근거·생각 (다시 생각은 필수) — Claude 가 이 글로 배웁니다" : "근거 (채택 말고는 필수) — Claude 가 이 글로 배웁니다"}"></textarea>
      <div class="row jdbtns">
        ${isRel ? `<button type="button" class="send" data-rel="all" title="7칸 모두 Claude 판단이 맞다고 확정">Claude 판단대로 모두 확정</button>
                   <button type="button" class="mini" data-rel="send">칸별로 고른 대로 확정</button>` : ""}
        ${acts.map(a => `<button type="button" class="${a === "채택" ? "send" : "mini"} ${a === "기각" ? "danger" : ""}" data-act="${esc(a)}"
            title="${esc(p.meaning?.[a] || ACT_HELP[a] || "")}">${esc(a)}</button>`).join("")}
        <span class="error"></span>
      </div>
    </article>`;
  }

  // ---------------------------------------------------------------- 두 줄 타임라인
  const COLORS = () => ({ claude: css("--indigo"), ok: css("--pine"), bad: css("--clay"), mid: css("--gold"), muted: css("--muted"), line: css("--line") });

  function timelineSVG(points, width) {
    if (!points.length) return `<p class="tiny">아직 이 기간에 판단이 없습니다.</p>`;
    const C = COLORS();
    const t = (s) => new Date(s.replace(" ", "T")).getTime();
    const day = 86400000;
    const t0 = Math.floor(Math.min(...points.map(p => t(p.created_at))) / day) * day;
    const t1 = Math.ceil((Math.max(...points.map(p => t(p.created_at))) + 1) / day) * day;
    const L = 64, R = 16, W = Math.max(320, width), H = 150, yC = 44, yB = 112;
    const days = Math.max(1, Math.round((t1 - t0) / day));
    const X = (ms) => L + (ms - t0) / (t1 - t0) * (W - L - R);
    const perDay = {};
    const pos = new Map();
    for (const p of points) {
      const ai = p.who !== "byeong";
      const d = Math.floor(t(p.created_at) / day), k = `${d}|${ai ? "a" : "b"}`;
      perDay[k] = (perDay[k] || 0) + 1;
      const i = perDay[k] - 1;
      const x = X(d * day + day / 2) + ((i % 5) - 2) * 7;
      const y = (ai ? yC : yB) + (Math.floor(i / 5) * 9) * (ai ? -1 : 1);
      pos.set(String(p.id), [x, y]);
    }
    const lines = [], dots = [];
    const lastOf = {};
    for (const p of points) {
      const xy = pos.get(String(p.id));
      const prev = lastOf[p.subject];
      if (prev) {
        const [x0, y0] = pos.get(String(prev.id));
        const my = (y0 + xy[1]) / 2;
        lines.push(`<path d="M${x0},${y0} C${x0},${my} ${xy[0]},${my} ${xy[0]},${xy[1]}" class="jdlink" data-s="${esc(p.subject)}"/>`);
      }
      lastOf[p.subject] = p;
      const ai = p.who !== "byeong", other = ai && p.who !== "claude";   // other = Claude 가 아닌 다른 회사 모델 (점선)
      const cls = ai ? "c" : (ACT_CLASS[p.action] ?? "");
      const col = ai ? C.claude : cls === "ok" ? C.ok : cls === "bad" ? C.bad : cls === "mid" ? C.mid : C.muted;
      const tip = `${p.subject_label || ""}\n${whoLabel(p.who)} · ${p.action}${p.recommendation ? ` (권고 ${p.recommendation})` : ""}${p.agree != null ? ` · 일치 ${Math.round(p.agree * 100)}%` : ""}\n${(p.summary || p.basis || "").slice(0, 120)}`;
      const shape = p.kind === "초고" ? `<rect x="${xy[0] - 5}" y="${xy[1] - 5}" width="10" height="10" rx="2"`
        : p.kind === "심층 분석" ? `<path d="M${xy[0]},${xy[1] - 7} L${xy[0] + 7},${xy[1]} L${xy[0]},${xy[1] + 7} L${xy[0] - 7},${xy[1]} Z"`
        : `<circle cx="${xy[0]}" cy="${xy[1]}" r="${p.action === "메모" ? 3.5 : 6}"`;
      const fill = p.legacy || p.action === "다시 생각" ? css("--card") : col;
      const clickable = p.kind === "판단";
      dots.push(`<g class="jddot${clickable ? " click" : ""}" data-s="${esc(p.subject)}" ${clickable ? `data-type="${esc(p.subject_type)}" data-key="${esc(p.subject_key)}"` : ""}>${shape} fill="${fill}" stroke="${col}" stroke-width="2"${other ? ` stroke-dasharray="2 2"` : ""}/><title>${esc(tip)}</title></g>`);
    }
    const ticks = [];
    const step = days <= 10 ? 1 : days <= 35 ? 7 : days <= 120 ? 14 : 30;
    for (let d = 0; d <= days; d += step) {
      const ms = t0 + d * day, x = X(ms), dt = new Date(ms);
      ticks.push(`<line x1="${x}" x2="${x}" y1="20" y2="${H - 18}" class="jdgrid"/><text x="${x}" y="${H - 4}" class="jdtick" text-anchor="middle">${dt.getMonth() + 1}/${dt.getDate()}</text>`);
    }
    return `<svg class="jdsvg" viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="Claude 와 병철의 판단 타임라인">
      ${ticks.join("")}
      <line x1="${L}" x2="${W - R}" y1="${yC}" y2="${yC}" class="jdlane"/><line x1="${L}" x2="${W - R}" y1="${yB}" y2="${yB}" class="jdlane"/>
      <text x="4" y="${yC + 4}" class="jdlanel">${points.some(p => p.who?.startsWith("ai:")) ? "AI" : "Claude"}</text><text x="4" y="${yB + 4}" class="jdlanel">병철</text>
      ${lines.join("")}${dots.join("")}</svg>`;
  }

  function trendBars(trend) {
    if (!trend?.length) return `<span class="tiny">병철의 결정이 쌓이면 일치율 추이가 보입니다.</span>`;
    return `<span class="jdtrend" title="주마다: 병철이 Claude 권고를 그대로 받아들인 비율">${trend.slice(-12).map(w =>
      `<span class="bar" style="--h:${Math.max(4, w.rate)}%" title="${esc(w.week)} 주 · ${w.rate}% (${w.n}건)"><i></i><b>${w.rate}</b></span>`).join("")}</span>`;
  }

  // ---------------------------------------------------------------- 사슬
  function chainHTML(c) {
    const rs = c.rounds;
    return `<div class="row"><b class="ptitle">사슬 — ${esc(c.label)}</b><span class="badge">${esc(c.subject_type)}</span><span class="badge ${c.state === "확인 대기" ? "s-후보" : c.state === "Claude 차례" ? "mid" : "ok"}">${esc(c.state)}</span>
        <button type="button" class="mini" data-close style="margin-left:auto">닫기</button></div>
      <ol class="jdchainlist">${rs.map((r, i) => `<li class="jdr ${r.who === "byeong" ? "byeong" : "claude"}${r.legacy ? " legacy" : ""}">
        <div class="row"><b>${esc(whoLabel(r.who))} ${r.n}판</b> ${actB(r.action)} ${r.who !== "byeong" ? recB(r.recommendation) + confB(r.confidence) : ""}
          ${r.agree != null ? `<span class="badge" title="Claude 직전 권고와 같은 정도">일치 ${Math.round(r.agree * 100)}%</span>` : ""}
          ${r.legacy ? `<span class="badge">예전 기록</span>` : ""}<span class="tiny">${when(r.created_at)}</span></div>
        ${r.summary ? `<p class="jdsum">${esc(r.summary)}</p>` : ""}
        ${r.who !== "byeong" ? steps(r.steps) + amended(r) : ""}
        ${r.who !== "byeong" && c.subject_type === "관계" && r.body?.slots ? slotTable(r, false) : ""}
        ${r.basis ? `<p class="jdbasis"><b>${r.who === "byeong" ? "근거" : "메모"}</b> ${esc(r.basis)}</p>` : ""}
        ${r.who === "byeong" && r.body?.decisions ? decisionsTable(r.body) : ""}
        ${r.lesson ? `<p class="jdlesson"><b>Claude 가 배운 것</b> ${esc(r.lesson)}</p>` : r.who === "byeong" && !r.legacy && r.action !== "메모" ? `<p class="tiny">Claude 가 다음 작업 때 이 판을 읽고 배운 것을 적습니다.</p>` : ""}
        ${i < rs.length - 1 ? `<div class="jdarrow">↓</div>` : ""}</li>`).join("")}</ol>`;
  }

  // ---------------------------------------------------------------- 판단 장부
  function rulesHTML(rules, domain) {
    const groups = {};
    for (const r of rules) (groups[r.category] ??= []).push(r);
    return `<p class="tiny" style="margin:4px 0 8px">병철의 결정·근거에서 Claude 가 뽑은 판단 규칙. Claude 는 판단하기 전에 켜진 규칙을 모두 읽습니다. 끄거나 직접 적을 수 있습니다.</p>`
      + (rules.length ? Object.entries(groups).map(([g, rs]) => `<div class="jdrg"><b class="tiny">${esc(g)}</b><ul>${rs.map(r => `
          <li class="${r.state === "꺼짐" ? "off" : ""}" data-rule="${r.id}"><span>${esc(r.rule)}</span>
            <span class="tiny">강도 ${r.strength}${r.source ? ` · ${esc(r.source)}` : ""}${r.created_by === "byeong" ? " · 병철" : ""}${r.examples?.length ? ` · 근거 ${r.examples.length}` : ""}</span>
            <button type="button" class="mini" data-toggle="${r.id}">${r.state === "켜짐" ? "끄기" : "켜기"}</button>
            <button type="button" class="mini danger" data-del="${r.id}">지우기</button></li>`).join("")}</ul></div>`).join("")
        : `<p class="tiny">아직 규칙이 없습니다 — 병철의 결정이 쌓이면 Claude 가 적습니다.</p>`)
      + `<form class="row jdruleform"><input type="text" name="category" placeholder="갈래 (예: 근거의 질)" style="width:150px" required>
          <input type="text" name="rule" placeholder="규칙 한 문장 — 직접 적기" style="flex:1;min-width:220px" required minlength="10">
          <input type="hidden" name="domain" value="${esc(domain)}"><button type="submit" class="mini">적기</button><span class="error"></span></form>`;
  }

  // ---------------------------------------------------------------- 붙이기
  function mount(el, domain, opts = {}) {
    let m = mounts.find(x => x.el === el);
    if (!m) {
      m = { el, domain, opts, days: 30 };
      mounts.push(m);
      el.innerHTML = opts.compact
        ? `<div class="jdinbox"></div>`
        : `<div class="panel jdhead"><div class="row"><b class="ptitle">판단 사슬 — ${esc(domain)}</b><span class="jdstats tiny"></span></div>
             <p class="tiny" style="margin:4px 0 0">Claude 가 수집·제안할 때마다 <b>권고·확신·이유(전제→근거→추론→반론→결론)</b>를 남기고, 병철이 채택·기각·수정·다시 생각·메모로 답하면 다음 판이 됩니다.
             Claude 는 병철의 근거를 읽고 판단 장부에 규칙을 쌓아 다음 판단에 씁니다(머신러닝이 아니라 기록을 읽는 방식). <b>일치율</b> = 병철이 Claude 권고를 그대로 받아들인 비율.</p>
             <div class="jdtrendrow"></div></div>
           <div class="panel" data-fold="jd-inbox-${esc(domain)}"><div class="row"><b class="ptitle">확인할 판단</b><span class="tiny jdcount"></span></div><div class="jdinbox"></div></div>
           <div class="panel" data-fold="jd-time-${esc(domain)}"><div class="row"><b class="ptitle">시간에 따른 판단 — Claude 줄 · 병철 줄</b>
               <select class="jddays" style="margin-left:auto"><option value="14">2주</option><option value="30" selected>30일</option><option value="90">90일</option><option value="0">전체</option></select></div>
             <div class="jdtime"></div>
             <p class="tiny jdlegend"><span class="lg" style="--c:var(--indigo)"></span>Claude 판 <span class="lg" style="--c:var(--pine)"></span>채택·확정
               <span class="lg" style="--c:var(--clay)"></span>기각 <span class="lg" style="--c:var(--gold)"></span>수정·다시 생각 <span class="lg" style="--c:var(--muted)"></span>보류·메모
               · 속 빈 점 = 예전 기록·다시 생각 · 네모 = 초고 · 마름모 = 심층 분석 · 선 = 같은 대상의 다음 판. 점을 누르면 아래에 사슬이 펼쳐집니다.</p></div>
           <div class="panel jdchain" hidden></div>
           <div class="panel" data-fold="jd-rules-${esc(domain)}"><div class="row"><b class="ptitle">판단 장부</b><span class="tiny jdrulecount"></span></div><div class="jdrules"></div></div>`;
      el.addEventListener("click", (e) => onClick(m, e));
      el.addEventListener("change", (e) => { if (e.target.matches(".jddays")) { m.days = +e.target.value; load(m); } });
      el.addEventListener("submit", (e) => onRule(m, e));
    }
    return load(m);
  }

  async function load(m) {
    const types = m.opts.types ? `&types=${encodeURIComponent(m.opts.types.join(","))}` : "";
    try {
      const pend = await api(`/pending?domain=${encodeURIComponent(m.domain)}${types}`);
      const inbox = m.el.querySelector(".jdinbox");
      inbox.innerHTML = pend.length ? pend.map(card).join("")
        : `<p class="tiny">${m.opts.compact ? "확인을 기다리는 관계 검토가 없습니다. 매일 아침 관계 탐구가 2~4쌍을 7칸으로 검토해 올립니다." : "지금 확인할 판단이 없습니다."}</p>`;
      if (m.opts.compact) { m.opts.onCount?.(pend.length); return; }
      m.el.querySelector(".jdcount").textContent = pend.length ? `${pend.length}건` : "";
      const tl = await api(`/timeline?domain=${encodeURIComponent(m.domain)}&days=${m.days}`);
      const st = tl.stats;
      m.el.querySelector(".jdstats").innerHTML = [
        st.agree_all != null ? `일치율 <b>${st.agree_all}%</b> (최근 10건 ${st.agree_recent}%, 결정 ${st.decisions}건)` : "일치율 — (아직 결정 없음)",
        `확인 대기 ${st.waiting}`, `Claude 차례 ${st.claude_turn}`, st.unreviewed ? `Claude 가 아직 안 읽은 병철 판 ${st.unreviewed}` : "", `규칙 ${st.rules}`,
      ].filter(Boolean).join(" · ");
      m.el.querySelector(".jdtrendrow").innerHTML = trendBars(st.trend);
      const box = m.el.querySelector(".jdtime");
      box.innerHTML = timelineSVG(tl.points, box.clientWidth || 900);
      const rules = await api(`/rules?domain=${encodeURIComponent(m.domain)}`);
      m.el.querySelector(".jdrulecount").textContent = rules.length ? `${rules.filter(r => r.state === "켜짐").length}개 켜짐` : "";
      m.el.querySelector(".jdrules").innerHTML = rulesHTML(rules, m.domain);
    } catch (e) {
      m.el.querySelector(".jdinbox").innerHTML = `<p class="error">${esc(e.message)}</p>`;
    }
  }

  async function showChain(m, type, key) {
    const box = m.el.querySelector(".jdchain");
    if (!box) return;
    try {
      const c = await api(`/chain?type=${encodeURIComponent(type)}&key=${encodeURIComponent(key)}`);
      box.innerHTML = chainHTML(c);
      box.hidden = false;
      box.scrollIntoView({ behavior: "smooth", block: "nearest" });
      m.el.querySelectorAll(".jdlink").forEach(l => l.classList.toggle("hl", l.dataset.s === `${type}:${key}`));
    } catch (e) { box.hidden = false; box.innerHTML = `<p class="error">${esc(e.message)}</p>`; }
  }

  async function onClick(m, e) {
    const dot = e.target.closest(".jddot.click");
    if (dot) return showChain(m, dot.dataset.type, dot.dataset.key);
    if (e.target.closest("[data-close]")) { m.el.querySelector(".jdchain").hidden = true; return; }
    const cardEl = e.target.closest(".jdcard");
    if (e.target.closest("[data-chain]") && cardEl) {
      const full = mounts.find(x => !x.opts.compact && x.domain === m.domain);
      if (full && !m.opts.compact) return showChain(full, cardEl.dataset.type, cardEl.dataset.key);
      return openChainDialog(cardEl.dataset.type, cardEl.dataset.key);
    }
    const seg = e.target.closest(".seg button");
    if (seg) {
      const tr = seg.closest("tr");
      tr.querySelectorAll(".seg button").forEach(b => b.setAttribute("aria-pressed", b === seg));
      const verdict = tr.className.match(/v-(\S+)/)?.[1];
      tr.querySelector(".jdfix").hidden = !(seg.dataset.d === "수정" || (seg.dataset.d === "기각" && verdict !== "있음"));
      return;
    }
    const rel = e.target.closest("[data-rel]");
    const act = e.target.closest("[data-act]");
    if (!(rel || act) || !cardEl) return;
    const err = cardEl.querySelector(".error");
    const basis = cardEl.querySelector("[data-basis]").value.trim();
    const body = { type: cardEl.dataset.type, key: cardEl.dataset.key, basis: basis || null };
    if (rel) {
      const rows = [...cardEl.querySelectorAll("tr[data-slot]")];
      body.action = "확정";
      body.decisions = rows.map(tr => {
        const chosen = rel.dataset.rel === "all" ? "채택" : tr.querySelector(".seg button[aria-pressed=true]")?.dataset.d;
        return { slot: tr.dataset.slot, decision: chosen, item: tr.querySelector('[data-f="item"]').value || null, why: tr.querySelector('[data-f="why"]').value || null };
      });
      const miss = body.decisions.filter(d => !d.decision).length;
      if (miss) { err.textContent = `아직 고르지 않은 칸이 ${miss}개 있습니다.`; return; }
    } else body.action = act.dataset.act;
    err.textContent = "";
    cardEl.querySelectorAll("button").forEach(b => { b.disabled = true; });
    try {
      await api("/decide", { method: "POST", body });
      document.dispatchEvent(new Event("notes-changed"));
      document.dispatchEvent(new CustomEvent("judgment-changed", { detail: m.domain }));
    } catch (x) {
      err.textContent = x.message;
      cardEl.querySelectorAll("button").forEach(b => { b.disabled = false; });
    }
  }

  async function onRule(m, e) {
    const f = e.target.closest(".jdruleform");
    if (!f) return;
    e.preventDefault();
    const d = Object.fromEntries(new FormData(f));
    try { await api("/rules", { method: "POST", body: d }); load(m); }
    catch (x) { f.querySelector(".error").textContent = x.message; }
  }

  // 규칙 켜기·끄기·지우기 (위임)
  document.addEventListener("click", async (e) => {
    const t = e.target.closest("[data-toggle]"), d = e.target.closest(".jdrules [data-del]");
    if (!t && !d) return;
    const li = (t || d).closest("[data-rule]");
    const m = mounts.find(x => x.el.contains(li));
    try {
      if (t) await api(`/rules/${t.dataset.toggle}`, { method: "PATCH", body: { state: li.classList.contains("off") ? "켜짐" : "꺼짐" } });
      else {
        if (!d.dataset.arm) { d.dataset.arm = "1"; d.textContent = "한 번 더"; setTimeout(() => { delete d.dataset.arm; d.textContent = "지우기"; }, 3000); return; }
        await api(`/rules/${d.dataset.del}`, { method: "DELETE" });
      }
      if (m) load(m);
    } catch (x) { alert(x.message); }
  });

  let dlg = null;
  async function openChainDialog(type, key) {
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.className = "jddialog";
      document.body.appendChild(dlg);
      dlg.addEventListener("click", (e) => { if (e.target === dlg || e.target.closest("[data-close]")) dlg.close(); });
    }
    try { dlg.innerHTML = `<div class="panel">${chainHTML(await api(`/chain?type=${encodeURIComponent(type)}&key=${encodeURIComponent(key)}`))}</div>`; }
    catch (e) { dlg.innerHTML = `<div class="panel"><p class="error">${esc(e.message)}</p><button type="button" data-close class="mini">닫기</button></div>`; }
    dlg.showModal();
  }

  // 결정하면 같은 분야의 모든 화면을 새로
  document.addEventListener("judgment-changed", (e) => { for (const m of mounts) if (m.domain === e.detail) load(m); });
  // 창 크기가 바뀌면 타임라인 다시 그림
  let rz = null;
  window.addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => mounts.filter(m => !m.opts.compact && m.el.offsetParent).forEach(load), 400); });

  window.judgmentUI = { mount, reload: (domain) => mounts.filter(m => !domain || m.domain === domain).forEach(load), openChain: openChainDialog };
})();
