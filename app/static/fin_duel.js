// 금융 탭 ⑨ 리포트 대결 (v47, 병철 2026-11-13 '내가 보유한 기업에 대한 매수리포트와 매도리포트끼리 대결하도록 하는 시스템 — 신문 말고 따로').
// 서버 app/modules/finance/duel.py: 보유 종목마다 fin_views(애널리스트·기관 리포트 요약)를 매수 편(긍정)·매도 편(부정)으로 나누고,
//   무료 LLM 이 ① 편마다 여는 주장 ② 서로 반박 ③ 심판의 쟁점 정리를 쓴다. 재료 번호 R = 리포트 · N = 기사 · F = 사실.
// 색은 한국식: 매수 편 = 빨강 계열(--clay), 매도 편 = 파랑 계열(--indigo). 사라·팔라는 없음 — 심판은 쟁점마다 근거의 기울기와 확인할 것만.
// v56(2026-11-19): 롱 편 = 매수 리포트 + 검증된 롱뷰 의견, 숏 편 = 매도 리포트 + 검증된 숏뷰 의견 (O = 의견, opinions.py 가 원문 대조 등 일곱 가지로 검증). 진영 종합 칸(camp).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  let inited = false, ov = null, det = null, sym = "", duelId = null, poll = null;
  const LEAN = { "롱 쪽": "g", "숏 쪽": "b", "매수 쪽": "g", "매도 쪽": "b", "팽팽": "m", "아직 모름": "" };
  const SIDE = { bull: ["롱 편", "g", "매수 리포트", "롱뷰"], bear: ["숏 편", "b", "매도 리포트", "숏뷰"] };
  const tl = (t, k) => t ? (t[k] ?? t[{ "롱 쪽": "매수 쪽", "숏 쪽": "매도 쪽" }[k]] ?? 0) : 0;   // v49 대결은 '매수 쪽·매도 쪽'으로 셈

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
  const tallyText = (t) => t ? `<span class="dl-t g">롱 쪽 ${tl(t, "롱 쪽")}</span> · <span class="dl-t m">팽팽 ${t["팽팽"] ?? 0}</span> · <span class="dl-t b">숏 쪽 ${tl(t, "숏 쪽")}</span>${t["아직 모름"] ? ` · 아직 모름 ${t["아직 모름"]}` : ""}` : "";

  // 재료 번호 → 무엇인지 (근거 딱지에 마우스를 올리면 보임, 누르면 아래 재료로)
  function refMap(m) {
    const out = {};
    for (const s of ["bull", "bear", "bench"]) for (const r of m?.[s] || []) out[r.ref] = `${r.house || "기관 미상"} ${r.day || ""} — ${(r.summary || "").slice(0, 120)}`;
    for (const s of ["bull", "bear"]) for (const x of m?.news?.[s] || []) out[x.ref] = `${x.publisher || ""} ${(x.published || "").slice(0, 10)} — ${x.title}`;
    for (const f of m?.facts || []) out[f.ref] = f.text;
    for (const d of m?.dossier || []) out[d.ref] = `심층 분석 · ${d.label} — ${(d.text || "").slice(0, 120)}`;
    for (const x of m?.issue_news || []) out[x.ref] = `${x.publisher || ""} ${(x.published || "").slice(0, 10)} — ${x.title}`;
    for (const s of ["bull", "bear", "bench"]) for (const o of m?.opinions?.[s] || []) out[o.ref] = `${o.who}${o.org ? ` (${o.org})` : ""} · ${o.publisher || ""} — ${(o.ko || o.quote || "").slice(0, 120)}`;
    return out;
  }
  const srcs = (list, map) => (list || []).length ? `<span class="dl-src">근거 ${list.map(k => `<a href="#dl-${esc(k)}" title="${esc(map[k] || "")}">${esc(k)}</a>`).join(" ")}</span>` : "";

  function report(r) {
    return `<li id="dl-${esc(r.ref)}"><div class="dl-rh"><b class="dl-ref">${esc(r.ref)}</b> <b>${esc(r.house || "기관 미상")}</b>${r.analyst ? ` <span class="tiny">${esc(r.analyst)}</span>` : ""}
        <span class="tiny">${esc(r.day || "")}${r.horizon ? ` · ${esc(r.horizon)}` : ""}</span>
        ${r.since_pct != null ? `<span class="tiny" title="리포트가 나온 날(${esc(r.since_from || "")}) 종가부터 최근 종가까지">리포트 뒤 주가 <b class="${r.since_pct > 0 ? "g" : r.since_pct < 0 ? "b" : ""}">${sgn(r.since_pct)}</b></span>` : ""}</div>
      ${(r.logic || []).length ? `<div>${esc((r.summary || "").split("논리: ")[0].trim() || "결론 한 줄 없음")}${r.origin ? ` <span class="badge" title="이 레포트를 찾은 경로">${esc(r.origin)}</span>` : ""}</div>
        <ol class="dl-logic">${r.logic.map(logicLine).join("")}</ol>` : `<div>${esc(r.summary)}</div>`}${r.key_numbers ? `<div class="tiny">숫자 — ${esc(r.key_numbers)}</div>` : ""}
      <div class="tiny">${esc(r.source || "")}${r.url ? ` · <a href="${esc(r.url)}" target="_blank" rel="noopener">출처 열기</a>` : ""}</div></li>`;
  }
  // v63 레포트의 논리 한 줄 — 쉬운 풀이 · 원문 그대로 · 실린 곳 · 원문 대조 여부
  function logicLine(p) {
    return `<li><div>${esc(p.ko || "")}</div><blockquote class="dl-quote">“${esc(p.quote || "")}”</blockquote>
      <div class="tiny">${p.checked ? `<span title="프로그램이 그 주소를 노트북에서 다시 열어 이 문장이 글자 그대로 있는지 확인함">✓ 원문 대조</span>` : `<span class="error" title="유료·자바스크립트 페이지라 노트북에서 열지 못해 글자 대조를 못 함 — 찾은 쪽(Claude)이 그 페이지에서 읽었다고 한 문장">원문 대조 못 함</span>`}
        ${p.outlet ? ` · ${esc(p.outlet)}` : ""}${p.url ? ` · <a href="${esc(p.url)}" target="_blank" rel="noopener">이 문장이 실린 곳</a>` : ""}</div></li>`;
  }
  // v63 레포트 논리 찾기 — 지난번 결과 한 줄
  function huntLine(h, symbol) {
    const st = h?.state || {}, r = h?.last?.[symbol];
    if (st.running) return `레포트 논리 찾는 중 — ${esc(st.progress || "")}`;
    if (!r) return `아직 찾지 않음 — 매일 ${h?.hour ?? 20}시 뒤 자동(대결 전에)`;
    if (r.error) return `${esc(hm(r.at))} 찾기 실패 — ${esc(r.error)}`;
    const o = r.by_origin || {}, dr = Object.entries(r.dropped || {});
    return `${esc(hm(r.at))} 새로 넣은 레포트 <b>${r.saved}</b>건 (롱 ${r.bull ?? 0} · 숏 ${r.bear ?? 0}) — 기사 본문 ${o["기사 본문"] ?? 0} · 한경 컨센서스 ${o["한경 컨센서스"] ?? 0} · Claude 웹 검색 ${o["Claude 웹 검색"] ?? 0}
      · 읽은 기사 ${r.read?.["기사"] ?? 0} · PDF ${r.read?.PDF ?? 0}${dr.length ? ` · <span title="${esc(dr.map(([k, n]) => `${k} ${n}`).join(" / "))}">대조에서 버린 줄 ${dr.reduce((a, [, n]) => a + n, 0)}</span>` : ""}${(r.notes || []).length ? ` · <span title="${esc(r.notes.join(" / "))}">못 읽은 곳·메모 ${r.notes.length}</span>` : ""}`;
  }
  const newsItem = (x) => `<li id="dl-${esc(x.ref)}"><b class="dl-ref">${esc(x.ref)}</b> <a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a>
    <span class="tiny">${esc(x.publisher || "")} · ${esc((x.published || "").slice(5, 10))}${x.key ? " · ★ 주가를 움직였다고 평가된 소식" : ""}</span>${x.why ? `<div class="tiny">${esc(x.why)}</div>` : ""}</li>`;

  // 검증된 의견 하나 — 누가(소속·직함) · 어디서 · 원문 그대로 · 번역 · 요지 · 통과한 검증 딱지
  function opinion(o) {
    return `<li id="dl-${esc(o.ref)}" class="dl-op"><div class="dl-rh"><b class="dl-ref">${esc(o.ref)}</b> <b>${esc(o.who)}</b>
        ${o.org || o.role ? `<span class="tiny">${esc([o.org, o.role].filter(Boolean).join(" · "))}</span>` : ""}
        <span class="badge">${esc(o.kind)}</span>${o.insider ? ` <span class="badge" title="이 회사 경영진·직원의 말 — 어느 편에도 넣지 않음">회사 사람</span>` : ""}
        <span class="tiny">${esc(o.publisher || "")} · ${esc((o.published || "").slice(0, 10))}${(o.outlets || []).length > 1 ? ` · 같은 말을 실은 매체 ${o.outlets.length}곳` : ""}</span></div>
      <blockquote class="dl-quote">“${esc(o.quote)}”</blockquote>
      ${o.ko ? `<div class="dl-ko">${esc(o.ko)}</div>` : ""}${o.point ? `<div class="tiny"><b>요지</b> ${esc(o.point)}</div>` : ""}${o.context ? `<div class="tiny"><b>자리</b> ${esc(o.context)}</div>` : ""}
      ${o.cue ? `<div class="tiny" title="롱·숏을 매긴 근거로, 원문 안에 글자 그대로 있는지 프로그램이 확인한 구절"><b>방향 근거 구절</b> “${esc(o.cue)}”</div>` : ""}
      <div class="dl-checks">${(o.checks || []).map(c => `<span title="프로그램이 글자로 확인한 것">✓ ${esc(c)}</span>`).join("")}${o.url ? ` <a href="${esc(o.url)}" target="_blank" rel="noopener">원문 열기</a>` : ""}</div></li>`;
  }
  function checkLine(ck) {
    if (!ck) return `<p class="tiny">의견은 대결을 붙일 때 새로 모읍니다 (기사 본문 · 아침 말말말 · 금융 유튜브 자막).</p>`;
    if (ck.error) return `<p class="tiny error">의견을 모으지 못했습니다 — ${esc(ck.error)}</p>`;
    const dr = Object.entries(ck.dropped_text || {});
    return `<p class="tiny">최근 ${ck.days ?? 60}일 — 기사 본문 ${ck.docs?.["기사"] ?? 0}건 · 영상 자막 ${ck.docs?.["영상"] ?? 0}개를 읽고, 사람이 이 회사에 대해 한 말 후보 ${ck.candidates ?? 0}건 가운데 <b>${ck.kept ?? 0}건이 검증 일곱 가지를 통과</b>했습니다.
      ${dr.length ? `<br>검증에서 버린 말 — ${dr.map(([k, n]) => `${esc(k)} ${n}`).join(" · ")}` : ""}${(ck.notes || []).length ? `<br><span title="${esc(ck.notes.join(" / "))}">못 읽은 곳 ${ck.notes.length}곳 (마우스를 올리면 보임)</span>` : ""}</p>`;
  }

  function materialBox(m, title) {
    if (!m) return "";
    const col = (side) => { const [label, c, rname, vname] = SIDE[side], reps = m[side] || [], nw = m.news?.[side] || [], ops = m.opinions?.[side] || [];
      return `<section class="dl-col ${c}"><h4 class="dl-h ${c}">${label}의 ${rname} <small>${reps.length}건</small></h4>
        ${reps.length ? `<ul class="dl-reps">${reps.map(report).join("")}</ul>` : `<p class="tiny dl-none">${rname}가 아직 없습니다 — 이 편은 아래 ${vname} 의견과 ${side === "bull" ? "호재" : "악재"} 기사로 세웁니다. Claude 에게 '${esc(m.symbol)} ${rname} 찾아서 넣어줘'라고 하면 더할 수 있습니다.</p>`}
        <h4 class="dl-h ${c}">${label}의 검증된 ${vname} 의견 <small>${ops.length}건 — 사람이 직접 한 말</small></h4>
        ${ops.length ? `<ul class="dl-reps">${ops.map(opinion).join("")}</ul>` : `<p class="tiny dl-none">검증을 통과한 ${vname} 의견이 없습니다.</p>`}
        <h5 class="dl-sub">${side === "bull" ? "최근 호재" : "최근 악재"} 기사 <small>${nw.length}건 (강한 것부터)</small></h5>
        ${nw.length ? `<ul class="dl-news">${nw.map(newsItem).join("")}</ul>` : `<p class="tiny">없음</p>`}</section>`; };
    // v67: 예전 fold.js 의 [접기] 대신 details 칸 — [전체 펼치기·접기]가 이 칸도 함께 여닫음
    return `<details class="panel dl-sec" data-dlk="sec:material"${isOpen("sec:material") ? " open" : ""}><summary class="row"><span class="dl-tw" aria-hidden="true">▸</span><b class="ptitle">${esc(title)}</b><span class="tiny">R = 리포트 · O = 검증된 의견 · N = 기사 · F = 사실 · X = 쟁점 기사 · D = 심층 분석 — 위 글의 '근거' 딱지가 가리키는 번호</span></summary>
      ${checkLine(m.opinion_check)}
      <div class="dl-vs">${col("bull")}${col("bear")}</div>
      ${(m.opinions?.bench || []).length ? `<h4 class="dl-h">심판석 참고 의견 <small>${m.opinions.bench.length}건 — 중립이거나 회사 사람의 말 (어느 편도 아님)</small></h4><ul class="dl-reps">${m.opinions.bench.map(opinion).join("")}</ul>` : ""}
      ${(m.bench || []).length ? `<h4 class="dl-h">심판석 참고 — 중립·혼합 리포트 <small>${m.bench.length}건 (어느 편도 아님)</small></h4><ul class="dl-reps">${m.bench.map(report).join("")}</ul>` : ""}
      <h4 class="dl-h">사실 <small>두 편이 함께 보는 숫자 (orchestra 가 가진 주가·실적)</small></h4>
      <ul class="dl-news">${(m.facts || []).map(f => `<li id="dl-${esc(f.ref)}"><b class="dl-ref">${esc(f.ref)}</b> <span class="badge">${esc(f.kind)}</span> ${esc(f.text)}</li>`).join("") || `<li class="tiny">없음</li>`}</ul>
      ${(m.issue_news || []).length ? `<h4 class="dl-h">쟁점마다 찾아 온 기사 <small>${m.issue_news.length}건 — 두 편이 함께 봄 (제목·요약만)</small></h4>
        <ul class="dl-news">${m.issue_news.map(x => `<li id="dl-${esc(x.ref)}"><b class="dl-ref">${esc(x.ref)}</b> <span class="badge">쟁점 ${x.issue}</span> <a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a>
          <span class="tiny">${esc(x.publisher || "")} · ${esc((x.published || "").slice(5, 10))}</span>${x.snippet ? `<div class="tiny">${esc(x.snippet)}</div>` : ""}</li>`).join("")}</ul>` : ""}
      ${(m.dossier || []).length ? `<h4 class="dl-h">기업 심층 분석 발췌 <small>⑧ 의 ${m.dossier[0].version}판 (${esc(m.dossier[0].period || "")}) — 두 편이 함께 봄</small></h4>
        <ul class="dl-news">${m.dossier.map(d => `<li id="dl-${esc(d.ref)}"><b class="dl-ref">${esc(d.ref)}</b> <span class="badge">${esc(d.label)}</span> <span class="tiny">${esc(d.text)}…</span></li>`).join("")}</ul>` : ""}</details>`;
  }

  // v49 쟁점 중심 대결: 쟁점 하나 = 한 칸. 그 안에서 편마다 '답 → 핵심 근거 → 상대의 논박 → 방어'가 위에서 아래로 이어지고, 맨 아래 심판이 두 핵심 근거의 상태를 가린다.
  const HOLD = { "버팀": "ok", "흔들림": "mid", "무너짐": "bad" };
  // 쟁점 열고 닫기 — 대결 id:쟁점 번호마다 접힌 것만 기억(기본은 펼침). 다시 그려도(5초 새로고침·종목 바꿈) 그대로 유지
  const FOLD_KEY = "orchestra.duel.folded";
  const panelOpen = {};   // v66: 근거 카드 · 에크먼 렌즈 · 내 쟁점 칸을 사용자가 열었나 (닫기 전까지 다시 그려도 유지)
  let folded = {};
  try { folded = JSON.parse(localStorage.getItem(FOLD_KEY) || "{}") || {}; } catch (e) { folded = {}; }
  const isOpen = (key) => !folded[key];
  function setFold(key, open) {
    if (open) delete folded[key]; else folded[key] = 1;
    const ks = Object.keys(folded); if (ks.length > 400) for (const k of ks.slice(0, ks.length - 400)) delete folded[k];
    try { localStorage.setItem(FOLD_KEY, JSON.stringify(folded)); } catch (e) { /* 저장 못 해도 이번 화면에선 유지 */ }
  }
  // v67: 대결 글의 큰 칸(심판·진영·약한 고리·재료)도 details — 제목을 누르거나 [전체 펼치기·접기]로 여닫음. tiny 는 이미 이스케이프한 HTML
  const secBox = (key, title, tiny, body, cls = "") => `<details class="panel dl-sec ${cls}" data-dlk="sec:${key}"${isOpen(`sec:${key}`) ? " open" : ""}><summary class="row"><span class="dl-tw" aria-hidden="true">▸</span><b class="ptitle">${esc(title)}</b>${tiny ? `<span class="tiny">${tiny}</span>` : ""}</summary>
      ${body}</details>`;
  // [전체 펼치기·접기] 줄 — 종목 머리 바로 아래 하나 (대결이 없어도 재료·근거 칸을 여닫음)
  const foldBar = (nIss) => `<div class="dl-foldbar row"><span class="tiny">${nIss ? `쟁점 ${nIss}개 · ` : ""}칸 제목을 누르면 하나씩 접고 펼칩니다 (접은 쟁점은 두 편의 답만 한 줄로 보임)</span>
      <span style="margin-left:auto"><button type="button" class="mini" data-dlfold="open">전체 펼치기</button> <button type="button" class="mini" data-dlfold="close">전체 접기</button></span></div>`;
  // 전체 여닫기 — #dl-box 안의 모든 칸(쟁점·심판·진영·약한 고리·재료·근거 카드·에크먼 렌즈). '내가 보는 쟁점' 입력 칸은 건드리지 않음.
  // 열림 상태는 setFold 로 기억해 5초 새로고침·종목 바꿈 뒤에도 그대로. 근거 카드·에크먼 렌즈는 열면 읽기만 함(돈 드는 실행 없음).
  function foldAll(box, open) {
    let n = 0;
    for (const el of box.querySelectorAll("details")) {
      if (el.classList.contains("dl-mine") || el.closest("#dl-evbox, #dl-akbox")) continue;   // 입력 칸 · 근거·렌즈 안쪽 작은 칸 제외
      if (el.dataset.dlk) setFold(el.dataset.dlk, open);
      if (el.open !== open) { el.open = open; n++; }
    }
    return n;
  }
  function duelBox(d) {
    const R = d.rounds, m = d.material, map = refMap(m);
    if (!R) return `<div class="panel"><p class="error">이 대결은 글을 쓰지 못했습니다 — ${esc(d.error || "LLM 이 막힘")}. [지금 재료로 다시 붙이기]로 다시 시킬 수 있습니다.</p></div>`;
    if (!(R.v >= 2)) return `<div class="panel"><p class="ppnote">이 대결은 예전 방식(각자 주장 → 반박)으로 붙인 것이라 쟁점별 공방이 없습니다 — [지금 재료로 다시 붙이기]를 누르면 새 방식(쟁점마다 핵심 근거를 걸고 서로 논박·방어)으로 다시 붙입니다.</p></div>${materialBox(m, "그때 쓴 재료")}`;
    const J = R.judge, O = R.open || {}, A = R.attack || {}, Df = R.defend || {};
    const pick = (list, n) => (list || []).find(x => x.issue === n);
    const sideCol = (side, n, jx) => { const [label, c] = SIDE[side], other = side === "bull" ? "bear" : "bull";
      const a = pick(O[side]?.answers, n), t = pick(A[other]?.attacks, n), df = pick(Df[side]?.defenses, n), status = jx?.[`${side}_core`];
      if (!a) return `<section class="dl-col ${c}"><h5 class="dl-h ${c}">${label}</h5><p class="tiny">이 쟁점에 답을 내지 못했습니다.</p></section>`;
      return `<section class="dl-col ${c}"><h5 class="dl-h ${c}">${label}의 답</h5>
        <p class="dl-claim">${esc(a.claim)}</p>
        <div class="dl-core"><b>핵심 근거</b>${status ? `<span class="dl-hold ${HOLD[status] ?? ""}" title="논박을 거친 뒤 심판이 본 이 근거의 상태">심판: ${esc(status)}</span>` : ""}<div>${esc(a.core || "근거를 내지 못함")}</div></div>
        ${a.because ? `<p class="dl-because">${esc(a.because)}</p>` : ""}${srcs(a.src, map)}
        <div class="dl-step atk"><b>↳ ${SIDE[other][0]}의 논박</b>${t ? `${t.concede ? ` <span class="badge">이 근거는 인정</span>` : ""}
          ${t.target ? `<div class="tiny">겨냥한 곳 — “${esc(t.target)}”</div>` : ""}<div>${esc(t.attack)}</div>${t.ask ? `<div class="dl-ask">물음 — ${esc(t.ask)}</div>` : ""}${srcs(t.src, map)}` : `<div class="tiny">논박이 없었습니다.</div>`}</div>
        <div class="dl-step def"><b>↳ ${label}의 방어</b>${df ? `<span class="dl-hold ${HOLD[df.holds] ?? ""}" title="방어한 편이 스스로 본 상태">스스로: ${esc(df.holds)}</span><div>${esc(df.answer)}</div>${srcs(df.src, map)}` : `<div class="tiny">방어가 없었습니다.</div>`}</div>
      </section>`; };
    const peek = (side, n) => { const a = pick(O[side]?.answers, n); return a ? `<span class="dl-peek-${SIDE[side][1]}"><b>${SIDE[side][0]}</b> ${esc(a.claim)}</span>` : ""; };
    const issueCards = (R.issues || []).map((x, i) => { const n = i + 1, jx = pick(J?.issues, n), key = `${d.id}:${n}`;
      return `<details class="panel dl-issue2" data-dlk="${esc(key)}"${isOpen(key) ? " open" : ""}><summary><h4><span class="dl-tw" aria-hidden="true">▸</span><span class="dl-no">쟁점 ${n}</span> ${esc(x.q)}<span class="dl-tbtn" role="button" title="이 쟁점 열기·닫기"></span>${x.mine ? ` <span class="badge" title="화면에 직접 적은 쟁점">내가 적은 쟁점</span>` : ""}
          ${jx ? `<span class="dl-lean ${LEAN[jx.lean] ?? ""}">${esc(jx.lean)}</span>` : ""}</h4>
          <p class="dl-peek tiny">${peek("bull", n)}${peek("bear", n)}</p></summary>
        ${x.why ? `<p class="tiny dl-why">${esc(x.why)}</p>` : ""}
        <div class="dl-vs">${sideCol("bull", n, jx)}${sideCol("bear", n, jx)}</div>
        ${jx ? `<div class="dl-verdict"><p class="dl-ev"><b>심판 — 실제로 부딪친 곳</b> ${esc(jx.clash)}</p>
          ${jx.evidence ? `<p class="dl-ev"><b>지금까지의 근거</b> ${esc(jx.evidence)}</p>` : ""}${jx.check ? `<p class="dl-ev"><b>다음에 확인할 것</b> ${esc(jx.check)}</p>` : ""}</div>` : ""}</details>`; }).join("");
    const used = [O.bull?.model, O.bear?.model, A.bull?.model, A.bear?.model, J?.model].filter(Boolean);
    const camp = (side) => { const [label, c, rname, vname] = SIDE[side], cp = O[side]?.camp, nR = (m[side] || []).length, nO = (m.opinions?.[side] || []).length;
      return `<section class="dl-col ${c}"><h4 class="dl-h ${c}">${label} 진영 <small>${rname} ${nR}건 + ${vname} 의견 ${nO}건</small></h4>
        ${cp ? `${cp.view ? `<p class="dl-thesis">${esc(cp.view)}</p>` : ""}
          <ol class="dl-pillars">${(cp.pillars || []).map(p => `<li>${esc(p.point)} <span class="tiny">— 리포트 ${p.n_reports} · 의견 ${p.n_opinions}</span>${srcs(p.backers, map)}</li>`).join("")}</ol>
          ${cp.split ? `<p class="dl-weak"><b>같은 편 안에서 엇갈리는 점</b> ${esc(cp.split)}</p>` : ""}` : `<p class="tiny">진영 종합이 없습니다${R.v < 3 ? " (예전 방식 대결 — 다시 붙이면 생김)" : ""}.</p>`}</section>`; };
    const campBox = R.v >= 3 ? secBox("camps", "두 진영 종합 — 리포트와 검증된 의견이 함께 미는 논지", "논지마다 받치는 번호는 그 편의 리포트(R)·의견(O)인지 프로그램이 확인한 것만 남김",
      `<div class="dl-vs">${camp("bull")}${camp("bear")}</div>`, "dl-camps") : "";
    return `${J ? secBox("judge", "심판의 정리 — 무엇을 두고 갈리나", `쟁점 ${J.issues.length}개의 기울기: ${tallyText(J.tally)}`, `<div class="dl-sum">${paras(J.summary)}</div>
        ${(J.blind || []).length ? `<p class="dl-weak"><b>재료가 없어 제대로 다투지 못한 것</b> ${J.blind.map(esc).join(" / ")}</p>` : ""}
        <p class="tiny">'기울기'와 '버팀·흔들림·무너짐'은 논박을 거친 뒤 재료의 사실이 어느 편 근거를 더 받치는지에 대한 심판(${esc(J.model || "")})의 읽기입니다. 종목을 사거나 팔라는 뜻이 아니고, 쟁점 수로 승패를 가리는 것도 아닙니다.</p>`, "dl-judge")
        : `<div class="panel"><p class="tiny">심판의 정리는 쓰지 못했습니다${d.error ? ` — ${esc(d.error)}` : ""}.</p></div>`}
      ${campBox}
      ${issueCards}
      ${(O.bull?.weak || []).length || (O.bear?.weak || []).length ? secBox("weak", "두 편이 스스로 인정한 약한 고리", "",
        `<div class="dl-vs">${["bull", "bear"].map(sd => `<section class="dl-col"><h5 class="dl-h ${SIDE[sd][1]}">${SIDE[sd][0]}${O[sd]?.no_reports ? ` <small>리포트 없이 기사만으로 세움</small>` : ""}</h5>
          <p class="dl-thesis">${esc(O[sd]?.thesis || "")}</p><p class="dl-weak">${(O[sd]?.weak || []).map(esc).join(" / ") || "없음"}</p></section>`).join("")}</div>
        <p class="tiny">쓴 모델 — ${[...new Set(used)].map(esc).join(" · ")}</p>`) : ""}
      ${materialBox(m, "이 대결에 쓴 재료")}`;
  }

  function draw() {
    const st = ov?.state || {};
    if ($("dl-huntall")) $("dl-huntall").disabled = !!ov?.hunt?.state?.running;
    $("dl-info").textContent = ov?.hunt?.state?.running ? `레포트 논리 찾는 중 — ${ov.hunt.state.symbol || ""} ${ov.hunt.state.progress || ""}` : st.running ? `붙이는 중 — ${st.progress || ""}` : `자동: 매일 ${ov?.auto_hour ?? 21}시 뒤, 새 리포트가 들어온 종목만 ${ov?.auto_max ?? 2}개까지`;
    const stale = (ov?.holdings || []).filter(h => h.stale);
    $("dl-all").disabled = !!st.running || !stale.length;
    $("dl-all").textContent = stale.length ? `새 리포트가 들어온 ${stale.length}종목 붙이기` : "새로 붙일 종목 없음";
    $("dl-chips").innerHTML = (ov?.holdings || []).map(h => `<button type="button" class="dl-chip" data-sym="${esc(h.symbol)}" aria-pressed="${h.symbol === sym}">
      <b>${esc(h.name)}</b> <span class="tiny">${esc(h.symbol)}</span><span class="dl-score" title="리포트 수 (괄호: 마지막 대결 때 검증된 의견 수)"><i class="g">롱 ${h.bull}${h.op_bull != null ? `(+${h.op_bull})` : ""}</i> : <i class="b">숏 ${h.bear}${h.op_bear != null ? `(+${h.op_bear})` : ""}</i>${h.bench ? ` <i>중립 ${h.bench}</i>` : ""}</span>
      ${h.last ? `<span class="tiny">${esc(md(h.last.made_at))} 대결${h.stale ? " · <b>새 리포트</b>" : ""}</span>` : `<span class="tiny">${h.stale ? "<b>붙일 수 있음</b>" : "아직 안 붙임"}</span>`}</button>`).join("")
      || `<p class="tiny">보유 종목(ETF 제외)이 없습니다.</p>`;
    if (!det) { $("dl-box").innerHTML = ""; return; }
    const d = det.duel, now = det.now, c = now.counts || {}, dc = d?.material?.counts || {};
    const stNow = det.state || {};
    // v66: 5초 새로고침이 #dl-box 를 통째로 다시 써서 펼친 에크먼 렌즈·근거 카드 칸이 몇 초 뒤 저절로 닫히던 것 —
    //      같은 종목이면 두 칸의 DOM 을 떼어 두었다가 그대로 다시 끼운다(열림·읽은 내용·스크롤 유지). 쓰던 쟁점 글도 지킴.
    const box = $("dl-box");
    const kept = {};
    for (const c of ["dl-evidence", "dl-ackman"]) { const n = box.querySelector(`details.${c}`); if (n && n.dataset.sym === det.symbol) kept[c] = n; }
    const ta = $("dl-issues"), typing = ta && ta.value !== ta.defaultValue ? { v: ta.value, focus: document.activeElement === ta, a: ta.selectionStart, b: ta.selectionEnd } : null;
    box.innerHTML = `<div class="panel dl-head"><div class="row"><b class="ptitle">${esc(det.name)} <span class="tiny">${esc(det.symbol)}</span></b>
        <span class="dl-score big"><i class="g">롱 — 매수 리포트 ${c.bull ?? 0}${dc.op_bull != null ? ` + 의견 ${dc.op_bull}` : ""}</i> <b>vs</b> <i class="b">숏 — 매도 리포트 ${c.bear ?? 0}${dc.op_bear != null ? ` + 의견 ${dc.op_bear}` : ""}</i>${c.bench ? ` <i>· 중립·혼합 리포트 ${c.bench}</i>` : ""}</span>
        <span style="margin-left:auto" class="row">
          ${(det.history || []).length > 1 ? `<select id="dl-hist" aria-label="지난 대결">${det.history.map(h => `<option value="${h.id}"${d && h.id === d.id ? " selected" : ""}>${esc(hm(h.made_at))}${h.tally ? ` (롱 쪽 ${tl(h.tally, "롱 쪽")} · 숏 쪽 ${tl(h.tally, "숏 쪽")})` : " (못 씀)"}</option>`).join("")}</select>` : ""}
          <button type="button" class="mini" id="dl-hunt"${ov?.hunt?.state?.running ? " disabled" : ""} title="기사 본문 · 한경 컨센서스 PDF · 구독 Claude 웹 검색에서 이 종목 레포트의 논리를 출처와 함께 찾아 넣음 (5~15분)">레포트 논리 찾기</button>
          <button type="button" class="mini" id="dl-run"${stNow.running ? " disabled" : ""}>${d ? "지금 재료로 다시 붙이기" : "이 종목 대결 붙이기"}</button></span></div>
      <details class="dl-mine"${(panelOpen.mine ?? !(det.my_issues || []).length) ? " open" : ""}><summary><b>내가 보는 쟁점</b> <span class="tiny">${(det.my_issues || []).length ? det.my_issues.map(esc).join(" · ") : "아직 없음 — 적어 두면 대결의 맨 앞 쟁점이 됩니다"}</span></summary>
        <textarea id="dl-issues" rows="4" placeholder="한 줄에 하나씩 (5개까지). 예: 매출 성장이 지속될 수 있는가">${esc((det.my_issues || []).join("\n"))}</textarea>
        <div class="row"><button type="button" class="mini" id="dl-save">쟁점 저장</button><span class="tiny" id="dl-saved">저장한 쟁점은 글자 그대로 맨 앞 쟁점이 되고, 나머지 한두 개는 진행자(LLM)가 리포트에서 더합니다. 저장한 뒤 [다시 붙이기]를 눌러야 반영됩니다.</span></div></details>
      <p class="tiny" style="margin:4px 0 0" id="dl-huntline">${huntLine(ov?.hunt, det.symbol)}</p>
      <p class="tiny" style="margin:4px 0 0">글 쓰는 통로 — 롱 편 ${esc((det.prefer?.bull || []).join(" → "))} · 숏 편 ${esc((det.prefer?.bear || []).join(" → "))} · 진행자·심판·의견 분류 ${esc((det.prefer?.judge || []).join(" → "))} (claude = 구독 Claude, 안 되면 뒤의 무료 통로)</p>
      <p class="tiny" style="margin:4px 0 0">${d ? `${esc(hm(d.made_at))} 에 붙인 대결${d.model ? ` · 쓴 모델 ${esc(d.model)}` : ""}${d.error ? ` · <span class="error">${esc(d.error)}</span>` : ""}` : "아직 붙인 대결이 없습니다 — 아래는 지금 모여 있는 재료입니다. [이 종목 대결 붙이기]를 누르면 10~15분 걸립니다(의견 모으기·검증 → 쟁점 정하기 → 진영 종합·여는 주장 → 논박 → 방어 → 심판)."}
        ${!c.bull || !c.bear ? ` · <b>${!c.bull ? "매수" : "매도"} 리포트가 없어</b> 그 편은 검증된 의견과 기사로 세웁니다.` : ""}</p></div>
      ${foldBar(d?.rounds?.v >= 2 ? (d.rounds.issues || []).length : 0)}
      ${d ? duelBox(d) : materialBox(now, "지금 모여 있는 재료")}
      <details class="panel dl-evidence" data-sym="${esc(det.symbol)}"${panelOpen.evidence ? " open" : ""}><summary><b>근거 카드 — 진영별 참고 자료</b> <span class="tiny">${det.evidence ? `오른다 ${det.evidence.long?.length ?? 0} · 내린다 ${det.evidence.short?.length ?? 0} · 그 밖 ${det.evidence.other?.length ?? 0}` : "펼치면 읽음"} (v59)</span></summary><div id="dl-evbox"></div></details>
      <details class="panel dl-ackman" data-sym="${esc(det.symbol)}"${panelOpen.ackman ? " open" : ""}><summary><b>에크먼 렌즈 — 두 진영 옆에 놓고 비교</b> <span class="tiny">퍼싱 스퀘어 8대 원칙 통과·미달 · 킬 스위치 (v65, 펼치면 읽음)</span></summary><div id="dl-akbox"></div></details>
      <p class="tiny dl-note">${esc(det.note)}</p>`;
    for (const [c, n] of Object.entries(kept)) box.querySelector(`details.${c}`)?.replaceWith(n);
    if (typing && $("dl-issues")) { const t2 = $("dl-issues"); t2.value = typing.v; if (typing.focus) { t2.focus({ preventScroll: true }); try { t2.setSelectionRange(typing.a, typing.b); } catch (e) { /* 무시 */ } } }
    const mine = box.querySelector("details.dl-mine");
    mine?.addEventListener("toggle", () => { panelOpen.mine = mine.open; });
    for (const el of document.querySelectorAll("#dl-box details[data-dlk]")) el.addEventListener("toggle", () => setFold(el.dataset.dlk, el.open));
    // [전체 펼치기·접기]는 init 에서 #dl-box 에 한 번 단 위임 처리(onBoxClick) — 다시 그려도 끊기지 않음
    const evd = $("dl-evbox")?.closest("details");
    const evFill = () => { panelOpen.evidence = evd.open; if (evd.open && !evd.dataset.done) { evd.dataset.done = "1"; window.finEvidence?.mountCamps($("dl-evbox"), det.symbol, det.evidence); } };
    if (evd) { evd.ontoggle = evFill; if (evd.open) evFill(); }
    const akd = $("dl-akbox")?.closest("details");
    const akFill = () => { panelOpen.ackman = akd.open; if (akd.open && !akd.dataset.done) { akd.dataset.done = "1"; window.finAckman?.mountCompare($("dl-akbox"), det.symbol); } };
    if (akd) { akd.ontoggle = akFill; if (akd.open) akFill(); }
    $("dl-run")?.addEventListener("click", async () => {
      $("dl-run").disabled = true;
      try { await api(`/duel/${sym}/run`, { method: "POST" }); } catch (e) { $("dl-err").textContent = e.message; }
      duelId = null; setTimeout(load, 800);
    });
    $("dl-hunt")?.addEventListener("click", async () => {
      $("dl-hunt").disabled = true;
      try { await api(`/duel/${sym}/hunt`, { method: "POST" }); } catch (e) { $("dl-err").textContent = e.message; }
      setTimeout(load, 800);
    });
    $("dl-hist")?.addEventListener("change", (e) => { duelId = Number(e.target.value); load(); });
    $("dl-save")?.addEventListener("click", async () => {
      const issues = $("dl-issues").value.split(/\n+/).map(x => x.trim()).filter(Boolean);
      try { const r = await api(`/duel/${sym}/issues`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ issues }) });
        det.my_issues = r.issues; $("dl-saved").textContent = `저장했습니다 (${r.issues.length}개) — [다시 붙이기]를 누르면 이 쟁점으로 붙입니다.`; }
      catch (e) { $("dl-err").textContent = e.message; }
    });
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
    if (ov?.state?.running || ov?.hunt?.state?.running) poll = setTimeout(load, 5000);
  }

  // v67 #dl-box 클릭 위임: ① [전체 펼치기·접기] ② 근거 딱지(R1·O2…)를 누르면 접힌 재료 칸을 먼저 펼쳐 그 줄로 감
  function onBoxClick(e) {
    const box = e.currentTarget;
    const b = e.target.closest("[data-dlfold]");
    if (b && box.contains(b)) { e.preventDefault(); foldAll(box, b.dataset.dlfold === "open"); return; }
    const a = e.target.closest('a[href^="#dl-"]');
    if (a) {
      const t = document.getElementById(decodeURIComponent(a.getAttribute("href").slice(1)));
      if (!t) return;
      for (let p = t.closest("details"); p; p = p.parentElement?.closest("details")) if (!p.open) { p.open = true; if (p.dataset.dlk) setFold(p.dataset.dlk, true); }
    }
  }

  function init() {
    inited = true;
    $("fv-duel").innerHTML = `
      <div class="panel">
        <div class="row"><b class="ptitle">리포트 대결 — 롱 진영 vs 숏 진영</b><span class="tiny" id="dl-info"></span>
          <span style="margin-left:auto"><button type="button" class="mini" id="dl-huntall" title="보유 종목 모두 — 종목마다 5~15분, 뒤에서 차례로">모든 보유 종목 레포트 논리 찾기</button>
            <button type="button" class="mini" id="dl-all">새 리포트가 들어온 종목 붙이기</button></span></div>
        <p class="tiny" style="margin:4px 0 0"><b>매수 리포트</b> = 증권사·기관이 그 종목을 좋게 보는 보고서(관점 '긍정'), <b>매도 리포트</b> = 나쁘게 보는 보고서(관점 '부정' — 매도·비중축소 의견, 적정 가치가 주가보다 낮다는 보고서). 둘 다 '애널리스트·기관 견해'입니다 — 채팅에서 Claude 가 넣은 것과, <b>레포트 논리 찾기</b>(매일 20시·버튼)가 ① 애널리스트 기사 본문 ② 한경 컨센서스의 한국 증권사 PDF ③ 구독 Claude 웹 검색(숏 쪽은 하향·매도 의견·공매도 보고서·적정가치를 따로 찾음)에서 찾은 것.
          찾은 레포트는 <b>논리 줄</b>마다 원문 문장 그대로 · 쉬운 풀이 · 실린 곳 주소를 달고, 프로그램이 원문을 다시 열어 글자로 대조합니다(어긋나면 버림, 유료 페이지라 못 열면 '원문 대조 못 함'). 논리가 하나도 없는 '상향·하향' 소식은 넣지 않습니다.
          <b>검증된 의견</b> = 여러 매체(기사 본문 · 아침 말말말 · 금융 유튜브 자막)에서 사람이 이 회사에 대해 <b>직접 한 말</b>. 프로그램이 ① 원문에 글자 그대로 있나 ② 말한 사람 이름이 글에 있나 ③ 소속·직함이 글에 있나 ④ 이 회사 얘기인가 ⑤ 롱·숏 근거 구절이 말 안에 있나 ⑥ 번역의 숫자·이름이 원문과 맞나 ⑦ 60일 안인가를 확인해, 모두 통과한 말만 씁니다('검증'은 그렇게 말했다는 확인이지 말이 맞다는 뜻은 아님).
          <b>롱 편</b> = 매수 리포트 + 롱뷰 의견, <b>숏 편</b> = 매도 리포트 + 숏뷰 의견 — 편마다 먼저 둘을 <b>종합</b>해 진영의 논지를 세운 뒤 맞붙습니다.
          <b>대결</b>은 <b>쟁점</b>(두 편이 같은 물음에 다른 답을 내는 지점) 중심입니다 — ① 진행자가 쟁점을 정하고(내가 적은 쟁점이 맨 앞) 쟁점마다 최근 기사를 찾아 옴 ② 두 편이 쟁점마다 답과 <b>핵심 근거 하나</b>를 걸고 ③ 서로 상대의 그 핵심 근거를 직접 <b>논박</b>하고 ④ 논박당한 편이 <b>방어</b>한 뒤 ⑤ 심판이 쟁점마다 두 핵심 근거가 <b>버팀 · 흔들림 · 무너짐</b> 가운데 어디인지와 <b>기울기</b>, 다음에 확인할 것을 가립니다. 글은 구독 Claude 가 먼저 쓰고 안 되면 무료 LLM 이 씁니다. 사거나 팔라는 말은 쓰지 않습니다 — 판단은 병철이 합니다.</p>
        <div class="dl-chips" id="dl-chips"></div>
        <div id="dl-err" class="error"></div>
      </div>
      <div id="dl-box"></div>`;
    $("dl-box").addEventListener("click", onBoxClick);
    $("dl-chips").addEventListener("click", (e) => { const b = e.target.closest("button[data-sym]"); if (b) { sym = b.dataset.sym; duelId = null; load(); } });
    $("dl-huntall").addEventListener("click", async () => {
      $("dl-huntall").disabled = true;
      try { await api("/duel/hunt", { method: "POST" }); } catch (e) { $("dl-err").textContent = e.message; }
      setTimeout(load, 800);
    });
    $("dl-all").addEventListener("click", async () => {
      $("dl-all").disabled = true;
      try { await api("/duel/run", { method: "POST" }); } catch (e) { $("dl-err").textContent = e.message; }
      setTimeout(load, 800);
    });
  }

  document.addEventListener("finduel", () => { if (!inited) init(); load(); });
})();
