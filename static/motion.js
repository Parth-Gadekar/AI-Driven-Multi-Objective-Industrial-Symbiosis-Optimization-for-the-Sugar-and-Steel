/* Kinetic editorial polish: 3D card tilt, cursor spotlight sheen, scroll reveals,
   scroll-illuminate words, odometer number roll (safe on added nodes only), and bento tile quick-jumps.
   Purely visual; never alters underlying model data or calculations. */
(() => {
  const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------------- 3D tilt + cursor spotlight sheen ---------------- */
  if (!reduced) {
    document.addEventListener("mousemove", (e) => {
      const spot = e.target.closest(".spotlight");
      if (spot) {
        const sr = spot.getBoundingClientRect();
        spot.style.setProperty("--mx", `${e.clientX - sr.left}px`);
        spot.style.setProperty("--my", `${e.clientY - sr.top}px`);
      }
      const card = e.target.closest(".tilt-card");
      if (card) {
        const r = card.getBoundingClientRect();
        const x = (e.clientX - r.left) / r.width - 0.5;
        const y = (e.clientY - r.top) / r.height - 0.5;
        card.style.transform = `perspective(1000px) rotateX(${(-y * 1.8).toFixed(2)}deg) rotateY(${(x * 2.2).toFixed(2)}deg)`;
      }
    });
    document.addEventListener("mouseout", (e) => {
      const card = e.target.closest(".tilt-card");
      if (card && !card.contains(e.relatedTarget)) card.style.transform = "";
    });
  }

  /* ---------------- Scroll reveals (if present) ---------------- */
  const revs = document.querySelectorAll(".reveal");
  if (revs.length && "IntersectionObserver" in window && !reduced) {
    const io = new IntersectionObserver((entries) => {
      entries.forEach((en) => {
        if (en.isIntersecting) {
          en.target.classList.add("in");
          io.unobserve(en.target);
        }
      });
    }, { threshold: 0.12 });
    revs.forEach((el) => io.observe(el));
  } else {
    revs.forEach((el) => el.classList.add("in"));
  }

  /* ---------------- Odometer roll on newly inserted KPI numbers ---------------- */
  if (!reduced) {
    const easeOutExpo = (t) => (t === 1 ? 1 : 1 - Math.pow(2, -10 * t));
    const animateNode = (node) => {
      if (node.dataset.odoStarted) return;
      const raw = node.textContent;
      const m = raw.match(/^([^0-9\u2212-]*)([\u2212-]?\d[\d,]*(?:\.\d+)?)(.*)$/);
      if (!m) return;
      const [, pre, numStr, suf] = m;
      const neg = numStr.startsWith("\u2212") || numStr.startsWith("-");
      const clean = parseFloat(numStr.replace(/\u2212/g, "-").replace(/,/g, ""));
      if (!Number.isFinite(clean)) return;
      const decimals = (numStr.split(".")[1] || "").length;
      node.dataset.odoStarted = "1";
      const start = performance.now(), dur = 480;
      const tick = (now) => {
        const t = Math.min(1, (now - start) / dur);
        const val = clean * easeOutExpo(t);
        const fmt = Math.abs(val).toLocaleString("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
        node.textContent = t < 1 ? `${pre}${neg && val < 0 ? (numStr.startsWith("\u2212") ? "\u2212" : "-") : ""}${fmt}${suf}` : raw;
        if (t < 1) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    };

    const obs = new MutationObserver((muts) => {
      for (const m of muts) {
        for (const added of m.addedNodes) {
          if (added.nodeType !== 1) continue;
          if (added.matches && added.matches(".kpi b, .scorehead b")) animateNode(added);
          if (added.querySelectorAll) added.querySelectorAll(".kpi b, .scorehead b").forEach(animateNode);
        }
      }
    });
    ["u-hero", "p-hero", "u-top"].forEach((id) => {
      const target = document.getElementById(id);
      if (target) obs.observe(target, { childList: true, subtree: true });
    });
  }
})();
