// 금융 탭 ⑨ 리포트 대결 (v47, 병철 2026-11-13 '내가 보유한 기업에 대한 매수리포트와 매도리포트끼리 대결하도록 하는 시스템 — 신문 말고 따로').
// 서버 app/modules/finance/duel.py: 보유 종목마다 fin_views(애널리스트·기관 리포트 요약)를 매수 편(긍정)·매도 편(부정)으로 나누고,
//   무료 LLM 이 ① 편마다 여는 주장 ② 서로 반박 ③ 심판의 쟁점 정리를 쓴다. 재료 번호 R = 리포트 · N = 기사 · F = 사실.
// 색은 한국식: 매수 편 = 빨강 계열(--clay), 매도 편 = 파랑 계열(--indigo). 사라·팔라는 없음 — 심판은 쟁점마다 근거의 기울기와 확인할 것만.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  let inited = false, ov = null, det = null, sym = "", duelId = null, poll = null;
  const LEAN = { "매수 쪽": "g", "매도 쪽": "b", "팽팽": "m", "아직 모름": "" };
  const SIDE = { bull: ["매수 편", "g"], bear: ["매도 편", "b"] };

  async function api(path, opts = {}) {
    const r = await fetch(`/api/finance${path}`, opts);
    const body = await r.json().catch(() => null);
    if (!r.ok) throw new Error(typeof body?.detail === "string" ? body.detail : `오류 ${r.status}`);
    return body;
  }
  const md = (d) => (d || "").slice(5, 10).replace("-", "/");
  const hm = (s) => `${md(s)} ${String(s || "").slice(11, 16)}`;
  const sgn = (v) => v == null ? "–" : `${v > 0 ? "+" : ""}${Number(v).toFixed(1)}%`;
  const paras = (s) => String(s || "").split(/\n+/).map(x => x.trim()).filter(Boolean).map(x => `<p>${esc(x)}</p>`).join("");
  const tallyText = (t) => t ? `<span class="dl-t g">매수 쪽 ${t["매수 쪽"] ?? 0}</span> · <span class="dl-t m">팽팽 ${t["팽팽"] ?? 0}</span> · <span class="dl-t b">매도 쪽 ${t["매도 쪽"] ?? 0}</span>${t["아직 모름"] ? ` · 아직 모름 ${t["아직 모름"]}` : ""}` : "";

  // 재료 번호 → 무엇인지 (근거 딱지에 마우스를 올리면 보임, 누르면 아래 재료로)
  function refMap(m) {
    const out = {};
    for (const s of ["bull", "bear", "bench"]) for (const r of m?.[s] || []) out[r.ref] = `${r.house || "기관 미상"} ${r.day || ""} — ${(r.summary || "").slice(0, 120)}`;
    for (const s of ["bull", "bear"]) for (const x of m?.news?.[s] || []) out[x.ref] = `${x.publisher || ""} ${(x.published || "").slice(0, 10)} — ${x.title}`;
    for (const f of m?.facts || []) out[f.ref] = f.text;
    return out;
  }
  const srcs = (list, map) => (list || []).length ? `<span class="dl-src">근거 ${list.map(k => `<a href="#dl-${esc(k)}" title="${esc(map[k] || "")}">${esc(k)}</a>`).join(" ")}</span>` : "";

  function report(r) {
    return `<li id="dl-${esc(r.ref)}"><div class="dl-rh"><b class="dl-ref">${esc(r.ref)}</b> <b>${esc(r.house || "기관 미상")}</b>${r.analyst ? ` <span class="tiny">${esc(r.analyst)}</span>` : ""}
        <span class="tiny">${esc(r.day || "")}${r.horizon ? ` · ${esc(r.horizon)}` : ""}</span>
        ${r.since_pct != null ? `<span class="tiny" title="리포트가 나온 날(${esc(r.since_from || "")}) 종가부터 최근 종가까지">리포트 뒤 주가 <b class="${r.since_pct > 0 ? "g" : r.since_pct < 0 ? "b" : ""}">${sgn(r.since_pct)}</b></span>` : ""}</div>
      <div>${esc(r.summary)}</div>${r.key_numbers ? `<div class="tiny">숫자 — ${esc(r.key_numbers)}</div>` : ""}
      <div class="tiny">${esc(r.source || "")}${r.url ? ` · <a href="${esc(r.url)}" target="_blank" rel="noopener">출처 열기</a>` : ""}</div></li>`;
  }
  const newsItem = (x) => `<li id="dl-${esc(x.ref)}"><b class="dl-ref">${esc(x.ref)}</b> <a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a>
    <span class="tiny">${esc(x.publisher || "")} · ${esc((x.published || "").slice(5, 10))}${x.key ? " · ★ 주가를 움직였다고 평가된 소식" : ""}</span>${x.why ? `<div class="tiny">${esc(x.why)}</div>` : ""}</li>`;

  function materialBox(m, title) {
    if (!m) return "";
    const col = (side) => { const [label, c] = SIDE[side], reps = m[side] || [], nw = m.news?.[side] || [];
      return `<section class="dl-col ${c}"><h4 class="dl-h ${c}">${label} 리포트 <small>${reps.length}건</small></h4>
        ${reps.length ? `<ul class="dl-reps">${reps.map(report).join("")}</ul>` : `<p class="tiny dl-none">${label} 리포트가 아직 없습니다 — 이 편은 아래 ${side === "bull" ? "호재" : "악재"} 기사만으로 세웁니다. Claude 에게 '${esc(m.symbol)} ${side === "bull" ? "매수" : "매도"} 리포트 찾아서 넣어줘'라고 하면 더할 수 있습니다.</p>`}
        <h5 class="dl-sub">${side === "bull" ? "최근 호재" : "최근 악재"} 기사 <small>${nw.length}건 (강한 것부터)</small></h5>
        ${nw.length ? `<ul class="dl-news">${nw.map(newsItem).join("")}</ul>` : `<p class="tiny">없음</p>`}</section>`; };
    return `<div class="panel" data-fold="duel-material"><div class="row"><b class="ptitle">${esc(title)}</b><span class="tiny">R = 리포트 · N = 기사 · F = 사실 — 위 글의 '근거' 딱지가 가리키는 번호</span></div>
      <div class="dl-vs">${col("bull")}${col("bear")}</div>
      ${(m.bench || []).length ? `<h4 class="dl-h">심판석 참고 — 중립·혼합 리포트 <small>${m.bench.length}건 (어느 편도 아님)</small></h4><ul class="dl-reps">${m.bench.map(report).join("")}</ul>` : ""}
      <h4 class="dl-h">사실 <small>두 편이 함께 보는 숫자 (orchestra 가 가진 주가·실적)</small></h4>
      <ul class="dl-news">${(m.facts || []).map(f => `<li id="dl-${esc(f.ref)}"><b class="dl-ref">${esc(f.ref)}</b> <span class="badge">${esc(f.kind)}</span> ${esc(f.text)}</li>`).join("") || `<li class="tiny">없음</li>`}</ul></div>`;
  }

  function duelBox(d) {
    const R = d.rounds, m = d.material, map = refMap(m);
    if (!R) return `<div class="panel"><p class="error">이 대결은 글을 쓰지 못했습니다 — ${esc(d.error || "무료 LLM 이 막힘")}. [이 종목 대결 붙이기]로 다시 시킬 수 있습니다.</p></div>`;
    const J = R.judge, O = R.open || {}, B = R.rebut || {};
    const openCol = (side) => { const [label, c] = SIDE[side], o = O[side];
      return `<section class="dl-col ${c}"><h4 class="dl-h ${c}">${label}${o?.no_reports ? ` <small>리포트 없이 기사만으로 세움</small>` : ""}</h4>
        ${o ? `<p class="dl-thesis">${esc(o.thesis)}</p><ol class="dl-points">${o.points.map(p => `<li><b>${esc(p.claim)}</b><div>${esc(p.because)}</div>${srcs(p.src, map)}</li>`).join("")}</ol>
          ${(o.weak || []).length ? `<p class="dl-weak"><b>스스로 인정하는 약한 고리</b> ${o.weak.map(esc).join(" / ")}</p>` : ""}<p class="tiny">쓴 모델 ${esc(o.model || "")}</p>` : `<p class="tiny">쓰지 못했습니다.</p>`}</section>`; };
    const rebCol = (side) => { const [label, c] = SIDE[side], other = side === "bull" ? "bear" : "bull", b = B[side], theirs = O[other]?.points || [];
      return `<section class="dl-col ${c}"><h4 class="dl-h ${c}">${label}의 반박 <small>${SIDE[other][0]}의 논거에</small></h4>
        ${b ? `<ul class="dl-reb">${b.rebuttals.map(x => `<li><div class="tiny">${SIDE[other][0]} ${x.to}번 — “${esc(theirs[x.to - 1]?.claim || "")}”</div>
          <div>${x.concede ? `<span class="badge">인정</span> ` : ""}${esc(x.reply)}</div>${srcs(x.src, map)}</li>`).join("") || `<li class="tiny">반박을 내지 못했습니다.</li>`}</ul>
          ${b.strongest ? `<p class="dl-weak"><b>이 편이 가장 믿는 한 가지</b> ${esc(b.strongest)}</p>` : ""}<p class="tiny">쓴 모델 ${esc(b.model || "")}</p>` : `<p class="tiny">쓰지 못했습니다.</p>`}</section>`; };
    return `
      ${J ? `<div class="panel dl-judge"><div class="row"><b class="ptitle">심판의 정리 — 무엇을 두고 갈리나</b><span class="tiny">쟁점 ${J.issues.length}개의 기울기: ${tallyText(J.tally)}</span></div>
        <div class="dl-sum">${paras(J.summary)}</div>
        <div class="dl-issues">${J.issues.map((x, i) => `<article class="dl-issue"><h4><span class="dl-no">쟁점 ${i + 1}</span> ${esc(x.issue)} <span class="dl-lean ${LEAN[x.lean] ?? ""}">${esc(x.lean)}</span></h4>
          <div class="dl-vs tight"><div class="dl-say g"><b>매수 편</b> ${esc(x.bull)}</div><div class="dl-say b"><b>매도 편</b> ${esc(x.bear)}</div></div>
          ${x.evidence ? `<p class="dl-ev"><b>지금까지의 근거</b> ${esc(x.evidence)}</p>` : ""}${x.check ? `<p class="dl-ev"><b>다음에 확인할 것</b> ${esc(x.check)}</p>` : ""}</article>`).join("")}</div>
        ${(J.blind || []).length ? `<p class="dl-weak"><b>두 편 모두 재료가 없어 말하지 못한 것</b> ${J.blind.map(esc).join(" / ")}</p>` : ""}
        <p class="tiny">'기울기'는 그 쟁점에서 지금까지 나온 사실이 어느 편 말을 더 받치는지에 대한 심판(무료 LLM ${esc(J.model || "")})의 읽기입니다. 종목을 사거나 팔라는 뜻이 아니고, 쟁점 수를 세어 승패를 가리는 것도 아닙니다.</p></div>`
        : `<div class="panel"><p class="tiny">심판의 쟁점 정리는 쓰지 못했습니다${d.error ? ` — ${esc(d.error)}` : ""}.</p></div>`}
      <div class="panel" data-fold="duel-open"><div class="row"><b class="ptitle">1라운드 — 여는 주장</b><span class="tiny">편마다 자기 편 리포트와 기사만으로 가장 강한 논거를 세움 (서로 다른 무료 LLM)</span></div>
        <div class="dl-vs">${openCol("bull")}${openCol("bear")}</div></div>
      <div class="panel" data-fold="duel-rebut"><div class="row"><b class="ptitle">2라운드 — 반박</b><span class="tiny">상대의 논거를 하나씩 받아침 (반박할 재료가 없으면 인정)</span></div>
        <div class="dl-vs">${rebCol("bull")}${rebCol("bear")}</div></div>
      ${materialBox(m, "이 대결에 쓴 재료")}`;
  }

  function draw() {
    const st = ov?.state || {};
    $("dl-info").textContent = st.running ? `붙이는 중 — ${st.progress || ""}` : `자동: 매일 ${ov?.auto_hour ?? 21}시 뒤, 새 리포트가 들어온 종목만 ${ov?.auto_max ?? 2}개까지`;
    const stale = (ov?.holdings || []).filter(h => h.stale);
    $("dl-all").disabled = !!st.running || !stale.length;
    $("dl-all").textContent = stale.length ? `새 리포트가 들어온 ${stale.length}종목 붙이기` : "새로 붙일 종목 없음";
    $("dl-chips").innerHTML = (ov?.holdings || []).map(h => `<button type="button" class="dl-chip" data-sym="${esc(h.symbol)}" aria-pressed="${h.symbol === sym}">
      <b>${esc(h.name)}</b> <span class="tiny">${esc(h.symbol)}</span><span class="dl-score"><i class="g">매수 ${h.bull}</i> : <i class="b">매도 ${h.bear}</i>${h.bench ? ` <i>중립 ${h.bench}</i>` : ""}</span>
      ${h.last ? `<span class="tiny">${esc(md(h.last.made_at))} 대결${h.stale ? " · <b>새 리포트</b>" : ""}</span>` : `<span class="tiny">${h.stale ? "<b>붙일 수 있음</b>" : "아직 안 붙임"}</span>`}</button>`).join("")
      || `<p class="tiny">보유 종목(ETF 제외)이 없습니다.</p>`;
    if (!det) { $("dl-box").innerHTML = ""; return; }
    const d = det.duel, now = det.now, c = now.counts || {};
    const stNow = det.state || {};
    $("dl-box").innerHTML = `<div class="panel dl-head"><div class="row"><b class="ptitle">${esc(det.name)} <span class="tiny">${esc(det.symbol)}</span></b>
        <span class="dl-score big"><i class="g">매수 리포트 ${c.bull ?? 0}건</i> <b>vs</b> <i class="b">매도 리포트 ${c.bear ?? 0}건</i>${c.bench ? ` <i>· 중립·혼합 ${c.bench}건</i>` : ""}</span>
        <span style="margin-left:auto" class="row">
          ${(det.history || []).length > 1 ? `<select id="dl-hist" aria-label="지난 대결">${det.history.map(h => `<option value="${h.id}"${d && h.id === d.id ? " selected" : ""}>${esc(hm(h.made_at))}${h.tally ? ` (매수 쪽 ${h.tally["매수 쪽"] ?? 0} · 매도 쪽 ${h.tally["매도 쪽"] ?? 0})` : " (못 씀)"}</option>`).join("")}</select>` : ""}
          <button type="button" class="mini" id="dl-run"${stNow.running ? " disabled" : ""}>${d ? "지금 재료로 다시 붙이기" : "이 종목 대결 붙이기"}</button></span></div>
      <p class="tiny" style="margin:4px 0 0">${d ? `${esc(hm(d.made_at))} 에 붙인 대결${d.model ? ` · 쓴 모델 ${esc(d.model)}` : ""}${d.error ? ` · <span class="error">${esc(d.error)}</span>` : ""}` : "아직 붙인 대결이 없습니다 — 아래는 지금 모여 있는 재료입니다. [이 종목 대결 붙이기]를 누르면 3~6분 걸립니다(무료 LLM 다섯 번)."}
        ${!c.bull || !c.bear ? ` · <b>${!c.bull ? "매수" : "매도"} 리포트가 없어</b> 그 편은 기사만으로 세웁니다.` : ""}</p></div>
      ${d ? duelBox(d) : materialBox(now, "지금 모여 있는 재료")}
      <p class="tiny dl-note">${esc(det.note)}</p>`;
    $("dl-run")?.addEventListener("click", async () => {
      $("dl-run").disabled = true;
      try { await api(`/duel/${sym}/run`, { method: "POST" }); } catch (e) { $("dl-err").textContent = e.message; }
      duelId = null; setTimeout(load, 800);
    });
    $("dl-hist")?.addEventListener("change", (e) => { duelId = Number(e.target.value); load(); });
  }

  async function load() {
    $("dl-err").textContent = "";
    try {
      ov = await api("/duel");
      if (!sym) sym = (ov.holdings.find(h => h.last) || ov.holdings.find(h => h.stale) || ov.holdings[0])?.symbol || "";
      det = sym ? await api(`/duel/${sym}${duelId ? `?id=${duelId}` : ""}`) : null;
    } catch (e) { $("dl-err").textContent = e.message; }
    draw();
    clearTimeout(poll);
    if (ov?.state?.running) poll = setTimeout(load, 5000);
  }

  function init() {
    inited = true;
    $("fv-duel").innerHTML = `
      <div class="panel">
        <div class="row"><b class="ptitle">리포트 대결 — 매수 리포트 vs 매도 리포트</b><span class="tiny" id="dl-info"></span>
          <span style="margin-left:auto"><button type="button" class="mini" id="dl-all">새 리포트가 들어온 종목 붙이기</button></span></div>
        <p class="tiny" style="margin:4px 0 0"><b>매수 리포트</b> = 증권사·기관이 그 종목을 좋게 보는 보고서(관점 '긍정'), <b>매도 리포트</b> = 나쁘게 보는 보고서(관점 '부정' — 매도·비중축소 의견, 적정 가치가 주가보다 낮다는 보고서). 둘 다 ⑧ 기업 심층 분석과 채팅에서 Claude 가 요약해 넣어 둔 '애널리스트·기관 견해'입니다.
          <b>대결</b>은 ① 편마다 변호인(무료 LLM)이 자기 편 리포트와 최근 호재·악재로 가장 강한 논거를 세우고 ② 서로 반박한 뒤 ③ 심판(다른 무료 LLM)이 <b>쟁점</b>(두 편이 다른 결론을 내는 지점)마다 양쪽 말, 지금까지 나온 사실이 어느 쪽을 받치는지(<b>기울기</b>), 다음에 확인할 것을 정리합니다. 사거나 팔라는 말은 쓰지 않습니다 — 판단은 병철이 합니다.</p>
        <div class="dl-chips" id="dl-chips"></div>
        <div id="dl-err" class="error"></div>
      </div>
      <div id="dl-box"></div>`;
    $("dl-chips").addEventListener("click", (e) => { const b = e.target.closest("button[data-sym]"); if (b) { sym = b.dataset.sym; duelId = null; load(); } });
    $("dl-all").addEventListener("click", async () => {
      $("dl-all").disabled = true;
      try { await api("/duel/run", { method: "POST" }); } catch (e) { $("dl-err").textContent = e.message; }
      setTimeout(load, 800);
    });
  }

  document.addEventListener("finduel", () => { if (!inited) init(); load(); });
})();
