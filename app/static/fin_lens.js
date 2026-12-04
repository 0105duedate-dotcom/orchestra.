// ③ 기업 분석 · 포트폴리오 구성 — 하위 메뉴 '퍼싱 스퀘어' · '컨센서스' + ④ 연동 줄 (v66, 병철 2026-12-04).
//  · 퍼싱 스퀘어: 고른 종목(③ 목록 · 보유 · ④ 보고서 회사)을 빌 애크먼의 시선으로 — fin_ackman.js 의 mountPershing (8대 원칙 · Long/Pass/Short ·
//    핵심 촉매 · 과거 언행 대조 · 킬 스위치 · 퍼싱 13F/13D). 분석이 없으면 [에크먼 렌즈로 보기] 버튼이 바로 부른다.
//  · 컨센서스: /api/ackman/consensus/{t} — 버핏·에크먼·드러켄밀러·테퍼·클라만·버리의 13F 보유·직전 분기 대비 매매·옵션·공개 발언 →
//    맨 위 가로 수직선(Short −100 ← 0 → +100 Long)에 투자자별 점과 컨센서스 표지.
//  · 연동 줄: /api/finance/company-link/{t} — ④ 기업 보고서의 최신 판 · 에크먼 렌즈 · 컨센서스 · 근거 카드를 ③ 종목 머리에. ④ 에서 판이 바뀌거나
//    (fincompany) 에크먼 분석이 끝나면(finackman) 바로 다시 읽는다.
// 색은 한국식: 롱 = 빨강 계열(--clay), 숏 = 파랑 계열(--indigo).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const pct = (w) => w == null ? "–" : `${(w * 100).toFixed(w < 0.01 ? 2 : 1)}%`;
  const usd = (v) => !v ? "–" : v >= 1e9 ? `$${(v / 1e9).toFixed(2)}B` : `$${(v / 1e6).toFixed(1)}M`;
  const sg = (v) => v == null ? "–" : `${v > 0 ? "+" : ""}${v}`;
  const side = (v) => v == null ? "" : v >= 20 ? "up" : v <= -20 ? "down" : "";
  const V = { Long: ["Long", "ak-pass"], Pass: ["Pass", "ak-watch"], Short: ["Short", "ak-fail"] };
  let tick = null, lastExt = null, mine = [];

  async function j(url) {
    const r = await fetch(url);
    const b = await r.json().catch(() => null);
    if (!r.ok) throw new Error(typeof b?.detail === "string" ? b.detail : `오류 ${r.status}`);
    return b;
  }

  // ---- 종목 고르기 (보유 · ③ 목록 · ④ 보고서 회사 칩 + 아무 티커)
  async function picker(box, which, t) {
    try { mine = (await j("/api/finance/company-search?q=&limit=60")).items; } catch (e) { mine = []; }
    box.innerHTML = `<div class="row bd-lenspick">
        <span class="bd-lenschips">${mine.map(c => `<button type="button" class="mini" data-lt="${esc(c.ticker)}" aria-pressed="${c.ticker === t}" title="${esc(c.name_ko || c.name_en || "")}${c.holding ? " · 보유" : ""}${c.pick ? ` · ③ ${esc(c.pick)}` : ""}${c.dossier ? " · ④ 보고서" : ""}">${esc(c.ticker)}${c.holding ? "<i class='bd-hold'>●</i>" : ""}</button>`).join("") || `<span class="tiny">보유·③ 목록·④ 보고서 회사가 아직 없습니다.</span>`}</span>
        <form class="row" data-lform><input data-lq placeholder="다른 티커" maxlength="12" style="width:100px"><button type="submit" class="mini">보기</button></form></div>`;
    box.querySelector("[data-lform]").addEventListener("submit", (e) => {
      e.preventDefault();
      const v = box.querySelector("[data-lq]").value.trim().toUpperCase();
      if (v) render(which, v, true);
    });
    box.addEventListener("click", (e) => { const b = e.target.closest("[data-lt]"); if (b) render(which, b.dataset.lt, true); });
  }

  // t = ③ 에서 고른 종목(바뀌었을 때만 따라감) · fromUser = 이 화면에서 직접 고름
  async function render(which, t, fromUser = false) {
    t = String(t || "").toUpperCase() || null;
    if (fromUser) tick = t;
    else if (t && t !== lastExt) { lastExt = t; tick = t; }
    const host = $(which === "ps" ? "bd-ps" : "bd-cs");
    if (!host) return;
    if (!host.dataset.ready) {
      host.innerHTML = `<div class="panel"><div class="row"><b class="ptitle">${which === "ps" ? "퍼싱 스퀘어 — 빌 애크먼의 시선으로 본 기업 분석" : "컨센서스 — 유명 투자자들은 이 기업에 어떤 포지션인가"}</b>
          <span class="tiny" data-lname></span></div><div data-lpick></div></div>
        <div class="panel" data-lbody></div>`;
      host.dataset.ready = "1";
      await picker(host.querySelector("[data-lpick]"), which, tick);
    }
    tick = (tick || mine.find(c => c.holding)?.ticker || mine[0]?.ticker || "").toUpperCase();
    for (const b of host.querySelectorAll("[data-lt]")) b.setAttribute("aria-pressed", b.dataset.lt === tick);
    const c = mine.find(x => x.ticker === tick);
    host.querySelector("[data-lname]").textContent = tick ? `${tick}${c ? ` · ${c.name_ko || c.name_en || ""}` : ""}` : "";
    const body = host.querySelector("[data-lbody]");
    if (!tick) { body.innerHTML = `<p class="tiny">위에서 종목을 고르세요.</p>`; return; }
    if (which === "ps") return window.finAckman?.mountPershing(body, tick);
    return drawConsensus(body, tick);
  }

  // ---- 컨센서스: 스펙트럼(가로 수직선) + 투자자 표
  function lanes(items) {   // 가까운 점은 줄을 바꿔 겹치지 않게
    const last = [];
    return items.map(it => {
      const x = (it.score + 100) / 2;
      let l = 0;
      while (last[l] != null && x - last[l] < 9) l++;
      last[l] = x;
      return { ...it, x, lane: l };
    });
  }

  function spectrum(d) {
    const pts = lanes(d.investors.filter(i => i.score != null).sort((a, b) => a.score - b.score));
    const nl = Math.max(1, ...pts.map(p => p.lane + 1));
    const cx = d.consensus == null ? null : (d.consensus + 100) / 2;
    return `<div class="cs-spec" role="img" aria-label="컨센서스 ${d.consensus == null ? "신호 없음" : sg(d.consensus)} (−100 강한 숏 ~ +100 강한 롱)">
        <div class="cs-dots" style="height:${nl * 26 + 6}px">${pts.map(p => `<span class="cs-dot ${side(p.score)}" style="left:${p.x}%;top:${p.lane * 26}px" title="${esc(p.name)} (${esc(p.firm)}) ${sg(p.score)} — ${esc(p.reasons.join(" · "))}"><i></i><b>${esc(p.name.split(" ").pop())}</b></span>`).join("")}</div>
        <div class="cs-track"><span class="cs-zero"></span>${cx == null ? "" : `<span class="cs-mark ${side(d.consensus)}" style="left:${cx}%"><b>${sg(d.consensus)}</b></span>`}</div>
        <div class="cs-axis"><span>−100 강한 숏</span><span>−50</span><span>0 중립</span><span>+50</span><span>+100 강한 롱</span></div>
      </div>`;
  }

  async function drawConsensus(el, t) {
    if (el.dataset.t !== t) el.innerHTML = `<p class="tiny">컨센서스 읽는 중…</p>`;
    el.dataset.t = t;
    let d;
    try { d = await j(`/api/ackman/consensus/${encodeURIComponent(t)}`); } catch (e) { el.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    if (el.dataset.t !== t) return;
    const CH = { new: "신규", increase: "증액", same: "유지", decrease: "감액", exit: "전량 매도" };
    // v67: 투자자 37명 — 신호(보유·발언)가 있는 사람을 위에(점수 큰 순), 없는 사람은 아래 접는 칸으로
    const sig = d.investors.filter(i => i.score != null || i.holds).sort((a, b) => (b.score ?? -999) - (a.score ?? -999));
    const quiet = d.investors.filter(i => !(i.score != null || i.holds));
    const row = i => `<tr class="${side(i.score)}">
        <td><b>${esc(i.name)}</b>${i.style_ko ? ` <span class="badge">${esc(i.style_ko)}</span>` : ""}<div class="tiny">${esc(i.firm)}</div></td>
        <td>${i.period ? esc(i.period) + (i.stale ? ` <span class="badge" title="공시를 멈춰 마지막 13F 가 오래됨 — 점수에서 13F 몫은 뺌">오래됨</span>` : "") : `<span class="tiny">아직 안 받음</span>`}</td>
        <td>${i.holds ? pct(i.weight) : "–"}<div class="tiny">${i.holds ? usd(i.value_usd) : ""}</div></td>
        <td>${esc(i.holds ? (CH[i.change] || i.change_ko || "–") : "보유 없음")}${i.change_pct != null && i.change !== "exit" && i.change ? ` <span class="tiny">${i.change_pct > 0 ? "+" : ""}${Number(i.change_pct).toFixed(1)}%</span>` : ""}</td>
        <td>${(i.options || []).map(o => `<span class="badge">${esc(o.put_call)} ${esc(CH[o.change] || o.change_ko || "")}</span>`).join(" ") || "–"}</td>
        <td>${(i.cards || []).map(c => `<div class="tiny">${c.stance === "bear" ? "숏" : c.stance === "bull" ? "롱" : "중립"} — ${c.url ? `<a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.claim)}</a>` : esc(c.claim)}</div>`).join("") || "–"}</td>
        <td><b>${sg(i.score)}</b><div class="tiny">${esc(i.label)}</div></td></tr>`;
    const rows = sig.map(row).join("") || `<tr><td colspan="7" class="tiny">이 종목을 들고 있거나 공개 발언한 유명 투자자가 아직 없습니다.</td></tr>`;
    const quietBox = quiet.length ? `<details class="howto"><summary class="tiny">이 종목 신호 없는 투자자 ${quiet.length}명 (보유·발언 없음)</summary>
        <p class="tiny">${quiet.map(i => `${esc(i.name)}(${esc(i.firm)}${i.period ? " · " + esc(i.period) : " · 아직 안 받음"})`).join(" · ")}</p></details>` : "";
    const html = `<div class="row"><b class="ptitle">컨센서스 ${d.consensus == null ? "— 신호 없음" : `<span class="${side(d.consensus)}">${sg(d.consensus)} · ${esc(d.label)}</span>`}</b>
        <span class="tiny">신호 있는 투자자 ${d.n_signals}명의 평균 · 13F 마지막 수집 ${esc((d.last_run || "아직").slice(0, 16))}</span></div>
      ${spectrum(d)}
      <div class="tscroll"><table class="ftable cs-tab" data-nofold><thead><tr><th>투자자</th><th>분기</th><th>비중 (그 투자자 포트폴리오 안)</th><th>직전 분기 대비</th><th>옵션</th><th>공개 발언 (근거 카드)</th><th>점수</th></tr></thead><tbody>${rows}</tbody></table></div>
      ${quietBox}
      <details class="howto"><summary class="tiny">점수는 어떻게 매기나</summary><p class="tiny">
        투자자마다 −100(강한 숏) ~ +100(강한 롱). 보통주를 들고 있으면 롱 쪽(+35, 그 투자자 포트폴리오 비중이 클수록 최대 +30 더) · 직전 분기보다 신규 +25 · 증액 +15 · 감액 −30.
        전량 매도 −50 · 풋옵션(값이 내리면 버는 계약) −60 이하 · 콜옵션(값이 오르면 버는 계약) +45 이상. 근거 카드에 그 사람 이름이 나오는 롱 발언 +10 · 공개 숏 발언 −25.
        컨센서스 = 신호가 있는 투자자 점수의 평균. ${esc(d.note)}</p></details>`;
    if (window.keepUI) window.keepUI(el, html); else el.innerHTML = html;
  }

  // ---- ③ 종목 머리의 연동 줄: ④ 보고서 · 에크먼 렌즈 · 컨센서스 · 근거 카드
  async function linkStrip(el, t) {
    if (!el || !t) return;
    let d;
    try { d = await j(`/api/finance/company-link/${encodeURIComponent(t)}`); } catch (e) { el.innerHTML = `<span class="tiny">${esc(e.message)}</span>`; return; }
    if (el.dataset.t !== t || !el.isConnected) return;
    const dz = d.dossier, ak = d.ackman, cs = d.consensus, ev = d.evidence;
    const [vk, vc] = V[ak?.verdict] || ["", ""];
    const html = `<span class="tiny bd-linkit">④ 보고서 ${dz ? (dz.last_n ? `<b>${dz.last_n}판</b> ${esc(dz.as_of_period || "")} · ${esc((dz.finished_at || "").slice(0, 10))}${dz.drafting ? " · <b>새 판 쓰는 중</b>" : ""}` : "쓰는 중") : "없음"}</span>
      <span class="tiny bd-linkit">에크먼 렌즈 ${ak ? `<b class="${vc}">${esc(vk)}</b> ${esc((ak.created_at || "").slice(5, 16))}` : "없음"} <button type="button" class="mini" data-golens="ps">퍼싱 스퀘어 →</button></span>
      <span class="tiny bd-linkit">컨센서스 ${cs && cs.score != null ? `<b class="${side(cs.score)}">${sg(cs.score)}</b> ${esc(cs.label)} (${cs.n_signals}명)` : "신호 없음"} <button type="button" class="mini" data-golens="cs">컨센서스 →</button></span>
      ${ev ? `<span class="tiny bd-linkit">근거 카드 오른다 ${ev.bull ?? 0} · 내린다 ${ev.bear ?? 0}</span>` : ""}
      ${dz?.summary ? `<details class="bd-linksum" data-key="bd-linksum"><summary class="tiny">④ 최신 판 한눈에 요약</summary><p class="tiny">${esc(dz.summary)}${dz.summary.length >= 180 ? "…" : ""}</p></details>` : ""}`;
    if (window.keepUI) window.keepUI(el, html); else el.innerHTML = html;
    if (!el._lkBound) {
      el._lkBound = true;
      el.addEventListener("click", (e) => {
        const b = e.target.closest("[data-golens]"); if (!b) return;
        lastExt = null;   // 이 종목으로 열기
        document.querySelector(`#bd-tabs [data-t="${b.dataset.golens}"]`)?.click();   // setTab 이 지금 종목(cur)으로 render
      });
    }
  }

  // ④ 에서 판이 바뀌거나 에크먼 분석이 끝나면 ③ 도 바로 (같은 페이지 안 실시간)
  const refresh = (e) => {
    const t = e.detail?.ticker;
    const lk = $("bd-link");
    if (lk && (!t || lk.dataset.t === t)) linkStrip(lk, lk.dataset.t);
    const cs = $("bd-cs")?.querySelector("[data-lbody]");
    if (cs && !$("bd-cs").hidden && (!t || cs.dataset.t === t)) drawConsensus(cs, cs.dataset.t);
  };
  document.addEventListener("finackman", refresh);
  document.addEventListener("fincompany", refresh);

  window.finLensTabs = { render, linkStrip, drawConsensus, spectrum };
})();
