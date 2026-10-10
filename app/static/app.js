// 공통: 상단 메뉴 탭 이동, 명암 전환, 헤더의 저장소 건수, 이름표(누가 썼나) 글자.

// 이름표 (v19): byeong 병철 · claude Claude · meta Meta · 'ai:회사/모델' 다른 회사 모델 (AI 대화 탭에서 고른 모델)
(() => {
  const BASE = { byeong: "병철", claude: "Claude", meta: "Meta" };
  const UPPER = { gpt: "GPT", glm: "GLM", ai: "AI", r1: "R1", v3: "V3", v4: "V4", llm: "LLM", oss: "OSS", vl: "VL" };
  const names = {};
  const pretty = (id) => {
    const name = String(id).split("/").slice(1).join("/") || String(id);
    const out = name.split(":")[0].split(/[-_ ]+/).filter(Boolean).map(w => UPPER[w.toLowerCase()] ?? (/^\d/.test(w) ? w : w[0].toUpperCase() + w.slice(1))).join(" ");
    return out.replace(/^GPT (\d)/, "GPT-$1");
  };
  const isAI = (w) => w === "claude" || String(w ?? "").startsWith("ai:");
  window.whoLabel = (w) => BASE[w] ?? names[w] ?? (String(w ?? "").startsWith("ai:") ? pretty(w.slice(3)) : (w ?? ""));
  window.whoClass = (w) => (BASE[w] ? w : String(w ?? "").startsWith("ai:") ? "ai" : "");
  window.isAI = isAI;
  window.loadWhoNames = () => fetch("/api/chat/names").then(r => r.ok ? r.json() : {}).then(d => {
    Object.assign(names, d || {});
    document.dispatchEvent(new CustomEvent("who-names"));
  }).catch(() => {});
  window.loadWhoNames();
})();

(() => {
  const DEFAULT_TAB = "dashboard";
  const THEME_KEY = "orchestra-theme";

  function show() {
    const links = [...document.querySelectorAll("#tabs a")];
    const names = links.map(a => a.dataset.tab);
    const h = location.hash.slice(1);
    // v22: 'AI 대화' 탭은 대시보드 아래 대화창으로 들어감 — 예전 주소(#chat)는 대시보드의 대화창으로
    if (h === "chat") { history.replaceState(null, "", "#dashboard"); setTimeout(() => document.getElementById("dash-chat")?.scrollIntoView({ block: "start" }), 120); }
    const name = names.includes(h) ? h : DEFAULT_TAB;
    for (const a of links) a.setAttribute("aria-selected", a.dataset.tab === name);
    for (const s of document.querySelectorAll("section.tab")) s.hidden = s.id !== `tab-${name}`;
    document.dispatchEvent(new CustomEvent("tabshown", { detail: name }));
  }

  // 명암: 브라우저 설정을 따르다가, 버튼을 누르면 그 선택을 기억한다.
  function initTheme() {
    try {
      const saved = localStorage.getItem(THEME_KEY);
      if (saved) document.documentElement.setAttribute("data-theme", saved);
    } catch (e) { /* 저장소를 못 쓰면 브라우저 설정을 따른다 */ }
    document.getElementById("theme").addEventListener("click", () => {
      const r = document.documentElement;
      let now = r.getAttribute("data-theme");
      if (!now) now = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
      const next = now === "dark" ? "light" : "dark";
      r.setAttribute("data-theme", next);
      try { localStorage.setItem(THEME_KEY, next); } catch (e) { /* 무시 */ }
    });
  }

  async function updateCount() {
    try {
      const notes = await (await fetch("/api/notes")).json();
      document.getElementById("note-count").textContent = notes.length.toLocaleString();
    } catch (e) { /* 서버가 꺼져 있으면 그대로 둔다 */ }
  }

  window.addEventListener("hashchange", show);
  document.addEventListener("notes-changed", updateCount);
  document.addEventListener("DOMContentLoaded", () => { initTheme(); show(); updateCount(); });
})();
