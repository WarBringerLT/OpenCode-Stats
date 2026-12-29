(() => {
  "use strict";

  const canvas = document.createElement("canvas");
  canvas.className = "snow-layer";
  canvas.setAttribute("aria-hidden", "true");
  Object.assign(canvas.style, {
    position: "fixed",
    inset: "0",
    width: "100%",
    height: "100%",
    pointerEvents: "none",
    zIndex: "2"
  });
  document.addEventListener("DOMContentLoaded", () => {
    document.body.append(canvas);
    const context = canvas.getContext("2d");
    if (!context) return;

    const flakes = [];
    let width = 0;
    let height = 0;
    let frame = 0;
    let enabled = localStorage.getItem("stats.snow") !== "false";
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

    function resize() {
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      const count = Math.min(110, Math.max(32, Math.round(width * height / 11500)));
      flakes.length = 0;
      for (let i = 0; i < count; i += 1) {
        flakes.push({
          x: Math.random() * width,
          y: Math.random() * height,
          radius: 0.8 + Math.random() * 2,
          speed: 0.35 + Math.random() * 0.9,
          drift: (Math.random() - 0.5) * 0.45,
          opacity: 0.2 + Math.random() * 0.55
        });
      }
    }

    function draw() {
      if (!enabled) return;
      context.clearRect(0, 0, width, height);
      for (const flake of flakes) {
        context.beginPath();
        context.fillStyle = `rgba(255,255,255,${flake.opacity})`;
        context.arc(flake.x, flake.y, flake.radius, 0, Math.PI * 2);
        context.fill();
        if (!reducedMotion.matches) {
          flake.y += flake.speed;
          flake.x += flake.drift + Math.sin(flake.y / 55) * 0.18;
          if (flake.y > height + 4) {
            flake.y = -4;
            flake.x = Math.random() * width;
          }
          if (flake.x < -4) flake.x = width + 4;
          if (flake.x > width + 4) flake.x = -4;
        }
      }
      if (!reducedMotion.matches) frame = window.requestAnimationFrame(draw);
    }

    function setEnabled(next) {
      enabled = Boolean(next);
      window.cancelAnimationFrame(frame);
      frame = 0;
      canvas.style.display = enabled ? "" : "none";
      if (enabled) {
        resize();
        draw();
      } else {
        context.clearRect(0, 0, width, height);
      }
    }

    resize();
    canvas.style.display = enabled ? "" : "none";
    if (enabled) draw();
    window.addEventListener("resize", () => {
      if (!enabled) return;
      window.cancelAnimationFrame(frame);
      resize();
      draw();
    }, { passive: true });
    reducedMotion.addEventListener?.("change", () => {
      window.cancelAnimationFrame(frame);
      if (enabled) draw();
    });
    window.addEventListener("stats:snow-setting", event => setEnabled(event.detail?.enabled));
    window.addEventListener("storage", event => {
      if (event.key === "stats.snow") setEnabled(event.newValue !== "false");
    });
  }, { once: true });
})();
