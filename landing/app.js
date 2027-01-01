/* CarbonDock Landing Page Interactions (vanilla JS, zero build step) */
(() => {
  "use strict";

  const FALLBACK_VERSION = "v1.4.0";
  const REPO_API = "https://api.github.com/repos/IbraHepishy/CarbonDock/releases/latest";
  const root = document.documentElement;
  const sysReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // 1. Theme toggle persisted in localStorage
  const savedTheme = localStorage.getItem("cd-theme");
  const initialTheme = savedTheme || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  root.setAttribute("data-theme", initialTheme);

  let rafId = 0;
  let drawCanvasFrame = null;
  let activeViewKey = "basic-gif";
  let applyThemeAssets = () => {};

  document.getElementById("theme-toggle")?.addEventListener("click", () => {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    localStorage.setItem("cd-theme", next);
    applyThemeAssets();
    if (typeof drawCanvasFrame === "function" && motionPaused) drawCanvasFrame();
  });

  // 2. Pause motion toggle (honors both user clicks and prefers-reduced-motion)
  const savedMotion = localStorage.getItem("cd-reduce-motion");
  let motionPaused = savedMotion !== null ? savedMotion === "1" : sysReduced;
  const motionBtn = document.getElementById("motion-toggle");
  const motionLabel = document.getElementById("motion-label");

  const syncMotionUI = () => {
    root.classList.toggle("reduce-motion", motionPaused);
    if (motionBtn) motionBtn.setAttribute("aria-pressed", String(motionPaused));
    if (motionLabel) motionLabel.textContent = motionPaused ? "Resume motion" : "Pause motion";
    if (motionPaused) {
      document.querySelectorAll(".reveal").forEach((el) => el.classList.add("is-visible"));
    }
  };
  syncMotionUI();

  motionBtn?.addEventListener("click", () => {
    motionPaused = !motionPaused;
    localStorage.setItem("cd-reduce-motion", motionPaused ? "1" : "0");
    syncMotionUI();
    applyThemeAssets();
    if (motionPaused && rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    } else if (!motionPaused && typeof drawCanvasFrame === "function" && !rafId) {
      rafId = requestAnimationFrame(drawCanvasFrame);
    }
  });

  // 3. Clearly visible ambient molecular-graph canvas in hero (hex rings + bonded nodes + pointer proximity)
  const canvas = document.getElementById("mol-canvas");
  if (canvas) {
    const ctx = canvas.getContext("2d");
    const heroSection = canvas.parentElement;
    if (ctx && heroSection) {
      let w = 0;
      let h = 0;
      const pointer = { x: -9999, y: -9999, active: false };

      const nodes = Array.from({ length: 36 }, (_, i) => ({
        x: ((i * 73 + 11) % 100) / 100,
        y: ((i * 41 + 17) % 100) / 100,
        vx: Math.sin(i * 1.9 + 0.4) * 0.00043,
        vy: Math.cos(i * 2.3 + 0.7) * 0.00036,
        r: i % 5 === 0 ? 4.4 : i % 3 === 0 ? 3.5 : 2.8,
        accent: i % 5 === 0,
      }));

      const rings = Array.from({ length: 6 }, (_, i) => ({
        x: (i * 0.19 + 0.09) % 0.94 + 0.03,
        y: ((i * 0.31 + 0.18) % 0.76) + 0.12,
        vx: Math.cos(i * 1.7 + 0.3) * 0.00022,
        vy: Math.sin(i * 2.1 + 0.5) * 0.00018,
        radius: 28 + (i % 3) * 14,
        angle: i * 0.9,
        spin: (i % 2 === 0 ? 1 : -1) * (0.0022 + (i % 3) * 0.0008),
      }));

      const resize = () => {
        const rect = heroSection.getBoundingClientRect();
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        w = rect.width;
        h = rect.height;
        canvas.width = Math.max(1, Math.floor(w * dpr));
        canvas.height = Math.max(1, Math.floor(h * dpr));
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      };

      const drawHexRing = (rx, ry, radius, angle, rgb, alpha) => {
        ctx.save();
        ctx.translate(rx, ry);
        ctx.rotate(angle);
        ctx.strokeStyle = `rgba(${rgb}, ${alpha.toFixed(3)})`;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        for (let k = 0; k < 6; k++) {
          const a = (Math.PI / 3) * k;
          const px = Math.cos(a) * radius;
          const py = Math.sin(a) * radius;
          if (k === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        }
        ctx.closePath();
        ctx.stroke();

        // Inner aromatic double-bond ticks
        ctx.lineWidth = 1.15;
        ctx.strokeStyle = `rgba(${rgb}, ${(alpha * 0.78).toFixed(3)})`;
        const inner = radius * 0.74;
        for (let k = 0; k < 6; k += 2) {
          const a1 = (Math.PI / 3) * k + 0.08;
          const a2 = (Math.PI / 3) * (k + 1) - 0.08;
          ctx.beginPath();
          ctx.moveTo(Math.cos(a1) * inner, Math.sin(a1) * inner);
          ctx.lineTo(Math.cos(a2) * inner, Math.sin(a2) * inner);
          ctx.stroke();
        }
        // Subtle vertex atoms
        ctx.fillStyle = `rgba(${rgb}, ${(alpha * 1.15).toFixed(3)})`;
        for (let k = 0; k < 6; k += 2) {
          const a = (Math.PI / 3) * k;
          ctx.beginPath();
          ctx.arc(Math.cos(a) * radius, Math.sin(a) * radius, 2.2, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      };

      const renderFrame = (advance) => {
        const dark = root.getAttribute("data-theme") === "dark";
        const baseRgb = dark ? "38, 184, 168" : "22, 126, 115";
        const accentRgb = dark ? "94, 234, 212" : "14, 148, 136";
        ctx.clearRect(0, 0, w, h);

        if (advance) {
          for (const rg of rings) {
            rg.x += rg.vx;
            rg.y += rg.vy;
            rg.angle += rg.spin;
            if (rg.x < 0.04 || rg.x > 0.96) rg.vx *= -1;
            if (rg.y < 0.08 || rg.y > 0.92) rg.vy *= -1;
          }
          for (const n of nodes) {
            n.x += n.vx;
            n.y += n.vy;
            if (n.x < 0.02 || n.x > 0.98) n.vx *= -1;
            if (n.y < 0.02 || n.y > 0.98) n.vy *= -1;
          }
        }

        // Draw drifting hexagonal aromatic ring motifs
        for (const rg of rings) {
          drawHexRing(rg.x * w, rg.y * h, rg.radius, rg.angle, baseRgb, dark ? 0.25 : 0.20);
        }

        // Draw bonded molecular network
        const linkDist = Math.min(200, Math.max(125, w * 0.16));
        ctx.lineWidth = 1.25;
        for (let i = 0; i < nodes.length; i++) {
          const ax = nodes[i].x * w;
          const ay = nodes[i].y * h;
          for (let j = i + 1; j < nodes.length; j++) {
            const bx = nodes[j].x * w;
            const by = nodes[j].y * h;
            const d = Math.hypot(ax - bx, ay - by);
            if (d < linkDist) {
              const alpha = (1 - d / linkDist) * (dark ? 0.40 : 0.30);
              ctx.strokeStyle = `rgba(${baseRgb}, ${alpha.toFixed(3)})`;
              ctx.beginPath();
              ctx.moveTo(ax, ay);
              ctx.lineTo(bx, by);
              ctx.stroke();
            }
          }
          // Interactive hover proximity bonds
          if (pointer.active) {
            const dp = Math.hypot(ax - pointer.x, ay - pointer.y);
            if (dp < 175) {
              const alpha = (1 - dp / 175) * (dark ? 0.52 : 0.40);
              ctx.strokeStyle = `rgba(${accentRgb}, ${alpha.toFixed(3)})`;
              ctx.beginPath();
              ctx.moveTo(ax, ay);
              ctx.lineTo(pointer.x, pointer.y);
              ctx.stroke();
            }
          }
        }

        // Draw atom nodes with glowing heteroatom halos
        for (const n of nodes) {
          const ax = n.x * w;
          const ay = n.y * h;
          if (n.accent) {
            ctx.fillStyle = `rgba(${accentRgb}, ${dark ? 0.16 : 0.11})`;
            ctx.beginPath();
            ctx.arc(ax, ay, n.r + 5.5, 0, Math.PI * 2);
            ctx.fill();
            ctx.fillStyle = `rgba(${accentRgb}, ${dark ? 0.68 : 0.58})`;
          } else {
            ctx.fillStyle = `rgba(${baseRgb}, ${dark ? 0.56 : 0.44})`;
          }
          ctx.beginPath();
          ctx.arc(ax, ay, n.r, 0, Math.PI * 2);
          ctx.fill();
        }
      };

      heroSection.addEventListener("pointermove", (ev) => {
        const rect = heroSection.getBoundingClientRect();
        pointer.x = ev.clientX - rect.left;
        pointer.y = ev.clientY - rect.top;
        pointer.active = true;
      });
      heroSection.addEventListener("pointerleave", () => {
        pointer.active = false;
      });

      drawCanvasFrame = () => {
        if (motionPaused) {
          rafId = 0;
          return;
        }
        if (!document.hidden) renderFrame(true);
        rafId = requestAnimationFrame(drawCanvasFrame);
      };

      resize();
      renderFrame(false);
      window.addEventListener("resize", () => {
        resize();
        if (motionPaused) renderFrame(false);
      });
      if (!motionPaused) rafId = requestAnimationFrame(drawCanvasFrame);
      window.addEventListener("beforeunload", () => {
        if (rafId) cancelAnimationFrame(rafId);
      });
    }
  }

  // 4. IntersectionObserver scroll reveals
  const reveals = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && !motionPaused) {
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            io.unobserve(entry.target);
          }
        }
      },
      { threshold: 0.1 }
    );
    reveals.forEach((el) => io.observe(el));
  } else {
    reveals.forEach((el) => el.classList.add("is-visible"));
  }

  // 5. Dual-UI & Analysis Showcase switcher (both walkthrough GIFs + 4 Light/Dark synced views)
  const HERO_IMGS = {
    light: "./assets/workbench_results_3d_2d.png",
    dark: "./assets/workbench_results_3d_2d_dark.png",
  };

  const VIEWS = {
    "basic-gif": {
      imgLight: "./assets/workflow_basic_autopilot.gif",
      imgDark: "./assets/workflow_basic_autopilot.gif",
      staticLight: "./assets/basic_autopilot.png",
      staticDark: "./assets/basic_autopilot_dark.png",
      alt: "Animated walkthrough of CarbonDock Basic Autopilot running the 4ASD VEGFR-2 example",
      winTitle: "Basic Mode — 3-Screen Autopilot Walkthrough",
      tag: "Bench-Chemist Mode",
      heading: "Basic Autopilot Walkthrough",
      desc: "Watch the full 3-screen guided flow from the Start Lobby through receptor loading, pocket detection, Vina docking, and synchronized 3Dmol.js + 2D interaction review.",
      bullets: [
        "Three presets: <code>Quick Screen</code>, <code>Balanced</code>, and <code>Protocol-Validated</code> (unlocks after a passing redock).",
        "Async RCSB CCD co-crystal ligand lookup with automatic pocket centering.",
        "Toggleable 3Dmol.js and 2D interaction diagrams on the results screen.",
      ],
      link: "./docs/interfaces/basic-mode/",
      linkLabel: "Open Basic Mode guide →",
    },
    "advanced-gif": {
      imgLight: "./assets/workflow_advanced_workbench.gif",
      imgDark: "./assets/workflow_advanced_workbench.gif",
      staticLight: "./assets/workbench_results_3d_2d.png",
      staticDark: "./assets/workbench_results_3d_2d_dark.png",
      alt: "Animated walkthrough of the CarbonDock 8-step Advanced Workbench",
      winTitle: "Advanced Mode — 8-Step Workbench Walkthrough",
      tag: "Modeler Mode",
      heading: "Advanced Workbench Walkthrough",
      desc: "Follow the complete 8-step workflow across engine selection, receptor curation, ligand preparation, pocket definition, consensus docking, ADMET, SAR, and reproducible exports.",
      bullets: [
        "Full control over Vina, AutoDock4/4Zn, Smina, GNINA, and receptor/ligand prep.",
        "Persistent 3Dmol.js (top) + context-aware 2D inspector (bottom) across steps.",
        "Seamless Light/Dark themes and per-engine filterable Activity Log drawer.",
      ],
      link: "./docs/interfaces/advanced-mode/",
      linkLabel: "Open Advanced Mode guide →",
    },
    results: {
      imgLight: "./assets/workbench_results_3d_2d.png",
      imgDark: "./assets/workbench_results_3d_2d_dark.png",
      alt: "CarbonDock 4ASD VEGFR-2 results view with Pose Audit, 3Dmol.js pose, and 2D interaction diagram",
      winTitle: "Advanced Workbench — Step 8 Docking & Poses",
      tag: "Pose Inspection",
      heading: "Results & 3D/2D Inspector",
      desc: "Inspect ranked poses across Vina, Smina, GNINA, and AutoDock4/4Zn with live ECR/Mean-Rank/Z-Score switching, synchronized 3Dmol.js scenes, and organic 2D interaction diagrams.",
      bullets: [
        "5-layer Pose Audit badge alongside computational <code>cLE</code>, <code>cLLE</code>, <code>cBEI</code>, <code>cSEI</code>, and <code>Ref RMSD</code>.",
        "PLIP, ProLIF, and Consensus interaction sources beside Poses and 6-Dim Evidence.",
        "Persistent dockable 3D+2D inspector across Right, Left, Bottom, or floating windows.",
      ],
      link: "./docs/interfaces/results-and-viewers/",
      linkLabel: "Open Results & Viewers guide →",
    },
    pocket: {
      imgLight: "./assets/pocket_3d_2d.png",
      imgDark: "./assets/pocket_3d_2d_dark.png",
      alt: "CarbonDock Step 6 Pocket and Search Box with 3D box and 2D pocket diagram",
      winTitle: "Advanced Workbench — Step 6 Pocket & Search Box",
      tag: "Site Definition",
      heading: "Pocket & Search Box",
      desc: "Define reproducible search boxes using co-crystal hetero ligands, consensus cavity detection (pyKVFinder + fpocket), standalone P2Rank, residue picking, or custom coordinates.",
      bullets: [
        "3D wireframe box overlaid on the target protein and extracted co-crystal ligand.",
        "Interactive 2D pocket diagram with draggable residue labels and SVG export.",
        "Feinstein-Brylinski box sizing floor and live residue-distance health checks.",
      ],
      link: "./docs/tutorials/02_advanced_workbench_pockets/",
      linkLabel: "Open Pocket Modes tutorial →",
    },
    admet: {
      imgLight: "./assets/admet_developability.png",
      imgDark: "./assets/admet_developability_dark.png",
      alt: "CarbonDock ADMET and Developability panel with BOILED-Egg and Oral Bioavailability Radar",
      winTitle: "Step 8 — ADMET & Developability",
      tag: "Developability Triage",
      heading: "ADMET & Drug-Likeness",
      desc: "Run deep-learning ADMET-AI predictions (when installed) or the built-in RDKit empirical fallback with full BOILED-Egg, Oral Bioavailability Radar, and medicinal chemistry rules.",
      bullets: [
        "Configurable backend (<code>auto</code>, <code>admet-ai</code>, <code>rdkit</code>), cache, timeout, and risk cutoffs.",
        "Lipinski, Veber, Ghose, Egan, Pfizer 3/75, GSK 4/400, Abbott F, ESOL, PAINS & Brenk.",
        "Zoomable vector SVG charts, editable review notes, and CSV/Excel exports.",
      ],
      link: "./docs/tutorials/04_admet_sar_and_cli/",
      linkLabel: "Open ADMET & SAR tutorial →",
    },
    sar: {
      imgLight: "./assets/sar_medchem_light.png",
      imgDark: "./assets/sar_medchem_dark.png",
      alt: "CarbonDock SAR and MedChem panel with 2x2 SVG charts and IFP matrix",
      winTitle: "Step 8 — SAR & MedChem",
      tag: "Series Analysis",
      heading: "SAR & MedChem Analytics",
      desc: "Analyze congeneric series using 2x2 HiDPI SVG charts, full-series residue interaction fingerprints (IFP), Pareto MPO, activity cliffs, R-group tables, and imported assays.",
      bullets: [
        "Import experimental IC<sub>50</sub>/K<sub>i</sub> tables to compute <code>eLE</code> and <code>eLLE</code> separately.",
        "Residue IFP matrix spans the entire docked series with live filtering.",
        "Native Light and Pine-Emerald Dark themes backed by bundled IBM Plex fonts.",
      ],
      link: "./docs/tutorials/03_consensus_and_selectivity/",
      linkLabel: "Open Consensus & Selectivity tutorial →",
    },
  };

  const resolveViewImg = (v) => {
    const dark = root.getAttribute("data-theme") === "dark";
    if (motionPaused && v.staticLight && v.staticDark) {
      return dark ? v.staticDark : v.staticLight;
    }
    return dark ? v.imgDark : v.imgLight;
  };

  const tabBtns = Array.from(document.querySelectorAll("[data-view]"));
  const indicator = document.getElementById("ui-tab-indicator");
  const moveIndicator = (btn) => {
    if (!indicator || !btn) return;
    indicator.style.width = `${btn.offsetWidth}px`;
    indicator.style.transform = `translateX(${btn.offsetLeft - 4.5}px)`;
  };

  const showView = (key, instant = false) => {
    const v = VIEWS[key];
    if (!v) return;
    activeViewKey = key;
    tabBtns.forEach((b) => {
      const active = b.dataset.view === key;
      b.classList.toggle("is-active", active);
      b.setAttribute("aria-selected", String(active));
      if (active) moveIndicator(b);
    });
    const src = resolveViewImg(v);
    const img = document.getElementById("showcase-img");
    const trigger = document.getElementById("showcase-lightbox-trigger");
    if (img) {
      if (instant || motionPaused) {
        img.src = src;
        img.alt = v.alt;
        img.style.opacity = "1";
      } else {
        img.style.opacity = "0";
        window.setTimeout(() => {
          img.src = src;
          img.alt = v.alt;
          img.style.opacity = "1";
        }, 120);
      }
    }
    if (trigger) {
      trigger.setAttribute("data-lightbox", src);
      trigger.setAttribute("data-caption", v.winTitle);
    }
    document.getElementById("showcase-win-title").textContent = v.winTitle;
    document.getElementById("showcase-tag").textContent = v.tag;
    document.getElementById("showcase-heading").textContent = v.heading;
    document.getElementById("showcase-desc").textContent = v.desc;
    document.getElementById("showcase-bullets").innerHTML = v.bullets.map((item) => `<li>${item}</li>`).join("");
    const link = document.getElementById("showcase-link");
    link.href = v.link;
    link.textContent = v.linkLabel;
  };

  applyThemeAssets = () => {
    const dark = root.getAttribute("data-theme") === "dark";
    const heroSrc = dark ? HERO_IMGS.dark : HERO_IMGS.light;
    const heroImg = document.getElementById("hero-img");
    const heroTrigger = document.getElementById("hero-lightbox-trigger");
    if (heroImg && heroImg.getAttribute("src") !== heroSrc) heroImg.src = heroSrc;
    if (heroTrigger) heroTrigger.setAttribute("data-lightbox", heroSrc);
    showView(activeViewKey, true);
  };

  tabBtns.forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
  window.addEventListener("resize", () => moveIndicator(document.querySelector("[data-view].is-active")));
  applyThemeAssets();
  window.requestAnimationFrame(() => moveIndicator(document.querySelector("[data-view].is-active")));

  // 6. Benchmark switcher (exact v1.4.0 numbers)
  const BENCH_DATA = {
    all: {
      headers: ["Engine", "n", "Top-1 ≤ 2 Å", "Best-of-N ≤ 2 Å", "Median RMSD (IQR)", "PoseBusters", "Strain", "Mean Time"],
      rows: [
        ["AutoDock Vina", "15", "80.0%", "93.3%", "0.85 (0.95) Å", "15/15", "8.9 kcal/mol", "81.3 s"],
        ["Smina (vinardo)", "15", "73.3%", "100.0%", "0.85 (2.09) Å", "15/15", "9.2 kcal/mol", "99.7 s"],
        ["GNINA (fast)", "15", "86.7%", "93.3%", "0.91 (0.83) Å", "15/15", "8.4 kcal/mol", "74.0 s"],
        ["AutoDock4", "13", "69.2%", "92.3%", "1.21 (1.99) Å", "13/13", "9.2 kcal/mol", "246.5 s"],
        ["AutoDock4Zn", "2", "50.0%", "100.0%", "3.28 (1.76) Å", "2/2", "14.2 kcal/mol", "202.1 s"],
        ["Consensus ECR", "15", "80.0%", "100.0%", "0.85 (0.90) Å", "15/15", "9.0 kcal/mol", "500.4 s"],
        ["Tier-Higher (CNN + Refine)", "15", "93.3%", "100.0%", "0.78 (0.73) Å", "15/15", "3.2 kcal/mol", "514.9 s", true],
      ],
    },
    pre2021: {
      headers: ["Engine", "n", "Top-1 ≤ 2 Å", "Success", "Median RMSD"],
      rows: [
        ["AutoDock Vina", "11", "9/11", "81.8%", "0.81 Å"],
        ["Smina (vinardo)", "11", "9/11", "81.8%", "0.74 Å"],
        ["GNINA (fast)", "11", "11/11", "100.0%", "0.90 Å"],
        ["AutoDock4", "11", "7/11", "63.6%", "1.18 Å"],
        ["Consensus ECR", "11", "10/11", "90.9%", "0.81 Å"],
        ["Tier-Higher (CNN + Refine)", "11", "11/11", "100.0%", "0.78 Å", true],
      ],
    },
    holdout: {
      headers: ["Engine", "n", "Top-1 ≤ 2 Å", "Success", "Median RMSD"],
      rows: [
        ["AutoDock Vina", "4", "3/4", "75.0%", "1.29 Å"],
        ["Smina (vinardo)", "4", "2/4", "50.0%", "2.76 Å"],
        ["GNINA (fast)", "4", "2/4", "50.0%", "2.92 Å"],
        ["AutoDock4", "2", "2/2", "100.0%", "1.39 Å"],
        ["AutoDock4Zn", "2", "1/2", "50.0%", "3.28 Å"],
        ["Consensus ECR", "4", "2/4", "50.0%", "2.92 Å"],
        ["Tier-Higher (CNN + Refine)", "4", "3/4", "75.0%", "1.07 Å", true],
      ],
    },
  };

  const renderBench = (key) => {
    const d = BENCH_DATA[key];
    if (!d) return;
    document.getElementById("bench-thead").innerHTML = `<tr>${d.headers
      .map((h, i) => `<th class="${i === 0 ? "" : "num"}">${h}</th>`)
      .join("")}</tr>`;
    document.getElementById("bench-tbody").innerHTML = d.rows
      .map((row) => {
        const hi = row.length > d.headers.length && row[row.length - 1];
        const cells = row.slice(0, d.headers.length);
        return `<tr class="${hi ? "is-highlight" : ""}">${cells
          .map((c, i) => `<td class="${i === 0 ? "" : "num"}">${i === 0 ? `<strong>${c}</strong>` : c}</td>`)
          .join("")}</tr>`;
      })
      .join("");
  };

  document.querySelectorAll("[data-bench]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-bench]").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-selected", String(active));
      });
      renderBench(btn.dataset.bench);
    });
  });
  renderBench("all");

  // 7. OS Install tabs + clipboard copy helper
  const bindCopy = (btnId, labelId, sourceId, idleText, doneText) => {
    const btn = document.getElementById(btnId);
    const lbl = document.getElementById(labelId);
    if (!btn || !lbl) return;
    btn.addEventListener("click", async () => {
      const text = document.getElementById(sourceId)?.textContent || "";
      try {
        await navigator.clipboard.writeText(text);
        btn.classList.add("is-copied");
        lbl.textContent = doneText;
        window.setTimeout(() => {
          btn.classList.remove("is-copied");
          lbl.textContent = idleText;
        }, 1600);
      } catch (_err) {
        lbl.textContent = "Select";
      }
    });
  };

  const INSTALL = {
    linux: {
      note: "Includes Vina, AutoDock4, AutoGrid4, fpocket, and PyMOL. Add GNINA, Smina, PoseBusters, or ProLIF from Environment.",
      code: `git clone https://github.com/IbraHepishy/CarbonDock.git && cd CarbonDock
micromamba env create -f environment-linux-macos.yml
micromamba activate carbondock && carbondock`,
    },
    windows: {
      note: "Native .exe installers bundle Vina 1.2.7. From source, install vina.exe and the private WSL2 GNINA/fpocket runtime.",
      code: `git clone https://github.com/IbraHepishy/CarbonDock.git && cd CarbonDock
micromamba env create -f environment.yml
micromamba activate carbondock
carbondock-cli install-tool vina && carbondock`,
    },
    macos: {
      note: "Includes Vina, AutoDock4, AutoGrid4, fpocket, and PyMOL. GNINA has no native macOS binary.",
      code: `git clone https://github.com/IbraHepishy/CarbonDock.git && cd CarbonDock
micromamba env create -f environment-linux-macos.yml
micromamba activate carbondock && carbondock`,
    },
  };

  const renderInstall = (osKey) => {
    const info = INSTALL[osKey];
    if (!info) return;
    document.getElementById("install-note").textContent = info.note;
    document.getElementById("install-code").textContent = info.code;
  };

  document.querySelectorAll("[data-os]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-os]").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-selected", String(active));
      });
      renderInstall(btn.dataset.os);
    });
  });
  renderInstall("linux");
  bindCopy("copy-install-btn", "copy-install-label", "install-code", "Copy", "Copied");
  bindCopy("copy-bib-btn", "copy-bib-label", "bibtex-code", "Copy BibTeX", "Copied");

  // 8. Lightbox modal
  const lightbox = document.getElementById("lightbox");
  const lbImg = document.getElementById("lightbox-img");
  const lbCap = document.getElementById("lightbox-caption");

  const openLightbox = (src, caption) => {
    if (!lightbox || !lbImg || !lbCap) return;
    lbImg.src = src;
    lbCap.textContent = caption || "";
    lightbox.hidden = false;
  };
  const closeLightbox = () => {
    if (!lightbox) return;
    lightbox.hidden = true;
    if (lbImg) lbImg.src = "";
  };

  document.querySelectorAll("[data-lightbox]").forEach((el) => {
    el.addEventListener("click", () => openLightbox(el.getAttribute("data-lightbox"), el.getAttribute("data-caption")));
    el.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        openLightbox(el.getAttribute("data-lightbox"), el.getAttribute("data-caption"));
      }
    });
  });
  document.getElementById("lightbox-close")?.addEventListener("click", closeLightbox);
  document.getElementById("lightbox-backdrop")?.addEventListener("click", closeLightbox);
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && lightbox && !lightbox.hidden) closeLightbox();
  });

  // 9. Live GitHub release version fetcher (falls back cleanly to v1.4.0)
  fetch(REPO_API, { headers: { Accept: "application/vnd.github+json" } })
    .then((res) => (res.ok ? res.json() : null))
    .then((data) => {
      const tag = data && typeof data.tag_name === "string" ? data.tag_name : FALLBACK_VERSION;
      const url = data && typeof data.html_url === "string" ? data.html_url : "https://github.com/IbraHepishy/CarbonDock/releases/latest";
      const navVer = document.getElementById("nav-release-version");
      const navLink = document.getElementById("nav-release-link");
      const heroVer = document.getElementById("hero-dl-ver");
      const heroLink = document.getElementById("hero-dl-link");
      if (navVer) navVer.textContent = tag;
      if (navLink) navLink.href = url;
      if (heroVer) heroVer.textContent = tag;
      if (heroLink) heroLink.href = url;
    })
    .catch(() => {});
})();
