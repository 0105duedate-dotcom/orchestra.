// 금융 탭 ① 아침 신문 (v44, 병철 2026-11-11 '매일 추합된 정보들을 신문처럼 쭉 읽기 편하게 매일 아침 9시에 그 이전까지의 정보 종합해서').
// 서버 app/modules/finance/paper.py 가 매일 9시에 한 호: 재료(data — 시세판·보유 종목·섹터 내러티브·거시·영상·견해) + 무료 LLM 이 쓴 기사(story).
// 기사가 없으면(LLM 이 막힘) 재료만으로 같은 틀에 앉힌다. 색은 한국식: 오름·호재 빨강 계열(--clay), 내림·악재 파랑 계열(--indigo).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const WEEK = ["일", "월", "화", "수", "목", "금", "토"];
  const CLS = { "우호": "g", "비우호": "b", "혼조": "m" };
  let inited = false, res = null, day = "", poll = null;

  async function api(path, opts = {}) {
    const r = await fetch(`/api/finance${path}`, opts);
    const body = await r.json().catch(() => null);
    if (!r.ok) throw new Error(typeof body?.detail === "string" ? body.detail : `오류 ${r.status}`);
    return body;
  }
  const longDay = (d) => { const t = new Date(`${d}T00:00:00`); return `${t.getFullYear()}년 ${t.getMonth() + 1}월 ${t.getDate()}일 ${WEEK[t.getDay()]}요일`; };
  const md = (d) => (d || "").slice(5, 10).replace("-", "/");
  const hm = (s) => `${md(s)} ${String(s || "").slice(11, 16)}`;
  const num = (v, d = 2) => v == null ? "–" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const ud = (v) => v == null ? "" : v > 0 ? "g" : v < 0 ? "b" : "";
  const arrow = (v, d = 2) => v == null ? "–" : `${v > 0 ? "▲" : v < 0 ? "▼" : ""}${Math.abs(v).toFixed(d)}%`;
  const sgn = (v, u = "%", d = 2) => v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(d)}${u}`;
  const paras = (s) => String(s || "").split(/\n+/).map(x => x.trim()).filter(Boolean).map(x => `<p>${esc(x)}</p>`).join("");
  const link = (x) => `<a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title_ko || x.title)}</a>`;

  // ---- 시세판
  function board(D) {
    const ix = (D.indices || []).map(i => `<div class="ppq"><span>${esc(i.name)}</span><b>${num(i.close)}</b><i class="${ud(i.change_pct)}">${arrow(i.change_pct)}</i>
      <small>${md(i.date)} 종가${i.estimated ? " · 추정" : ""}</small></div>`);
    const mk = (D.markets || []).map(m => `<div class="ppq"><span>${esc(m.name)}</span><b>${num(m.close, m.rate ? 2 : m.close >= 1000 ? 1 : 2)}${m.rate ? "%" : ""}</b>
      <i class="${ud(m.change)}">${m.rate ? sgn(m.change, "%p", 3) : arrow(m.change_pct)}</i><small>${md(m.date)}</small></div>`);
    const pf = D.portfolio?.day_rate != null ? [`<div class="ppq mine"><span>내 계좌 (하루)</span><b class="${ud(D.portfolio.day_rate)}">${sgn(D.portfolio.day_rate)}</b><i></i><small>${hm(D.portfolio.taken_at)} 기록</small></div>`] : [];
    return `<div class="ppboard">${[...pf, ...ix, ...mk].join("")}</div>`;
  }

  // ---- 기업
  function company(h, S) {
    const s = (h.sessions || []).at(-1);
    const st = (S?.companies || []).find(c => c.symbol === h.symbol);
    const bars = (h.sessions || []).map(x => `<i class="${ud(x.move)}${x.big ? " big" : ""}" style="--h:${Math.min(100, Math.abs(x.move) * 14 + 8)}%" title="${esc(x.date)} ${sgn(x.move)}${x.excess != null ? ` · 지수 대비 ${sgn(x.excess, "%p")}` : ""}"></i>`).join("");
    const head = `<div class="ppco-h"><b>${esc(h.name)}</b><span class="tiny">${esc(h.symbol)}${h.etf ? " · ETF" : ""}</span>
      ${s ? `<span class="ppmv ${ud(s.move)}">${arrow(s.move)}</span><span class="tiny">${md(s.date)} 종가 ${num(s.close)}${s.excess != null ? ` · 지수 대비 ${sgn(s.excess, "%p")}` : ""}</span>` : `<span class="tiny">주가 자료 없음</span>`}
      <span class="ppbars" aria-hidden="true">${bars}</span></div>`;
    if (h.etf) return `<article class="ppco etf">${head}</article>`;
    const keys = [...(h.key_good || []), ...(h.key_bad || [])];
    const fresh = [...(h.good || []), ...(h.bad || [])];
    const title = st?.title || "";
    const body = st?.body || h.headline || (fresh.length ? "" : "지난 호 뒤 새로 들어온 호재·악재가 없습니다.");
    return `<article class="ppco">${head}
      ${title ? `<h5>${esc(title)}</h5>` : ""}
      ${body ? `<div class="ppbody">${paras(body)}</div>` : ""}
      ${keys.length ? `<ul class="ppkey">${keys.map(k => `<li class="${k.tone === "호재" ? "g" : "b"}"><b>${k.tone === "호재" ? "주가를 올린 호재" : "주가를 내린 악재"}</b>
        <span class="tiny">${md(k.tday)} ${arrow(k.move)}</span> ${link(k)}${k.key_why ? `<div class="tiny">${esc(k.key_why)}</div>` : ""}</li>`).join("")}</ul>` : ""}
      ${fresh.length || h.n_repeat ? `<details class="ppmore"><summary class="tiny">새 호재 ${h.n_good} · 새 악재 ${h.n_bad}${h.n_repeat ? ` · 이미 나온 내용이라 뺀 것 ${h.n_repeat}` : ""}${h.n_unsorted ? ` · 아직 못 나눈 것 ${h.n_unsorted}` : ""}</summary>
        <ul>${fresh.map(x => `<li class="${x.tone === "호재" ? "g" : "b"}"><span class="pptone">${esc(x.tone)}</span> ${link(x)}${x.why ? `<div class="tiny">${esc(x.why)}</div>` : ""}</li>`).join("")}</ul>
        ${(h.n_good > (h.good || []).length || h.n_bad > (h.bad || []).length) ? `<p class="tiny">강한 것부터 4개씩만 — 전부는 ③ 보유 종목 호재·악재에서.</p>` : ""}</details>` : ""}
      ${h.earnings ? `<p class="tiny">다음 실적 발표 ${esc(h.earnings.date)} ${esc(h.earnings.time || "")}</p>` : ""}
    </article>`;
  }

  // ---- 섹터
  function sector(s, S) {
    const st = (S?.sectors || []).find(x => x.etf === s.etf);
    const em = s.etf_moves;
    return `<article class="ppsec">
      <div class="ppco-h"><b>${esc(s.name)}</b><span class="tiny">${esc(s.etf)} · 내 종목 ${s.holdings.map(esc).join(" · ")}</span>
        ${em ? `<span class="tiny">ETF 5거래일 <b class="${ud(em.d5)}">${sgn(em.d5, "%", 1)}</b> (S&amp;P 500 ${sgn(em.spy5, "%", 1)})</span>` : ""}</div>
      ${st?.title ? `<h5>${esc(st.title)}</h5>` : ""}${st?.body ? `<div class="ppbody">${paras(st.body)}</div>` : ""}
      <ul class="ppnarr">${s.narratives.map(n => `<li><span class="nrbadge ${CLS[n.stance] || "m"}">${esc(n.stance)}</span> <b>${esc(n.name)}</b> <span class="tiny">${esc(n.trend)} · 열기 ${n.heat}</span>
        <div>${esc(n.today || "")}</div>
        ${(n.sources || []).length ? `<div class="tiny">근거 ${n.sources.map(x => `<a href="${esc(x.url)}" target="_blank" rel="noopener" title="${esc(x.title)}">${esc(x.publisher || x.kind || "자료")}</a>`).join(" · ")}</div>` : ""}</li>`).join("")}</ul>
    </article>`;
  }

  function draw() {
    const P = res?.paper, st = res?.state || {};
    const days = res?.days || [];
    const i = P ? days.indexOf(P.day) : -1;
    $("pp-prev").disabled = !(i >= 0 && i < days.length - 1);
    $("pp-next").disabled = !(i > 0);
    $("pp-day").innerHTML = days.map(d => `<option value="${d}"${P && d === P.day ? " selected" : ""}>${d}</option>`).join("") || `<option value="">아직 없음</option>`;
    const isToday = P && P.day === res.today;
    $("pp-run").textContent = !days.includes(res?.today) ? "오늘 호 지금 만들기" : "지금까지의 정보로 오늘 호 다시 만들기";
    $("pp-run").disabled = !!st.running;
    $("pp-info").textContent = st.running ? `만드는 중 — ${st.progress || ""}` : `매일 아침 ${res?.hour ?? 9}시에 한 호`;
    if (!P) {
      $("pp-paper").innerHTML = `<div class="panel empty"><b>아직 낸 신문이 없습니다</b>매일 아침 ${res?.hour ?? 9}시에 그때까지 모은 정보로 한 호를 냅니다. 지금 바로 보려면 위의 [오늘 호 지금 만들기]를 누르세요 (1~2분).</div>`;
      return;
    }
    const D = P.data, S = P.story, C = D.counts || {};
    const stocks = (D.holdings || []).filter(h => !h.etf), etfs = (D.holdings || []).filter(h => h.etf);
    const lead = S?.lead
      ? `<h3>${esc(S.headline || "오늘의 머리기사")}</h3>${S.one_line ? `<p class="ppone">${esc(S.one_line)}</p>` : ""}<div class="pplead">${paras(S.lead)}</div>`
      : `<h3>${esc(md(D.since))} ~ ${esc(md(D.cutoff))} 사이 — 새 호재 ${C.good ?? 0} · 새 악재 ${C.bad ?? 0} · 핵심 ${C.key ?? 0}</h3>
         <p class="ppone">기사는 아직 쓰지 못했습니다(무료 LLM 이 막힘). 아래는 모은 재료 그대로입니다 — 45분 뒤부터 자동으로 다시 씁니다.</p>`;
    const M = D.macro || {};
    $("pp-paper").innerHTML = `<div class="panel paper">
      <header class="ppmast">
        <div class="ppmeta"><span>제 ${P.edition} 호</span><span>${esc(longDay(P.day))}</span><span>${esc(hm(P.cutoff))} 마감</span></div>
        <h2>오케스트라 조간</h2>
        <div class="ppmeta sub"><span>${esc(hm(D.since))} 뒤부터 ${esc(hm(P.cutoff))} 까지 모인 소식</span>
          <span>새 호재 ${C.good ?? 0} · 새 악재 ${C.bad ?? 0} · 재탕으로 뺀 것 ${C.repeat ?? 0} · 내러티브 기록 ${C.narratives ?? 0} · 거시 자료 ${C.macro_items ?? 0} · 영상 ${C.videos ?? 0}</span></div>
      </header>
      ${board(D)}
      <section class="pptop">${lead}</section>
      ${P.error && isToday ? `<p class="error">${esc(P.error)}</p>` : ""}
      <div class="ppgrid">
        <section class="ppmain">
          <h4 class="pph">기업 — 내 종목</h4>
          ${stocks.map(h => company(h, S)).join("")}
          ${etfs.length ? `<div class="ppetfs">${etfs.map(h => company(h, S)).join("")}</div>` : ""}
        </section>
        <aside class="ppside">
          ${(S?.watch || []).length ? `<h4 class="pph">오늘 볼 것</h4><ul class="ppwatch">${S.watch.map(w => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}
          <h4 class="pph">거시경제</h4>
          ${S?.macro ? `${S.macro.title ? `<h5>${esc(S.macro.title)}</h5>` : ""}<div class="ppbody">${paras(S.macro.body)}</div>` : ""}
          ${(M.briefs || []).length ? `<ul class="ppmini">${M.briefs.map(b => `<li><b>${esc(b.theme)}</b> <span class="tiny">${md(b.week)} 주 정리${b.new ? " · 새로 씀" : ""}</span><div>${esc(b.headline)}</div></li>`).join("")}</ul>` : ""}
          ${(M.items || []).length ? `<h5 class="ppsub">새로 들어온 자료</h5><ul class="ppmini">${M.items.map(x => `<li><span class="badge">${esc(x.kind)}</span> <a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="tiny">${esc(x.source)} · ${esc(x.theme)}</span><div class="tiny">${esc(x.points)}</div></li>`).join("")}</ul>` : ""}
          ${!S?.macro && !(M.briefs || []).length && !(M.items || []).length ? `<p class="tiny">이 사이 새 거시 자료는 없습니다 — 위 시세판의 금리·환율·유가만 참고.</p>` : ""}
          ${(D.calendar || []).length ? `<h4 class="pph">일정</h4><ul class="ppmini">${D.calendar.map(c => `<li><b>${md(c.date)}</b> ${esc(c.what)}</li>`).join("")}</ul>` : ""}
          ${(D.views || []).length ? `<h4 class="pph">새 애널리스트 견해</h4><ul class="ppmini">${D.views.map(v => `<li><b>${esc(v.target)}</b> <span class="tiny">${esc([v.house, v.stance, v.as_of].filter(Boolean).join(" · "))}</span><div>${esc(v.summary)}</div>${v.url ? `<a class="tiny" href="${esc(v.url)}" target="_blank" rel="noopener">원문 ↗</a>` : ""}</li>`).join("")}</ul>` : ""}
          ${(D.videos || []).length ? `<h4 class="pph">새로 정리된 영상</h4><ul class="ppmini">${D.videos.map(v => `<li><a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title)}</a> <span class="tiny">${esc(v.channel || "")}</span><div class="tiny">${esc(v.one_line)}</div></li>`).join("")}</ul>` : ""}
        </aside>
      </div>
      <h4 class="pph">섹터 — 지금 도는 이야기</h4>
      ${(D.narratives || []).length ? `<div class="ppsecs">${D.narratives.map(s => sector(s, S)).join("")}</div>` : `<p class="tiny">이 사이 새로 적힌 내러티브 기록이 없습니다 — ⑤ 섹터 내러티브에서 지금까지의 흐름을 볼 수 있습니다.</p>`}
      <footer class="ppfoot tiny">${esc(res.not_advice)}${P.model ? ` · 기사 쓴 모델 ${esc(P.model)}` : ""} · 만든 때 ${esc(hm(P.updated_at))}
        ${!S && isToday ? "" : ""}</footer>
    </div>`;
  }

  async function load(d) {
    $("pp-err").textContent = "";
    try { res = await api(`/paper${d ? `?day=${d}` : ""}`); }
    catch (e) { $("pp-err").textContent = e.message; return; }
    day = res.paper?.day || "";
    draw();
    clearTimeout(poll);
    if (res.state?.running) poll = setTimeout(() => load(day === res.today ? "" : day), 4000);
  }

  function init() {
    inited = true;
    $("fv-paper").innerHTML = `
      <div class="panel ppbar">
        <div class="row"><b class="ptitle">아침 신문</b><span class="tiny" id="pp-info"></span>
          <span style="margin-left:auto" class="row">
            <button type="button" class="mini" id="pp-prev" title="지난 호">◀ 지난 호</button>
            <select id="pp-day" aria-label="날짜"></select>
            <button type="button" class="mini" id="pp-next" title="다음 호">다음 호 ▶</button>
            <button type="button" class="mini" id="pp-run">오늘 호 지금 만들기</button>
          </span></div>
        <p class="tiny" style="margin:4px 0 0">지난 호를 낸 뒤부터 아침 9시까지 orchestra 가 모은 것 — <b>기업</b>(③ 호재·악재와 핵심) · <b>섹터</b>(⑤ 내러티브) · <b>거시경제</b>(⑥ 주간 정리·자료, 시세판) · 새 영상 요약과 애널리스트 견해 — 을 한 장으로 엮습니다.
          숫자와 목록은 모은 그대로이고, 기사 글은 무료 LLM 이 그 재료만 보고 씁니다.</p>
        <div id="pp-err" class="error"></div>
      </div>
      <div id="pp-paper"></div>`;
    $("pp-day").addEventListener("change", () => load($("pp-day").value));
    $("pp-prev").addEventListener("click", () => { const ds = res.days, i = ds.indexOf(day); if (i >= 0 && i < ds.length - 1) load(ds[i + 1]); });
    $("pp-next").addEventListener("click", () => { const ds = res.days, i = ds.indexOf(day); if (i > 0) load(ds[i - 1]); });
    $("pp-run").addEventListener("click", async () => {
      $("pp-run").disabled = true;
      const has = (res?.days || []).includes(res?.today);
      try { await api(`/paper/run?force=${has ? "true" : "false"}`, { method: "POST" }); } catch (e) { $("pp-err").textContent = e.message; }
      setTimeout(() => load(""), 800);
    });
  }

  document.addEventListener("finpaper", () => { if (!inited) init(); load(day && res && day !== res.days?.[0] ? day : ""); });
})();
