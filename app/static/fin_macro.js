// 금융 ⑧ 거시경제 — 분야별 주간 정리 (v38, 병철 요청 2026-10-21 '각 거시분야에 맞는 장표들을 모아서 요약 및 정리').
// 분야 칸 안: 이번 주 정리(Claude 정기 작업, 지난 주 판 고르기) → orchestra 지표 지금 값 → 공식 자료 → 리포트 → (yt_charts.js 가 붙이는) 유튜브 장표.
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const inline = (s) => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  function md(text) {   // 짧은 마크다운: 제목 · 목록 · 굵게 · 링크 · 문단
    const out = []; let list = null;
    const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
    for (const raw of String(text || "").split(/\n/)) {
      const line = esc(raw.trimEnd());
      let m;
      if (!line.trim()) { close(); continue; }
      if ((m = line.match(/^(#{1,4})\s+(.*)/))) { close(); out.push(`<h${Math.min(6, m[1].length + 3)}>${inline(m[2])}</h${Math.min(6, m[1].length + 3)}>`); continue; }
      if ((m = line.match(/^\s*[-*]\s+(.*)/))) { if (list !== "ul") { close(); out.push("<ul>"); list = "ul"; } out.push(`<li>${inline(m[1])}</li>`); continue; }
      if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== "ol") { close(); out.push("<ol>"); list = "ol"; } out.push(`<li>${inline(m[1])}</li>`); continue; }
      close(); out.push(`<p>${inline(line)}</p>`);
    }
    close();
    return out.join("");
  }
  const num = (v) => v == null ? "–" : Math.abs(v) >= 1000 ? (+v).toLocaleString(undefined, { maximumFractionDigits: 1 }) : (+v).toLocaleString(undefined, { maximumFractionDigits: 3 });
  const chg = (v, u) => v == null ? "" : `<span class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : ""}${u === "bp" ? Math.round(v) + "bp" : v + "%"}</span>`;

  function briefHtml(b, weeks, theme) {
    if (!b) return `<div class="mbbrief empty"><p class="tiny">아직 이 분야의 주간 정리가 없습니다 — 매주 월요일 아침 Claude 정기 작업이 공식 자료·리포트·유튜브 장표를 모아 씁니다.</p></div>`;
    const sig = (b.signals || []).length ? `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>무엇이</th><th>지금</th><th>방향</th><th>왜 중요한가</th></tr></thead><tbody>${b.signals.map(s => `<tr><td><b>${esc(s.what)}</b></td><td>${esc(s.now)}</td><td>${esc(s.direction)}</td><td>${esc(s.why)}</td></tr>`).join("")}</tbody></table></div>` : "";
    const watch = (b.watch || []).length ? `<div><b class="tiny">다음에 볼 것</b><ul class="mbwatch">${b.watch.map(w => `<li><b>${esc(w.when)}</b> ${esc(w.what)}${w.why ? ` — <span class="tiny">${esc(w.why)}</span>` : ""}</li>`).join("")}</ul></div>` : "";
    const src = (b.sources || []).length ? `<details class="ytsec"><summary>그 밖에 쓴 출처 ${b.sources.length}</summary><ul>${b.sources.map(s => `<li>${inline(esc(String(s)))}</li>`).join("")}</ul></details>` : "";
    return `<div class="mbbrief">
      <div class="row"><b class="ptitle">주간 정리</b><span class="tiny">${esc(b.week)} 주 · ${esc(String(b.created_at || "").slice(5, 16))} · ${b.created_by === "claude" ? "Claude" : esc(window.whoLabel?.(b.created_by) || b.created_by)}</span>
        ${weeks.length > 1 ? `<label class="field" style="margin-left:auto">지난 정리 <select data-mbweek="${esc(theme)}">${weeks.map(w => `<option${w === b.week ? " selected" : ""}>${esc(w)}</option>`).join("")}</select></label>` : ""}</div>
      <p class="mbhead">${esc(b.headline)}</p>
      <div class="md">${md(b.body)}</div>${sig}${watch}${src}</div>`;
  }

  function indHtml(xs) {
    if (!(xs || []).length) return "";
    return `<div class="mbind"><b class="tiny">orchestra 지표 — 지금 (1주 · 1달 변화)</b><div class="mbchips">${xs.map(x => `<span class="mbchip" title="${esc(`${x.freq} · ${x.date} 기준`)}"><b>${esc(x.name)}</b> ${num(x.value)}${x.unit && !/^(pt|지수)$/.test(x.unit) ? esc(x.unit === "%" || x.unit === "%p" ? x.unit : " " + x.unit) : ""} ${x.chg_w != null ? `1주 ${chg(x.chg_w, x.chg_unit)}` : ""} ${x.chg_m != null ? `${x.freq === "월별" ? "전달" : "1달"} ${chg(x.chg_m, x.chg_unit)}` : ""}</span>`).join("")}</div></div>`;
  }

  function itemHtml(it) {
    return `<article class="chcard mbitem" data-mbitem="${it.id}">
      <div class="chhead"><span class="chscope ${it.kind === "공식" ? "sc-macro" : "sc-sector"}">${esc(it.kind)}</span><b class="chtitle">${esc(it.title)}</b></div>
      <div class="tiny chsrc"><a href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.source)}</a>${it.published ? ` · ${esc(it.published)}` : ""}${it.kind === "리포트" ? " · 요약만 (원문·그림은 출처에서)" : ""}</div>
      <div class="chbody${it.image_url_local ? "" : " noimg"}">
        ${it.image_url_local ? `<a class="chimg" href="${esc(it.image_url_local)}" target="_blank" rel="noopener"><img loading="lazy" alt="${esc(it.title)}" src="${esc(it.image_url_local)}"></a>` : ""}
        <div class="chtext md">${md(it.points)}</div></div>
      ${(it.numbers || []).length ? `<div class="mbchips">${it.numbers.map(n => `<span class="mbchip"><b>${esc(n.what)}</b> ${esc(n.value)}${n.when ? ` <span class="tiny">(${esc(n.when)})</span>` : ""}</span>`).join("")}</div>` : ""}
      <div class="row chfoot"><span style="margin-left:auto"><button type="button" class="mini danger" data-mbdel="${it.id}">지우기</button></span></div>
    </article>`;
  }

  // 분야 칸 안쪽 (유튜브 장표 html 은 yt_charts.js 가 넘김)
  function groupInner(t, ytHtml) {
    if (!t) return ytHtml ? `<div class="chlist">${ytHtml}</div>` : "";
    const off = (t.items || []).filter(x => x.kind === "공식"), rep = (t.items || []).filter(x => x.kind === "리포트");
    const sec = (title, n, body, open) => n ? `<details class="mbsec"${open ? " open" : ""}><summary><b>${title}</b> <span class="tiny">${n}</span></summary><div class="chlist">${body}</div></details>` : "";
    return `<p class="tiny mbabout">${esc(t.about)}</p>
      <div data-mbbrief="${esc(t.theme)}">${briefHtml(t.brief, t.weeks || [], t.theme)}</div>
      ${indHtml(t.indicators)}
      ${sec("공식 기관 자료", off.length, off.map(itemHtml).join(""), true)}
      ${sec("증권사 · 기관 리포트", rep.length, rep.map(itemHtml).join(""), true)}
      ${ytHtml ? sec("유튜브 장표", (ytHtml.match(/class="chcard/g) || []).length, ytHtml, true) : ""}`;
  }

  async function load() {
    const r = await fetch("/api/finance/macro-brief");
    if (!r.ok) throw new Error(`거시 정리를 못 불러왔습니다 (${r.status})`);
    return r.json();
  }

  function wire(root, reload) {
    if (root._mbwired) return;
    root._mbwired = true;
    root.addEventListener("change", async (e) => {
      const s = e.target.closest("select[data-mbweek]"); if (!s) return;
      const theme = s.dataset.mbweek;
      try {
        const b = await (await fetch(`/api/finance/macro-brief/brief?theme=${encodeURIComponent(theme)}&week=${encodeURIComponent(s.value)}`)).json();
        const weeks = [...s.options].map(o => o.value);
        root.querySelector(`[data-mbbrief="${CSS.escape(theme)}"]`).innerHTML = briefHtml(b, weeks, theme);
      } catch (err) { alert(err.message); }
    });
    root.addEventListener("click", async (e) => {
      const b = e.target.closest("button[data-mbdel]"); if (!b) return;
      if (!confirm("이 자료를 지울까요? (주간 정리 글은 그대로)")) return;
      try { await fetch(`/api/finance/macro-brief/items/${b.dataset.mbdel}`, { method: "DELETE" }); await reload(); } catch (err) { alert(err.message); }
    });
  }

  window.finMacro = { load, groupInner, wire, md };
})();
