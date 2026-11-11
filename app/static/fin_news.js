// 금융 탭 ③ 보유 종목 호재 · 악재 (v43, 병철 2026-11-11): 날짜마다 내 계좌 종목별로 새로 들어온 소식을 호재·악재·중립으로.
// v44: 맨 위 '핵심 호재·악재'(주가를 올린 호재 · 내린 악재 — 서버 news.attribute 가 주가 움직임과 맞춰 고름) + 재탕(이미 나온 내용)은 목록에서 빼고 개수만.
// 서버 app/modules/finance/news.py 가 SEC 공시 · Yahoo · Google 뉴스를 모으고 무료 LLM 이 나눈다. 여기서는 읽기 + [지금 모으기].
// 색은 한국식: 호재 = 빨강 계열(--clay), 악재 = 파랑 계열(--indigo).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const LS = "news:prefs";
  const WEEK = ["일", "월", "화", "수", "목", "금", "토"];
  const SRC = { sec: "SEC 공시", yahoo: "Yahoo Finance", google_en: "Google 뉴스", google_ko: "Google 뉴스(한국어)" };
  let inited = false, data = null, poll = null, symFilter = "";

  const prefs = () => { try { return JSON.parse(localStorage.getItem(LS) || "{}"); } catch (e) { return {}; } };
  const savePrefs = () => {
    try { localStorage.setItem(LS, JSON.stringify({ tone: $("nw-tone").value, min: $("nw-min").value, days: $("nw-days").value, sym: symFilter })); } catch (e) { /* 없어도 됨 */ }
  };

  async function api(path, opts = {}) {
    const res = await fetch(`/api/finance${path}`, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : undefined,
                                                     body: opts.body ? JSON.stringify(opts.body) : undefined });
    const body = await res.json().catch(() => null);
    if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : `오류 ${res.status}`);
    return body;
  }

  const dayLabel = (d) => {
    const t = new Date(`${d}T00:00:00`);
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const diff = Math.round((today - t) / 864e5);
    return `${t.getMonth() + 1}월 ${t.getDate()}일 (${WEEK[t.getDay()]})${diff === 0 ? " · 오늘" : diff === 1 ? " · 어제" : ""}`;
  };
  const dots = (n) => `<span class="nwdots" title="강도 ${n || 1} / 3">${"●".repeat(n || 1)}<span>${"●".repeat(3 - (n || 1))}</span></span>`;

  function item(x, tone) {
    const t = x.title_ko || x.title;
    return `<li class="nwitem ${tone}">
      <div class="nwt">${tone === "neutral" ? "" : dots(x.strength)}<a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(t)}</a>
        ${x.topic ? `<span class="badge">${esc(x.topic)}</span>` : ""}${x.source === "sec" ? `<span class="badge ok">공시</span>` : ""}</div>
      ${x.why ? `<div class="nwwhy">${esc(x.why)}</div>` : ""}
      <div class="tiny nwmeta">${esc([x.publisher && x.source !== "sec" ? x.publisher : SRC[x.source], x.published].filter(Boolean).join(" · "))}
        ${x.title_ko && x.title_ko !== x.title ? ` · <span title="원래 제목">${esc(x.title)}</span>` : ""}
        ${(x.also || []).length ? ` · 같은 소식 ${x.also.map(a => `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.publisher)}</a>`).join(", ")}` : ""}</div>
    </li>`;
  }

  function symCard(s) {
    const min = +$("nw-min").value, tone = $("nw-tone").value;
    const ok = (x) => (x.strength || 1) >= min;
    const good = s.good.filter(ok), bad = s.bad.filter(ok), neu = tone === "all" ? s.neutral : [];
    const showG = tone !== "bad", showB = tone !== "good";
    const reps = s.repeats || [];
    if (!(showG && good.length) && !(showB && bad.length) && !neu.length && !s.unsorted.length) return "";
    const name = s.dossier
      ? `<button type="button" class="linkish" data-dz="${esc(s.symbol)}" title="⑧ 심층 분석 · 관계 보기">${esc(s.name)}</button>`
      : `<b>${esc(s.name)}</b>`;
    return `<div class="nwsym">
      <div class="row nwsym-h">${name}<span class="tiny">${esc(s.symbol)}</span>
        ${s.good.length ? `<span class="nwcnt g">호재 ${s.good.length}</span>` : ""}${s.bad.length ? `<span class="nwcnt b">악재 ${s.bad.length}</span>` : ""}
        ${s.neutral.length ? `<span class="tiny">중립 ${s.neutral.length}</span>` : ""}${s.other ? `<span class="tiny" title="이 회사가 주인공이 아닌 기사">· 무관 ${s.other}</span>` : ""}
        ${reps.length ? `<span class="tiny" title="이미 과거에 나온 내용을 다시 전하는 기사">· 재탕이라 뺌 ${reps.length}</span>` : ""}
        ${s.held ? "" : `<span class="badge">지금은 없는 종목</span>`}</div>
      ${s.headline ? `<p class="nwhead">${esc(s.headline)}</p>` : ""}
      <div class="nwcols">
        ${showG ? `<div class="nwcol good"><div class="nwcol-h">호재</div>${good.length ? `<ul>${good.map(x => item(x, "good")).join("")}</ul>` : `<p class="tiny">없음</p>`}</div>` : ""}
        ${showB ? `<div class="nwcol bad"><div class="nwcol-h">악재</div>${bad.length ? `<ul>${bad.map(x => item(x, "bad")).join("")}</ul>` : `<p class="tiny">없음</p>`}</div>` : ""}
      </div>
      ${neu.length ? `<details class="nwneu"><summary class="tiny">중립 ${neu.length}개</summary><ul>${neu.map(x => item(x, "neutral")).join("")}</ul></details>` : ""}
      ${reps.length ? `<details class="nwneu"><summary class="tiny">이미 나온 내용이라 뺀 소식 ${reps.length}개 (잘못 뺐는지 확인용)</summary><ul>${reps.map(r => `<li class="nwitem neutral">
        <div class="nwt"><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title)}</a></div>
        <div class="tiny nwmeta">${esc(r.publisher || "")}${r.first_title ? ` · 먼저 나온 소식(${esc((r.first_day || "").slice(5))}): ${esc(r.first_title)}` : " · 같은 제목의 기사가 이미 있음"}</div></li>`).join("")}</ul></details>` : ""}
      ${s.unsorted.length ? `<details class="nwneu"><summary class="tiny">아직 못 나눈 소식 ${s.unsorted.length}개 (LLM 이 막혀 다음 정리 때 다시)</summary><ul>${s.unsorted.map(x => item(x, "neutral")).join("")}</ul></details>` : ""}
    </div>`;
  }

  // ---- 핵심 호재·악재 (v44): 종목마다 최근 거래일 등락 띠 + 주가를 올린 호재 · 내린 악재
  const sgn = (v, d = 2) => v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(d)}`;
  const md = (d) => (d || "").slice(5).replace("-", "/");
  function keyItem(x, tone) {
    const by = x.key_by === "규칙" ? "시각이 맞아 임시로 고름 (LLM 이 막힘 — 다음 정리 때 다시)" : `LLM 평가${x.key_by ? ` (${x.key_by})` : ""}`;
    return `<li class="nwitem ${tone}">
      <div class="nwt">${dots(x.strength)}<a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title_ko || x.title)}</a>
        ${x.topic ? `<span class="badge">${esc(x.topic)}</span>` : ""}</div>
      <div class="kmvline"><b class="${x.move > 0 ? "g" : "b"}">${md(x.tday)} 거래일 ${x.move > 0 ? "▲" : "▼"}${Math.abs(x.move ?? 0).toFixed(2)}%</b>${x.excess != null ? ` <span class="tiny">지수 대비 ${sgn(x.excess)}%p</span>` : ""}</div>
      ${x.key_why || x.why ? `<div class="nwwhy">${esc(x.key_why || x.why)}</div>` : ""}
      <div class="tiny nwmeta">${esc([x.publisher && x.source !== "sec" ? x.publisher : SRC[x.source], x.published].filter(Boolean).join(" · "))} · ${esc(by)}
        · <button type="button" class="linkbtn" data-irr="${x.id}" title="이름만 같은 다른 회사 소식이면 눌러서 빼기">이 회사 소식 아님</button></div>
    </li>`;
  }
  function drawKey() {
    const ks = (data.key || []).filter(k => !symFilter || k.symbol === symFilter);
    const n = ks.reduce((a, k) => a + k.good.length + k.bad.length, 0);
    const lk = data.last?.key;
    $("nw-key-info").textContent = `${$("nw-days").value}일 안 ${n}건` + (lk?.by ? ` · 고른 방법 ${lk.by === "규칙" ? "규칙(임시)" : lk.by}` : "");
    $("nw-key-note").textContent = data.key_note || "";
    $("nw-key").innerHTML = ks.map(k => `<div class="nwsym">
      <div class="row nwsym-h"><b>${esc(k.name)}</b><span class="tiny">${esc(k.symbol)}</span>
        <span class="kmoves" title="최근 거래일 등락 — 굵은 칸이 '크게 움직인 날'">${k.sessions.map(s =>
          `<span class="kmv ${s.move > 0 ? "g" : s.move < 0 ? "b" : ""}${s.big ? " big" : ""}" title="${esc(s.date)} · 지수 대비 ${sgn(s.excess)}%p${s.big ? " · 크게 움직인 날" : ""}">${md(s.date)} ${sgn(s.move, 1)}%</span>`).join("")}</span></div>
      ${k.good.length || k.bad.length ? `<div class="nwcols">
        <div class="nwcol good"><div class="nwcol-h">주가를 올린 호재</div>${k.good.length ? `<ul>${k.good.map(x => keyItem(x, "good")).join("")}</ul>` : `<p class="tiny">없음</p>`}</div>
        <div class="nwcol bad"><div class="nwcol-h">주가를 내린 악재</div>${k.bad.length ? `<ul>${k.bad.map(x => keyItem(x, "bad")).join("")}</ul>` : `<p class="tiny">없음</p>`}</div>
      </div>` : `<p class="tiny" style="margin:4px 0 0">${k.sessions.some(s => s.big) ? "크게 움직인 날은 있었지만, 그 움직임을 설명한다고 평가된 호재·악재는 없습니다." : "이 기간에 크게 움직인 날이 없습니다."}</p>`}
    </div>`).join("") || `<p class="tiny">아직 없습니다 — 호재·악재를 한 번 정리한 뒤에 주가 움직임과 맞춰 고릅니다.</p>`;
  }

  function draw() {
    if (!data) return;
    drawKey();
    const last = data.last, st = data.state || {};
    const stocks = data.holdings.filter(h => !h.etf), etfs = data.holdings.filter(h => h.etf);
    $("nw-info").textContent = st.running ? `모으는 중 — ${st.progress || ""}` : last ? `마지막 정리 ${last.at.slice(5, 16)}` : "아직 정리 전";
    $("nw-run").disabled = !!st.running;
    const models = [...new Set((last?.done || []).map(d => d.model).filter(Boolean))];
    $("nw-note").innerHTML = [
      `대상 ${stocks.length}종목${etfs.length ? ` (ETF ${etfs.map(h => esc(h.symbol)).join("·")} 는 회사 소식이 없어 뺌)` : ""}`,
      `자동 정리: 매일 ${data.run_hours.map(h => `${h}시`).join(" · ")} 뒤`,
      models.length ? `나눈 모델 ${models.map(esc).join(", ")}` : "",
      (last?.done || []).some(d => d.old) ? `이번 정리에서 재탕으로 뺀 소식 ${(last.done || []).reduce((a, d) => a + (d.old || 0), 0)}건` : "",
      esc(data.not_advice),
    ].filter(Boolean).join(" · ")
      + ((last?.errors || []).length ? ` <details class="tiny" style="display:inline"><summary>받지 못한 곳 ${last.errors.length}</summary>${last.errors.map(e => `<div>${esc(e)}</div>`).join("")}</details>` : "")
      + (st.error ? `<div class="error">${esc(st.error)}</div>` : "");
    // 최근 7일 집계 칩 (누르면 그 종목만)
    $("nw-week").innerHTML = stocks.length ? `<span class="tiny">최근 7일</span>` + stocks.map(h => {
      const w = data.week[h.symbol] || { good: 0, bad: 0, good_w: 0, bad_w: 0 };
      const lean = w.good_w - w.bad_w;
      return `<button type="button" class="nwchip${symFilter === h.symbol ? " on" : ""}" data-sym="${esc(h.symbol)}" title="강도 합: 호재 ${w.good_w} · 악재 ${w.bad_w}">
        <b>${esc(h.name)}</b> <span class="g">▲${w.good}</span> <span class="b">▼${w.bad}</span>
        <i class="lean ${lean > 0 ? "g" : lean < 0 ? "b" : ""}" style="--w:${Math.min(100, Math.abs(lean) * 12)}%"></i></button>`;
    }).join("") + (symFilter ? ` <button type="button" class="mini" data-sym="">모든 종목</button>` : "") : "";
    const days = data.days.map(d => {
      const syms = d.symbols.filter(s => !symFilter || s.symbol === symFilter);
      const cards = syms.map(symCard).filter(Boolean).join("");
      const ng = syms.reduce((n, s) => n + s.good.length, 0), nb = syms.reduce((n, s) => n + s.bad.length, 0);
      return `<div class="panel nwday" data-fold="news-${d.day}">
        <div class="row"><b class="ptitle">${dayLabel(d.day)}</b><span class="tiny">새로 들어온 소식 — <span class="nwcnt g">호재 ${ng}</span> <span class="nwcnt b">악재 ${nb}</span></span></div>
        ${cards || `<p class="tiny">고른 조건에 맞는 소식이 없습니다.</p>`}</div>`;
    }).join("");
    $("nw-days-box").innerHTML = days || `<div class="panel"><p class="tiny">${last ? "고른 기간에 모은 소식이 없습니다." : "아직 한 번도 모으지 않았습니다 — [지금 모으기]를 누르면 지난 3일치를 모읍니다(종목마다 30초~1분)."}</p></div>`;
  }

  async function load() {
    $("nw-err").textContent = "";
    try { data = await api(`/news?days=${$("nw-days").value}`); }
    catch (e) { $("nw-err").textContent = e.message; return; }
    draw();
    clearTimeout(poll);
    if (data.state?.running) poll = setTimeout(load, 5000);
  }

  function init() {
    inited = true;
    const p = prefs();
    if (p.tone) $("nw-tone").value = p.tone;
    if (p.min) $("nw-min").value = p.min;
    if (p.days) $("nw-days").value = p.days;
    symFilter = p.sym || "";
    for (const id of ["nw-tone", "nw-min"]) $(id).addEventListener("change", () => { savePrefs(); draw(); });
    $("nw-days").addEventListener("change", () => { savePrefs(); load(); });
    $("nw-run").addEventListener("click", async () => {
      $("nw-run").disabled = true;
      try { await api("/news/run", { method: "POST" }); } catch (e) { $("nw-err").textContent = e.message; }
      setTimeout(load, 800);
    });
    $("nw-week").addEventListener("click", (e) => {
      const b = e.target.closest("[data-sym]"); if (!b) return;
      symFilter = symFilter === b.dataset.sym ? "" : b.dataset.sym; savePrefs(); draw();
    });
    $("nw-key").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-irr]"); if (!b) return;
      b.disabled = true;
      try { await api(`/news/${b.dataset.irr}/irrelevant`, { method: "POST" }); } catch (err) { $("nw-err").textContent = err.message; }
      load();
    });
    $("nw-days-box").addEventListener("click", (e) => {
      const b = e.target.closest("[data-dz]"); if (b) window.finDossier?.open(b.dataset.dz);
    });
  }

  document.addEventListener("finnews", () => { if (!inited) init(); load(); });
})();
