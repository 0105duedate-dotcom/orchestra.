// 금융 탭 ⑤ 섹터 내러티브 (v44, 병철 2026-11-11 '내가 보유하고 있는 종목이 포함된 섹터에 대해서 어떤 내러티브가 돌고 있는지 지속적으로 업데이트').
// 서버 app/modules/finance/narrative.py 가 섹터마다 Google 뉴스·보유 종목 소식·애널리스트 견해·유튜브 장표를 모아 무료 LLM 으로 내러티브를 '이어서' 적는다.
// 여기서는 읽기 + [지금 살피기]. 색은 한국식: 우호 = 빨강 계열(--clay), 비우호 = 파랑 계열(--indigo), 혼조 = 금색(--gold).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const WEEK = ["일", "월", "화", "수", "목", "금", "토"];
  const CLS = { "우호": "g", "비우호": "b", "혼조": "m" };
  const TREND = { "강해짐": "▲ 강해짐", "약해짐": "▽ 약해짐", "뒤집힘": "⟲ 뒤집힘", "유지": "– 유지", "새로 등장": "＋ 새로 등장" };
  let inited = false, data = null, poll = null;

  async function api(path, opts = {}) {
    const res = await fetch(`/api/finance${path}`, opts);
    const body = await res.json().catch(() => null);
    if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : `오류 ${res.status}`);
    return body;
  }
  const md = (d) => { const t = new Date(`${d}T00:00:00`); return `${t.getMonth() + 1}/${t.getDate()}(${WEEK[t.getDay()]})`; };
  const sgn = (v) => v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
  const heat = (n) => `<span class="nrheat" title="열기 ${n} / 3 — 1 가끔 언급 · 2 여러 매체 · 3 시장의 중심 화제">${"●".repeat(n || 1)}<span>${"●".repeat(3 - (n || 1))}</span></span>`;
  const srcs = (list) => (list || []).length ? `<div class="tiny nrsrc">근거 ${list.map(s =>
    `<a href="${esc(s.url)}" target="_blank" rel="noopener" title="${esc(s.title)}">${esc(s.publisher || s.kind || "자료")}${s.kind && s.kind !== "기사" ? ` <i>(${esc(s.kind)})</i>` : ""}</a>`).join(" · ")}</div>` : "";

  function card(n, today) {
    const L = n.latest, c = CLS[L.stance] || "m";
    const strip = n.strip.map(s => `<i class="${s.stance ? CLS[s.stance] : ""} h${s.heat || 0}${s.day === today ? " now" : ""}" title="${esc(md(s.day))}${s.stance ? ` · ${esc(s.stance)} · 열기 ${s.heat}` : " · 기록 없음"}"></i>`).join("");
    const hist = n.history.slice(1);
    return `<article class="nrcard ${c}${n.cooled ? " cooled" : ""}">
      <div class="nrhead">
        <h4>${esc(n.name)}</h4>
        <span class="nrbadge ${c}">${esc(L.stance)}</span><span class="nrtrend">${esc(TREND[L.trend] || L.trend)}</span>${heat(L.heat)}
        ${n.tickers.length ? `<span class="tiny">닿는 내 종목 ${n.tickers.map(esc).join(" · ")}</span>` : ""}
        ${n.other_sectors.length ? `<span class="badge" title="같은 이야기가 다른 섹터에도 돕니다">${n.other_sectors.map(esc).join("·")}에도</span>` : ""}
      </div>
      <div class="nrstrip" aria-label="최근 14일 방향">${strip}<span class="tiny">최근 14일 · 처음 ${esc(md(n.first_day))}${n.cooled ? " · 식음" : ""}</span></div>
      ${n.summary ? `<p class="nrsum">${esc(n.summary)}</p>` : ""}
      <div class="nrtoday"><b>${esc(md(L.day))}</b> ${esc(L.today || "")}</div>
      ${srcs(L.sources)}
      ${hist.length ? `<details class="nrhist"><summary class="tiny">지난 기록 ${hist.length}개 — 좋았다 나빴다 한 흐름</summary>${hist.map(g => `
        <div class="nrrow"><span class="nrday">${esc(md(g.day))}</span><span class="nrbadge ${CLS[g.stance] || "m"}">${esc(g.stance)}</span><span class="nrtrend">${esc(TREND[g.trend] || g.trend)}</span>${heat(g.heat)}
          <div>${esc(g.today || "")}${srcs(g.sources)}</div></div>`).join("")}</details>` : ""}
    </article>`;
  }

  function draw() {
    if (!data) return;
    const st = data.state || {}, last = data.last;
    $("nr-info").textContent = st.running ? `살피는 중 — ${st.progress || ""}` : last ? `마지막 살핌 ${last.at.slice(5, 16)}` : "아직 살피기 전";
    $("nr-run").disabled = !!st.running;
    const models = [...new Set((last?.done || []).map(d => d.model).filter(Boolean))];
    $("nr-note").innerHTML = [
      `자동: 매일 ${data.run_hours.map(h => `${h}시`).join(" · ")} 뒤 (호재·악재 정리 다음, 아침 신문 앞)`,
      models.length ? `읽은 모델 ${models.map(esc).join(", ")}` : "",
      data.unknown.length ? `섹터를 몰라 뺀 종목 ${data.unknown.map(u => esc(u.name)).join(", ")} (config finance.json "narrative_sectors" 로 정할 수 있음)` : "",
      esc(data.note),
    ].filter(Boolean).join(" · ")
      + ((last?.errors || []).length ? ` <details class="tiny" style="display:inline"><summary>읽지 못한 곳 ${last.errors.length}</summary>${last.errors.map(e => `<div>${esc(e)}</div>`).join("")}</details>` : "")
      + (st.error ? `<div class="error">${esc(st.error)}</div>` : "");
    // v47 내러티브 수명: 이야기가 며칠째 이어지나 · 끊겼다 다시 나왔나 · 잠잠해졌나 (서버 narrative.persistence — 계산만)
    const L = data.life || {}, LT = { "이어짐": "", "다시 등장": "back", "새로 등장": "new", "잠잠": "quiet", "식음": "quiet" };
    const lrow = (x) => `<li><span class="nrbadge ${CLS[x.stance] || "m"}">${esc(x.stance)}</span> <b>${esc(x.name)}</b>
      <span class="nrstrip pplife" aria-hidden="true">${(x.strip || []).map(g => `<i class="${g ? CLS[g.stance] || "m" : ""}" style="${g ? `opacity:${0.4 + 0.2 * (g.heat || 1)}` : ""}" title="${g ? `${esc(g.day)} ${esc(g.stance)} · 열기 ${g.heat}` : "기록 없음"}"></i>`).join("")}</span>
      <span class="pplifetag ${LT[x.status] ?? ""}">${x.status === "이어짐" ? `${x.streak}일째` : esc(x.status)}</span>
      <div class="tiny">${esc(x.status === "이어짐" ? `처음 ${md(x.first_day)} · 기록일 ${x.span_logs}일 가운데 ${x.n_days}일 언급${x.runs > 1 ? ` · 그 사이 ${x.runs - 1}번 끊김` : ""}${x.flips ? ` · 방향이 ${x.flips}번 바뀜` : ""}`
        : x.status === "다시 등장" ? `${md(x.back_from)} 뒤 기록일 ${x.gap}일 동안 안 보이다가 ${md(x.back_on)} 부터 다시 ${x.streak}일째 · 처음 ${md(x.first_day)}`
        : x.status === "새로 등장" ? `${md(x.first_day)} 처음 잡힘` : `${md(x.last_day)} 뒤 기록일 ${x.away}일째 언급 없음 · 그 전 ${x.n_days}일 언급 (처음 ${md(x.first_day)})`)} · ${(x.sectors || []).map(esc).join("·")}</div></li>`;
    const lsec = (t, xs, note) => xs.length ? `<section><h4 class="pptri-h">${t} <small>${xs.length}개${note ? ` — ${note}` : ""}</small></h4><ul class="pplifelist">${xs.map(lrow).join("")}</ul></section>` : "";
    const li = L.items || [];
    const lifeBox = li.length ? `<div class="panel" data-fold="narr-life"><div class="row"><b class="ptitle">이야기의 수명 — 얼마나 이어지고 있나</b>
        <span class="tiny">${esc(md(L.since))} 부터 기록일 ${L.all_days}일 (기록일 = 내러티브를 살핀 날) · 띠의 한 칸이 기록일 하루, 진할수록 열기가 높음 · '다시 등장' = 기록일 2일 넘게 안 보이다가 최근 5기록일 안에 돌아온 이야기</span></div>
      <div class="pplifegrid">${lsec("다시 등장한 이야기", li.filter(x => x.status === "다시 등장"), "사라졌다가 돌아온 것")}${lsec("이어지는 이야기", li.filter(x => x.status === "이어짐").sort((a, b) => b.streak - a.streak || b.heat - a.heat), "오래 이어진 것부터")}
        ${lsec("새로 등장한 이야기", li.filter(x => x.status === "새로 등장"), "")}${lsec("잠잠해진 이야기", li.filter(x => x.status === "잠잠" || x.status === "식음"), "마지막 기록일에 언급이 없는 것")}</div></div>` : "";
    $("nr-box").innerHTML = lifeBox + data.sectors.map(s => {
      const live = s.narratives.filter(n => !n.cooled), cold = s.narratives.filter(n => n.cooled);
      const em = s.etf_moves;
      const g = live.filter(n => n.latest.stance === "우호").length, b = live.filter(n => n.latest.stance === "비우호").length, m = live.length - g - b;
      return `<div class="panel nrsec" data-fold="narr-${esc(s.etf)}">
        <div class="row"><b class="ptitle">${esc(s.name)} <span class="tiny">${esc(s.etf)}</span></b>
          <span class="tiny">내 종목 ${s.holdings.map(h => esc(h.name)).join(" · ")}</span>
          <span class="tiny">${live.length ? `도는 이야기 ${live.length}개 — <span class="nrc g">우호 ${g}</span> · <span class="nrc b">비우호 ${b}</span> · <span class="nrc m">혼조 ${m}</span>` : ""}</span>
          ${em ? `<span class="tiny" title="섹터 ETF ${esc(s.etf)} 수익률 (${esc(em.date)} 종가까지) — 이야기와 실제 주가를 나란히">ETF 5거래일 <b class="${em.d5 > 0 ? "nrc g" : "nrc b"}">${sgn(em.d5)}</b> (S&amp;P 500 ${sgn(em.spy5)}) · 20거래일 <b class="${em.d20 > 0 ? "nrc g" : "nrc b"}">${sgn(em.d20)}</b> (${sgn(em.spy20)})</span>` : ""}
        </div>
        ${live.length ? `<div class="nrgrid">${live.map(n => card(n, data.today)).join("")}</div>`
          : `<p class="tiny">${last ? "이 섹터에서 아직 잡힌 이야기가 없습니다 (자료가 없었거나 LLM 이 막힘)." : "아직 한 번도 살피지 않았습니다 — [지금 살피기]를 누르면 지난 3일치 기사부터 읽습니다(섹터마다 1분 안팎)."}</p>`}
        ${cold.length ? `<details class="nrcold"><summary class="tiny">식은 이야기 ${cold.length}개 (${data.quiet_days}일 넘게 조용)</summary><div class="nrgrid">${cold.map(n => card(n, data.today)).join("")}</div></details>` : ""}
        <p class="tiny nrq">찾아보는 말: ${s.queries.map(esc).join(" / ")}</p>
      </div>`;
    }).join("") || `<div class="panel"><p class="tiny">내 계좌에 섹터를 아는 종목이 없습니다.</p></div>`;
  }

  async function load() {
    $("nr-err").textContent = "";
    try { data = await api(`/narratives?days=${$("nr-days").value}`); }
    catch (e) { $("nr-err").textContent = e.message; return; }
    draw();
    clearTimeout(poll);
    if (data.state?.running) poll = setTimeout(load, 5000);
  }

  function init() {
    inited = true;
    $("fv-narrative").innerHTML = `
      <div class="panel">
        <div class="row"><b class="ptitle">섹터 내러티브 — 내 종목이 속한 섹터에 지금 도는 이야기</b><span class="tiny" id="nr-info"></span>
          <span style="margin-left:auto" class="row">
            <label class="field">기간 <select id="nr-days"><option value="14">14일</option><option value="30" selected>30일</option><option value="90">90일</option><option value="365">1년</option></select></label>
            <button type="button" class="mini" id="nr-run">지금 살피기</button>
          </span></div>
        <p class="tiny" style="margin:4px 0 0"><b>내러티브</b> = 시장 참여자들이 어떤 섹터를 사고파는 이유로 되풀이해 말하는 이야기(예: 'AI 설비투자가 이익으로 돌아오나'). 회사 하나의 단발 소식(③ 호재·악재)과 달리, 여러 기사가 같은 틀로 반복하는 <b>섹터 전체의 이야기</b>입니다.
          이야기마다 <b>방향</b>(그 섹터 주가에 <span class="nrc g">우호</span> · <span class="nrc b">비우호</span> · <span class="nrc m">혼조</span> = 찬반이 맞섬), <b>흐름</b>(지난 기록보다 강해짐 · 약해짐 · 뒤집힘), <b>열기</b>(●●● 시장의 중심 화제 ~ ● 가끔 언급)를 날마다 이어 적어, 좋았다 나빴다 한 흐름이 띠와 '지난 기록'에 남습니다.
          자료: Google 뉴스(영어·한국어 섹터 검색) + 보유 종목의 강한 호재·악재 + 애널리스트 견해 + 유튜브 장표.</p>
        <p class="tiny" id="nr-note" style="margin:4px 0 0"></p>
        <div id="nr-err" class="error"></div>
      </div>
      <div id="nr-box"></div>`;
    $("nr-days").addEventListener("change", load);
    $("nr-run").addEventListener("click", async () => {
      $("nr-run").disabled = true;
      try { await api("/narratives/run", { method: "POST" }); } catch (e) { $("nr-err").textContent = e.message; }
      setTimeout(load, 800);
    });
  }

  document.addEventListener("finnarrative", () => { if (!inited) init(); load(); });
})();
