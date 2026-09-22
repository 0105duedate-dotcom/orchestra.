// 공통: 상단 메뉴 탭 이동, 명암 전환, 헤더의 저장소 건수.
(() => {
  // 대시보드(9단계)가 생기기 전까지는 기억 저장소를 첫 화면으로 쓴다.
  const DEFAULT_TAB = "memory";
  const THEME_KEY = "orchestra-theme";

  function show() {
    const links = [...document.querySelectorAll("#tabs a")];
    const names = links.map(a => a.dataset.tab);
    const name = names.includes(location.hash.slice(1)) ? location.hash.slice(1) : DEFAULT_TAB;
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
