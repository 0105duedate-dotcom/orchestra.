// 상단 메뉴 탭 이동. 주소의 #이름 으로 탭을 고르므로 새로고침해도 그 탭이 유지된다.
(() => {
  // 대시보드(9단계)가 생기기 전까지는 기억 저장소를 첫 화면으로 쓴다.
  const DEFAULT_TAB = "memory";

  function show() {
    const links = [...document.querySelectorAll("#tabs a")];
    const names = links.map(a => a.dataset.tab);
    const name = names.includes(location.hash.slice(1)) ? location.hash.slice(1) : DEFAULT_TAB;
    for (const a of links) a.classList.toggle("active", a.dataset.tab === name);
    for (const s of document.querySelectorAll("section.tab")) s.hidden = s.id !== `tab-${name}`;
    document.dispatchEvent(new CustomEvent("tabshown", { detail: name }));
  }

  window.addEventListener("hashchange", show);
  document.addEventListener("DOMContentLoaded", show);
})();
