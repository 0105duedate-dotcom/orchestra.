// 다시 그려도 보던 자리를 지키기 (v32.2, 병철 2026-10-15 '결말 반전 칸을 눌러서 읽고 있는데 계속 새로고침되면서 칸이 닫혀').
// 몇 초마다 새로 받아 innerHTML 로 통째로 다시 그리는 화면(카드뉴스 자료·유튜브 요약·이미지 모음·영어 에세이·AI 대화)에서
//  ① 받은 내용이 지난번과 같으면 아예 다시 그리지 않고,
//  ② 달라서 다시 그릴 때는 펼친 칸(<details>)·안쪽 스크롤 위치·쓰던 글·커서·창 스크롤을 그대로 되살린다.
// 쓰는 법: keepUI(요소, html) — 다시 그렸으면 true, 같아서 건너뛰었으면 false.
(() => {
  const ID_ATTRS = ["id", "data-card", "data-id", "data-eid", "data-ch", "data-key", "data-a", "data-t", "data-c", "data-k", "data-i", "name"];

  function sig(n) {   // 이 요소를 알아볼 이름 (위치가 아니라 내용·표지로)
    for (const a of ID_ATTRS) {
      const v = n.getAttribute?.(a);
      if (v) return `${n.tagName}[${a}=${v}]`;
    }
    if (n.tagName === "DETAILS") {
      const s = n.querySelector(":scope > summary");
      return `DETAILS:${(s?.textContent || "").trim().slice(0, 60)}`;
    }
    return `${n.tagName}.${(n.className && typeof n.className === "string" ? n.className.trim().split(/\s+/).slice(0, 2).join(".") : "")}`;
  }

  function path(n, root) {
    const parts = [];
    for (let x = n; x && x !== root; x = x.parentElement) {
      const s = sig(x);
      if (ID_ATTRS.some(a => x.getAttribute?.(a)) || x === n || x.tagName === "DETAILS") parts.push(s);
    }
    return parts.reverse().join(">");
  }

  function keyed(root, sel) {   // [키, 요소] — 같은 키가 여럿이면 순번을 붙임
    const seen = new Map(), out = [];
    for (const n of root.querySelectorAll(sel)) {
      const k = path(n, root);
      const i = seen.get(k) || 0;
      seen.set(k, i + 1);
      out.push([`${k}#${i}`, n]);
    }
    return out;
  }

  function snap(root) {
    const st = { open: new Map(), scroll: new Map(), val: new Map(), focus: null, winY: window.scrollY };
    for (const [k, d] of keyed(root, "details")) st.open.set(k, d.open);
    for (const n of root.querySelectorAll("*")) {   // 안쪽 스크롤(참고 글 상자 등) — 굴린 것만 기억
      if (n.scrollTop > 0 || n.scrollLeft > 0) { const k = path(n, root); if (!st.scroll.has(k)) st.scroll.set(k, [n.scrollTop, n.scrollLeft]); }
    }
    const act = document.activeElement;
    for (const [k, f] of keyed(root, "textarea, input:not([type]), input[type=text], input[type=search], input[type=number], input[type=url]")) {
      if (f.value !== f.defaultValue) st.val.set(k, f.value);
      if (f === act) st.focus = [k, f.selectionStart, f.selectionEnd];
    }
    return st;
  }

  function restore(root, st) {
    for (const [k, d] of keyed(root, "details")) if (st.open.has(k) && d.open !== st.open.get(k)) d.open = st.open.get(k);
    for (const [k, f] of keyed(root, "textarea, input:not([type]), input[type=text], input[type=search], input[type=number], input[type=url]")) {
      if (st.val.has(k)) f.value = st.val.get(k);
      if (st.focus && st.focus[0] === k) {
        f.focus({ preventScroll: true });
        try { f.setSelectionRange(st.focus[1], st.focus[2]); } catch { /* 숫자 칸 등 */ }
      }
    }
    if (st.scroll.size) {
      const done = new Set();
      for (const n of root.querySelectorAll("*")) {
        if (n.scrollHeight <= n.clientHeight && n.scrollWidth <= n.clientWidth) continue;
        const k = path(n, root), s = st.scroll.get(k);
        if (s && !done.has(k)) { n.scrollTop = s[0]; n.scrollLeft = s[1]; done.add(k); }
      }
    }
    if (Math.abs(window.scrollY - st.winY) > 2) window.scrollTo(window.scrollX, st.winY);
  }

  window.keepUI = function keepUI(el, html) {
    if (!el) return false;
    if (el._keepHtml === html && el._keepFirst === el.firstChild && el.childNodes.length) return false;   // 그대로면 손대지 않음 (읽던 칸·선택한 글자 그대로)
    const st = el.childNodes.length ? snap(el) : null;
    el.innerHTML = html;
    el._keepHtml = html;
    el._keepFirst = el.firstChild;   // 다른 코드가 그 사이 내용을 바꿨으면 다음엔 다시 그림
    if (st) restore(el, st);
    return true;
  };
})();
