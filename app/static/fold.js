// 접기 (모든 탭 공통)
//  ① data-fold="이름" 이 붙은 패널: 머리줄 오른쪽 [접기]로 통째로 숨겼다 다시 켠다. 상태는 이 브라우저에 기억.
//  ② 줄이 8개 넘는 표와 목록: 7줄만 보여 주고 [나머지 N줄 보기]로 펼친다. 표가 다시 그려져도 펼친 상태는 유지.
//  화면 코드는 그대로 두고, 바뀐 부분을 지켜보다가(MutationObserver) 알아서 붙인다.
(() => {
  const LIMIT = 8, SHOW = 7;
  const LISTS = ".views, #notes, #g-list, #e-cands, #d-notes, #e-research, .foldlist";
  const mem = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* 저장 못 해도 동작은 함 */ } },
  };
  const opened = new Set();   // 사용자가 펼친 표·목록
  let seq = 0;
  const keyOf = (el) => el.id || el.dataset.foldId || (el.dataset.foldId = "f" + (++seq));

  // ---- ① 패널 접기
  function setupPanel(p) {
    if (p.dataset.foldReady) return;
    p.dataset.foldReady = "1";
    const key = "fold:" + p.dataset.fold;
    const head = p.querySelector(":scope > .row") || p.querySelector(":scope > summary") || p.firstElementChild;
    if (!head) return;
    head.classList.add("fold-head");
    const b = document.createElement("button");
    b.type = "button";
    b.className = "mini foldbtn";
    const apply = (folded) => {
      p.classList.toggle("folded", folded);
      b.textContent = folded ? "펼치기 ▾" : "접기 ▴";
      b.setAttribute("aria-expanded", String(!folded));
    };
    b.addEventListener("click", (e) => {
      e.preventDefault();
      const f = !p.classList.contains("folded");
      apply(f);
      mem.set(key, f ? "1" : "0");
      if (!f) window.dispatchEvent(new Event("resize"));  // 숨어 있던 차트 크기 다시 맞춤
    });
    head.appendChild(b);
    apply(mem.get(key) === "1");
  }

  // ---- ② 긴 표·목록
  function toggleBtn(owner, total, place) {
    let b = owner._foldBtn;
    if (!b) {
      b = document.createElement("button");
      b.type = "button";
      b.className = "mini foldmore";
      b.addEventListener("click", () => {
        const k = keyOf(owner);
        opened.has(k) ? opened.delete(k) : opened.add(k);
        owner._foldApply?.();
      });
      owner._foldBtn = b;
    }
    place(b);
    const label = opened.has(keyOf(owner)) ? "접기 ▴" : `나머지 ${total - SHOW}줄 보기 ▾`;
    if (b.textContent !== label) b.textContent = label;
  }

  function setupTable(t) {
    if ("nofold" in t.dataset) return;
    const apply = () => {
      const rows = t.tBodies[0] ? [...t.tBodies[0].rows] : [];
      const main = rows.filter(r => !r.classList.contains("rpdet"));
      const anchor = t.closest(".tscroll") || t;
      if (main.length <= LIMIT) {
        rows.forEach(r => r.classList.remove("rowfold"));
        t._foldBtn?.remove();
        return;
      }
      const open = opened.has(keyOf(t));
      let n = 0;
      for (const r of rows) {
        if (!r.classList.contains("rpdet")) n++;
        r.classList.toggle("rowfold", !open && n > SHOW);
      }
      toggleBtn(t, main.length, (b) => { if (anchor.nextElementSibling !== b) anchor.after(b); });
    };
    t._foldApply = apply;
    apply();
  }

  function setupList(box) {
    const apply = () => {
      const items = [...box.children].filter(el => !el.classList.contains("foldmore") && !el.classList.contains("thread"));
      if (items.length <= LIMIT) {
        [...box.children].forEach(el => el.classList.remove("rowfold"));
        box._foldBtn?.remove();
        return;
      }
      const open = opened.has(keyOf(box));
      items.forEach((el, i) => el.classList.toggle("rowfold", !open && i >= SHOW));
      box.querySelectorAll(":scope > .thread").forEach(th =>
        th.classList.toggle("rowfold", th.previousElementSibling?.classList.contains("rowfold") ?? false));
      toggleBtn(box, items.length, (b) => { if (box.lastElementChild !== b) box.appendChild(b); });
    };
    box._foldApply = apply;
    apply();
  }

  // ---- 지켜보기
  let pending = false;
  const obs = new MutationObserver(() => {
    if (!pending) { pending = true; requestAnimationFrame(scan); }
  });
  function scan() {
    pending = false;
    obs.disconnect();
    try {
      document.querySelectorAll("[data-fold]").forEach(setupPanel);
      document.querySelectorAll("table").forEach(setupTable);
      document.querySelectorAll(LISTS).forEach(setupList);
    } finally {
      obs.observe(document.body, { childList: true, subtree: true });
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", scan);
  else scan();
})();
