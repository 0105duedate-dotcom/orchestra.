// 금융 ② 매일 상관 기록 (v35, 병철 요청 2026-10-19 '종목 간 상관계수 업데이트를 매일').
// GET /api/finance/corr/daily?set&period&adjust → 평균 상관 흐름 그래프 · 가장 많이 바뀐 짝(1주·1달) · 종목별 평균 상관 변화.
// <details id="c-daily"> 를 처음 열 때 불러옴. localStorage corr:daily = {set, period, adjust}.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const f2 = (v) => v == null ? "–" : (v > 0 ? "+" : "") + (+v).toFixed(2);
  const dcls = (v) => v == null ? "" : v > 0 ? "cbad" : v < 0 ? "cgood" : "";
  let st = { set: "", period: "3m", adjust: "beta" }, chart = null, poll = null, inited = false;
  try { Object.assign(st, JSON.parse(localStorage.getItem("corr:daily") || "{}")); } catch (e) { /* 없어도 됨 */ }
  const save = () => { try { localStorage.setItem("corr:daily", JSON.stringify(st)); } catch (e) { /* 막혀도 됨 */ } };

  async function api(path, opts = {}) {
    const res = await fetch(`/api/finance${path}`, { ...opts });
    const body = await res.json().catch(() => null);
    if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : `오류 ${res.status}`);
    return body;
  }

  function spark(vals) {   // 작은 선 (SVG) — 최근 60거래일 그 짝의 상관
    const v = vals.filter(x => x != null);
    if (v.length < 2) return "";
    const W = 90, H = 22, lo = Math.min(-0.2, ...v), hi = Math.max(0.2, ...v);
    const pts = vals.map((x, i) => x == null ? null : `${(i / (vals.length - 1) * W).toFixed(1)},${(H - (x - lo) / (hi - lo) * H).toFixed(1)}`).filter(Boolean).join(" ");
    const z = (H - (0 - lo) / (hi - lo) * H).toFixed(1);
    return `<svg class="cdspark" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true"><line x1="0" x2="${W}" y1="${z}" y2="${z}" stroke="var(--line)"/><polyline fill="none" stroke="var(--clay)" stroke-width="1.4" points="${pts}"/></svg>`;
  }

  function draw(d) {
    const h = d.history;
    const sets = d.sets || [];
    $("cd-set").innerHTML = sets.length ? sets.map(s => `<option value="${esc(s.key)}">${esc(s.name)} (${s.symbols.length}종목${s.days ? ` · ${s.days}일 기록` : " · 아직 기록 없음"})</option>`).join("")
      : `<option value="">기록할 묶음이 없습니다 — 계좌를 불러오거나 바구니를 저장하세요</option>`;
    if (st.set && sets.some(s => s.key === st.set)) $("cd-set").value = st.set;
    for (const b of $("cd-period").querySelectorAll("button")) b.setAttribute("aria-pressed", b.dataset.p === st.period);
    for (const b of $("cd-adjust").querySelectorAll("button")) b.setAttribute("aria-pressed", b.dataset.a === st.adjust);
    const L = d.last || {}, S = d.state || {};
    $("cd-info").innerHTML = S.running ? `기록하는 중… ${esc(S.progress || "")}` :
      [L.at ? `마지막 기록 ${esc(L.at.slice(5, 16))}` : "아직 기록한 적 없음 — [지금 기록]을 누르면 지난 60거래일을 거슬러 계산합니다",
       (L.errors || []).length ? `<span class="error">${esc(L.errors.join(" / "))}</span>` : "", S.error ? `<span class="error">${esc(S.error)}</span>` : ""].filter(Boolean).join(" · ");
    $("cd-head").innerHTML = (L.headline || []).map(x => `<li>${esc(x)}</li>`).join("");
    $("cd-sum").textContent = (L.headline || [])[0] || $("cd-sum").textContent;
    $("cd-run").disabled = !!S.running;
    if (!h || !h.latest) {
      $("cd-movers").innerHTML = ""; $("cd-stocks").innerHTML = "";
      if (chart) { chart.destroy(); chart = null; }
      return;
    }
    const ser = h.series || [];
    if (window.Chart) {
      if (chart) chart.destroy();
      chart = new Chart($("cd-chart"), {
        type: "line",
        data: { labels: ser.map(x => x.end.slice(5)), datasets: [{ label: `평균 상관 (${h.adjust === "beta" ? "베타 보정" : "원래 수익률"} · ${h.period === "3m" ? "3개월" : "1년"} 창)`, data: ser.map(x => x.avg),
          borderColor: css("--clay"), backgroundColor: css("--clay"), borderWidth: 2, pointRadius: 0, tension: 0.2 }] },
        options: { maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
          plugins: { legend: { labels: { boxWidth: 12 } } }, scales: { y: { suggestedMin: -0.1, suggestedMax: 0.5 } } },
      });
    }
    const c = h.compare || {}, lt = h.latest, N = Object.fromEntries(lt.symbols.map((s, i) => [s, lt.names[i]]));
    const nm = (s) => N[s] && N[s] !== s ? `${esc(N[s])} <span class="tiny">${esc(s)}</span>` : esc(s);
    $("cd-movers").innerHTML = `<caption class="tiny" style="text-align:left">가장 많이 바뀐 짝 — ${esc(lt.end)} 기준 · 평균 ${f2(lt.avg)}${c.avg_m1 != null ? ` (1달 전 ${f2(c.avg_m1)})` : ""} · 기준 지수 ${esc(lt.bench || "")}</caption>
      <thead><tr><th>짝</th><th>지금</th><th>1주 전${c.w1 ? ` <span class="tiny">${esc(c.w1.slice(5))}</span>` : ""}</th><th>1달 전${c.m1 ? ` <span class="tiny">${esc(c.m1.slice(5))}</span>` : ""}</th><th>1주 변화</th><th>1달 변화</th><th>최근 60거래일</th></tr></thead><tbody>`
      + h.movers.map(m => `<tr${m.big ? ' class="cdbig"' : ""}><td>${nm(m.a)} × ${nm(m.b)}</td><td><b>${f2(m.now)}</b></td><td>${f2(m.w1)}</td><td>${f2(m.m1)}</td>
        <td class="${dcls(m.d_w1)}">${f2(m.d_w1)}</td><td class="${dcls(m.d_m1)}">${f2(m.d_m1)}</td><td>${spark(m.series || [])}</td></tr>`).join("") + "</tbody>";
    $("cd-stocks").innerHTML = `<caption class="tiny" style="text-align:left">종목마다 다른 종목들과의 평균 상관 — 오르면 바구니 안에서 더 '같이' 움직이는 쪽으로 (분산 효과가 줄어듦)</caption>
      <thead><tr><th>종목</th><th>지금</th><th>1달 전</th><th>1달 변화</th><th>β (그 창, 지수 대비)</th></tr></thead><tbody>`
      + h.stocks.map(x => `<tr><td>${nm(x.s)}</td><td>${f2(x.now)}</td><td>${f2(x.m1)}</td><td class="${dcls(x.d_m1)}">${f2(x.d_m1)}</td><td>${x.beta == null ? "–" : x.beta.toFixed(2)}</td></tr>`).join("") + "</tbody>";
  }

  async function load() {
    try {
      const first = await api(`/corr/daily`);
      if (!st.set || !first.sets.some(s => s.key === st.set)) st.set = first.sets[0]?.key || "";
      const d = st.set ? await api(`/corr/daily?set=${encodeURIComponent(st.set)}&period=${st.period}&adjust=${st.adjust}`) : first;
      draw(d);
      clearTimeout(poll);
      if (d.state?.running) poll = setTimeout(load, 4000);
    } catch (e) { $("cd-info").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
  }

  async function init() {
    if (inited) return; inited = true;
    try { await window.finUI?.loadScript("Chart"); } catch (e) { /* 그래프 없이도 표는 */ }
    $("cd-set").addEventListener("change", () => { st.set = $("cd-set").value; save(); load(); });
    $("cd-period").addEventListener("click", (e) => { const b = e.target.closest("[data-p]"); if (b) { st.period = b.dataset.p; save(); load(); } });
    $("cd-adjust").addEventListener("click", (e) => { const b = e.target.closest("[data-a]"); if (b) { st.adjust = b.dataset.a; save(); load(); } });
    $("cd-run").addEventListener("click", async () => {
      $("cd-run").disabled = true;
      try { await api(`/corr/daily/run`, { method: "POST" }); } catch (e) { $("cd-info").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
      setTimeout(load, 1500);
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    const box = $("c-daily");
    if (!box) return;
    box.addEventListener("toggle", async () => { if (box.open) { await init(); load(); } else clearTimeout(poll); });
  });
})();
