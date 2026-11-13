// 유튜브 요약 (v29): 금융 ⑪ · 레퍼런스 '유튜브 요약' · 문제 정의 · 보험 · 대시보드(모든 분야)에 같은 칸을 붙인다.
// window.ytUI.mount(el, area|null) — area 를 주면 그 분야 렌즈가 있는 영상, null 이면 모든 분야(고르기 칩).
// v29.3: 영상은 한 번 보고(공통 정리 + 분야마다 관련도) → 분야 렌즈(금융·레퍼런스·보험·문제 정의)가 따로 깊게 → [더 깊게]로 층을 쌓음.
//        구독은 채널의 '갈래'(올린 동영상 · 생방송 다시보기 · 둘 다 · 재생목록) — 재생목록은 불러와서 고름.
(() => {
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const BASE = "/api/youtube";
  const AREAS = ["금융", "레퍼런스", "보험", "문제 정의", "기타"];
  const LENS_AREAS = ["금융", "레퍼런스", "보험", "문제 정의"];
  const AREA_LABEL = { "레퍼런스": "레퍼런스(영화·음악·책 · 카드뉴스)" };   // v39 배분 칸 이름
  const SOURCES = { videos: "올린 동영상", streams: "생방송 다시보기(풀버전)", all: "동영상 + 생방송", playlist: "재생목록 하나" };
  const KIND_CLS = { "사실": "fact", "의견": "opin", "전망": "fore" };
  // 렌즈 칸 이름 (lenses.py FRAMES · DEEPER 의 열쇠)
  const L = {
    thesis: "핵심 논리", concepts: "먼저 알 개념", chain: "논리 사슬", facts: "사실", opinions: "의견", forecasts: "전망", companies: "회사",
    macro: "거시 고리", second_order: "맞다면 따라오는 것 (2·3차 효과)", counter: "반대 논리 · 약점", checkpoints: "맞았는지 확인할 지표",
    orchestra: "orchestra 자료와 비교", risk_story: "이 영상 속 위험", concept_ladder: "개념 사다리 (기초 → 실무)", risk_view: "위험으로 보기",
    pricing: "위험률 · 요율", reserving_capital: "책임준비금 · 자본 (IFRS17 · K-ICS)", stages: "상품개발 실무 단계", formulas: "나온 식",
    practice: "혼자 해 볼 연습", product_idea: "상품 아이디어", core_idea: "핵심 생각", flow: "사유의 흐름", works: "작품 · 사례",
    themes: "다른 매체로 이어질 주제", orchestra_themes: "orchestra 주제 색인", quotes: "짧은 인용", questions_left: "남기는 질문",
    essay_angles: "글 방향", card_news: "카드뉴스 흐름", problem: "문제", victim: "누가 피해를 입나", loss: "무엇을 잃나",
    freq_severity: "얼마나 자주 · 크게", cost_bearer: "지금 누가 비용을 내나", why_unsolved: "왜 아직 못 풀었나", insurability: "보험가능성 따져 보기",
    similar: "겹치는 문제 후보", evidence_needed: "더 찾아볼 자료", candidate: "문제 후보로 올릴까", lessons: "배울 점", links: "다른 분야와 이어짐",
    restated: "이번 층의 물음", assumptions: "의심할 전제", deeper: "한 층 더", evidence: "받치거나 무너뜨리는 증거", connections: "다른 분야의 눈으로",
    next_questions: "다음에 물을 것", big_picture: "큰 그림",
    subject: "다루는 작품", explain: "작품 자세히", scenes: "짚은 장면 · 해석", links_to_find: "엮어 볼 작품", image_ideas: "배경 사진 아이디어",
    kind: "종류", title: "제목", creator: "만든 사람",
    insured_event: "무엇을 사고로 볼까", exposure: "무엇을 단위로 셀까", frequency: "얼마나 자주", severity: "얼마나 크게", correlation: "한꺼번에 터질 위험(집적)",
  };
  const LEAD = new Set(["thesis", "risk_story", "core_idea", "problem", "restated"]);

  async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                   body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) {
      const d = body?.detail;
      throw new Error(typeof d === "string" ? d : Array.isArray(d) ? "입력 칸을 확인해 주세요" : `오류 ${res.status}`);
    }
    return body;
  }

  function inline(s) {   // s 는 이미 esc 된 글
    return s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>")
            .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  }
  function md(text) {
    const out = []; let para = [], list = null;
    const fP = () => { if (para.length) out.push(`<p>${inline(esc(para.join(" ")))}</p>`); para = []; };
    const fL = () => { if (list) out.push(`<${list.tag}>${list.items.map(i => `<li>${inline(esc(i))}</li>`).join("")}</${list.tag}>`); list = null; };
    for (const raw of String(text || "").replace(/\r/g, "").split("\n")) {
      const l = raw.trim(); let m;
      if (!l) { fP(); fL(); continue; }
      if ((m = l.match(/^#{1,4}\s+(.*)$/))) { fP(); fL(); out.push(`<h5>${inline(esc(m[1]))}</h5>`); continue; }
      if ((m = l.match(/^[-*•]\s+(.*)$/))) { fP(); if (list && list.tag !== "ul") fL(); (list ??= { tag: "ul", items: [] }).items.push(m[1]); continue; }
      if ((m = l.match(/^\d+[.)]\s+(.*)$/))) { fP(); if (list && list.tag !== "ol") fL(); (list ??= { tag: "ol", items: [] }).items.push(m[1]); continue; }
      fL(); para.push(l);
    }
    fP(); fL();
    return out.join("");
  }

  const secs = (t) => {
    const p = String(t || "").trim().split(":").map(Number);
    if (!p.length || p.length > 3 || p.some(isNaN)) return null;
    return p.reduce((a, b) => a * 60 + b, 0);
  };
  const tlink = (vid, t) => {
    const s = secs(t);
    return s == null ? "" : `<a class="ytt" href="https://www.youtube.com/watch?v=${esc(vid)}&t=${s}s" target="_blank" rel="noopener">${esc(t)}</a>`;
  };
  const when = (s) => (s && s.length >= 16 ? s.slice(5, 16) : s ?? "");
  const stateBadge = (s) => `<span class="ytstate s-${{ "대기": "wait", "도는 중": "run", "완료": "done", "실패": "fail" }[s] || "wait"}">${esc(s === "도는 중" ? "Gemini 가 보는 중" : s)}</span>`;
  const pct = (x) => x == null ? "" : `${Math.round(x * 100)}`;
  const txt = (v) => typeof v === "object" && v ? Object.values(v).filter(x => typeof x !== "object").join(" — ") : String(v ?? "");

  // ---------------------------------------------------------------- 렌즈 한 층 그리기
  function valHtml(k, v, vid) {
    if (v == null || v === "" || (Array.isArray(v) && !v.length)) return "";
    if (typeof v === "string" || typeof v === "number") return `<p>${inline(esc(String(v)))}</p>`;
    if (Array.isArray(v)) {
      if (typeof v[0] !== "object") return `<ul>${v.map(x => `<li>${inline(esc(String(x)))}</li>`).join("")}</ul>`;
      if (k === "concepts" || k === "concept_ladder") return `<dl class="ytdl">${v.map(c => `<dt>${esc(c.term)}</dt><dd>${esc(c.explain)}</dd>`).join("")}</dl>`;
      if (k === "chain" || k === "flow") return `<ol class="ytchain">${v.map(c => `<li>${c.step ? `<span class="ytk">${esc(c.step)}</span> ` : ""}${esc(c.text)} ${tlink(vid, c.t)}</li>`).join("")}</ol>`;
      if (k === "companies") return `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>회사</th><th>논리에서 맡은 역할</th><th>보는 쪽</th><th>확인할 것</th></tr></thead><tbody>${
        v.map(c => `<tr><td><b>${esc(c.ticker || "")}</b> ${esc(c.name || "")}</td><td>${esc(c.role || "")}</td><td>${esc(c.stance || "")}</td><td>${esc(c.check || "")}</td></tr>`).join("")}</tbody></table></div>`;
      if (k === "checkpoints") return `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>무엇을 보면</th><th>언제</th><th>그게 무슨 뜻</th></tr></thead><tbody>${
        v.map(c => `<tr><td>${esc(c.what || "")}</td><td>${esc(c.when || "")}</td><td>${esc(c.means || "")}</td></tr>`).join("")}</tbody></table></div>`;
      if (k === "insurability") return `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>조건</th><th>판정</th><th>왜</th></tr></thead><tbody>${
        v.map(c => `<tr><td>${esc(c.test || "")}</td><td><span class="ytk v-${esc(c.verdict || "")}">${esc(c.verdict || "")}</span></td><td>${esc(c.why || "")}</td></tr>`).join("")}</tbody></table></div>`;
      if (k === "essay_angles") return v.map(c => `<div class="ytangle"><b>${esc(c.title || "")}</b><p>${esc(c.angle || "")}</p></div>`).join("");
      if (k === "practice") return `<ol>${v.map(c => `<li>${esc(c.q || txt(c))}${c.hint ? `<details class="tiny"><summary>풀이 방향</summary>${esc(c.hint)}</details>` : ""}</li>`).join("")}</ol>`;
      if (k === "assumptions") return `<ul>${v.map(c => `<li><b>${esc(c.assumption || "")}</b> → ${esc(c.doubt || "")}</li>`).join("")}</ul>`;
      if (k === "deeper") return v.map(c => `<div class="ytdeep"><b>${esc(c.point || "")}</b><p>${esc(c.reasoning || "")}</p></div>`).join("");
      if (k === "evidence") return `<ul>${v.map(c => `<li><span class="ytk ${c.for_or_against === "반대" ? "v-걸림" : "v-통과"}">${esc(c.for_or_against || "")}</span> ${esc(c.what || "")}</li>`).join("")}</ul>`;
      if (k === "connections" || k === "links") return `<ul>${v.map(c => `<li><span class="ytarea">${esc(c.area || "")}</span> ${esc(c.link || "")}</li>`).join("")}</ul>`;
      if (k === "quotes") return `<ul>${v.map(c => `<li>“${esc(c.text || "")}” ${tlink(vid, c.t)}</li>`).join("")}</ul>`;
      if (k === "formulas") return `<ul>${v.map(c => `<li><b>${esc(c.name || "")}</b> <code>${esc(c.formula || "")}</code> — ${esc(c.meaning || "")}</li>`).join("")}</ul>`;
      if (k === "works") return `<ul>${v.map(c => `<li>${c.kind ? `<span class="ytarea">${esc(c.kind)}</span> ` : ""}<b>${esc(c.name || "")}</b> ${esc(c.why || "")}</li>`).join("")}</ul>`;
      if (k === "scenes") return `<ul>${v.map(c => `<li><b>${esc(c.scene || "")}</b> ${tlink(vid, c.t)}<br>${esc(c.reading || "")}</li>`).join("")}</ul>`;
      if (k === "links_to_find") return `<ul>${v.map(c => `<li><span class="ytarea">${esc(c.kind || "")}</span> <b>${esc(c.title || "")}</b> — ${esc(c.why || "")}</li>`).join("")}</ul>`;
      return `<ul>${v.map(c => `<li>${esc(txt(c))}</li>`).join("")}</ul>`;
    }
    if (typeof v === "object") {
      if (v.cards) return `${v.title ? `<b>${esc(v.title)}</b>` : ""}<ol>${(v.cards || []).map(c => `<li>${esc(c)}</li>`).join("")}</ol>`;
      return `<dl class="ytdl">${Object.entries(v).filter(([, w]) => w).map(([kk, w]) => `<dt>${esc(L[kk] || kk)}</dt><dd>${esc(txt(w))}</dd>`).join("")}</dl>`;
    }
    return "";
  }

  function layerHtml(layer, vid) {
    const b = layer.body || {};
    const keys = Object.keys(b).filter(k => k !== "big_picture");
    const lead = keys.filter(k => LEAD.has(k)).map(k => `<div class="ytlead">${valHtml(k, b[k], vid)}</div>`).join("");
    const rest = keys.filter(k => !LEAD.has(k)).map(k => { const h = valHtml(k, b[k], vid); return h ? `<div class="ytex"><h5>${esc(L[k] || k)}</h5>${h}</div>` : ""; }).join("");
    return `${lead}${rest}${b.big_picture ? `<div class="ytbig"><b>큰 그림</b> ${inline(esc(b.big_picture))}</div>` : ""}`;
  }

  function lensHtml(l, vid) {
    const busy = l.state === "대기" || l.state === "도는 중";
    const layers = (l.layers || []).map((x, i) => `<details class="ytlayer"${i === l.layers.length - 1 ? " open" : ""}>
        <summary><b>${x.depth}층</b> ${x.depth === 1 ? `${esc(l.area)}의 눈으로` : `더 깊게${x.focus ? ` — ${esc(x.focus)}` : ""}`} <span class="tiny">${esc(when(x.at))}</span></summary>
        ${layerHtml(x, vid)}</details>`).join("");
    return `<div class="ytlens" data-lens="${esc(l.area)}">
      <div class="tiny ytlenswhy">${l.relevance != null ? `관련도 ${pct(l.relevance)} · ` : ""}${l.forced ? "병철이 고른 분야 · " : ""}${esc(l.why || "")}${l.focus ? ` · 볼 대목: ${esc(l.focus)}` : ""}</div>
      ${layers || (busy ? "" : `<p class="tiny">아직 생각한 층이 없습니다.</p>`)}
      ${busy ? `<p class="tiny ytthink">⏳ ${l.depth ? `${l.depth + 1}층을` : "렌즈를"} 생각하는 중 — 영상은 다시 보지 않고 정리본으로 (1분 안팎)</p>` : ""}
      ${l.state === "실패" ? `<p class="error">${esc(l.error || "")}</p>` : ""}
      <div class="ytdeepen">
        <input type="text" data-act="focus" placeholder="(선택) 더 파고들 물음 — 예) 이 논리가 틀린다면 무엇 때문일까?">
        <button type="button" class="mini" data-act="deepen" data-area="${esc(l.area)}"${busy || (l.depth || 0) >= 6 ? " disabled" : ""}>더 깊게 (${(l.depth || 0) + 1}층)</button>
      </div>
    </div>`;
  }

  function baseHtml(r) {
    const d = r.data || {};
    const vid = r.video_id;
    const sec = (title, body, open = false) => body ? `<details class="ytsec"${open ? " open" : ""}><summary>${title}</summary>${body}</details>` : "";
    const concepts = (d.concepts || []).map(c => `<dt>${esc(c.term)}</dt><dd>${esc(c.explain)}</dd>`).join("");
    const sections = (d.sections || []).map(s => `<li><div class="ytsh">${tlink(vid, s.t)} <b>${esc(s.heading)}</b></div><div>${esc(s.detail)}</div></li>`).join("");
    const claims = (d.claims || []).map(c => `<tr><td><span class="ytkind ${KIND_CLS[c.kind] || ""}">${esc(c.kind || "")}</span></td><td>${esc(c.claim)}</td><td>${esc(c.evidence)}</td><td>${tlink(vid, c.t)}</td></tr>`).join("");
    const nums = (d.numbers || []).map(n => `<tr><td>${esc(n.what)}</td><td><b>${esc(n.value)}</b></td><td>${esc(n.when || "")}</td><td>${tlink(vid, n.t)}</td></tr>`).join("");
    const old = d.extra && Object.keys(d.extra).length ? `<div class="ytex">${Object.entries(d.extra).map(([k, v]) => `<h5>${esc(L[k] || k)}</h5>${valHtml(k, v, vid)}`).join("")}</div>` : "";
    return `${d.speaker ? `<p class="tiny">말하는 사람: ${esc(d.speaker)}</p>` : ""}
      ${r.summary ? `<div class="ytsum">${md(r.summary)}</div>` : ""}
      ${sec("개념 풀이", concepts ? `<dl class="ytdl">${concepts}</dl>` : "", true)}
      ${sec("구간별 내용", sections ? `<ol class="ytsecs">${sections}</ol>` : "")}
      ${sec("주장과 근거", claims ? `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>종류</th><th>주장</th><th>영상이 든 근거</th><th>시각</th></tr></thead><tbody>${claims}</tbody></table></div>` : "")}
      ${sec("나온 숫자", nums ? `<div class="tscroll"><table class="ftable" data-nofold><thead><tr><th>무엇</th><th>값</th><th>기준</th><th>시각</th></tr></thead><tbody>${nums}</tbody></table></div>` : "")}
      ${sec("예전 분야 칸", old)}
      ${sec("더 확인할 것", (d.questions || []).length ? `<ul>${d.questions.map(q => `<li>${esc(q)}</li>`).join("")}</ul>` : "")}
      ${d.caution ? `<p class="ytcaution"><b>주의</b> ${esc(d.caution)}</p>` : ""}`;
  }

  // v35: 금융 영상이면 화면의 장표(yt_charts.js) — 금융이 주 분야이거나 금융 관련도 0.35 이상 · 금융 렌즈가 있음
  const finRel = (r) => r.area === "금융" || (r.lenses || []).some(l => l.area === "금융") || ((r.data?.areas || {})["금융"]?.score || 0) >= 0.35;
  function mountCharts(card) {
    const box = card?.querySelector("[data-ytcharts]");
    if (box && !box.childElementCount) window.ytCharts?.mountNote(box, Number(box.dataset.ytcharts));
  }

  function detailHtml(r, pick) {
    const d = r.data || {};
    const lenses = r.lenses || [];
    const cur = lenses.find(l => l.area === pick) ? pick : (lenses[0]?.area || "공통");
    const missing = LENS_AREAS.concat(["기타"]).filter(a => !lenses.some(l => l.area === a));
    const qa = (d.qa || []).map(q => `<div class="ytqa"><div class="q">Q. ${esc(q.q)} <span class="tiny">${esc(when(q.at))}${q.rewatch ? " · 영상 다시 봄" : ""}</span></div><div class="a">${md(q.a)}</div></div>`).join("");
    const areas = d.areas || {};
    const tabs = lenses.map(l => `<button type="button" data-tab="${esc(l.area)}" aria-pressed="${l.area === cur}">${esc(l.area)}${l.relevance != null ? ` ${pct(l.relevance)}` : ""}${(l.depth || 0) > 1 ? ` · ${l.depth}층` : ""}${l.state === "대기" || l.state === "도는 중" ? " ⏳" : ""}</button>`).join("")
      + `<button type="button" data-tab="공통" aria-pressed="${cur === "공통"}">공통 정리</button>`;
    return `
      <div class="ytbar">
        <a class="mini" href="${esc(r.watch_url)}" target="_blank" rel="noopener">유튜브에서 보기</a>
        <button type="button" class="mini" data-act="redo" title="Gemini 가 영상을 처음부터 다시 봅니다 (하루 영상 한도를 씀)">다시 요약</button>
        <button type="button" class="mini danger" data-act="del">지우기</button>
        <span class="tiny">${r.data?.via?.how === "자막" ? `<b title="Gemini 가 영상을 보지 않고, 자막(${esc(r.data.via.generated ? "자동 자막" : "업로더 자막")} · ${esc(r.data.via.lang || "")})을 다른 LLM 이 읽고 정리 — 화면(장표·장면)은 못 봄">자막으로 정리</b> · ` : ""}${esc(r.model || "")}${r.tokens_in ? ` · 읽은 양 ${Math.round(r.tokens_in / 1000)}k 토큰` : ""}${r.chunks > 1 ? ` · ${r.chunks}토막으로 나눠 봄` : ""}</span>
      </div>
      ${r.error && r.state !== "완료" ? `<p class="error">${esc(r.error)}</p>` : ""}
      ${(r.data || {}).time_fix?.state === "완료" ? `<details class="tiny ytsec"><summary>시점 바로잡음 (${esc(String(r.data.time_fix.at || "").slice(5, 16))}) — 오늘 날짜를 몰라 최근 사실을 '가상·미래·오류'로 적었던 곳</summary><ul>${(r.data.time_fix.changed || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul>${r.data.time_fix.before?.caution ? `<p>고치기 전 주의 칸: ${esc(r.data.time_fix.before.caution)}</p>` : ""}</details>` : (r.data || {}).time_fix?.state === "대기" ? `<p class="tiny">시점 바로잡기 기다림 — 오늘 날짜를 몰라 잘못 적은 곳을 고칩니다</p>` : ""}
      ${(r.data || {}).incomplete ? `<p class="tiny warn">⚠ ${esc(r.data.incomplete)}${r.recheck_at ? ` — 다음 다시 보기 ${esc(String(r.recheck_at).slice(5, 16))}` : ""}</p>` : ""}
      ${Object.keys(areas).length ? `<div class="ytareabar tiny">분야마다 닿는 정도: ${LENS_AREAS.map(a => `<span class="ytrel" title="${esc(areas[a]?.why || "")}"><span class="ytrelbar"><i style="width:${Math.round((areas[a]?.score || 0) * 100)}%"></i></span>${esc(a)} ${pct(areas[a]?.score ?? 0)}</span>`).join("")}</div>` : ""}
      ${r.state === "완료" ? `<div class="filters yttabs" role="tablist">${tabs}</div>` : ""}
      <div class="ytpane">${cur === "공통" ? baseHtml(r) : lensHtml(lenses.find(l => l.area === cur), r.video_id)}</div>
      ${r.state === "완료" && finRel(r) ? `<details class="ytsec ytchartsec" open><summary>화면의 장표 · 그래프 → 투자로 잇기</summary><div class="ytcharts" data-ytcharts="${r.id}"></div></details>` : ""}
      ${r.state === "완료" && missing.length ? `<div class="row ytaddlens"><span class="tiny">이 분야의 눈으로도 보기</span>
        <select data-act="lensarea">${missing.map(a => `<option>${a}</option>`).join("")}</select>
        <button type="button" class="mini" data-act="addlens">렌즈 더하기</button></div>` : ""}
      <div class="ytnote"><label class="tiny">내 메모 (다음 요약·렌즈·질문에도 쓰임)</label>
        <textarea data-act="note" rows="2" placeholder="이 영상에서 특히 볼 것, 생각한 것">${esc(r.note || "")}</textarea>
        <button type="button" class="mini" data-act="savenote">메모 저장</button></div>
      <div class="ytask"><b class="tiny">질문하기</b>${qa}
        <textarea data-act="q" rows="2" placeholder="예) 여기서 말한 손해율이 무엇이고 왜 중요한가요?"></textarea>
        <div class="row"><label class="tiny"><input type="checkbox" data-act="rewatch"> 영상 다시 보고 답하기 (1~3분, 정리본에 없는 것)</label>
          <button type="button" class="send" data-act="ask">물어보기</button><span class="tiny" data-act="askmsg"></span></div></div>`;
  }

  function lensChips(r, here) {
    const ls = r.lenses || [];
    if (!ls.length) return "";
    return `<div class="ytchips">${ls.map(l => `<span class="ytlenschip${l.area === here ? " here" : ""}${l.state === "대기" || l.state === "도는 중" ? " busy" : ""}" title="${l.state}${l.depth ? ` · ${l.depth}층` : ""}">${esc(l.area)}${l.relevance != null ? ` ${pct(l.relevance)}` : ""}${(l.depth || 0) > 1 ? ` ·${l.depth}층` : ""}</span>`).join("")}</div>`;
  }

  function cardHtml(r, open, here) {
    const title = r.title_ko && r.title_ko !== r.title ? `${esc(r.title_ko)} <span class="tiny">${esc(r.title || "")}</span>` : esc(r.title || r.url);
    return `<article class="ytcard${open ? " open" : ""}" data-id="${r.id}">
      <div class="ythead" data-act="toggle" role="button" tabindex="0" aria-expanded="${open}">
        <img loading="lazy" alt="" src="${esc(r.thumb_url || `https://i.ytimg.com/vi/${r.video_id}/mqdefault.jpg`)}">
        <div class="ytmeta">
          <div class="ytt1">${title}</div>
          <div class="tiny">${esc(r.channel || "")}${r.duration_min ? ` · ${Math.round(r.duration_min)}분` : ""} · ${stateBadge(r.state)} · ${esc(when(r.done_at || r.created_at))}${r.n_qa ? ` · 질문 ${r.n_qa}` : ""}${r.channel_ref ? ` · <span class="ytauto" title="구독에서 저절로">채널 자동</span>` : ""}${r.recheck_at ? ` · <span class="ytauto warn" title="영상 길이를 다 덮지 못한 요약 — 갓 끝난 생방송이면 다시보기가 덜 만들어졌을 수 있어 다시 봅니다">덜 됨 · ${esc(String(r.recheck_at).slice(5, 16))} 다시 봄</span>` : ""}</div>
          ${r.one_line ? `<div class="yt1">${esc(r.one_line)}</div>` : r.state === "실패" ? `<div class="error">${esc(r.error || "")}</div>` : r.state === "대기" && r.error ? `<div class="tiny">다시 할 차례 기다림 — ${esc(r.error)}</div>` : ""}
          ${lensChips(r, here)}
          ${(r.tickers || []).length ? `<div class="ytchips">${r.tickers.map(t => `<span class="ytchip">${esc(t)}</span>`).join("")}</div>` : ""}
        </div>
      </div>
      <div class="ytbody"${open ? "" : " hidden"}></div>
    </article>`;
  }

  // ---------------------------------------------------------------- 칸 하나
  function mount(el, area, opts = {}) {
    if (!el) return;
    if (el._yt) { el._yt.load(); return el._yt; }
    const all = !area;
    let fArea = area || "", q = "", items = [], openId = null, timer = null;
    let fChan = "";        // v41 고른 채널 ("" = 모든 채널)
    const picks = {};      // 카드마다 고른 렌즈 탭
    const areaOpts = (def) => ["자동", ...AREAS].map(a => `<option value="${a}"${a === def ? " selected" : ""}>${a === "자동" ? "자동 (영상을 보고 닿는 분야마다)" : `${a} + 자동`}</option>`).join("");
    el.innerHTML = `
      <div class="yt">
        <div class="ytadd">
          <input type="url" class="yturl" placeholder="유튜브 영상 주소 — youtube.com/watch?v=… · youtu.be/… · shorts/… · live/…">
          <select class="ytaddarea" aria-label="분야">${areaOpts(area || "자동")}</select>
          <input type="text" class="ytaddnote" placeholder="(선택) 특히 볼 것 — 예) 손해율 개선 이유">
          <button type="button" class="send ytgo">요약하기</button>
        </div>
        <div class="tiny ytmsg"></div>
        <details class="ythow"><summary class="tiny">어떻게 돌아가나</summary><p class="tiny">
          <b>① 한 번 보기</b> Gemini 가 공개 영상을 주소만 받아 화면과 소리를 직접 봅니다(자막·영상은 저장하지 않음, 무료 하루 8시간 분량, 2시간 반이 넘으면 1시간씩 나눠 봄).
          이때 공통 정리(요약·개념·구간별 내용·주장과 근거·숫자)와 함께 <b>분야마다 닿는 정도</b>(0~100)를 매깁니다 — 한 영상이 금융 90 · 보험 40 처럼 여러 분야에 닿을 수 있습니다.
          <b>② 분야 렌즈</b> 닿는 정도가 35 넘는 분야(최대 3개)와 병철이 고른 분야마다, 그 분야의 눈으로 따로 깊게 생각합니다 — 영상을 다시 보지 않고 정리본으로(영상 한도를 안 씀).
          금융 = 논리 사슬·사실/의견/전망·2·3차 효과·반대 논리·확인할 지표 / 보험 = 개념 사다리·위험으로 보기·요율·준비금·자본·연습 문제 /
          레퍼런스 = 사유의 흐름·이어질 주제·글 방향·카드뉴스 / 문제 정의 = 피해·손실·빈도·심도·보험가능성 다섯 조건. 같은 종목을 다룬 다른 영상·심층 분석·주제 색인·문제 후보와도 비교합니다.
          <b>③ 더 깊게</b> 렌즈마다 [더 깊게]를 누르면(물음을 적어도 됨) 앞 층을 받아 한 층 더 — 당연하게 여긴 전제 의심 → 2·3차 효과 → 증거 → 다른 분야의 눈 → 다음 질문. 6층까지.
          <b>④ 칸마다</b> 금융 탭엔 금융 렌즈가 있는 영상, 보험 탭엔 보험 렌즈가 있는 영상 — 한 영상이 여러 탭에 나옵니다.
          <b>⑤ 구독</b> 채널의 갈래(올린 동영상 · 생방송 다시보기 풀버전 · 재생목록 하나)를 3시간마다 읽어 새 영상만. 방송 중인 생방송은 끝날 때까지 기다립니다.</p></details>
        <details class="ytchan"><summary><b class="tiny">구독</b> <span class="tiny ytchsum"></span></summary>
          <div class="ytchadd">
            <input type="text" class="ytchurl" placeholder="채널 주소(youtube.com/@이름) · @핸들 · 재생목록 주소 · 그 채널의 영상 주소">
            <select class="ytchsrc" aria-label="읽을 곳">${Object.entries(SOURCES).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
            <span class="ytplwrap" hidden><button type="button" class="mini ytplload">재생목록 불러오기</button>
              <select class="ytplsel" aria-label="재생목록"><option value="">(먼저 불러오기)</option></select></span>
            <select class="ytcharea" aria-label="분야">${areaOpts("자동")}</select>
            <input type="text" class="ytchnote" placeholder="(선택) 이 갈래에서 특히 볼 것 — 예) 내용 전개 구조">
            <input type="text" class="ytchkw" placeholder="(선택) 제목 거르기 말 — 쉼표로">
            <label class="tiny"><input type="checkbox" class="ytchshorts" checked> 쇼츠 빼기</label>
            <label class="tiny">최대 <input type="number" class="ytchmax" value="0" min="0" max="1000" style="width:56px">분 (0 = 제한 없음)</label>
            <label class="tiny">한 번에 <input type="number" class="ytchper" value="2" min="1" max="5" style="width:46px">편</label>
            <label class="tiny">지금 최근 <input type="number" class="ytchback" value="1" min="0" max="5" style="width:46px">편도</label>
            <button type="button" class="send ytchgo">구독</button>
          </div>
          <div class="tiny ytchmsg"></div>
          <div class="ytchlist"></div>
        </details>
        <details class="ytbudget"><summary><b class="tiny">하루 시청 시간 배분</b> <span class="tiny ytbsum"></span></summary>
          <p class="tiny">Gemini 가 하루에 영상을 볼 수 있는 시간(무료 8시간 = 480분)을 분야마다 나눕니다. 몫을 다 쓴 분야의 영상은 내일로 미뤄지고(대기),
            0분인 분야의 영상은 보지 않습니다 — 단 '몫 없으면 자막'을 켠 분야는 Gemini 대신 자막을 다른 LLM(Mistral → Groq)이 읽고 정리합니다(시청 시간을 안 씀, 화면은 못 봄, 노래뿐인 영상은 자막이 없어 못 함).
            렌즈·[더 깊게]는 영상을 다시 보지 않고, v40부터 Gemini 대신 Mistral → Groq 가 먼저 씁니다(Gemini 는 마지막 예비). '자동' 영상은 같은 구독 채널이 예전에 받은 분야로 셉니다.</p>
          <div class="ytbtop">
            <label class="tiny">하루 전체 <input type="number" class="ytbtotal" min="0" max="1440" step="10" style="width:70px">분</label>
            <span class="tiny">빠르게:</span>
            <button type="button" class="mini" data-bpre="fin">전부 금융</button>
            <button type="button" class="mini" data-bpre="half">카드뉴스 반 · 금융 반</button>
            <button type="button" class="mini" data-bpre="even">고르게</button>
          </div>
          <div class="ytbrows"></div>
          <div class="ytbtop">
            <label class="tiny"><input type="checkbox" class="ytbleft"> 밤 <span class="ytbhour">21</span>시 뒤, 몫이 남은 분야에 기다리는 영상이 없으면 남은 전체 시간을 다른 분야가 써도 됨 (0분 분야는 제외)</label>
          </div>
          <div class="ytbtop">
            <label class="tiny"><input type="checkbox" class="ytbquota"> Gemini 무료 한도에 막히면 기다리지 말고 자막으로 먼저 요약 (금융 영상은 3시간 뒤 Gemini 가 다시 봐서 장표까지 채움)</label>
          </div>
          <div class="ytbtop"><button type="button" class="send ytbsave">저장</button> <span class="tiny ytbmsg"></span></div>
        </details>
        <div class="row ytfilter">
          ${all ? `<div class="filters ytareas" role="group" aria-label="분야"></div>`
                : `<label class="tiny" title="이 칸은 '${esc(area)}' 분야(또는 그 분야 렌즈가 있는) 영상만 보여 줍니다"><input type="checkbox" class="ytallareas"> 다른 분야 요약도 보기</label>`}
          <input type="search" class="ytq" placeholder="제목·요약·내용에서 찾기">
          <span class="tiny ytcount"></span>
        </div>
        <div class="filters ytchans" role="group" aria-label="채널" hidden></div>
        <div class="ytchpane">
          <div class="ytchhead" hidden></div>
          <div class="ytlist"></div>
        </div>
      </div>`;
    const $ = (sel) => el.querySelector(sel);

    async function load() {
      clearTimeout(timer);
      let d;
      try { d = await api(`${BASE}?${new URLSearchParams({ area: fArea, q, channel: fChan })}`); }
      catch (err) { $(".ytlist").innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
      items = d.items;
      if (!d.ready) $(".ytmsg").innerHTML = `<span class="error">${esc(d.why)}</span>`;
      if (all) {
        const n = d.counts || {};
        $(".ytareas").innerHTML = [["", "전체"], ...AREAS.map(a => [a, `${a} ${n[a] || 0}`])]
          .map(([v, l]) => `<button type="button" data-area="${esc(v)}" aria-pressed="${v === fArea}">${esc(l)}</button>`).join("");
      }
      drawChans(d.channels || []);
      const sh = d.share;   // v32: 하루 몫(무료 Gemini 영상 8시간)을 카드뉴스·금융·보험이 반씩
      $(".ytcount").textContent = `${items.length}개` + (sh?.caps ? ` · 오늘 본 영상 ${Math.round(sh.total_used)}/${Math.round(sh.daily)}분 — `
        + AREAS.filter(a => sh.caps[a] > 0 || sh.used[a] > 0).map(a => `${a} ${Math.round(sh.used[a])}/${Math.round(sh.caps[a])}`).join(" · ") : "")
        // v47: 우선 채널 순서 · Gemini 한도가 풀린 뒤 물은 횟수 · 지금 다른 일을 쉬는 까닭
        + ((sh?.priority || []).length ? ` · 먼저 보는 채널 ${sh.priority.join(" → ")}` : "")
        + (sh?.calls ? ` · Gemini 요청(한도 풀린 뒤) 우선 채널 ${sh.calls.prio ?? 0}번 · 그 밖 ${sh.calls.others ?? 0}번${sh.calls.hits ? ` · 한도에 걸림 ${sh.calls.hits}번` : ""}` : "")
        + (sh?.hold ? ` · ⏸ ${sh.hold}` : "");
      if (sh?.caps) budgetShow(sh, false);
      const list = $(".ytlist");
      const oldBody = openId ? list.querySelector(`.ytcard[data-id="${openId}"] .ytbody`) : null;   // 펼쳐 읽던 요약은 옮겨 붙임
      const redrawn = keepUI(list, items.length ? items.map(r => cardHtml(r, r.id === openId, fArea)).join("")
        : fChan ? `<p class="tiny">이 칸에는 '${esc(fChan)}' 채널 영상이 없습니다${q ? " (찾는 말과 맞는 것이 없음)" : ""}.</p>`
        : `<p class="tiny">아직 ${fArea ? `${esc(fArea)} 렌즈가 있는 ` : ""}영상이 없습니다. 위에 주소를 넣고 [요약하기].${!all && fArea ? " 다른 분야로 요약한 영상은 '다른 분야 요약도 보기'를 켜면 보입니다." : ""}</p>`);
      if (redrawn && oldBody && oldBody.innerHTML) {
        const nb = list.querySelector(`.ytcard[data-id="${openId}"] .ytbody`);
        if (nb) { nb.replaceWith(oldBody); oldBody.hidden = false; }
      }
      if (openId && items.some(r => r.id === openId)) openDetail(openId, false);
      schedule(d.busy);
    }

    // ---- v41 채널 고르기 (병철 2026-10-25): 채널을 고르면 그 채널 영상 요약만 따로 한 구획에
    function drawChans(ch) {
      if (fChan && !ch.some(c => c.channel === fChan)) ch = [{ channel: fChan, n: 0 }, ...ch];
      const bar = $(".ytchans"), head = $(".ytchhead");
      bar.hidden = !ch.length;
      const total = ch.reduce((t, c) => t + c.n, 0);
      keepUI(bar, `<span class="tiny ytchlbl">채널</span>`
        + `<button type="button" data-chan="" aria-pressed="${!fChan}">모든 채널 ${total}</button>`
        + ch.map(c => `<button type="button" data-chan="${esc(c.channel)}" aria-pressed="${c.channel === fChan}">${esc(c.channel)} ${c.n}</button>`).join(""));
      head.hidden = !fChan;
      $(".ytchpane").classList.toggle("bychan", !!fChan);
      if (fChan) keepUI(head, `<b>${esc(fChan)}</b> <span class="tiny">이 채널 영상 요약 ${items.length}편${q ? " (찾는 말로 거름)" : ""}</span>
        <button type="button" class="mini" data-chan="">모든 채널로</button>`);
    }
    function pickChan(e) {
      const b = e.target.closest("[data-chan]"); if (!b) return;
      if (b.dataset.chan === fChan) return;
      fChan = b.dataset.chan; openId = null; load();
    }

    // v32.8 '오늘 본 영상 시간 표시도 지속적으로': 일이 돌 때 6초, 한가할 때도 30초마다 새로 받음(목록은 keepUI 라 같으면 안 건드림).
    // 칸이 가려져 있으면 받지 않고 5초마다 보이는지만 봄 → 다시 보이면 바로 새로 받음.
    // ---- v39 하루 시청 시간 배분 (병철 2026-10-25)
    let bEdit = false;   // 고치는 중이면 30초마다 새로 받아도 입력칸을 덮지 않음
    function budgetRow(a, cap, used, total, subs, nsub) {
      const pct = cap > 0 ? Math.min(100, used / cap * 100) : (used > 0 ? 100 : 0);
      return `<div class="ytbrow" data-ba="${esc(a)}">
        <span class="ytbname">${esc(AREA_LABEL[a] ?? a)}</span>
        <input type="range" class="ytbrange" min="0" max="${total}" step="10" value="${cap}" aria-label="${esc(a)} 몫">
        <input type="number" class="ytbnum" min="0" max="${total}" step="5" value="${cap}" style="width:64px"><span class="tiny">분</span>
        <span class="ytbbar" title="오늘 쓴 시간"><i style="width:${pct.toFixed(0)}%" class="${used >= cap && cap > 0 ? "full" : ""}"></i></span>
        <label class="tiny ytbsubs" title="이 분야 시청 몫이 없거나 다 쓰면, Gemini 대신 자막을 다른 LLM(Mistral 등)이 읽고 정리 — 시청 시간을 안 씀, 화면은 못 봄"><input type="checkbox" class="ytbsub"${subs ? " checked" : ""}> 몫 없으면 자막</label>
        <span class="tiny ytbused">오늘 ${Math.round(used)}분${nsub ? ` · 자막 ${nsub}편` : ""}</span></div>`;
    }
    function budgetSum() {
      const total = +$(".ytbtotal").value || 0;
      const sum = [...el.querySelectorAll(".ytbnum")].reduce((t, x) => t + (+x.value || 0), 0);
      const over = sum > total;
      $(".ytbmsg").innerHTML = `분야 몫 합 <b>${Math.round(sum)}</b> / ${Math.round(total)}분`
        + (over ? ` <span class="error">— ${Math.round(sum - total)}분 넘음</span>` : sum < total ? ` · 나누지 않은 ${Math.round(total - sum)}분(밤 나눠 쓰기에만)` : "");
      $(".ytbsave").disabled = over;
    }
    function budgetShow(sh, force) {
      $(".ytbsum").textContent = `전체 ${Math.round(sh.daily)}분 — ` + AREAS.filter(a => sh.caps[a] > 0).map(a => `${a} ${Math.round(sh.caps[a])}`).join(" · ")
        + ` · 오늘 ${Math.round(sh.total_used)}분 씀`;
      $(".ytbhour").textContent = sh.leftover_hour ?? 21;
      if (bEdit && !force) {   // 고치는 중: 오늘 쓴 막대만
        for (const a of AREAS) {
          const row = el.querySelector(`.ytbrow[data-ba="${a}"]`); if (!row) continue;
          const cap = +row.querySelector(".ytbnum").value || 0, used = sh.used[a] || 0;
          row.querySelector(".ytbbar i").style.width = `${cap > 0 ? Math.min(100, used / cap * 100) : (used > 0 ? 100 : 0)}%`;
          row.querySelector(".ytbused").textContent = `오늘 ${Math.round(used)}분` + (sh.subs_today?.[a] ? ` · 자막 ${sh.subs_today[a]}편` : "");
        }
        return;
      }
      $(".ytbtotal").value = sh.daily;
      $(".ytbleft").checked = !!sh.leftover;
      $(".ytbquota").checked = sh.quota_subs !== false;
      $(".ytbrows").innerHTML = AREAS.map(a => budgetRow(a, sh.caps[a] || 0, sh.used[a] || 0, sh.daily, sh.subs?.[a], sh.subs_today?.[a])).join("");
      budgetSum();
    }
    function budgetSet(caps) {
      for (const a of AREAS) {
        const row = el.querySelector(`.ytbrow[data-ba="${a}"]`); if (!row) continue;
        row.querySelector(".ytbnum").value = row.querySelector(".ytbrange").value = caps[a] ?? 0;
      }
      bEdit = true; budgetSum();
    }

    function schedule(busy) {
      clearTimeout(timer);
      if (!el.isConnected) return;
      if (el.offsetParent === null) { timer = setTimeout(() => schedule(busy), 5000); el._ytHidden = true; return; }
      if (el._ytHidden) { el._ytHidden = false; load(); return; }
      timer = setTimeout(() => { if ($(".ytchan")?.open) loadChannels(); load(); }, busy ? 6000 : 30000);
    }

    function chanHtml(c) {
      const n = c.counts || {};
      return `<div class="ytch${c.enabled ? "" : " off"}" data-ch="${c.id}">
        <div class="row"><a href="${esc(c.source === "playlist" ? `https://www.youtube.com/playlist?list=${c.playlist_id}` : c.url)}" target="_blank" rel="noopener"><b>${esc(c.title || c.handle || c.channel_id)}</b></a>
          <span class="ytsrc tiny">${esc(c.source_label || "")}</span>
          <label class="tiny">분야 <select data-chact="area">${["자동", ...AREAS].map(a => `<option${a === c.area ? " selected" : ""}>${a}</option>`).join("")}</select></label>
          <span class="tiny">넣음 ${n["넣음"] || 0} · 요약 ${c.done} · 건너뜀 ${n["건너뜀"] || 0}${c.last_check ? ` · 마지막 확인 ${esc(when(c.last_check))}` : ""}${c.enabled ? "" : " · <b>꺼짐</b>"}</span></div>
        <div class="tiny">${[c.note ? `볼 것: ${esc(c.note)}` : "", c.keywords ? `거르기 말: ${esc(c.keywords)}` : "", c.skip_shorts ? "쇼츠 뺌" : "",
                             c.max_min ? `최대 ${c.max_min}분` : "", `한 번에 ${c.per_check}편`].filter(Boolean).join(" · ")}</div>
        ${c.last_error ? `<div class="tiny error">${esc(c.last_error)}</div>` : ""}
        <div class="btns"><button type="button" class="mini" data-chact="check">지금 확인</button>
          <button type="button" class="mini" data-chact="toggle">${c.enabled ? "끄기" : "켜기"}</button>
          <button type="button" class="mini" data-chact="videos">본 영상</button>
          <button type="button" class="mini danger" data-chact="del" title="구독만 끊음 — 만든 요약은 남음">구독 끊기</button></div>
        <div class="ytchvids" hidden></div>
      </div>`;
    }

    async function loadChannels() {
      try {
        const d = await api(`${BASE}/channels?${new URLSearchParams({ area: area || "", others: 1 })}`);
        const oth = d.others ?? [];   // v32.8 다른 분야로 구독한 갈래도 보여 줌 (분야를 바꾸면 사라져 '구독이 없다'처럼 보였음)
        $(".ytchsum").textContent = `${area ? `이 분야 ${d.items.length}개` : `${d.items.length}개`}${oth.length ? ` · 다른 분야 ${oth.length}개` : ""} · ${d.every_h}시간마다 확인 · 오늘 채널 영상 ${d.today}/${d.daily_max}편`;
        $(".ytchlist").innerHTML = (d.items.length ? d.items.map(chanHtml).join("")
            : `<p class="tiny">${area ? `'${esc(area)}'(또는 자동)으로 구독한 채널은 아직 없습니다.` : "아직 구독이 없습니다."}</p>`)
          + (oth.length ? `<div class="tiny" style="margin-top:8px"><b>다른 분야로 구독한 채널</b> — 이 칸의 요약에는 안 들어옵니다. 여기로 오게 하려면 분야를 '${esc(area)}' 또는 '자동'으로 바꾸세요.</div>`
              + oth.map(chanHtml).join("") : "");
      } catch (err) { $(".ytchlist").innerHTML = `<p class="error">${esc(err.message)}</p>`; }
    }

    async function loadPlaylists() {
      const url = $(".ytchurl").value.trim();
      if (!url) { $(".ytchmsg").textContent = "먼저 채널 주소나 @핸들을 적어 주세요."; return; }
      $(".ytplload").disabled = true; $(".ytchmsg").textContent = "재생목록을 불러오는 중…";
      try {
        const d = await api(`${BASE}/channels/playlists?${new URLSearchParams({ url })}`);
        $(".ytplsel").innerHTML = d.playlists.length ? d.playlists.map(p => `<option value="${esc(p.playlist_id)}">${esc(p.title)}${p.count ? ` (${esc(p.count)}편)` : ""}</option>`).join("")
          : `<option value="">재생목록이 없음</option>`;
        $(".ytchmsg").textContent = `${d.title || ""} — 재생목록 ${d.playlists.length}개`;
      } catch (err) { $(".ytchmsg").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
      finally { $(".ytplload").disabled = false; }
    }

    async function addChannel() {
      const url = $(".ytchurl").value.trim(), source = $(".ytchsrc").value;
      if (!url) { $(".ytchmsg").textContent = "채널 주소나 @핸들을 적어 주세요."; return; }
      const playlist = source === "playlist" ? ($(".ytplsel").value || (url.includes("list=") ? url : "")) : null;
      if (source === "playlist" && !playlist) { $(".ytchmsg").textContent = "[재생목록 불러오기]로 하나를 고르거나 재생목록 주소를 넣어 주세요."; return; }
      $(".ytchgo").disabled = true; $(".ytchmsg").textContent = "채널을 찾는 중…";
      try {
        const c = await api(`${BASE}/channels`, { method: "POST", body: {
          url, source, playlist, area: $(".ytcharea").value, note: $(".ytchnote").value.trim() || null, keywords: $(".ytchkw").value.trim() || null,
          skip_shorts: $(".ytchshorts").checked, max_min: Number($(".ytchmax").value) || 0,
          per_check: Number($(".ytchper").value) || 2, backfill: Number($(".ytchback").value) || 0 } });
        $(".ytchmsg").innerHTML = c.down
          ? `<b>${esc(c.title || "")}</b> · ${esc(c.source_label)} 구독은 됐습니다 — 유튜브가 지금 영상 목록을 안 보여 줘서(잠깐씩 막히는 일이 잦음) 다음 확인 때 기준을 잡습니다.`
          : `<b>${esc(c.title || "")}</b> · ${esc(c.source_label)} 구독 — 최근 ${(c.counts || {})["넣음"] || 0}편은 바로 요약 대기열에, 나머지 ${(c.counts || {})["건너뜀"] || 0}편은 이미 있던 영상이라 건너뜀.`;
        for (const k of [".ytchurl", ".ytchnote", ".ytchkw"]) $(k).value = "";
        await loadChannels(); await load();
      } catch (err) { $(".ytchmsg").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
      finally { $(".ytchgo").disabled = false; }
    }

    async function onChannel(e) {
      const b = e.target.closest("[data-chact]"); if (!b || b.tagName === "SELECT") return;
      const box = b.closest("[data-ch]"), id = box.dataset.ch, act = b.dataset.chact;
      try {
        if (act === "check") {
          b.disabled = true; b.textContent = "확인 중…";
          const r = await api(`${BASE}/channels/${id}/check`, { method: "POST" });
          $(".ytchmsg").innerHTML = r.error ? `<span class="error">${esc(r.error)}</span>`
            : r.primed ? `${esc(r.title || "")}: 영상 목록을 처음 읽어 기준을 잡았습니다 (대기열 ${r.queued}편, 구독 전 영상 ${r.skipped}편은 건너뜀)`
            : `${esc(r.title || "")}: 새 영상 ${r.new}편 → 요약 대기열 ${r.queued}편${r.skipped ? ` · 건너뜀 ${r.skipped}` : ""}${r.held ? ` · 오늘 한도로 내일 ${r.held}` : ""}${r.live ? ` · 방송 중·예정 ${r.live}편은 끝나면` : ""}${r.via === "page" ? " · (탭 페이지로 읽음)" : ""}`;
          await loadChannels(); await load();
        } else if (act === "toggle") {
          await api(`${BASE}/channels/${id}`, { method: "PATCH", body: { enabled: b.textContent === "켜기" } }); await loadChannels();
        } else if (act === "del") {
          if (!confirm("이 구독을 끊을까요? (이미 만든 요약은 남습니다)")) return;
          await api(`${BASE}/channels/${id}`, { method: "DELETE" }); await loadChannels();
        } else if (act === "videos") {
          const v = box.querySelector(".ytchvids");
          if (!v.hidden) { v.hidden = true; return; }
          const rows = await api(`${BASE}/channels/${id}/videos`);
          v.innerHTML = rows.length ? `<ul>${rows.map(x => `<li><span class="ytk">${esc(x.state)}</span> <a href="https://www.youtube.com/watch?v=${esc(x.video_id)}" target="_blank" rel="noopener">${esc(x.title || x.video_id)}</a>
            <span class="tiny">${esc((x.published || "").slice(0, 10))}${x.reason ? ` · ${esc(x.reason)}` : ""}${x.note_state ? ` · 요약 ${esc(x.note_state)}` : ""}</span></li>`).join("")}</ul>` : `<p class="tiny">아직 없음</p>`;
          v.hidden = false;
        }
      } catch (err) { $(".ytchmsg").innerHTML = `<span class="error">${esc(err.message)}</span>`; b.disabled = false; }
    }

    async function openDetail(id, toggle = true) {
      const card = el.querySelector(`.ytcard[data-id="${id}"]`);
      if (!card) return;
      const body = card.querySelector(".ytbody");
      if (toggle && !body.hidden) { body.hidden = true; card.classList.remove("open"); openId = null; card.querySelector(".ythead").setAttribute("aria-expanded", "false"); return; }
      // 저절로 새로 고칠 때, 병철이 무언가 적는 중이면 건드리지 않음
      if (!toggle && body.innerHTML && [...body.querySelectorAll("textarea, input[type=text]")].some(x => x.value !== x.defaultValue || x === document.activeElement)) return;
      openId = id;
      card.classList.add("open");
      card.querySelector(".ythead").setAttribute("aria-expanded", "true");
      body.hidden = false;
      if (!body.innerHTML) body.innerHTML = `<p class="tiny">불러오는 중…</p>`;
      try {
        const r = await api(`${BASE}/${id}`);
        card._data = r;
        keepUI(body, detailHtml(r, picks[id] ?? (fArea && r.lenses?.some(l => l.area === fArea) ? fArea : undefined)));   // 저절로 새로 고쳐도 펼친 칸·스크롤 유지
        mountCharts(card);
      } catch (err) { body.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
    }

    async function add() {
      const url = $(".yturl").value.trim();
      if (!url) { $(".ytmsg").textContent = "유튜브 주소를 넣어 주세요."; return; }
      $(".ytgo").disabled = true;
      try {
        const r = await api(BASE, { method: "POST", body: { url, area: $(".ytaddarea").value, note: $(".ytaddnote").value.trim() || null } });
        $(".ytmsg").innerHTML = r.existed ? `이미 있는 영상입니다 — 고른 분야 렌즈를 더했고, 아래 목록에서 엽니다.` : `대기열에 넣었습니다 — Gemini 가 보는 데 영상 길이에 따라 1~5분, 그 뒤 분야 렌즈가 1분 안팎씩.`;
        $(".yturl").value = ""; $(".ytaddnote").value = "";
        openId = r.existed ? r.id : openId;
        await load();
      } catch (err) { $(".ytmsg").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
      finally { $(".ytgo").disabled = false; }
    }

    $(".ytgo").addEventListener("click", add);
    $(".ytchgo").addEventListener("click", addChannel);
    $(".ytplload").addEventListener("click", loadPlaylists);
    $(".ytchsrc").addEventListener("change", () => { $(".ytplwrap").hidden = $(".ytchsrc").value !== "playlist"; });
    $(".ytchlist").addEventListener("click", onChannel);
    $(".ytchlist").addEventListener("change", async (e) => {
      if (!e.target.matches('[data-chact="area"]')) return;
      const id = e.target.closest("[data-ch]").dataset.ch;
      try { await api(`${BASE}/channels/${id}`, { method: "PATCH", body: { area: e.target.value } }); $(".ytchmsg").textContent = `분야를 '${e.target.value}'로 — 앞으로 들어오는 영상부터`; await loadChannels(); }
      catch (err) { $(".ytchmsg").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
    });
    $(".ytchan").addEventListener("toggle", () => { if ($(".ytchan").open) loadChannels(); });
    $(".ytbudget").addEventListener("input", (e) => {
      const row = e.target.closest(".ytbrow");
      if (e.target.classList.contains("ytbtotal")) {
        const t = +e.target.value || 0;
        el.querySelectorAll(".ytbrange, .ytbnum").forEach(x => x.max = t);
      } else if (row) {
        const v = e.target.value;
        if (e.target.classList.contains("ytbrange")) row.querySelector(".ytbnum").value = v;
        else row.querySelector(".ytbrange").value = v;
      }
      bEdit = true; budgetSum();
    });
    $(".ytbudget").addEventListener("click", async (e) => {
      const pre = e.target.dataset?.bpre;
      const total = +$(".ytbtotal").value || 0;
      if (pre) {
        const caps = Object.fromEntries(AREAS.map(a => [a, 0]));
        if (pre === "fin") caps["금융"] = total;
        else if (pre === "half") { caps["레퍼런스"] = Math.floor(total / 2); caps["금융"] = total - caps["레퍼런스"]; }
        else { const n = AREAS.length, each = Math.floor(total / n / 5) * 5; AREAS.forEach(a => caps[a] = each); caps["금융"] += total - each * n; }
        budgetSet(caps); return;
      }
      if (e.target.classList.contains("ytbsave")) {
        const areas = Object.fromEntries(AREAS.map(a => [a, +el.querySelector(`.ytbrow[data-ba="${a}"] .ytbnum`).value || 0]));
        try {
          const subs = Object.fromEntries(AREAS.map(a => [a, !!el.querySelector(`.ytbrow[data-ba="${a}"] .ytbsub`)?.checked]));
          const sh = await api(`${BASE}/budget`, { method: "PUT", body: { total, areas, leftover: $(".ytbleft").checked, subs, quota_subs: $(".ytbquota").checked } });
          bEdit = false; budgetShow(sh, true); $(".ytbmsg").textContent = "저장했습니다 — 다음 영상부터 이 배분으로"; load();
        } catch (err) { $(".ytbmsg").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
      }
    });
    $(".ytbleft").addEventListener("change", () => { bEdit = true; });
    $(".ytbquota").addEventListener("change", () => { bEdit = true; });
    $(".ytbrows").addEventListener("change", (e) => { if (e.target.classList.contains("ytbsub")) bEdit = true; });
    $(".yturl").addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
    $(".ytchans").addEventListener("click", pickChan);
    $(".ytchhead").addEventListener("click", pickChan);
    let qt = null;
    $(".ytq").addEventListener("input", () => { clearTimeout(qt); qt = setTimeout(() => { q = $(".ytq").value.trim(); load(); }, 300); });
    if (!all) $(".ytallareas").addEventListener("change", (e) => { fArea = e.target.checked ? "" : area; load(); });
    if (all) $(".ytareas").addEventListener("click", (e) => { const b = e.target.closest("[data-area]"); if (b) { fArea = b.dataset.area; load(); } });
    el.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && e.target.matches(".ythead")) { e.preventDefault(); e.target.click(); } });
    el.addEventListener("click", async (e) => {
      const tab = e.target.closest("[data-tab]");
      if (tab) {
        const card = tab.closest(".ytcard"), id = Number(card.dataset.id);
        picks[id] = tab.dataset.tab;
        if (card._data) { card.querySelector(".ytbody").innerHTML = detailHtml(card._data, picks[id]); mountCharts(card); }
        return;
      }
      const b = e.target.closest("[data-act]");
      if (!b || b.tagName === "SELECT" || b.tagName === "TEXTAREA" || b.tagName === "INPUT") return;
      const card = b.closest(".ytcard"); if (!card) return;
      const id = Number(card.dataset.id), act = b.dataset.act;
      if (act === "toggle") { openDetail(id); return; }
      if (act === "redo") {
        b.disabled = true;
        try { await api(`${BASE}/${id}/redo`, { method: "POST" }); await load(); } catch (err) { alert(err.message); b.disabled = false; }
      }
      if (act === "del") {
        if (!confirm("이 영상 요약(렌즈·질문과 답 포함)을 지울까요?")) return;
        try { await api(`${BASE}/${id}`, { method: "DELETE" }); openId = null; await load(); } catch (err) { alert(err.message); }
      }
      if (act === "savenote") {
        b.disabled = true;
        try { await api(`${BASE}/${id}`, { method: "PATCH", body: { note: card.querySelector('[data-act="note"]').value } }); b.textContent = "저장함"; }
        catch (err) { alert(err.message); } finally { b.disabled = false; }
      }
      if (act === "addlens") {
        const a = card.querySelector('[data-act="lensarea"]').value;
        b.disabled = true;
        try { await api(`${BASE}/${id}/lens`, { method: "POST", body: { area: a } }); picks[id] = a; card.querySelector(".ytbody").innerHTML = ""; await openDetail(id, false); load(); }
        catch (err) { alert(err.message); b.disabled = false; }
      }
      if (act === "deepen") {
        const a = b.dataset.area, focus = card.querySelector('[data-act="focus"]')?.value.trim() || null;
        b.disabled = true;
        try { await api(`${BASE}/${id}/lens/${encodeURIComponent(a)}/deepen`, { method: "POST", body: { focus } }); picks[id] = a; card.querySelector(".ytbody").innerHTML = ""; await openDetail(id, false); load(); }
        catch (err) { alert(err.message); b.disabled = false; }
      }
      if (act === "ask") {
        const ta = card.querySelector('[data-act="q"]'), msg = card.querySelector('[data-act="askmsg"]');
        const question = ta.value.trim(); if (!question) return;
        const rewatch = card.querySelector('[data-act="rewatch"]').checked;
        b.disabled = true; msg.textContent = rewatch ? "Gemini 가 영상을 다시 보는 중… (1~3분)" : "답을 쓰는 중…";
        try {
          const r = await api(`${BASE}/${id}/ask`, { method: "POST", body: { question, rewatch } });
          card._data = r;
          card.querySelector(".ytbody").innerHTML = detailHtml(r, picks[id]);
          mountCharts(card);
        } catch (err) { msg.innerHTML = `<span class="error">${esc(err.message)}</span>`; b.disabled = false; }
      }
    });
    const api_ = { load, el };
    el._yt = api_;
    load();
    loadChannels();
    return api_;
  }

  // data-yt-area 를 단 칸은 저절로: <details> 는 처음 열 때, 나머지는 바로. data-yt-area="" 이면 모든 분야
  function auto() {
    for (const host of document.querySelectorAll("[data-yt-area]")) {
      const area = host.dataset.ytArea || null;
      const target = host.querySelector(".ytmount") || host;
      const det = host.closest("details") || (host.tagName === "DETAILS" ? host : null);
      if (det) {
        if (det.open) mount(target, area);
        det.addEventListener("toggle", () => { if (det.open) mount(target, area); });
      } else mount(target, area);
    }
  }
  window.ytUI = { mount };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", auto); else auto();
})();
