// 대시보드 탭: 모듈별 요약 카드 + 최근 기억 저장소. 카드를 누르면 그 탭으로.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  const WHO = { byeong: "병철", claude: "Claude", meta: "Meta" };
  const when = (s) => (s && s.length >= 16 ? s.slice(5, 16) : s ?? "");

  function card(tab, num, title, big, bigLabel, lines, alert) {
    return `<a class="dcard${alert ? " alert" : ""}" href="#${tab}">
      <div class="dh"><span class="n">${num}</span>${esc(title)}</div>
      <div class="big">${big}<span>${esc(bigLabel)}</span></div>
      <ul>${lines.filter(Boolean).map(l => `<li>${l}</li>`).join("")}</ul>
      ${alert ? `<div class="todo">${alert}</div>` : ""}
    </a>`;
  }

  function finCard(f) {
    if (f.error) return card("finance", "01", "금융", "!", "", [esc(f.error)]);
    const c = f.counts, lr = f.last_refresh, errs = lr?.errors?.length ?? 0;
    return card("finance", "01", "금융", c.companies, "개 기업 추적", [
      `거시 지표 ${c.macro}개 · 섹터 ${c.prices}개`,
      `마지막 받은 때 <b>${esc(lr?.at?.slice(0, 16) ?? "아직 없음")}</b>${f.auto?.running ? " (받는 중…)" : ""}`,
      c.macro_latest ? `거시 최신 ${esc(c.macro_latest.slice(0, 7))}` : "",
      errs ? `<span class="error">받지 못한 것 ${errs}건</span>` : "",
      c.reports ? `실적 발표 ${c.reports}건 · 두 출처 일치 ${c.reports_ok} · 추정치 받은 회사 ${c.estimates_companies}${c.reports_check ? ` · <span class="error">확인 필요 ${c.reports_check}</span>` : ""}` : "",
      `채택된 기업 관계 ${c.edges_adopted}개 · 가이던스 ${c.guidance}건`,
    ], c.edge_candidates ? `결정할 관계 후보 <b>${c.edge_candidates}</b>건` : (!lr ? "처음이면 [지금 새로 받기]" : ""));
  }

  function refCard(r) {
    if (r.error) return card("reference", "02", "레퍼런스", "!", "", [esc(r.error)]);
    const w = r.watcher ?? {};
    const topics = Object.entries(r.by_topic ?? {}).map(([k, v]) => `${esc(k)} ${v}`).join(" · ");
    const cb = r.combos ?? {};
    return card("reference", "02", "레퍼런스", r.total ?? 0, "개 (게시물 + 글)", [
      topics,
      r.last_batch ? `최근 묶음 <b>${esc(r.last_batch)}</b> · ${r.last_batch_count}개` : "아직 가져온 묶음 없음",
      `읽은 글 ${r.readings ?? 0}편 · 내용 주제 ${r.themes ?? 0}개${r.unindexed ? ` · 주제 없음 ${r.unindexed}` : ""}`,
      `저장한 조합 ${cb.n ?? 0}개${cb.adopted ? ` (채택 ${cb.adopted})` : ""} · 뜻 연결 ${r.insight_links}개`,
      `자동 가져오기 ${w.enabled ? "켜짐" : "꺼짐"}${w.last_scan ? ` · 마지막 확인 ${esc(w.last_scan.slice(5, 16))}` : ""}`,
      w.last_error ? `<span class="error">${esc(w.last_error)}</span>` : "",
    ], cb.empty ? `종합 설명이 빈 조합 <b>${cb.empty}</b>개` : r.undescribed ? `설명이 빈 게시물 <b>${r.undescribed}</b>개` : "");
  }

  function probCard(p) {
    if (p.error) return card("problem", "03", "문제 정의", "!", "", [esc(p.error)]);
    const s = p.by_status ?? {};
    return card("problem", "03", "문제 정의", s["채택"] ?? 0, "개 채택", [
      `후보 ${s["후보"] ?? 0} · 보류 ${s["보류"] ?? 0} · 기각 ${s["기각"] ?? 0}`,
      ...(p.latest ?? []).map(x => `<span class="clip">#${x.id} ${esc(x.title)}</span>`),
    ], s["후보"] ? `결정할 후보 <b>${s["후보"]}</b>건` : "");
  }

  function memCard(m) {
    return card("memory", "··", "기억 저장소", m.total, "건", [
      `최근 7일 Claude·Meta 의 제안·질문 ${m.week_proposals}건`,
    ], "");
  }

  async function load() {
    let d;
    try { d = await (await fetch("/api/dashboard")).json(); }
    catch (e) { $("d-cards").innerHTML = `<div class="panel empty"><b>불러오지 못했습니다</b>${esc(e.message)}</div>`; return; }
    $("d-when").textContent = new Date().toLocaleString("ko-KR", { month: "long", day: "numeric", weekday: "short", hour: "2-digit", minute: "2-digit" });
    $("d-cards").innerHTML = finCard(d.finance) + refCard(d.reference) + probCard(d.problem)
      + card("insurance", "04", "보험", "–", "", ["8단계 · 4개월차부터"], "") + memCard(d.memory);
    $("d-notes").innerHTML = d.memory.recent.map(n => `
      <a class="dnote" href="#memory">
        <span class="who ${esc(n.who)}"></span>
        <span class="name ${esc(n.who)}">${esc(WHO[n.who] ?? n.who)}</span>
        <span class="kind">${esc(n.kind)}</span>
        ${n.stage ? `<span class="ref">${esc(n.stage)}</span>` : ""}
        <span class="body">${esc(n.body)}</span>
        <span class="when">#${n.id} · ${esc(when(n.created_at))}</span>
      </a>`).join("") || `<p class="tiny">아직 기록이 없습니다.</p>`;
  }

  document.addEventListener("tabshown", (e) => { if (e.detail === "dashboard") load(); });
})();
