/* PizzaShop admin (/admin/): tema, mobil yon menyu, menyu qidiruvi, profil menyusi, dashboard grafigi.
 * Shablonlar: templates/admin/{base_site,nav_sidebar,index}.html */
(function () {
  "use strict";
  const THEME_KEY = "pizzashop_theme"; // sayt bilan bitta kalit — tema hamma joyda bir xil
  const root = document.documentElement;

  /* ---------- Tema: dark (asosiy) ↔ light ---------- */
  function setTheme(mode) {
    root.dataset.theme = mode;
    try {
      localStorage.setItem(THEME_KEY, mode);
    } catch (e) {
      /* maxfiy rejim — faqat shu sahifada */
    }
    document.dispatchEvent(new CustomEvent("pz:theme", { detail: mode }));
  }
  document.querySelectorAll("[data-pz-theme]").forEach((btn) =>
    btn.addEventListener("click", () => setTheme(root.dataset.theme === "light" ? "dark" : "light"))
  );

  /* ---------- Yon menyu (telefon/planshet: chapdan chiquvchi panel) ---------- */
  const body = document.body;
  const openSidebar = () => body.classList.add("pz-sidebar-open");
  const closeSidebar = () => body.classList.remove("pz-sidebar-open");
  document.querySelectorAll("[data-pz-sidebar-open]").forEach((b) => b.addEventListener("click", openSidebar));
  document.querySelectorAll("[data-pz-sidebar-close]").forEach((b) => b.addEventListener("click", closeSidebar));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeSidebar();
  });

  /* ---------- Menyu qidiruvi: mos bo'limlar ochiladi, qolganlari yashiriladi ---------- */
  const filter = document.querySelector("[data-pz-filter]");
  if (filter) {
    const groups = [...document.querySelectorAll("[data-pz-group]")];
    const initiallyOpen = new Map(groups.map((g) => [g, g.open]));
    const empty = document.querySelector("[data-pz-empty]");
    const standalone = [...document.querySelectorAll(".pz-nav > [data-pz-item]")];
    const labels = [...document.querySelectorAll(".pz-nav-label")];
    filter.addEventListener("input", () => {
      const q = filter.value.trim().toLowerCase();
      let any = false;
      standalone.forEach((a) => {
        const hit = !q || a.textContent.toLowerCase().includes(q);
        a.hidden = !hit;
        any = any || hit;
      });
      groups.forEach((g) => {
        const groupName = g.querySelector("summary").textContent.toLowerCase();
        let hits = 0;
        g.querySelectorAll("[data-pz-item]").forEach((a) => {
          const hit = !q || groupName.includes(q) || a.textContent.toLowerCase().includes(q);
          a.hidden = !hit;
          if (hit) hits++;
        });
        g.hidden = q && hits === 0;
        g.open = q ? hits > 0 : initiallyOpen.get(g);
        any = any || hits > 0;
      });
      labels.forEach((l) => (l.hidden = !!q));
      if (empty) empty.hidden = !q || any;
    });
    filter.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        filter.value = "";
        filter.dispatchEvent(new Event("input"));
      }
    });
  }

  /* ---------- Profil menyusi: tashqariga bosilganda yopiladi ---------- */
  document.addEventListener("click", (e) => {
    document.querySelectorAll("details.pz-user[open]").forEach((d) => {
      if (!d.contains(e.target)) d.removeAttribute("open");
    });
  });

  /* ---------- Dashboard: 14 kunlik tushum grafigi (Chart.js, static/js/vendor) ---------- */
  function drawChart() {
    const canvas = document.getElementById("pz-revenue-chart");
    const dataEl = document.getElementById("pz-chart-data");
    if (!canvas || !dataEl || !window.Chart) return;
    const data = JSON.parse(dataEl.textContent);
    const css = getComputedStyle(root);
    const v = (name) => css.getPropertyValue(name).trim();
    const ctx = canvas.getContext("2d");
    const grad = ctx.createLinearGradient(0, 0, 0, canvas.parentElement.clientHeight || 280);
    grad.addColorStop(0, "rgba(255, 93, 41, 0.95)");
    grad.addColorStop(1, "rgba(254, 156, 28, 0.55)");
    const money = (n) => Math.round(n).toLocaleString("ru-RU").replace(/,/g, " ");

    if (canvas._chart) canvas._chart.destroy();
    canvas._chart = new window.Chart(ctx, {
      data: {
        labels: data.labels,
        datasets: [
          {
            type: "bar",
            label: canvas.dataset.l1,
            data: data.revenue,
            backgroundColor: grad,
            borderRadius: 8,
            borderSkipped: false,
            maxBarThickness: 28,
            yAxisID: "y",
          },
          {
            type: "line",
            label: canvas.dataset.l2,
            data: data.orders,
            borderColor: v("--pz-accent-2") || "#FE9C1C",
            backgroundColor: v("--pz-accent-2") || "#FE9C1C",
            borderWidth: 2,
            tension: 0.35,
            pointRadius: 0,
            pointHoverRadius: 4,
            yAxisID: "y1",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: v("--pz-surface-2"),
            titleColor: v("--pz-text"),
            bodyColor: v("--pz-text"),
            borderColor: v("--pz-border"),
            borderWidth: 1,
            padding: 10,
            callbacks: {
              label: (c) => (c.datasetIndex === 0 ? ` ${money(c.parsed.y)} so'm` : ` ${c.parsed.y} ${c.dataset.label.toLowerCase()}`),
            },
          },
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: v("--pz-muted"), font: { family: "Montserrat", size: 11 } }, border: { display: false } },
          y: {
            grid: { color: v("--pz-border") },
            border: { display: false },
            ticks: { color: v("--pz-muted"), font: { family: "Montserrat", size: 11 }, callback: (n) => (n >= 1e6 ? n / 1e6 + "M" : n >= 1e3 ? n / 1e3 + "k" : n) },
          },
          y1: { position: "right", grid: { display: false }, border: { display: false }, ticks: { color: v("--pz-muted"), precision: 0, font: { family: "Montserrat", size: 11 } } },
        },
      },
    });
  }
  window.addEventListener("load", drawChart);
  document.addEventListener("pz:theme", drawChart);
})();
