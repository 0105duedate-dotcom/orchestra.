// 근거 카드 참고 자료 (v59 Step 5, 2026-12-01) — ③ 기업 분석(전제 칸) · ④ 기업 보고서 · ⑤ 보고서 대결이 함께 쓴다.
// API /api/evidence/ticker/{ticker} (Step 1) 를 그대로 읽는다. 카드는 '누가 무엇을 주장했나'의 기록일 뿐 — 결정은 화면 버튼에서만.
// 입장 색은 한국식: 오른다(bull) = 빨강 계열(--clay), 내린다(bear) = 파랑 계열(--indigo).
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const STANCE = { bull: ["오른다", "bull"], bear: ["내린다", "bear"], neutral: ["중립", "neutral"], mixed: ["엇갈림", "mixed"] };
  const SRC = { youtube: "유튜브", ib_report: "IB 리포트", ib_public: "IB 공개 글", news_quote: "기사 속 IB 의견", chart: "장표", manual: "손으로" };

  function link(c) {
    const u = c.source_url_or_path || "";
    if (/^https?:\/\//.test(u)) return `<a href="${esc(u)}" target="_blank" rel="noopener">원문</a>`;
    return u ? `<span class="tiny" title="${esc(u)}">파일: ${esc(u.split(/[\\/]/).pop())}</span>` : "";
  }

  function card(c) {
    const [sk, scls] = STANCE[c.stance] || STANCE.neutral;
    const conf = c.confidence == null ? "–" : `${Math.round(c.confidence * 100)}%`;
    const when = String(c.published_at || c.collected_at || "").slice(0, 10);
    return `<li class="ev-card">
      <div class="ev-meta"><span class="ev-st ${scls}">${sk}</span>
        <span>${esc(SRC[c.source_type] || c.source_type)} · ${esc(c.source_name || "출처 미상")}</span>
        <span>${esc(when)}</span><span title="확신도 — 출처가 숫자·근거를 얼마나 분명히 댔나 (맞을 확률이 아님)">확신도 ${conf}</span>${link(c)}</div>
      <div class="ev-claim">${esc(c.claim)}</div></li>`;
  }

  const list = (cards, empty) => cards.length ? `<ul class="ev-list">${cards.map(card).join("")}</ul>` : `<p class="tiny">${esc(empty)}</p>`;

  function split(cards) {
    const o = { long: [], short: [], other: [] };
    for (const c of cards || []) o[c.stance === "bull" ? "long" : c.stance === "bear" ? "short" : "other"].push(c);
    return o;
  }

  async function fetchCards(ticker, limit = 40) {
    const r = await fetch(`/api/evidence/ticker/${encodeURIComponent(ticker)}?limit=${limit}`);
    if (!r.ok) throw new Error(`근거 카드를 못 읽음 (${r.status})`);
    return (await r.json()).cards || [];
  }

  const NOTE = `<p class="tiny">근거 카드 = 유튜브·IB 리포트·장표·기사에서 프로그램이 뽑은 '누가 무엇을 주장했나'. 주장이 맞다는 뜻도, 사라·팔라는 뜻도 아닙니다 — 참고 자료이고 결정은 병철이 버튼으로 합니다.</p>`;

  // 한 줄 목록 (기업 분석 · 보고서). el 에 그린다. 실패해도 다른 칸은 그대로.
  async function mount(el, ticker, opts = {}) {
    if (!el || !ticker) return;
    el.innerHTML = `<p class="tiny">근거 카드 읽는 중…</p>`;
    let cards;
    try { cards = await fetchCards(ticker, opts.limit || 40); }
    catch (e) { el.innerHTML = `<p class="tiny">${esc(e.message)}</p>`; return; }
    const s = split(cards);
    el.innerHTML = `${NOTE}<p class="tiny">${esc(ticker)} 카드 ${cards.length}장 — <span class="ev-st bull">오른다 ${s.long.length}</span> · <span class="ev-st bear">내린다 ${s.short.length}</span> · 중립·엇갈림 ${s.other.length}</p>`
      + list(cards, "아직 이 종목의 근거 카드가 없습니다 (유튜브 요약·IB 수집이 돌면 쌓입니다).");
  }

  // 롱/숏 두 칸 (대결). ev = 서버의 detail.evidence ({long, short, other}) — 없으면 API 로 읽음.
  async function mountCamps(el, ticker, ev) {
    if (!el || !ticker) return;
    let s = ev && Array.isArray(ev.long) ? ev : null;
    if (!s) {
      try { s = split(await fetchCards(ticker)); } catch (e) { el.innerHTML = `<p class="tiny">${esc(e.message)}</p>`; return; }
    }
    el.innerHTML = `${NOTE}<div class="dl-vs">
        <section class="dl-col g"><h5 class="dl-h g">롱 진영 참고 — 오른다 카드 ${s.long.length}</h5>${list(s.long, "없음")}</section>
        <section class="dl-col b"><h5 class="dl-h b">숏 진영 참고 — 내린다 카드 ${s.short.length}</h5>${list(s.short, "없음")}</section></div>
      ${(s.other || []).length ? `<details><summary class="tiny">중립·엇갈림 카드 ${s.other.length}장</summary>${list(s.other, "")}</details>` : ""}
      <p class="tiny">이 카드들은 대결 글(LLM)에 넣지 않았습니다 — 두 진영 논지 옆에 놓고 비교해 보는 자료입니다.</p>`;
  }

  window.finEvidence = { mount, mountCamps, split };
})();
