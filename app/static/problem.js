// 문제 정의 탭 (5단계): 후보 카드, 보험가능성 판정 표, 채택·보류·기각 버튼.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const when = (s) => (s && s.length >= 16 ? s.slice(5, 16) : s ?? "");
  const WHO_LABEL = { byeong: "병철", claude: "Claude", meta: "Meta" };
  const FIELDS = [
    ["victim", "누가 피해를 입나"],
    ["loss", "무엇을 잃나"],
    ["freq_severity", "빈도·심도"],
    ["cost_bearer", "지금 비용 부담자"],
    ["why_unsolved", "왜 시장이 안 풀었나"],
  ];

  let meta = null;
  let status = "후보";     // 처음엔 결정할 것(후보)부터 보여준다
  let openId = null;
  let started = false;
  let timer = null;

  function fillStatus(counts) {
    const el = $("p-status");
    const all = Object.values(counts).reduce((a, b) => a + b, 0);
    el.innerHTML = `<span class="lbl">상태</span>`
      + [["", `모두 ${all}`], ...meta.status.map(s => [s, `${s} ${counts[s] ?? 0}`])]
        .map(([v, t]) => `<button type="button" data-v="${esc(v)}" aria-pressed="${status === v}">${esc(t)}</button>`)
        .join("");
  }

  function gradesHtml(p) {
    return `<span class="grades" title="보험가능성 1차 판정">${p.insurability
      .map(i => `<span class="${i.grade ? "g-" + i.grade : "g-none"}" title="${esc(i.label)}">${i.grade ?? "·"}</span>`)
      .join("")}</span>`;
  }

  function linkify(url) {
    const safe = /^https?:\/\//i.test(url);
    return safe ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(url)}</a>` : esc(url);
  }

  function bodyHtml(p) {
    const rows = FIELDS.filter(([k]) => p[k]).map(([k, l]) => `<dt>${l}</dt><dd>${esc(p[k])}</dd>`).join("");
    const src = p.sources.length ? `<dt>출처</dt><dd>${p.sources.map(linkify).join("<br>")}</dd>` : "";
    const ins = p.insurability.map(i => `
      <tr><td class="gr ${i.grade ? "g-" + i.grade : "g-none"}">${i.grade ?? "–"}</td>
          <td class="lb">${esc(i.label)}</td><td>${esc(i.memo ?? (i.grade ? "" : "아직 판정 전"))}</td></tr>`).join("");
    const hist = (p.decisions ?? []).map(n =>
      `<div>${esc(when(n.created_at))} · <b>${esc(n.body.split("→").pop().split("(")[0].trim())}</b> — ${esc(n.basis)} <span>(기억 저장소 #${n.id})</span></div>`
    ).join("");
    return `
      <div class="pb">
        ${rows || src ? `<dl>${rows}${src}</dl>` : ""}
        <table class="ins"><thead><tr><th>판정</th><th>요건</th><th>근거</th></tr></thead><tbody>${ins}</tbody></table>
        <div class="decide">
          <textarea placeholder="판단 근거 (필수) — 왜 채택·보류·기각하는지"></textarea>
          <div class="btns">
            ${meta.decisions.map(d => `<button type="button" data-d="${d}" disabled${p.status === d ? ' title="이미 이 상태입니다"' : ""}>${d}</button>`).join("")}
            <span class="error"></span>
          </div>
        </div>
        ${hist ? `<div class="hist">${hist}</div>` : ""}
      </div>`;
  }

  function cardHtml(p) {
    return `
      <article class="prob" data-id="${p.id}">
        <div class="ph" tabindex="0">
          <span class="badge s-${esc(p.status)}">${esc(p.status)}</span>
          <h3>${esc(p.title)}</h3>
          ${gradesHtml(p)}
          <span class="ref">#${p.id} · ${esc(WHO_LABEL[p.created_by] ?? p.created_by)} · ${esc(when(p.created_at))}</span>
        </div>
      </article>`;
  }

  async function load() {
    const q = new URLSearchParams();
    const kw = $("p-keyword").value.trim();
    if (kw) q.set("keyword", kw);
    const all = await (await fetch("/api/problems?" + q)).json();
    const counts = {};
    for (const p of all) counts[p.status] = (counts[p.status] ?? 0) + 1;
    fillStatus(counts);
    const shown = status ? all.filter(p => p.status === status) : all;
    $("p-count").textContent = `${shown.length}건`;
    $("problems").innerHTML = shown.length
      ? shown.map(cardHtml).join("")
      : `<div class="panel empty"><b>${status ? `'${esc(status)}' 상태인 문제가 없습니다` : "아직 문제가 없습니다"}</b>데스크톱 앱에서 "이번 주 문제 후보 조사해서 넣어줘"라고 요청하면 여기에 쌓입니다.</div>`;
    if (openId !== null && shown.some(p => p.id === openId)) await openCard(openId);
    else openId = null;
  }

  async function openCard(id) {
    const card = $("problems").querySelector(`.prob[data-id="${id}"]`);
    if (!card) return;
    const res = await fetch(`/api/problems/${id}`);
    if (!res.ok) return;
    const p = await res.json();
    card.querySelector(".pb")?.remove();
    card.insertAdjacentHTML("beforeend", bodyHtml(p));
    openId = id;
    const ta = card.querySelector(".decide textarea");
    const btns = [...card.querySelectorAll(".decide button")];
    const sync = () => btns.forEach(b => { b.disabled = !ta.value.trim() || b.dataset.d === p.status; });
    ta.addEventListener("input", sync);
    btns.forEach(b => b.addEventListener("click", () => decide(p, b.dataset.d, ta.value, card)));
  }

  async function decide(p, decision, basis, card) {
    const err = card.querySelector(".decide .error");
    err.textContent = "";
    const res = await fetch(`/api/problems/${p.id}/decision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision, basis }),
    });
    if (!res.ok) {
      const e = await res.json().catch(() => ({}));
      err.textContent = "실패: " + (Array.isArray(e.detail) ? e.detail.map(d => d.msg).join(", ") : e.detail ?? res.status);
      return;
    }
    // 결정한 카드가 지금 필터에서 사라지지 않도록, 그 상태의 목록으로 옮겨 펼쳐 둔다.
    status = decision;
    openId = p.id;
    await load();
    document.dispatchEvent(new Event("notes-changed"));
  }

  async function onAdd(e) {
    e.preventDefault();
    $("pf-error").textContent = "";
    const v = (id) => $(id).value.trim() || null;
    const payload = {
      title: $("pf-title").value.trim(),
      ...Object.fromEntries(FIELDS.map(([k]) => [k, v("pf-" + k)])),
      sources: $("pf-sources").value.split("\n").map(s => s.trim()).filter(Boolean),
    };
    const res = await fetch("/api/problems", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const e2 = await res.json().catch(() => ({}));
      $("pf-error").textContent = "실패: " + (Array.isArray(e2.detail) ? e2.detail.map(d => d.msg).join(", ") : e2.detail ?? res.status);
      return;
    }
    const saved = await res.json();
    $("p-form").reset();
    $("p-add").open = false;
    status = "후보";
    openId = saved.id;
    await load();
  }

  async function init() {
    meta = await (await fetch("/api/problems/meta")).json();
    $("p-status").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-v]");
      if (!b) return;
      status = b.dataset.v;
      load();
    });
    $("p-keyword").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 250); });
    $("p-form").addEventListener("submit", onAdd);
    const toggle = (e) => {
      const head = e.target.closest(".prob > .ph");
      if (!head) return;
      const id = Number(head.parentElement.dataset.id);
      if (openId === id) { head.parentElement.querySelector(".pb")?.remove(); openId = null; }
      else { $("problems").querySelectorAll(".pb").forEach(x => x.remove()); openCard(id); }
    };
    $("problems").addEventListener("click", toggle);
    $("problems").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.matches(".ph")) toggle(e); });
    await load();
  }

  document.addEventListener("tabshown", (e) => {
    if (e.detail !== "problem") return;
    if (!started) { started = true; init(); } else if (meta) load();
    window.judgmentUI?.mount(document.getElementById("p-judgment"), "문제 정의");   // 판단 사슬 (v18)
  });
  document.addEventListener("judgment-changed", (e) => { if (e.detail === "문제 정의" && started && meta) load(); });
})();
