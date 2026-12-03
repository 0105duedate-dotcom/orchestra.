// 04 보험 탭 · 신기술 위험 보험 레이더 (v64): AI·자율주행·드론·로봇 위험을 다루는 보험 상품 목록.
// 상품은 파이프라인·Claude 가 '후보'로만 올리고, 확인·관심·제외는 병철이 여기 버튼으로 정한다.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const link = (u) => /^https?:\/\//i.test(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u.replace(/^https?:\/\/(www\.)?/, "").slice(0, 70))}</a>` : esc(u);
  let meta = null, tech = "", status = "", keyword = "", openId = null, started = false, poll = null;

  const techLabel = (k) => (meta?.techs.find(t => t.key === k)?.label ?? k);

  function chips(el, label, items, cur, attr) {
    el.innerHTML = `<span class="lbl">${label}</span>` + items.map(([v, t]) =>
      `<button type="button" data-${attr}="${esc(v)}" aria-pressed="${cur === v}">${esc(t)}</button>`).join("");
  }

  function drawFilters() {
    const c = meta.counts, all = Object.values(c.tech).reduce((a, b) => a + b, 0);
    chips($("ir-tech"), "분야", [["", `모두 ${all}`], ...meta.techs.map(t => [t.key, `${t.label} ${c.tech[t.key] ?? 0}`])], tech, "t");
    chips($("ir-status"), "상태", [["", "모두"], ...meta.status.map(s => [s, `${s} ${c.status[s] ?? 0}`])], status, "s");
    const a = c.articles, run = meta.run;
    const last = meta.last?.collect ? ` · 지난번 새 기사 ${meta.last.collect.ok.reduce((x, y) => x + y.new, 0)}개, 새 상품 ${meta.last.organize?.new_products ?? 0}개` : "";
    $("ir-run-info").textContent = run.running ? "찾는 중… (1~3분)"
      : `기사 ${Object.values(a).reduce((x, y) => x + y, 0)}개 (정리 대기 ${a["대기"] ?? 0}) · ${meta.hours > 0 ? meta.hours + "시간마다 자동" : "자동 꺼짐"}${run.last_at ? " · 마지막 " + run.last_at.slice(5, 16) : ""}${last}`;
    $("ir-run").disabled = !!run.running;
  }

  // v64.3 구조 해부
  const AN = [["frame", "상품 틀"], ["who", "누가 가입·보호받나"], ["trigger", "보험사고(무엇이 일어나야 하나)"], ["parts", "담보 구성"],
    ["exclusions", "면책·빠지는 것"], ["limits", "한도·자기부담"], ["basis", "배상청구/사고발생 기준"], ["pricing", "요율 요소"],
    ["capacity", "위험을 누가 지나"], ["distribution", "판매 방식"], ["actuary", "계리 관점"], ["unknown", "아직 공개 안 된 것"], ["note", "참고"]];
  function val(v) {
    if (Array.isArray(v)) {
      if (v.length && typeof v[0] === "object") return `<table class="ins anat"><thead><tr><th>담보</th><th>누구 손해</th><th>내용</th></tr></thead><tbody>${
        v.map(x => `<tr><td class="lb">${esc(x.name)}</td><td>${esc(x.party || "")}</td><td>${esc(x.what || "")}</td></tr>`).join("")}</tbody></table>`;
      return `<ul>${v.map(x => `<li>${esc(x)}</li>`).join("")}</ul>`;
    }
    return esc(v);
  }
  function anatomyHtml(a) {
    if (!a) return `<div class="anatomy empty tiny">구조 해부 아직 없음</div>`;
    const rows = AN.filter(([k]) => a[k] && (!Array.isArray(a[k]) || a[k].length))
      .map(([k, l]) => `<dt>${l}</dt><dd class="${k === "actuary" ? "act" : ""}">${val(a[k])}</dd>`).join("");
    const src = (a.sources || []).map(link).join("<br>");
    return `<div class="anatomy"><div class="aone"><b>한 줄 정체</b> ${esc(a.one_line)}</div><dl>${rows}${src ? `<dt>해부 출처</dt><dd>${src}</dd>` : ""}</dl></div>`;
  }

  async function loadOverview() {
    const o = await (await fetch("/api/insurance/tech/overview")).json();
    if (!o.concepts) { $("ir-ov").innerHTML = "<div class='tiny'>아직 없음</div>"; return; }
    $("ir-ov").innerHTML = `<div class="ovc"><b class="ptitle">① 하나씩 — 상품을 뜯어 보는 개념</b>${o.concepts.map((c, i) =>
      `<div class="ovi"><span class="n">${i + 1}</span><div><b>${esc(c.term)}</b><div>${esc(c.plain)}</div>${c.why ? `<div class="tiny">왜 중요한가 — ${esc(c.why)}</div>` : ""}</div></div>`).join("")}</div>`
      + (o.big_picture?.length ? `<div class="ovc"><b class="ptitle">② 큰 그림 — 상품들을 묶어 보면</b>${o.big_picture.map(b =>
      `<div class="ovb"><b>${esc(b.title)}</b><div>${esc(b.body)}</div></div>`).join("")}</div>` : "")
      + `<div class="tiny">정리 ${esc((o.updated || "").slice(0, 16))}</div>`;
  }

  function card(p) {
    const open = p.id === openId;
    const rows = [["보험사", [p.insurer, p.partner && `함께: ${p.partner}`].filter(Boolean).join(" · ") || "확인 필요"],
      ["보장 종류", p.coverage], ["나라", p.country], ["출시·발표", p.launched], ["무엇을 보장하나", p.summary],
      ["보험사고 정의", p.trigger_note], ["한도·판매", p.limits]].filter(([, v]) => v);
    const src = (p.sources || []).map(link).join("<br>");
    const arts = (p.articles || []).map(a => `<div>${esc((a.published || "").slice(0, 10))} · <a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a> <span class="tiny">${esc(a.publisher || "")}</span></div>`).join("");
    return `<div class="prob ir" data-id="${p.id}">
      <div class="ph"><span class="badge s-${esc(p.status)}">${esc(p.status)}</span>
        <h3>${esc(p.name)}</h3>
        <span class="chip">${esc(techLabel(p.tech))}</span><span class="chip">${esc(p.coverage)}</span>
        ${p.country ? `<span class="chip">${esc(p.country)}</span>` : ""}
        ${p.anatomy ? `<span class="chip">해부</span>` : ""}
        <span class="tiny">${esc(p.insurer || "보험사 확인 필요")} · ${esc(p.launched || "")}${p.origin === "seed" ? " · 첫 조사" : p.origin === "pipeline" ? " · 자동 수집" : ""}</span></div>
      ${open ? `<div class="pb">
        <dl>${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}${src ? `<dt>출처</dt><dd>${src}</dd>` : ""}</dl>
        ${anatomyHtml(p.anatomy)}
        ${arts ? `<div class="hist"><b>관련 기사</b>${arts}</div>` : ""}
        <div class="decide">
          <textarea placeholder="메모 (선택) — 왜 관심·제외인지, 프로토타입에 쓸 점">${esc(p.status_memo || "")}</textarea>
          <div class="btns">${meta.status.map(s => `<button type="button" data-st="${s}"${p.status === s ? " disabled" : ""}>${s}</button>`).join("")}<span class="error"></span></div>
        </div></div>` : ""}
    </div>`;
  }

  async function loadList() {
    const qs = new URLSearchParams({ tech, status, keyword });
    let list = await (await fetch(`/api/insurance/tech?${qs}`)).json();
    if (openId) {
      const i = list.findIndex(p => p.id === openId);
      if (i >= 0) list[i] = await (await fetch(`/api/insurance/tech/${openId}`)).json();
    }
    $("ir-count").textContent = `${list.length}개`;
    $("ir-list").innerHTML = list.length ? list.map(card).join("") : `<div class="panel empty">아직 없음 — [지금 찾기]를 눌러 보세요</div>`;
  }

  async function loadArticles() {
    const arts = await (await fetch("/api/insurance/tech/articles?limit=40")).json();
    $("ir-arts").innerHTML = arts.map(a => `<div class="irart"><span class="badge">${esc(a.llm_state)}</span>
      <span class="tiny">${esc((a.published || a.collected_at || "").slice(0, 10))} · ${esc(techLabel(a.tech) || "")}</span>
      <a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a> <span class="tiny">${esc(a.publisher || "")}</span></div>`).join("") || "<div class='tiny'>아직 없음</div>";
  }

  async function loadMeta() {
    meta = await (await fetch("/api/insurance/tech/meta")).json();
    drawFilters();
    if (meta.run.running && !poll) poll = setInterval(async () => {
      await loadMeta();
      if (!meta.run.running) { clearInterval(poll); poll = null; loadList(); loadArticles(); }
    }, 5000);
  }

  async function refresh() { await loadMeta(); await loadList(); if ($("ir-arts-det").open) loadArticles(); }

  function bind() {
    $("ir-tech").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; tech = b.dataset.t; refresh(); });
    $("ir-status").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; status = b.dataset.s; refresh(); });
    let t = null;
    $("ir-keyword").addEventListener("input", e => { clearTimeout(t); t = setTimeout(() => { keyword = e.target.value.trim(); loadList(); }, 300); });
    $("ir-run").addEventListener("click", async () => { await fetch("/api/insurance/tech/run", { method: "POST" }); loadMeta(); });
    $("ir-arts-det").addEventListener("toggle", e => { if (e.target.open) loadArticles(); });
    $("ir-ov-det").addEventListener("toggle", e => { if (e.target.open) loadOverview(); });
    $("ir-list").addEventListener("click", async e => {
      const box = e.target.closest(".ir"); if (!box) return;
      const id = +box.dataset.id;
      const st = e.target.closest("button[data-st]");
      if (st) {
        const memo = box.querySelector("textarea")?.value ?? "";
        const r = await fetch(`/api/insurance/tech/${id}/status`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: st.dataset.st, memo }) });
        if (!r.ok) { box.querySelector(".error").textContent = (await r.json()).detail ?? "실패"; return; }
        return refresh();
      }
      if (e.target.closest(".ph") && !e.target.closest("a")) { openId = openId === id ? null : id; loadList(); }
    });
  }

  document.addEventListener("tabshown", e => {
    if (e.detail !== "insurance" || !$("ir-list")) return;
    if (!started) { started = true; bind(); }
    refresh().catch(() => { $("ir-list").innerHTML = `<div class="panel empty">서버에서 목록을 받지 못했습니다</div>`; });
  });
})();
