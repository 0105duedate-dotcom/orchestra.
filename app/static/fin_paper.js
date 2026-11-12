// 금융 탭 ① 아침 신문 (v44 → v45 신문 판형, 병철 2026-11-11 '실제 신문과 유사하게 · 사진도 포함 — 금융데이터·통계 장표만, 인물만 나온 것은 금지').
// 서버 app/modules/finance/paper.py 가 매일 9시에 한 호: 재료(data) + 무료 LLM 이 쓴 기사(story).
//   v45 재료: 시세판·내 계좌는 모두 '끝난 지난 거래일 종가'(closes.py) · 아침 사전 정리본(briefing.py — 밤사이 미국 시장 · 미국 전문가 코멘트 · 한국 아침 방송·매체)
//   · 그림(figures): orchestra 숫자로 직접 그리는 장표(own, 여기서 SVG 로 그림) + 검사를 통과한 유튜브 화면 장표·공식 기관 그림(사람이 나온 화면은 서버가 걸러 냄).
// 기사가 없으면(LLM 이 막힘) 재료만으로 같은 판에 앉힌다. 색은 한국식: 오름·호재 빨강 계열(--clay), 내림·악재 파랑 계열(--indigo).
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const WEEK = ["일", "월", "화", "수", "목", "금", "토"];
  const CLS = { "우호": "g", "비우호": "b", "혼조": "m" };
  const STANCE = { "낙관": "g", "비관": "b", "신중": "m", "중립": "" };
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
  const srcLinks = (ns, sources) => (Array.isArray(ns) ? ns : [ns]).map(n => (sources || []).find(s => s.n === n)).filter(Boolean)
    .map(s => `<a href="${esc(s.url)}" target="_blank" rel="noopener" title="${esc(s.title)}">${esc(s.publisher || (s.kind === "영상" ? "영상" : "기사"))}</a>`).join(" · ");

  // ---- 직접 그리는 장표 (SVG) — orchestra 가 가진 숫자만
  function svgBars(f) {
    const S = f.series || [], W = 520, rowH = 26, L = 150, H = S.length * rowH + 14;
    const max = Math.max(0.5, ...S.map(s => Math.abs(s.value ?? 0)));
    const neg = S.some(s => s.value < 0), pos = S.some(s => s.value > 0), VAL = 62;   // 막대 끝에 값을 적을 자리(VAL)를 양쪽에 남김
    const left = L + (neg ? VAL : 0), right = W - (pos ? VAL : 8);
    const span = (right - left) / (neg && pos ? 2 : 1), x0 = neg ? left + span : left;
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(f.title)}" class="ppsvg">
      <line x1="${x0}" y1="4" x2="${x0}" y2="${H - 6}" class="axis"/>
      ${S.map((s, i) => { const w = Math.abs(s.value ?? 0) / max * span, y = 8 + i * rowH, up = s.value >= 0;
        return `<text x="${L - 8}" y="${y + 13}" text-anchor="end" class="lab">${esc(String(s.label).slice(0, 14))}</text>
          <rect x="${up ? x0 : x0 - w}" y="${y}" width="${Math.max(1, w)}" height="${rowH - 9}" class="${s.ref ? "ref" : up ? "up" : "dn"}"/>
          <text x="${up ? x0 + w + 5 : x0 - w - 5}" y="${y + 13}" text-anchor="${up ? "start" : "end"}" class="val ${s.ref ? "" : up ? "g" : "b"}">${sgn(s.value, f.unit || "", 2)}</text>`; }).join("")}
    </svg>`;
  }
  function svgLines(f) {
    const S = f.series || [], W = 560, H = 230, P = { l: 38, r: 128, t: 10, b: 20 };
    const all = S.flatMap(s => s.values), lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo) * 0.08 || 1;
    const n = Math.max(...S.map(s => s.values.length));
    const X = (i) => P.l + i / (n - 1) * (W - P.l - P.r), Y = (v) => P.t + (hi + pad - v) / (hi - lo + 2 * pad) * (H - P.t - P.b);
    const ticks = [lo, (lo + hi) / 2, hi];
    const ly = S.map(s => Y(s.values.at(-1)) + 4);   // 끝값 이름표 — 서로 겹치면 위아래로 벌림
    if (ly.length === 2 && Math.abs(ly[0] - ly[1]) < 14) { const mid = (ly[0] + ly[1]) / 2, up = ly[0] <= ly[1] ? 0 : 1; ly[up] = mid - 7; ly[1 - up] = mid + 7; }
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(f.title)}" class="ppsvg">
      ${ticks.map(t => `<line x1="${P.l}" x2="${W - P.r}" y1="${Y(t)}" y2="${Y(t)}" class="grid"/><text x="${P.l - 5}" y="${Y(t) + 4}" text-anchor="end" class="tick">${t.toFixed(0)}</text>`).join("")}
      ${lo < 100 && hi > 100 ? `<line x1="${P.l}" x2="${W - P.r}" y1="${Y(100)}" y2="${Y(100)}" class="axis"/>` : ""}
      ${S.map((s, k) => `<polyline points="${s.values.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ")}" class="ln ln${k}"/>
        <text x="${W - P.r + 6}" y="${ly[k]}" class="lab ln${k}t">${esc(s.label)} ${s.values.at(-1).toFixed(1)}</text>`).join("")}
      <text x="${P.l}" y="${H - 4}" class="tick">60거래일 전</text><text x="${W - P.r}" y="${H - 4}" text-anchor="end" class="tick">${esc(md(S[0]?.last) || "최근")}</text>
    </svg>`;
  }
  function figure(f, caption, cls = "") {
    if (!f) return "";
    const pic = f.kind === "own" ? (f.type === "lines" ? svgLines(f) : svgBars(f))
      : `<a href="${esc(f.url || f.img)}" target="_blank" rel="noopener" title="원자료 열기"><img src="${esc(f.img)}" alt="${esc(f.title)}" loading="lazy"></a>`;
    const cap = caption || f.what || "";
    return `<figure class="ppfig ${f.kind === "own" ? "own" : "pic"} ${cls}">
      ${f.kind === "own" ? `<div class="ppfig-t">${esc(f.title)}</div>` : ""}${pic}
      <figcaption><b>▲ ${esc(f.kind === "own" ? "그래픽" : f.title)}</b> ${esc(cap)}
        <span class="ppsrc">자료: ${f.url ? `<a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.source || "")}</a>` : esc(f.source || "")}${f.as_of ? ` · ${esc(f.as_of)} 기준` : ""}</span></figcaption>
    </figure>`;
  }

  // ---- 시장 지도: finviz 종가 히트맵 (v46) — finviz 등락률 + SPY 비중으로 다시 그린 지도. 색은 finviz 와 같게(오름 초록 · 내림 빨강)
  function squarify(items, x, y, w, h) {   // items: [{v, …}] 큰 것부터 → [{…, x, y, w, h}]
    const out = [], total = items.reduce((a, b) => a + b.v, 0);
    if (!total || w <= 0 || h <= 0) return out;
    let rest = items.map(i => ({ ...i, a: i.v / total * w * h })), X = x, Y = y, W = w, H = h;
    const worst = (row, side) => { const s = row.reduce((a, b) => a + b.a, 0), mx = Math.max(...row.map(r => r.a)), mn = Math.min(...row.map(r => r.a));
      return Math.max(side * side * mx / (s * s), s * s / (side * side * mn)); };
    while (rest.length) {
      const side = Math.min(W, H); let row = [rest[0]], i = 1;
      while (i < rest.length && worst([...row, rest[i]], side) <= worst(row, side)) row.push(rest[i++]);
      const s = row.reduce((a, b) => a + b.a, 0), thick = s / side; let off = 0;
      for (const r of row) { const len = r.a / thick;
        out.push(W >= H ? { ...r, x: X, y: Y + off, w: thick, h: len } : { ...r, x: X + off, y: Y, w: len, h: thick }); off += len; }
      if (W >= H) { X += thick; W -= thick; } else { Y += thick; H -= thick; }
      rest = rest.slice(row.length);
    }
    return out;
  }
  const hmColor = (p) => { const t = Math.max(-1, Math.min(1, p / 3)), mid = [65, 69, 84], hi = t >= 0 ? [48, 204, 90] : [246, 53, 56], k = Math.abs(t);
    return `rgb(${mid.map((m, i) => Math.round(m + (hi[i] - m) * k)).join(",")})`; };
  function heatmap(hm) {
    if (!hm || !(hm.sectors || []).length) return "";
    const W = 1100, H = 620, HEAD = 15;
    const secs = squarify(hm.sectors.map(s => ({ s, v: Math.max(s.weight, 0.01) })), 0, 0, W, H);
    const body = secs.map(({ s, x, y, w, h }) => {
      const tiles = squarify(s.tiles.map(t => ({ t, v: Math.max(t.w, 0.0001) })), x + 1, y + HEAD, w - 2, h - HEAD - 1);
      return `<g><rect x="${x}" y="${y}" width="${w}" height="${h}" class="hmsec"/>
        <text x="${x + 4}" y="${y + 11}" class="hmsec-t">${esc(s.name)} ${sgn(s.perf)}</text>
        ${tiles.map(({ t, x: tx, y: ty, w: tw, h: th }) => { const fs = Math.max(7, Math.min(22, Math.min(tw / (t.t.length * 0.62), th / 2.4)));
          return `<g><rect x="${tx.toFixed(1)}" y="${ty.toFixed(1)}" width="${Math.max(0, tw - 0.6).toFixed(1)}" height="${Math.max(0, th - 0.6).toFixed(1)}" fill="${hmColor(t.p)}"><title>${esc(t.n)} (${esc(t.t)}) ${sgn(t.p)}</title></rect>
            ${tw > 26 && th > 16 ? `<text x="${(tx + tw / 2).toFixed(1)}" y="${(ty + th / 2 - (th > 30 ? fs * 0.15 : -fs * 0.35)).toFixed(1)}" text-anchor="middle" class="hmt" style="font-size:${fs.toFixed(1)}px">${esc(t.t)}</text>` : ""}
            ${tw > 30 && th > 30 ? `<text x="${(tx + tw / 2).toFixed(1)}" y="${(ty + th / 2 + fs * 0.85).toFixed(1)}" text-anchor="middle" class="hmp" style="font-size:${Math.max(6.5, fs * 0.62).toFixed(1)}px">${sgn(t.p)}</text>` : ""}</g>`; }).join("")}</g>`; }).join("");
    const scale = [-3, -2, -1, 0, 1, 2, 3].map(p => `<i style="background:${hmColor(p)}">${p > 0 ? "+" : ""}${p}%</i>`).join("");
    const rows = [...hm.sectors].sort((a, b) => b.perf - a.perf).map(s => `<tr><td><b>${esc(s.name)}</b></td><td class="n ${ud(s.perf)}">${sgn(s.perf)}</td><td class="n">${s.weight}%</td><td class="n">${s.up}/${s.n}</td>
      <td>${(s.pull_up || []).map(x => `${esc(x.t)} <span class="g">${sgn(x.p, "%", 1)}</span>`).join(" · ") || "–"}</td><td>${(s.pull_down || []).map(x => `${esc(x.t)} <span class="b">${sgn(x.p, "%", 1)}</span>`).join(" · ") || "–"}</td></tr>`).join("");
    return `<figure class="ppfig ppheat"><div class="ppfig-t">S&amp;P 500 시장 지도 — ${hm.live ? `장중 (${esc(hm.made_at)} 한국 시각)` : `${esc(md(hm.as_of))} 종가`} 하루 등락률
        <span class="tiny">오른 종목 ${hm.breadth.up} · 내린 종목 ${hm.breadth.down} · 전체 ${hm.total}${hm.avg != null ? ` · 비중 평균 ${sgn(hm.avg)}` : ""}</span></div>
      <a href="${esc(hm.url)}" target="_blank" rel="noopener" title="finviz 에서 원래 지도 열기"><svg viewBox="0 0 ${W} ${H}" class="hmsvg" role="img" aria-label="S&P 500 히트맵">${body}</svg></a>
      <div class="hmscale">${scale}</div>
      <figcaption><b>▲ finviz 종가 히트맵</b> 칸 하나가 한 종목 — 색은 하루 등락률(초록 오름 · 빨강 내림, finviz 와 같은 색), 칸 크기는 S&amp;P 500 안 비중. 칸에 마우스를 올리면 종목 이름과 등락률.
        <span class="ppsrc">자료: <a href="${esc(hm.url)}" target="_blank" rel="noopener">${esc(hm.source)}</a> — finviz 지도의 숫자를 받아 orchestra 가 다시 그린 그림${hm.live ? " · 장이 열려 있을 때 만든 호라 종가가 아닙니다" : ""}</span></figcaption></figure>
      <div class="tscroll"><table class="ppquotes hmtable" data-nofold><thead><tr><th>섹터</th><th class="n">등락률</th><th class="n">비중</th><th class="n">오른 종목</th><th>끌어올린 종목</th><th>끌어내린 종목</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  // ---- 밤사이 사건 (v46) — 분야마다 다른 LLM 이 기사에서 뽑은 것 전부
  const DIR = { "호재": "g", "악재": "b", "엇갈림": "m", "불확실": "" };
  function events(D) {
    const b = D.briefing?.events, ev = b?.body?.events || [];
    if (!ev.length) return "";
    return `<section class="ppbox ppevents"><h3 class="pph">밤사이 사건 <small>${ev.length}건 — ${b.body.desk ? `시장에 큰 것부터 (겹친 보도 ${b.body.desk.merged}건은 하나로 묶음)` : "새 것부터"} · 주식 시장에 영향을 줄 만한 것 전부</small></h3>
      <ol class="ppev">${ev.map(x => `<li><span class="when">${esc((x.when || "").slice(5))}</span><span class="cat">${esc(x.cat)}</span><i class="stance ${DIR[x.dir] ?? ""}">${esc(x.dir)}</i>
        <div class="what"><b>${esc(x.what)}</b>${x.why ? ` <span class="why">${esc(x.why)}</span>` : ""}
          <span class="tiny">${(x.who || []).length ? `영향 ${x.who.map(esc).join(" · ")} · ` : ""}${srcLinks(x.n, b.sources)}${x.merged ? ` · 같은 사건 보도 ${x.merged}건을 묶음` : ""}</span>
          ${x.conflict ? `<span class="tiny conflict">엇갈린 보도 — ${esc(x.conflict)}</span>` : ""}</div></li>`).join("")}</ol>
      <p class="ppby">${(b.body.groups || []).map(g => `${esc(g.label)} — ${g.events}건${g.model ? ` (${esc(g.model)})` : g.error ? " (못 씀)" : ""}`).join(" · ")}</p></section>`;
  }

  // ---- 시세판 (모두 지난 거래일 종가)
  function board(D) {
    const cell = (name, val, chg, cls, d, late, est) => `<div class="ppq${late ? " late" : ""}"><span>${esc(name)}</span><b>${val}</b><i class="${cls}">${chg}</i>
      ${late ? `<small title="이 지표는 기준일 값이 아직 안 올라와 그 전 값입니다">${md(d)} 종가 †</small>` : est ? `<small title="FRED 가 아직 안 올려 ETF 등락률로 이은 추정치">추정</small>` : ""}</div>`;
    const ix = (D.indices || []).map(i => cell(i.name, num(i.close), arrow(i.change_pct), ud(i.change_pct), i.date, i.late ?? (D.ref_us && i.date < D.ref_us), i.estimated));
    const mk = (D.markets || []).map(m => { const pct = m.unit === "%" || (m.rate && m.unit !== "%p");
      return cell(m.name, `${num(m.close, m.close >= 1000 ? 1 : 2)}${pct ? "%" : ""}`, m.rate ? sgn(m.change, "%p", 2) : arrow(m.change_pct), ud(m.rate ? m.change : m.change_pct),
        m.date, m.late ?? false, false); });
    const refs = D.ref_us || D.ref_kr ? `<div class="ppboard-h"><b>지난 거래일 종가</b> 미국 ${esc(md(D.ref_us) || "–")} · 한국 ${esc(md(D.ref_kr) || "–")}
      ${(D.late || []).length ? `<span class="late">† 기준일 값이 아직 안 나온 지표는 그 전 종가</span>` : ""}</div>` : "";
    return `${refs}<div class="ppboard">${[...ix, ...mk].join("")}</div>`;
  }
  function accountBox(D) {
    const p = D.portfolio || {};
    if (p.day_rate == null) return `<div class="ppear"><span class="k">내 계좌</span><span class="tiny">자료 없음</span></div>`;
    const closeBasis = p.basis === "종가";
    return `<div class="ppear"><span class="k">내 계좌 · ${closeBasis ? `${esc(md(p.date))} 종가 기준` : `${esc(hm(p.taken_at))} 기록`}</span>
      <b class="${ud(p.day_rate)}">${arrow(p.day_rate)}</b><span class="tiny">하루${p.pl_rate != null ? ` · 매수가 대비 <b class="${ud(p.pl_rate)}">${sgn(p.pl_rate)}</b>` : ""}</span>
      ${closeBasis && p.n_missing ? `<span class="tiny">종가를 못 받은 종목 ${p.n_missing}</span>` : ""}</div>`;
  }

  // ---- 기업 기사
  function company(h, S, fig) {
    const s = (h.sessions || []).at(-1);
    const st = (S?.companies || []).find(c => c.symbol === h.symbol);
    const bars = (h.sessions || []).map(x => `<i class="${ud(x.move)}${x.big ? " big" : ""}" style="--h:${Math.min(100, Math.abs(x.move) * 14 + 8)}%" title="${esc(x.date)} ${sgn(x.move)}${x.excess != null ? ` · 지수 대비 ${sgn(x.excess, "%p")}` : ""}"></i>`).join("");
    const kicker = `<div class="ppkick"><b>${esc(h.name)}</b><span>${esc(h.symbol)}${h.etf ? " · ETF" : ""}</span>
      ${s ? `<span class="ppmv ${ud(s.move)}">${arrow(s.move)}</span><span>${md(s.date)} 종가 ${num(s.close)}${s.excess != null ? ` · 지수 대비 ${sgn(s.excess, "%p")}` : ""}${h.pl_rate != null ? ` · 매수가 대비 ${sgn(h.pl_rate)}` : ""}</span>` : `<span>주가 자료 없음</span>`}
      <span class="ppbars" aria-hidden="true">${bars}</span></div>`;
    if (h.etf) return `<article class="ppart etf">${kicker}</article>`;
    const keys = [...(h.key_good || []), ...(h.key_bad || [])];
    const fresh = [...(h.good || []), ...(h.bad || [])];
    const body = st?.body || h.headline || (fresh.length ? "" : "지난 호 뒤 새로 들어온 호재·악재가 없습니다.");
    return `<article class="ppart">${kicker}
      ${st?.title ? `<h4>${esc(st.title)}</h4>` : ""}
      ${fig ? figure(fig.f, fig.caption, "inart") : ""}
      ${body ? `<div class="ppbody">${paras(body)}</div>` : ""}
      ${keys.length ? `<ul class="ppkey">${keys.map(k => `<li class="${k.tone === "호재" ? "g" : "b"}"><b>${k.tone === "호재" ? "주가를 올린 호재" : "주가를 내린 악재"}</b>
        <span class="tiny">${md(k.tday)} ${arrow(k.move)}</span> ${link(k)}${k.key_why ? `<div class="tiny">${esc(k.key_why)}</div>` : ""}</li>`).join("")}</ul>` : ""}
      ${fresh.length || h.n_repeat ? `<details class="ppmore"><summary class="tiny">새 호재 ${h.n_good} · 새 악재 ${h.n_bad}${h.n_repeat ? ` · 이미 나온 내용이라 뺀 것 ${h.n_repeat}` : ""}${h.n_unsorted ? ` · 아직 못 나눈 것 ${h.n_unsorted}` : ""}</summary>
        <ul>${fresh.map(x => `<li class="${x.tone === "호재" ? "g" : "b"}"><span class="pptone">${esc(x.tone)}</span> ${link(x)}${x.why ? `<div class="tiny">${esc(x.why)}</div>` : ""}</li>`).join("")}</ul>
        ${(h.n_good > (h.good || []).length || h.n_bad > (h.bad || []).length) ? `<p class="tiny">강한 것부터 4개씩만 — 전부는 ③ 보유 종목 호재·악재에서.</p>` : ""}</details>` : ""}
      ${h.earnings ? `<p class="tiny">다음 실적 발표 ${esc(h.earnings.date)} ${esc(h.earnings.time || "")}</p>` : ""}
    </article>`;
  }

  // ---- 섹터 기사
  function sector(s, S, fig) {
    const st = (S?.sectors || []).find(x => x.etf === s.etf);
    const em = s.etf_moves;
    return `<article class="ppart">
      <div class="ppkick"><b>${esc(s.name)}</b><span>${esc(s.etf)} · 내 종목 ${s.holdings.map(esc).join(" · ")}</span>
        ${em ? `<span>ETF 5거래일 <b class="${ud(em.d5)}">${sgn(em.d5, "%", 1)}</b> (S&amp;P 500 ${sgn(em.spy5, "%", 1)})</span>` : ""}</div>
      ${st?.title ? `<h4>${esc(st.title)}</h4>` : ""}${fig ? figure(fig.f, fig.caption, "inart") : ""}${st?.body ? `<div class="ppbody">${paras(st.body)}</div>` : ""}
      <ul class="ppnarr">${s.narratives.map(n => `<li><span class="nrbadge ${CLS[n.stance] || "m"}">${esc(n.stance)}</span> <b>${esc(n.name)}</b> <span class="tiny">${esc(n.trend)} · 열기 ${n.heat}</span>
        <div>${esc(n.today || "")}</div>
        ${(n.sources || []).length ? `<div class="tiny">근거 ${n.sources.map(x => `<a href="${esc(x.url)}" target="_blank" rel="noopener" title="${esc(x.title)}">${esc(x.publisher || x.kind || "자료")}</a>`).join(" · ")}</div>` : ""}</li>`).join("")}</ul>
    </article>`;
  }

  // ---- 사전 정리본으로 만든 면: 밤사이 뉴욕 · 말말말 · 아침 방송가
  function wallstreet(D, S, fig) {
    const b = D.briefing?.us_wrap, w = b?.body;
    if (!w && !S?.wallstreet) return "";
    return `<article class="ppart"><div class="ppkick"><b>밤사이 뉴욕</b><span>${esc(md(D.ref_us))} 미국 장 마감</span></div>
      <h4>${esc(S?.wallstreet?.title || w?.headline || "뉴욕 증시 마감")}</h4>${fig ? figure(fig.f, fig.caption, "inart") : ""}
      <div class="ppbody">${paras(S?.wallstreet?.body || w?.summary)}</div>
      ${(w?.drivers || []).length ? `<ul class="ppmini">${w.drivers.map(d => `<li><b>${esc(d.what)}</b> ${esc(d.why || "")} <span class="tiny">${srcLinks(d.n, b.sources)}</span></li>`).join("")}</ul>` : ""}
      ${(w?.movers || []).length ? `<p class="tiny ppmovers">${w.movers.map(m => `<b>${esc(m.name)}</b>${m.move ? ` ${esc(m.move)}` : ""}${m.why ? ` — ${esc(m.why)}` : ""}`).join(" · ")}</p>` : ""}
      ${b?.model ? `<p class="ppby">정리 ${esc(b.model)} · 기사 ${(b.sources || []).length}건</p>` : ""}</article>`;
  }
  function voices(D) {
    const q = D.briefing?.quotes, qs = q?.body?.quotes || [];
    if (qs.length) {
      return `<section class="ppbox"><h3 class="pph">말말말 <small>밤사이 미국에서 나온 말 그대로 — ${qs.length}건 (기사 ${q.body.articles ?? 0}편 · 인터뷰 영상 ${q.body.videos ?? 0}편에서${q.body.candidates ? ` · 따옴표 안의 말 후보 ${q.body.candidates}개` : ""})</small></h3>
        <ul class="ppvoices q">${qs.map(v => `<li><div class="who"><b>${esc(v.who)}</b>${v.role || v.org ? ` <span>${esc([v.role, v.org].filter(Boolean).join(", "))}</span>` : ""}
          <i class="stance ${STANCE[v.stance] ?? ""}">${esc(v.stance)}</i></div>
          <blockquote lang="en">“${esc(v.quote)}”</blockquote>
          ${v.ko ? `<p class="ko">${esc(v.ko)}</p>` : ""}
          <div class="tiny">${v.context ? `${esc(v.context)} · ` : ""}${v.topic ? `${esc(v.topic)} · ` : ""}${v.kind === "영상" ? `인터뷰 영상${v.auto_subs ? "(자동 자막)" : ""} ` : ""}${srcLinks(v.n, q.sources)}</div></li>`).join("")}</ul>
        <p class="ppby">영어 문장은 기사 본문·영상 자막에 그대로 있는지 검사를 통과한 것만 실었습니다(통과 못 해 버린 것 ${q.body.dropped ?? 0}건). 자동 자막은 받아쓰기라 철자가 틀릴 수 있습니다 · 정리 ${esc(q.model || "")}</p></section>`;
    }
    const b = D.briefing?.experts, e = b?.body;
    if (!e || !(e.voices || []).length) return "";
    return `<section class="ppbox"><h3 class="pph">말말말 <small>밤사이 미국 전문가</small></h3>
      <ul class="ppvoices">${e.voices.map(v => `<li><div class="who"><b>${esc(v.who || v.org)}</b>${v.who && v.org ? ` <span>${esc(v.org)}</span>` : ""}
        <i class="stance ${STANCE[v.stance] ?? ""}">${esc(v.stance)}</i></div>
        <blockquote>${esc(v.said)}</blockquote><div class="tiny">${v.topic ? `${esc(v.topic)} · ` : ""}${srcLinks(v.n, b.sources)}</div></li>`).join("")}</ul>
      ${e.summary ? `<p class="ppnote">${esc(e.summary)}</p>` : ""}
      <p class="ppby">기사 제목·요약에서 뽑은 요지입니다(직접 인용 아님) · 정리 ${esc(b.model || "")}</p></section>`;
  }
  function broadcast(D, S, fig) {
    const b = D.briefing?.kr_morning, k = b?.body;
    if (!k && !S?.broadcast) return "";
    return `<article class="ppart"><div class="ppkick"><b>아침 방송가</b><span>오늘 아침까지 한국 방송·유튜브·매체</span></div>
      <h4>${esc(S?.broadcast?.title || k?.headline || "아침 방송이 짚은 것")}</h4>${fig ? figure(fig.f, fig.caption, "inart") : ""}
      <div class="ppbody">${paras(S?.broadcast?.body || k?.summary)}</div>
      ${(k?.points || []).length ? `<ul class="ppmini">${k.points.map(p => `<li><b>${esc(p.who)}</b> ${esc(p.what)} <span class="tiny">${srcLinks(p.n, b.sources)}</span></li>`).join("")}</ul>` : ""}
      ${(k?.kr_watch || []).length ? `<ul class="ppwatch">${k.kr_watch.map(w => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}
      ${k?.split ? `<p class="ppnote">엇갈리는 곳 — ${esc(k.split)}</p>` : ""}
      ${b?.model ? `<p class="ppby">정리 ${esc(b.model)} · 자료 ${(b.sources || []).length}건 (영상 ${(b.sources || []).filter(s => s.kind === "영상").length})</p>` : ""}</article>`;
  }
  function preStatus(D, isToday) {
    const kinds = res?.pre?.kinds || {}, bf = D.briefing;
    if (!bf) return "";
    const miss = Object.keys(kinds).filter(k => !bf[k]?.body && !(k === "quotes" && bf.experts?.body));
    if (!miss.length) return "";
    return `<p class="ppnote">사전 정리본이 빠진 갈래 — ${miss.map(k => `${esc(kinds[k].label)}${bf[k]?.error ? ` (${esc(bf[k].error.slice(0, 80))})` : ""}`).join(" · ")}${isToday ? " · 위의 [사전 정리 다시]로 다시 시킬 수 있습니다." : ""}</p>`;
  }

  // ---- 시세표 (맨 아래, 신문 주식 시세면처럼)
  function quoteTable(D) {
    const rows = (D.holdings || []).map(h => { const s = (h.sessions || []).at(-1); return s ? `<tr><td>${esc(h.name)}</td><td>${esc(h.symbol)}</td><td class="n">${num(s.close)}</td>
      <td class="n ${ud(s.move)}">${sgn(s.move)}</td><td class="n ${ud(s.excess)}">${s.excess == null ? "–" : sgn(s.excess, "%p")}</td>
      <td class="n ${ud(h.pl_rate)}">${h.pl_rate == null ? "–" : sgn(h.pl_rate)}</td><td class="n">${h.weight == null ? "–" : `${h.weight.toFixed(1)}%`}</td><td>${md(s.date)}</td></tr>` : ""; }).join("");
    return rows ? `<div class="tscroll"><table class="ppquotes" data-nofold><thead><tr><th>종목</th><th>코드</th><th class="n">종가</th><th class="n">하루</th><th class="n">지수 대비</th><th class="n">매수가 대비</th><th class="n">비중</th><th>거래일</th></tr></thead><tbody>${rows}</tbody></table></div>` : "";
  }

  function draw() {
    const P = res?.paper, st = res?.state || {}, pre = res?.pre?.state || {};
    const days = res?.days || [];
    const i = P ? days.indexOf(P.day) : -1;
    $("pp-prev").disabled = !(i >= 0 && i < days.length - 1);
    $("pp-next").disabled = !(i > 0);
    $("pp-day").innerHTML = days.map(d => `<option value="${d}"${P && d === P.day ? " selected" : ""}>${d}</option>`).join("") || `<option value="">아직 없음</option>`;
    const isToday = P && P.day === res.today;
    $("pp-run").textContent = !days.includes(res?.today) ? "오늘 호 지금 만들기" : "지금까지의 정보로 오늘 호 다시 만들기";
    $("pp-run").disabled = !!st.running || !!pre.running;
    $("pp-pre").disabled = !!st.running || !!pre.running;
    $("pp-info").textContent = pre.running ? `사전 정리 중 — ${pre.progress || ""}` : st.running ? `만드는 중 — ${st.progress || ""}` : `매일 아침 ${res?.hour ?? 9}시에 한 호`;
    if (!P) {
      $("pp-paper").innerHTML = `<div class="panel empty"><b>아직 낸 신문이 없습니다</b>매일 아침 ${res?.hour ?? 9}시에 그때까지 모은 정보로 한 호를 냅니다. 지금 바로 보려면 위의 [오늘 호 지금 만들기]를 누르세요 (1~2분).</div>`;
      return;
    }
    const D = P.data, S = P.story, C = D.counts || {};
    const stocks = (D.holdings || []).filter(h => !h.etf), etfs = (D.holdings || []).filter(h => h.etf);
    // 그림 자리: 기사를 쓴 모델이 고른 자리 → 남은 자리는 정해 둔 순서로
    const figs = D.figures || [], byId = Object.fromEntries(figs.map(f => [f.id, f])), at = {}, used = new Set();
    for (const g of S?.figures || []) if (byId[g.id] && !at[g.place] && !used.has(g.id)) { at[g.place] = { f: byId[g.id], caption: g.caption }; used.add(g.id); }
    const take = (place, pick) => { if (at[place]) return; const f = figs.find(x => !used.has(x.id) && pick(x)); if (f) { at[place] = { f, caption: "" }; used.add(f.id); } };
    take("lead", f => f.kind !== "own"); take("lead", f => f.id === "own:index");
    take("macro", f => f.kind === "macro"); take("wallstreet", f => f.id === "own:index");
    take("companies", f => f.id === "own:moves"); take("sectors", f => f.id === "own:sectors");
    take("macro", f => f.kind !== "own");
    const rest = figs.filter(f => !used.has(f.id));
    const M = D.macro || {};
    const lead = S?.lead
      ? `<h2 class="pphead">${esc(S.headline || "오늘의 머리기사")}</h2>${S.one_line ? `<p class="ppdeck">${esc(S.one_line)}</p>` : ""}
         <div class="pplead">${at.lead ? figure(at.lead.f, at.lead.caption, "lead") : ""}<div class="${at.lead ? "ppwrap" : "ppcols"} drop">${paras(S.lead)}</div></div>
         <p class="ppby">orchestra 편집부${P.model ? ` · 기사 ${esc(P.model)}` : ""} · ${esc(hm(P.cutoff))} 마감</p>`
      : `<h2 class="pphead">${esc(md(D.since))} ~ ${esc(md(D.cutoff))} 사이 — 새 호재 ${C.good ?? 0} · 새 악재 ${C.bad ?? 0} · 핵심 ${C.key ?? 0}</h2>
         <p class="ppdeck">기사는 아직 쓰지 못했습니다(무료 LLM 이 막힘). 아래는 모은 재료와 사전 정리본 그대로입니다 — 45분 뒤부터 자동으로 다시 씁니다.</p>
         ${at.lead ? figure(at.lead.f, at.lead.caption, "lead") : ""}`;
    const ws = wallstreet(D, S, at.wallstreet), bc = broadcast(D, S, at.broadcast), vo = voices(D), evs = events(D), hmap = heatmap(D.heatmap);
    $("pp-paper").innerHTML = `<div class="panel paper">
      <div class="ppmast">
        <div class="ppmeta"><span>제 ${P.edition} 호</span><span>${esc(longDay(P.day))}</span><span>${esc(hm(P.cutoff))} 마감</span></div>
        <div class="ppname"><div class="ppear left"><span class="k">오늘 한 줄</span><span>${esc(S?.one_line || `새 호재 ${C.good ?? 0} · 새 악재 ${C.bad ?? 0} · 핵심 ${C.key ?? 0}`)}</span></div>
          <h1>오케스트라 조간</h1>${accountBox(D)}</div>
        <div class="ppmeta sub"><span>${esc(hm(D.since))} 뒤부터 ${esc(hm(P.cutoff))} 까지 모인 소식</span>
          <span>호재 ${C.good ?? 0} · 악재 ${C.bad ?? 0} · 재탕으로 뺀 것 ${C.repeat ?? 0} · 내러티브 ${C.narratives ?? 0} · 사전 정리본 ${C.briefings ?? 0}/${C.briefings_all ?? 3} · 밤사이 사건 ${C.events ?? 0} · 발언 ${C.voices ?? 0} · 영상 ${C.videos ?? 0} · 장표 사진 ${C.pictures ?? 0}</span></div>
      </div>
      ${board(D)}
      <div class="ppfront">
        <section class="pptop">${lead}</section>
        <aside class="pprail">
          ${(S?.watch || []).length ? `<section class="ppbox"><h3 class="pph">오늘 볼 것</h3><ul class="ppwatch">${S.watch.map(w => `<li>${esc(w)}</li>`).join("")}</ul></section>` : ""}
          ${(D.calendar || []).length ? `<section class="ppbox"><h3 class="pph">일정</h3><ul class="ppmini">${D.calendar.map(c => `<li><b>${md(c.date)}</b> ${esc(c.what)}</li>`).join("")}</ul></section>` : ""}
        </aside>
      </div>
      ${P.error && isToday ? `<p class="error">${esc(P.error)}</p>` : ""}
      ${ws || bc || vo || evs ? `<h3 class="ppsect"><span>밤사이 · 아침</span></h3><div class="ppgrid2 pppair">${ws}${bc}</div>${evs}${vo}` : ""}
      ${preStatus(D, isToday)}
      <h3 class="ppsect"><span>기업</span></h3>
      ${at.companies ? figure(at.companies.f, at.companies.caption, "wide") : ""}
      <div class="ppgrid2">${stocks.map(h => company(h, S, at[`company:${h.symbol}`])).join("")}</div>
      ${etfs.length ? `<div class="ppetfs">${etfs.map(h => company(h, S)).join("")}</div>` : ""}
      <h3 class="ppsect"><span>산업</span></h3>
      ${hmap}
      ${S?.market_map ? `<article class="ppart ppmapart">${S.market_map.title ? `<h4>${esc(S.market_map.title)}</h4>` : ""}<div class="ppbody ppcols">${paras(S.market_map.body)}</div></article>` : ""}
      ${at.sectors && !hmap ? figure(at.sectors.f, at.sectors.caption, "wide") : ""}
      ${(D.narratives || []).length ? `<div class="ppgrid2">${D.narratives.map(s => sector(s, S, at[`sector:${s.etf}`])).join("")}</div>` : `<p class="tiny">이 사이 새로 적힌 내러티브 기록이 없습니다 — ⑤ 섹터 내러티브에서 지금까지의 흐름을 볼 수 있습니다.</p>`}
      <h3 class="ppsect"><span>경제</span></h3>
      <div class="ppfront">
        <section class="ppart">
          ${S?.macro ? `${S.macro.title ? `<h4>${esc(S.macro.title)}</h4>` : ""}${at.macro ? figure(at.macro.f, at.macro.caption, "inart") : ""}<div class="ppbody ppcols">${paras(S.macro.body)}</div>` : (at.macro ? figure(at.macro.f, at.macro.caption, "inart") : "")}
          ${!S?.macro && !(M.briefs || []).length && !(M.items || []).length ? `<p class="tiny">이 사이 새 거시 자료는 없습니다 — 위 시세판의 금리·환율·유가만 참고.</p>` : ""}
          ${(M.items || []).length ? `<h5 class="ppsub">새로 들어온 자료</h5><ul class="ppmini">${M.items.map(x => `<li><span class="badge">${esc(x.kind)}</span> <a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="tiny">${esc(x.source)} · ${esc(x.theme)}</span><div class="tiny">${esc(x.points)}</div></li>`).join("")}</ul>` : ""}
        </section>
        <aside class="pprail">
          ${(M.briefs || []).length ? `<section class="ppbox"><h3 class="pph">분야별 주간 정리</h3><ul class="ppmini">${M.briefs.map(b => `<li><b>${esc(b.theme)}</b> <span class="tiny">${md(b.week)} 주${b.new ? " · 새로 씀" : ""}</span><div>${esc(b.headline)}</div></li>`).join("")}</ul></section>` : ""}
          ${(D.views || []).length ? `<section class="ppbox"><h3 class="pph">새 애널리스트 견해</h3><ul class="ppmini">${D.views.map(v => `<li><b>${esc(v.target)}</b> <span class="tiny">${esc([v.house, v.stance, v.as_of].filter(Boolean).join(" · "))}</span><div>${esc(v.summary)}</div>${v.url ? `<a class="tiny" href="${esc(v.url)}" target="_blank" rel="noopener">출처</a>` : ""}</li>`).join("")}</ul></section>` : ""}
          ${(D.videos || []).length ? `<section class="ppbox"><h3 class="pph">새로 정리된 영상</h3><ul class="ppmini">${D.videos.map(v => `<li><a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title)}</a> <span class="tiny">${esc(v.channel || "")}</span><div class="tiny">${esc(v.one_line)}</div></li>`).join("")}</ul></section>` : ""}
        </aside>
      </div>
      ${rest.length ? `<h3 class="ppsect"><span>오늘의 장표</span></h3><div class="ppgallery">${rest.map(f => figure(f, "", "")).join("")}</div>` : ""}
      <h3 class="ppsect"><span>시세표 — 내 종목 지난 거래일 종가</span></h3>
      ${quoteTable(D)}
      <footer class="ppfoot tiny">${esc(res.not_advice)} 사진은 금융·통계 장표만 싣습니다(사람이 나온 화면은 싣지 않음 — 유튜브 화면 장표는 실기 전에 한 장씩 검사).
        시세판과 내 계좌는 끝난 지난 거래일 종가 기준이며, 계좌 비율은 마지막으로 읽은 보유 수량에 종가를 곱해 낸 값입니다.
        ${P.model ? ` · 기사 쓴 모델 ${esc(P.model)}` : ""} · 만든 때 ${esc(hm(P.updated_at))}${(D.errors || []).length ? ` · 못 받은 것: ${esc(D.errors.join(" / "))}` : ""}</footer>
    </div>`;
  }

  async function load(d) {
    $("pp-err").textContent = "";
    try { res = await api(`/paper${d ? `?day=${d}` : ""}`); }
    catch (e) { $("pp-err").textContent = e.message; return; }
    day = res.paper?.day || "";
    draw();
    clearTimeout(poll);
    if (res.state?.running || res.pre?.state?.running) poll = setTimeout(() => load(day === res.today ? "" : day), 4000);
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
            <button type="button" class="mini" id="pp-pre" title="밤사이 미국 시장 · 밤사이 사건 · 발언 그대로 · 한국 아침 방송·매체를 지금 다시 정리 (10~20분, 갈래마다 다른 무료 LLM)">사전 정리 다시</button>
            <button type="button" class="mini" id="pp-run">오늘 호 지금 만들기</button>
          </span></div>
        <p class="tiny" style="margin:4px 0 0">아침 흐름 — 7시 호재·악재 → 8시 섹터 내러티브 → <b>7:45~8:40 사전 정리</b>(밤사이 미국 시장 · 밤사이 사건 · 발언 그대로 · 한국 아침 방송·매체를 갈래·분야마다 다른 무료 LLM 이) → <b>9시 신문</b>.
          시세판과 내 계좌는 끝난 지난 거래일 종가 기준이고, 숫자와 목록은 모은 그대로, 기사 글은 무료 LLM 이 그 재료만 보고 씁니다.</p>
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
    $("pp-pre").addEventListener("click", async () => {
      $("pp-pre").disabled = true;
      try { await api("/briefing/run?force=true", { method: "POST" }); } catch (e) { $("pp-err").textContent = e.message; }
      setTimeout(() => load(""), 800);
    });
  }

  document.addEventListener("finpaper", () => { if (!inited) init(); load(day && res && day !== res.days?.[0] ? day : ""); });
})();
