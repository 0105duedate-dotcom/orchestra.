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

  // ---- 밤사이 사건 (v46 → v47: 호재 · 악재 · 혼조로 모아서. 엇갈린 보도는 가장 새 보도를 싣고, 다른 보도는 눌러서 펼침)
  const DIR = { "호재": "g", "악재": "b", "엇갈림": "m", "불확실": "m", "혼조": "m" };
  const KIND3 = [["호재", "g", "호재"], ["악재", "b", "악재"], ["혼조", "m", "혼조 · 불확실"]];
  const kind3 = (v) => v === "호재" || v === "악재" ? v : "혼조";
  const trio = (items, keyOf, render, cls = "") => `<div class="pptrio ${cls}">${KIND3.map(([k, c, label]) => { const xs = items.filter(x => keyOf(x) === k);
    return `<section class="pptri"><h4 class="pptri-h ${c}">${label} <small>${xs.length}건</small></h4>${xs.length ? render(xs, k) : `<p class="tiny">없음</p>`}</section>`; }).join("")}</div>`;
  function eventItem(x, sources) {
    const vs = x.versions || [], others = vs.filter(v => v.what !== x.what);
    const alt = others.length ? `<details class="ppalt${x.conflict ? " clash" : ""}"><summary>${x.conflict ? `<b>엇갈린 보도</b> — ${esc(x.conflict)} <u>다른 보도 ${others.length}건 보기</u>` : `같은 사건을 다룬 다른 보도 ${others.length}건 보기`}</summary>
        <ol>${vs.map(v => `<li${v.what === x.what ? ` class="now"` : ""}><span class="when">${esc((v.when || "").slice(5))}</span> <i class="stance ${DIR[v.dir] ?? ""}">${esc(v.dir)}</i>
          ${v.what === x.what ? `<span class="tiny">지금 실린 가장 새 보도</span>` : ""}<div>${esc(v.what)}${v.why ? ` <span class="why">${esc(v.why)}</span>` : ""} <span class="tiny">${srcLinks(v.n, sources)}</span></div></li>`).join("")}</ol></details>`
      : x.conflict ? `<span class="tiny conflict">엇갈린 보도 — ${esc(x.conflict)}</span>` : "";
    return `<li><span class="when">${esc((x.when || "").slice(5))}</span><span class="cat">${esc(x.cat)}</span><i class="stance ${DIR[x.dir] ?? ""}">${esc(x.dir)}</i>
      <div class="what"><b>${esc(x.what)}</b>${x.why ? ` <span class="why">${esc(x.why)}</span>` : ""}
        <span class="tiny">${(x.who || []).length ? `영향 ${x.who.map(esc).join(" · ")} · ` : ""}${srcLinks(x.latest_n || x.n, sources)}${x.merged && !others.length ? ` · 같은 사건 보도 ${x.merged}건을 묶음` : ""}</span>
        ${alt}</div></li>`;
  }
  function events(D) {
    const b = D.briefing?.events, ev = b?.body?.events || [];
    if (!ev.length) return "";
    const nc = ev.filter(x => x.conflict).length;
    return `<section class="ppbox ppevents"><h3 class="pph">밤사이 사건 <small>${ev.length}건 — 호재 · 악재 · 혼조로 모음, 묶음 안에서는 ${b.body.desk ? `시장에 큰 것부터 (겹친 보도 ${b.body.desk.merged}건은 하나로 묶음)` : "새 것부터"}${nc ? ` · 엇갈린 보도 ${nc}건은 가장 새 보도를 싣고, 반대 보도는 눌러서 펼침` : ""}</small></h3>
      ${trio(ev, x => kind3(x.dir), xs => `<ol class="ppev">${xs.map(x => eventItem(x, b.sources)).join("")}</ol>`)}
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
      ${[["주가를 올린 호재", "g", h.key_good || []], ["주가를 내린 악재", "b", h.key_bad || []]].filter(([, , xs]) => xs.length).map(([t, c, xs]) => `<h5 class="pptri-h ${c}">${t} <small>${xs.length}건</small></h5>
        <ul class="ppkey">${xs.map(k => `<li class="${c}"><span class="tiny">${md(k.tday)} ${arrow(k.move)}</span> ${link(k)}${k.key_why ? `<div class="tiny">${esc(k.key_why)}</div>` : ""}</li>`).join("")}</ul>`).join("")}
      ${fresh.length || h.n_repeat ? `<details class="ppmore"><summary class="tiny">새 호재 ${h.n_good} · 새 악재 ${h.n_bad}${h.n_repeat ? ` · 이미 나온 내용이라 뺀 것 ${h.n_repeat}` : ""}${h.n_unsorted ? ` · 아직 못 나눈 것 ${h.n_unsorted}` : ""}</summary>
        <div class="ppduo">${[["호재", "g", h.good || []], ["악재", "b", h.bad || []]].map(([t, c, xs]) => `<div><h5 class="pptri-h ${c}">${t} <small>${xs.length}건</small></h5>
          ${xs.length ? `<ul>${xs.map(x => `<li class="${c}">${link(x)}${x.why ? `<div class="tiny">${esc(x.why)}</div>` : ""}</li>`).join("")}</ul>` : `<p class="tiny">없음</p>`}</div>`).join("")}</div>
        ${(h.n_good > (h.good || []).length || h.n_bad > (h.bad || []).length) ? `<p class="tiny">강한 것부터 4개씩만 — 전부는 ③ 보유 종목 호재·악재에서.</p>` : ""}</details>` : ""}
      ${h.earnings ? `<p class="tiny">다음 실적 발표 ${esc(h.earnings.date)} ${esc(h.earnings.time || "")}</p>` : ""}
    </article>`;
  }

  // ---- 산업면 (v48, 병철 2026-11-15 '내러티브의 지속 기간과 설명이 분리돼 있는데 통합해서 섹터별로 구분하고 열고 닫기 · 구체적인 설명은 팝업으로 · 수명 글이 줄 중간에서 끊기지 않게')
  //   섹터 하나 = 접었다 펴는 한 칸(<details>): 섹터 기사 → 우호 · 비우호 · 혼조 · 잠잠해진 이야기. 이야기 한 줄 = 이름(누르면 팝업) + 띠 + 수명(따로 한 줄).
  //   팝업 = 그 이야기가 무엇인지(summary) · 오늘 기록 · 흐름·열기 · 수명 · 근거 링크.
  const LIFE = { "이어짐": "", "다시 등장": "back", "새로 등장": "new", "잠잠": "quiet", "식음": "quiet" };
  const lifeStrip = (x) => `<span class="nrstrip pplife" aria-hidden="true">${(x?.strip || []).map(g => `<i class="${g ? CLS[g.stance] || "m" : ""}" style="${g ? `opacity:${0.4 + 0.2 * (g.heat || 1)}` : ""}" title="${g ? `${esc(g.day)} ${esc(g.stance)} · 열기 ${g.heat}` : "기록 없음"}"></i>`).join("")}</span>`;
  const lifeText = (x) => !x ? "" : x.status === "이어짐" ? `${x.streak}일째 이어짐 — 처음 ${md(x.first_day)}, 기록일 ${x.span_logs}일 가운데 ${x.n_days}일 언급${x.runs > 1 ? `, 그 사이 ${x.runs - 1}번 끊김` : ""}${x.flips ? `, 방향이 ${x.flips}번 바뀜` : ""}`
    : x.status === "다시 등장" ? `다시 등장 — ${md(x.back_from)} 뒤 기록일 ${x.gap}일 동안 안 보이다가 ${md(x.back_on)} 부터 ${x.streak}일째 (처음 ${md(x.first_day)})`
    : x.status === "새로 등장" ? `새로 등장 — ${md(x.first_day)} 처음 잡힘`
    : `${x.status} — ${md(x.last_day)} 뒤 기록일 ${x.away}일째 언급 없음, 그 전 ${x.n_days}일 언급 (처음 ${md(x.first_day)})`;
  let NARR = {};   // 팝업에 띄울 이야기들 — `${etf}:${id}` → {n(오늘 기록), x(수명), sector}
  const foldMem = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* 기억 못 해도 동작 */ } } };
  function sectorBlocks(D, S, at) {
    NARR = {};
    const L = D.narr_life || {}, items = L.items || [], names = L.sector_names || {}, byId = Object.fromEntries(items.map(x => [x.id, x]));
    const secs = (D.narratives || []).map(s => ({ ...s }));
    for (const x of items) for (const e of x.sectors || []) if (!secs.some(s => s.etf === e)) secs.push({ etf: e, name: names[e] || e, holdings: [], narratives: [], etf_moves: null });
    if (!secs.length) return "";
    const row = (etf, name, n, x) => { const key = `${etf}:${n?.id ?? x?.id}`; NARR[key] = { n, x, sector: name };
      const stance = n?.stance || x?.stance, lt = n?.life?.text && !x ? n.life.text : lifeText(x), st = x?.status || n?.life?.status;
      return `<li><button type="button" class="ppnbtn" data-narr="${esc(key)}" title="눌러서 이 이야기의 자세한 설명 보기">${esc(n?.name || x?.name)}</button>
        <span class="tiny">${n ? `${esc(n.trend)} · 열기 ${n.heat}` : `마지막 방향 ${esc(stance || "")}`}</span>${x ? lifeStrip(x) : ""}
        ${lt ? `<div class="pplifeline ${LIFE[st] ?? ""}">${esc(lt)}</div>` : ""}</li>`; };
    return `<div class="row ppsecbar"><span class="tiny">섹터 이름줄을 누르면 접고 펼칩니다 · 이야기 이름을 누르면 자세한 설명이 팝업으로 뜹니다 · 띠의 한 칸이 기록일 하루(진할수록 열기가 높음)${L.all_days ? ` · 기록 ${esc(md(L.since))} 부터 ${L.all_days}일` : ""}</span>
        <span style="margin-left:auto"><button type="button" class="mini" data-secall="1">모두 펼치기</button> <button type="button" class="mini" data-secall="0">모두 접기</button></span></div>
      ${secs.map(s => {
        const st = (S?.sectors || []).find(x => x.etf === s.etf), em = s.etf_moves, fig = at[`sector:${s.etf}`];
        const todayIds = new Set(s.narratives.map(n => n.id));
        const rest = items.filter(x => (x.sectors || []).includes(s.etf) && !todayIds.has(x.id));
        const live = [...s.narratives.map(n => ({ n, x: byId[n.id] })), ...rest.filter(x => x.status !== "잠잠" && x.status !== "식음").map(x => ({ n: null, x }))];
        const quiet = rest.filter(x => x.status === "잠잠" || x.status === "식음");
        const groups = [["우호", "g"], ["비우호", "b"], ["혼조", "m"]].map(([k, c]) => [k, c, live.filter(({ n, x }) => (CLS[n?.stance || x?.stance] || "m") === c)]);
        const open = foldMem.get(`ppsec:${s.etf}`) !== "0";
        return `<details class="ppsec" data-sec="${esc(s.etf)}"${open ? " open" : ""}>
          <summary><b>${esc(s.name)}</b> <span class="tiny">${esc(s.etf)}${(s.holdings || []).length ? ` · 내 종목 ${s.holdings.map(esc).join(" · ")}` : ""}</span>
            ${em ? `<span class="tiny">ETF 5거래일 <b class="${ud(em.d5)}">${sgn(em.d5, "%", 1)}</b> (S&amp;P 500 ${sgn(em.spy5, "%", 1)})</span>` : ""}
            <span class="ppseccount">${groups.map(([k, c, xs]) => `<i class="${c}">${k} ${xs.length}</i>`).join(" · ")}${quiet.length ? ` · <i>잠잠 ${quiet.length}</i>` : ""}</span></summary>
          <div class="ppsecbody">
            ${st?.title ? `<h4>${esc(st.title)}</h4>` : ""}${fig ? figure(fig.f, fig.caption, "inart") : ""}${st?.body ? `<div class="ppbody ppcols">${paras(st.body)}</div>` : ""}
            <div class="ppsecgrid">${groups.filter(([, , xs]) => xs.length).map(([k, c, xs]) => `<section><h5 class="pptri-h ${c}">${k} 이야기 <small>${xs.length}개</small></h5>
              <ul class="ppnarr">${xs.map(({ n, x }) => row(s.etf, s.name, n, x)).join("")}</ul></section>`).join("")}
              ${quiet.length ? `<section><h5 class="pptri-h">잠잠해진 이야기 <small>${quiet.length}개 — 마지막 기록일에 언급이 없는 것</small></h5><ul class="ppnarr">${quiet.map(x => row(s.etf, s.name, null, x)).join("")}</ul></section>` : ""}</div>
            ${!live.length && !quiet.length ? `<p class="tiny">이 섹터에서 잡힌 이야기가 없습니다.</p>` : ""}
          </div></details>`; }).join("")}
      ${L.all_days && L.all_days < 10 ? `<p class="tiny">기록을 시작한 지 ${L.all_days}일이라 아직 '다시 등장'을 가릴 만큼 쌓이지 않았습니다 — 날이 쌓일수록 정확해집니다.</p>` : ""}`;
  }
  function narrPopup(key) {
    const it = NARR[key]; if (!it) return;
    const { n, x, sector } = it, stance = n?.stance || x?.stance, lt = n?.life?.text && !x ? n.life.text : lifeText(x);
    let dlg = $("pp-dlg");
    if (!dlg) { dlg = document.createElement("dialog"); dlg.id = "pp-dlg"; dlg.className = "ppdlg"; document.body.appendChild(dlg);
      dlg.addEventListener("click", (e) => { if (e.target === dlg || e.target.closest("[data-close]")) dlg.close(); }); }
    dlg.innerHTML = `<article>
      <header><span class="nrbadge ${CLS[stance] || "m"}">${esc(stance || "")}</span> <span class="tiny">${esc(sector)} 섹터의 이야기</span>
        <button type="button" class="mini" data-close style="margin-left:auto" aria-label="닫기">닫기 ✕</button></header>
      <h3>${esc(n?.name || x?.name)}</h3>
      ${lt ? `<p class="ppdlg-life">${x ? lifeStrip(x) : ""} ${esc(lt)}</p>` : ""}
      ${(n?.summary || x?.summary) ? `<h5>무슨 이야기인가</h5><div class="ppbody">${paras(n?.summary || x?.summary)}</div>` : ""}
      ${n ? `<h5>${esc(md(n.day))} 기록 — ${esc(n.stance)} · ${esc(n.trend)} · 열기 ${n.heat}</h5><div class="ppbody">${paras(String(n.today || "").replace(/ \/ /g, "\n"))}</div>`
          : `<p class="tiny">이번 호 사이에는 새 기록이 없습니다 — 마지막 기록은 ${esc(md(x?.last_day))} (${esc(x?.stance || "")} · 열기 ${x?.heat ?? "–"}). 지난 기록은 ⑤ 섹터 내러티브에서 볼 수 있습니다.</p>`}
      ${(n?.sources || []).length ? `<h5>근거</h5><ul class="ppmini">${n.sources.map(q => `<li><a href="${esc(q.url)}" target="_blank" rel="noopener">${esc(q.title || q.publisher || "자료")}</a> <span class="tiny">${esc(q.publisher || q.kind || "")}</span></li>`).join("")}</ul>` : ""}
      <p class="tiny">내러티브는 '시장에서 지금 도는 이야기'를 기사 제목·보고서 요약에서 무료 LLM 이 뽑은 것입니다. 사실 판정도, 사거나 팔라는 뜻도 아닙니다.</p></article>`;
    if (!dlg.open) dlg.showModal();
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
  // v47 말말말: 호재 · 악재 · 혼조로 모음. v55(병철 2026-11-18 '인물 별로 이야기를 하나로 뭉치면 — 호재 칸에 인물별로, 악재 칸에 인물별로'):
  //   칸 안에서 사람마다 카드 하나 — 같은 사람이 여러 기사·영상에서 한 말을 모두 그 카드에. 'Colello' 와 'Brian Colello' 처럼 성이 같고 한쪽 이름이 다른 쪽에 들어 있으면 같은 사람으로 봄.
  //   카드: 누구(직함·소속·어떤 사람) → 말마다 [배경 → 자리 → 말(번역 · 원문) → 요지 → 시장에는 → 출처]. 말이 많은 사람부터.
  const toneOf = (v) => v.tone || ({ "낙관": "호재", "비관": "악재" }[v.stance] ?? "혼조");
  const nameToks = (s) => String(s || "").toLowerCase().replace(/[.,'’"()]/g, " ").split(/\s+/).filter(w => w && !/^(dr|mr|ms|mrs|jr|sr)$/.test(w));
  const samePerson = (a, b) => { const x = nameToks(a), y = nameToks(b); if (!x.length || !y.length) return false;
    if (x.join(" ") === y.join(" ")) return true; if (x.at(-1) !== y.at(-1)) return false;
    const [s, l] = x.length <= y.length ? [x, y] : [y, x]; return s.every(w => l.includes(w)); };
  let fullNames = [];   // 이 호 말말말 전체에서 본 이름들 — 'Colello' 처럼 짧게 적힌 사람도 다른 칸의 온전한 이름('Brian Colello')으로 보임
  function personGroups(xs) {
    const cards = [];
    for (const v of xs) {
      let c = cards.find(c => samePerson(c.who, v.who));
      if (!c) cards.push(c = { who: v.who, list: [] });
      if (nameToks(v.who).length > nameToks(c.who).length) c.who = v.who;   // 더 온전한 이름으로
      c.list.push(v);
    }
    for (const c of cards) { const f = (k) => c.list.map(x => x[k]).find(Boolean); c.role = f("role"); c.org = f("org"); c.who_is = f("who_is");
      const full = fullNames.filter(n => samePerson(n, c.who)).sort((a, b) => nameToks(b).length - nameToks(a).length)[0]; if (full) c.who = full; }
    return cards.sort((a, b) => b.list.length - a.list.length);
  }
  function voiceCards(xs, q) {
    return `<ul class="ppvoices q ctx">${personGroups(xs).map(c => `<li class="ppperson">
      <div class="who"><b>${esc(c.who)}</b>${c.role || c.org ? ` <span>${esc([c.role, c.org].filter(Boolean).join(", "))}</span>` : ""}${c.list.length > 1 ? ` <i class="ppcount">말 ${c.list.length}개</i>` : ""}</div>
      ${c.who_is ? `<p class="qline"><b>누구</b>${esc(c.who_is)}</p>` : ""}
      ${c.list.map((x, i) => { const prev = c.list[i - 1]; const newDoc = !prev || prev.n !== x.n || prev.about !== x.about;
        return `<div class="qone">
        ${newDoc && x.about ? `<p class="qline"><b>배경</b>${esc(x.about)}</p>` : ""}
        ${x.context ? `<p class="qline"><b>자리</b>${esc(x.context)}</p>` : ""}
        ${x.ko ? `<p class="ko">“${esc(x.ko)}”</p>` : ""}
        <blockquote lang="en">“${esc(x.quote)}”</blockquote>
        ${x.point ? `<p class="qline"><b>요지</b>${esc(x.point)}</p>` : ""}
        ${x.means ? `<p class="qline means"><b>시장에는</b>${esc(x.means)}</p>` : ""}
        <div class="tiny">${x.topic ? `${esc(x.topic)} · ` : ""}말한 사람의 시각 ${esc(x.stance)} · ${x.kind === "영상" ? `인터뷰 영상${x.auto_subs ? "(자동 자막)" : ""} ` : ""}${srcLinks(x.n, q.sources)}${x.doc_title ? ` 「${esc(x.doc_title)}」` : ""}</div></div>`; }).join("")}
      </li>`).join("")}</ul>`;
  }
  function voices(D) {
    const q = D.briefing?.quotes, qs = q?.body?.quotes || [];
    fullNames = [...new Set(qs.map(v => v.who).filter(Boolean))];
    if (qs.length) {
      const old = !qs.some(v => v.point || v.about);
      return `<section class="ppbox"><h3 class="pph">말말말 <small>밤사이 미국에서 나온 말 — ${qs.length}건 (기사 ${q.body.articles ?? 0}편 · 인터뷰 영상 ${q.body.videos ?? 0}편에서). 주식 시장에 호재로 읽히는 말 · 악재로 읽히는 말 · 혼조로 모으고, 칸 안에서는 사람마다 한 카드로 묶었습니다(말이 많은 사람부터). 말마다 어떤 일로 · 어떤 자리에서 한 말인지와 그 요지를 붙였습니다</small></h3>
        ${old ? `<p class="ppnote">이 호의 발언은 맥락을 붙이기 전(v46)에 정리된 것이라 배경·요지가 없습니다 — [사전 정리 다시]를 누르면 맥락을 붙여 다시 정리합니다.</p>` : ""}
        ${trio(qs, toneOf, xs => voiceCards(xs, q), "stack")}
        <p class="ppby">영어 문장은 기사 본문·영상 자막에 그대로 있는지 검사를 통과한 것만 실었습니다(통과 못 해 버린 것 ${q.body.dropped ?? 0}건). 번역의 [대괄호]는 '그것' 같은 말이 가리키는 것을 편집부가 풀어 적은 것이고, 배경·요지·'시장에는'은 무료 LLM 이 기사 앞뒤 글을 읽고 쓴 풀이입니다. 자동 자막은 받아쓰기라 철자가 틀릴 수 있습니다 · 정리 ${esc(q.model || "")}</p></section>`;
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
  function broadcast(D, S, fig, isToday) {
    const b = D.briefing?.kr_morning, k = b?.body;
    if (!k && !S?.broadcast) return "";
    const chans = k?.channels || [], waiting = isToday ? res?.pre?.prio_waiting : null;
    return `<article class="ppart"><div class="ppkick"><b>아침 방송가</b><span>오늘 아침까지 한국 방송·유튜브·매체 — 우선 채널 ${["위폴", "김단테", "모건스탠리", "골드만삭스"].join(" → ")} 먼저</span></div>
      <h4>${esc(S?.broadcast?.title || k?.headline || "아침 방송이 짚은 것")}</h4>${fig ? figure(fig.f, fig.caption, "inart") : ""}
      ${D.supplement ? `<p class="ppnote"><b>추가판</b> ${esc(hm(D.supplement.at))} — ${esc(D.supplement.what)}</p>` : ""}
      ${k && k.top_ok === false ? `<p class="ppnote">위폴 아침 생방송 요약은 이 호에 들어가지 못했습니다${waiting ? ` (${esc(waiting)})` : ""} — 오후 3시 전에 들어오면 이 면을 추가판으로 다시 씁니다.</p>` : ""}
      <div class="ppbody">${paras(S?.broadcast?.body || k?.summary)}</div>
      ${(D.shows?.items || []).length && chans.length ? `<p class="ppnote">우선 채널 ${chans.length}편은 아래 '방송가 — 채널별 방송'에 꼭지·장표와 함께 실었습니다.</p>` : ""}
      ${((D.shows?.items || []).length ? [] : chans).map(c => `<section class="ppchan"><h5><span class="pprank">${c.rank + 1}순위</span> ${esc(c.who)}${c.title ? ` — ${esc(c.title)}` : ""} <span class="tiny">${srcLinks(c.n, b.sources)}</span></h5>
        <div class="ppbody">${paras(c.said)}</div>
        ${(c.takeaways || []).length ? `<ul class="ppwatch">${c.takeaways.map(t => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}</section>`).join("")}
      ${(k?.points || []).length ? `<h5 class="ppsub">그 밖의 방송 · 매체</h5><ul class="ppmini">${k.points.map(p => `<li><b>${esc(p.who)}</b> ${esc(p.what)} <span class="tiny">${srcLinks(p.n, b.sources)}</span></li>`).join("")}</ul>` : ""}
      ${(k?.kr_watch || []).length ? `<h5 class="ppsub">오늘 한국장에서 볼 것</h5><ul class="ppwatch">${k.kr_watch.map(w => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}
      ${k?.split ? `<p class="ppnote">엇갈리는 곳 — ${esc(k.split)}</p>` : ""}
      ${b?.model ? `<p class="ppby">정리 ${esc(b.model)} · 자료 ${(b.sources || []).length}건 (영상 ${(b.sources || []).filter(s => s.kind === "영상").length})</p>` : ""}</article>`;
  }
  // v55 방송가 — 채널별 방송 (병철 2026-11-18 '위폴은 미국 증시 요약과 전문가 초대석 두 가지 — 둘 다 살려서 · 영상의 장표도 · 골드만삭스·김단테 같은 다른 경제채널도').
  //   서버 paper.shows(): 방송마다 꼭지(미국 증시 요약 | 전문가 초대석)로 나눈 방송 순서(Gemini 가 영상을 보고 쓴 것)와, 영상 속 시각으로 꼭지에 배정한 장표.
  //   사전 정리(kr_morning)가 그 방송을 풀어 쓴 글·핵심이 있으면 카드 머리에. 오늘 호는 화면을 열 때마다 서버가 다시 셈 → 늦게 끝난 방송·장표도 들어옴.
  const tlink = (url, sec, t) => sec == null ? `<span class="when">${esc(t || "")}</span>` : `<a class="when" href="${esc(url)}${String(url).includes("?") ? "&" : "?"}t=${sec}s" target="_blank" rel="noopener" title="이 대목부터 영상 보기">${esc(t)}</a>`;
  function showChart(c) {
    return `<figure class="ppfig ppshowfig"><a href="${esc(c.url)}" target="_blank" rel="noopener" title="영상의 이 장면으로"><img loading="lazy" src="${esc(c.img)}" alt="${esc(c.title || "장표")}"></a>
      <figcaption><b>${esc(c.title || c.chart_type || "장표")}</b>${c.reading ? ` ${esc(c.reading)}` : c.what ? ` ${esc(c.what)}` : ""}
        <span class="tiny">${[c.as_of && `기준 ${c.as_of}`, c.source && `원자료 ${c.source}`].filter(Boolean).map(esc).join(" · ")}</span></figcaption></figure>`;
  }
  function showPart(x, p, open) {
    const secs = p.sections || [];
    const list = `<ol class="ppsecs">${secs.map(sc => `<li>${tlink(x.url, sc.sec, sc.t)} <b>${esc(sc.heading)}</b>${sc.detail ? `<div>${esc(sc.detail)}</div>` : ""}</li>`).join("")}</ol>`;
    return `<section class="ppseg"><h5>${esc(p.name)}${p.title && p.title !== x.title ? ` <small>${esc(p.title)}</small>` : ""}</h5>
      ${p.guest ? `<p class="tiny ppguest">출연 ${esc(p.guest)}</p>` : ""}
      ${secs.length ? (open ? list : `<details><summary>방송 순서 ${secs.length}꼭지 펼치기</summary>${list}</details>`) : `<p class="tiny">이 꼭지의 방송 순서는 요약에 없습니다.</p>`}
      ${(p.charts || []).length ? `<div class="ppcharts">${p.charts.map(showChart).join("")}</div>` : ""}</section>`;
  }
  function showsSection(D) {
    const items = D.shows?.items || [];
    if (!items.length) return "";
    const kb = D.briefing?.kr_morning, chans = kb?.body?.channels || [];
    const chanOf = (x) => chans.find(c => (kb.sources || []).some(s => s.n === c.n && s.url === x.url));
    const nCharts = items.reduce((a, x) => a + x.parts.reduce((b, p) => b + (p.charts || []).length, 0), 0), nWait = items.reduce((a, x) => a + (x.charts_waiting || 0), 0);
    return `<h3 class="ppsect"><span>방송가 — 채널별 방송</span></h3>
      <p class="ppnote">이 호 사이에 정리가 끝난 경제 방송 ${items.length}편${D.shows.more ? ` (그 밖 ${D.shows.more}편은 ⑩ 유튜브에서)` : ""} — 우선 채널 먼저. 위폴처럼 진행자의 미국 증시 요약 뒤에 전문가 초대석이 이어지는 방송은 두 꼭지로 나눠 실었고,
        방송 순서는 Gemini 가 영상을 보고 적은 것을 그대로 옮겼습니다(시각을 누르면 그 대목부터 영상). 장표 ${nCharts}장은 영상 속 시각에 맞춰 꼭지 아래에${nWait ? ` — 아직 읽는 중인 장표 ${nWait}장은 읽히면 이 면에 더해집니다` : ""}.</p>
      ${items.map((x, i) => { const ch = chanOf(x), two = x.parts.length > 1, open = x.rank === 0;
        return `<article class="ppart ppshow${x.rank === 0 ? " top" : ""}">
          <div class="ppkick"><b>${x.rank != null ? `<span class="pprank">${x.rank + 1}순위</span> ` : ""}${esc(x.channel || "유튜브")}</b>
            <span>${x.minutes ? `${Math.round(x.minutes)}분 · ` : ""}${x.published ? `방송 ${esc(md(x.published))} · ` : ""}정리 ${esc(hm(x.done_at))}</span></div>
          <h4><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a></h4>
          ${x.speaker ? `<p class="tiny">${esc(x.speaker)}</p>` : ""}
          ${ch ? `<div class="ppbody">${paras(ch.said)}</div>${(ch.takeaways || []).length ? `<ul class="ppwatch">${ch.takeaways.map(t => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}`
               : x.one_line ? `<p class="ppdeck small">${esc(x.one_line)}</p>` : ""}
          ${x.summary ? `<div class="ppbody">${paras(x.summary)}</div>` : ""}
          <div class="${two ? "ppgrid2 ppsegs" : "ppsegs"}">${x.parts.map(p => showPart(x, p, open || i < 2)).join("")}</div>
          ${x.charts_waiting ? `<p class="tiny">이 방송의 장표 ${x.charts_waiting}장은 아직 읽는 중입니다.</p>` : ""}</article>`; }).join("")}`;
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
    $("pp-info").textContent = pre.running ? `사전 정리 중 — ${pre.progress || ""}` : st.running ? `만드는 중 — ${st.progress || ""}`
      : res?.closed_today && !days.includes(res?.today) ? "오늘은 휴장일 — 신문을 내지 않습니다. 오늘 소식은 다음 거래일 호에 모두 담습니다"
      : res?.pre?.prio_waiting && !days.includes(res?.today) ? `오늘 호 대기 — ${res.pre.prio_waiting}` : `거래일 아침 ${res?.hour ?? 9}시에 한 호 (휴장일은 쉬고, 다음 거래일 호가 휴장일 소식까지)`;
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
    const inShows = new Set((D.shows?.items || []).flatMap(x => x.parts.flatMap(p => (p.charts || []).map(c => `yt:${c.id}`))));
    const rest = figs.filter(f => !used.has(f.id) && !inShows.has(f.id));
    const M = D.macro || {};
    const lead = S?.lead
      ? `<h2 class="pphead">${esc(S.headline || "오늘의 머리기사")}</h2>${S.one_line ? `<p class="ppdeck">${esc(S.one_line)}</p>` : ""}
         <div class="pplead">${at.lead ? figure(at.lead.f, at.lead.caption, "lead") : ""}<div class="${at.lead ? "ppwrap" : "ppcols"} drop">${paras(S.lead)}</div></div>
         <p class="ppby">orchestra 편집부${P.model ? ` · 기사 ${esc(P.model)}` : ""} · ${esc(hm(P.cutoff))} 마감</p>`
      : `<h2 class="pphead">${esc(md(D.since))} ~ ${esc(md(D.cutoff))} 사이 — 새 호재 ${C.good ?? 0} · 새 악재 ${C.bad ?? 0} · 핵심 ${C.key ?? 0}</h2>
         <p class="ppdeck">기사는 아직 쓰지 못했습니다(무료 LLM 이 막힘). 아래는 모은 재료와 사전 정리본 그대로입니다 — 45분 뒤부터 자동으로 다시 씁니다.</p>
         ${at.lead ? figure(at.lead.f, at.lead.caption, "lead") : ""}`;
    const ws = wallstreet(D, S, at.wallstreet), bc = broadcast(D, S, at.broadcast, isToday), vo = voices(D), evs = events(D), hmap = heatmap(D.heatmap), secs = sectorBlocks(D, S, at);
    $("pp-paper").innerHTML = `<div class="panel paper">
      <div class="ppmast">
        <div class="ppmeta"><span>제 ${P.edition} 호</span><span>${esc(longDay(P.day))}</span><span>${esc(hm(P.cutoff))} 마감</span></div>
        <div class="ppname"><div class="ppear left"><span class="k">오늘 한 줄</span><span>${esc(S?.one_line || `새 호재 ${C.good ?? 0} · 새 악재 ${C.bad ?? 0} · 핵심 ${C.key ?? 0}`)}</span></div>
          <h1>오케스트라 조간</h1>${accountBox(D)}</div>
        <div class="ppmeta sub"><span>${esc(hm(D.since))} 뒤부터 ${esc(hm(P.cutoff))} 까지 모인 소식${D.after_break ? ` — <b>휴장일(${esc(md(D.after_break.days[0]))}${D.after_break.days.length > 1 ? `~${esc(md(D.after_break.days.at(-1)))}` : ""}) 동안의 소식 포함</b>` : ""}</span>
          <span>호재 ${C.good ?? 0} · 악재 ${C.bad ?? 0} · 재탕으로 뺀 것 ${C.repeat ?? 0} · 내러티브 ${C.narratives ?? 0} · 사전 정리본 ${C.briefings ?? 0}/${C.briefings_all ?? 3} · 밤사이 사건 ${C.events ?? 0} · 발언 ${C.voices ?? 0} · 영상 ${C.videos ?? 0} · 방송 ${(D.shows?.items || []).length} · 장표 사진 ${C.pictures ?? 0}</span></div>
      </div>
      ${board(D)}
      ${hmap ? `<h3 class="ppsect"><span>시장 지도 — 오늘의 분위기</span></h3>${hmap}
        ${S?.market_map ? `<article class="ppart ppmapart">${S.market_map.title ? `<h4>${esc(S.market_map.title)}</h4>` : ""}<div class="ppbody ppcols">${paras(S.market_map.body)}</div></article>` : ""}` : ""}
      <div class="ppfront">
        <section class="pptop">${lead}</section>
        <aside class="pprail">
          ${(S?.watch || []).length ? `<section class="ppbox"><h3 class="pph">오늘 볼 것</h3><ul class="ppwatch">${S.watch.map(w => `<li>${esc(w)}</li>`).join("")}</ul></section>` : ""}
          ${(D.calendar || []).length ? `<section class="ppbox"><h3 class="pph">일정</h3><ul class="ppmini">${D.calendar.map(c => `<li><b>${md(c.date)}</b> ${esc(c.what)}</li>`).join("")}</ul></section>` : ""}
        </aside>
      </div>
      ${P.error && isToday ? `<p class="error">${esc(P.error)}</p>` : ""}
      ${ws || bc || vo || evs ? `<h3 class="ppsect"><span>밤사이 · 아침</span></h3><div class="ppgrid2 pppair">${ws}${bc}</div>${evs}${vo}` : ""}
      ${isToday && res?.pre?.prio_waiting && !bc ? `<p class="ppnote">${esc(res.pre.prio_waiting)} — 끝나면 '아침 방송가'에 싣습니다.</p>` : ""}
      ${showsSection(D)}
      ${preStatus(D, isToday)}
      <h3 class="ppsect"><span>기업</span></h3>
      ${at.companies ? figure(at.companies.f, at.companies.caption, "wide") : ""}
      <div class="ppgrid2">${stocks.map(h => company(h, S, at[`company:${h.symbol}`])).join("")}</div>
      ${etfs.length ? `<div class="ppetfs">${etfs.map(h => company(h, S)).join("")}</div>` : ""}
      <h3 class="ppsect"><span>산업</span></h3>
      ${!hmap && S?.market_map ? `<article class="ppart ppmapart">${S.market_map.title ? `<h4>${esc(S.market_map.title)}</h4>` : ""}<div class="ppbody ppcols">${paras(S.market_map.body)}</div></article>` : ""}
      ${at.sectors ? figure(at.sectors.f, at.sectors.caption, "wide") : ""}
      ${secs || `<p class="tiny">아직 잡힌 내러티브 기록이 없습니다 — ⑤ 섹터 내러티브에서 [지금 살피기].</p>`}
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
        <p class="tiny" style="margin:4px 0 0">아침 흐름 — 7시 호재·악재 → 8시 섹터 내러티브 → <b>7:30~8:40 사전 정리</b>(밤사이 미국 시장 · 밤사이 사건 · 발언 그대로 · 한국 아침 방송·매체를 갈래·분야마다 다른 무료 LLM 이) → <b>9시 신문</b>.
          유튜브는 위폴 → 김단테 → 모건스탠리 순으로 먼저 보고, <b>위폴 아침 생방송</b>(7시대 시작 · 9시쯤 끝남)이 요약될 때까지 신문이 10시 15분까지 기다립니다(더 늦으면 먼저 내고 추가판).
          시세판과 내 계좌는 끝난 지난 거래일 종가 기준이고, 숫자와 목록은 모은 그대로, 기사 글은 무료 LLM 이 그 재료만 보고 씁니다.</p>
        <div id="pp-err" class="error"></div>
      </div>
      <div id="pp-paper"></div>`;
    $("pp-day").addEventListener("change", () => load($("pp-day").value));
    $("pp-paper").addEventListener("click", (e) => {   // v48: 이야기 이름 → 팝업 · 섹터 모두 펼치기/접기
      const nb = e.target.closest("[data-narr]"); if (nb) { narrPopup(nb.dataset.narr); return; }
      const all = e.target.closest("[data-secall]");
      if (all) for (const d of $("pp-paper").querySelectorAll("details.ppsec")) { d.open = all.dataset.secall === "1"; foldMem.set(`ppsec:${d.dataset.sec}`, d.open ? "1" : "0"); }
    });
    $("pp-paper").addEventListener("toggle", (e) => { const d = e.target; if (d.matches?.("details.ppsec")) foldMem.set(`ppsec:${d.dataset.sec}`, d.open ? "1" : "0"); }, true);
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
