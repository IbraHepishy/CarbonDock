---
name: modern-desktop-ui
description: >-
  Apply modern, native, anti-AI-slop scientific desktop UI design principles
  when building or redesigning PySide6 views in CarbonDock. Use when redesigning
  Start Lobby, Basic Autopilot, Advanced 8-Step Workbench, Results Analysis, or
  theme.py QSS stylesheets.
---

# Modern Scientific Desktop UI Skill (Anti-AI-Slop)

Design CarbonDock to feel like a **precision native instrument** (comparable to Linear, VS Code, ChimeraX, and modern Schrödinger Maestro), not a generic web-template dashboard.

## 1. Reject AI-Slop Patterns
- **No** oversized saturated gradient hero banners or decorative fluff that wastes vertical viewport height.
- **No** nested card-inside-card borders (e.g., `QGroupBox` inside rounded `QFrame` with double 16–24 px padding).
- **No** rainbow pill badges on every row or button—reserve color strictly for scientific meaning (`Evidence Consistent`, `Review Required`, `QC Failed`, active selection).
- **No** mixed emoji/unicode arrows (`→`, `▲`, `⚠`) alongside vector SVG icons—use crisp single-weight SVG icons from `gui/icons.py`.
- **No** scattered inline `.setStyleSheet()` overrides or hardcoded hex colors outside `gui/theme.py` and `gui/icons.py`.

## 2. Target Visual Grammar (Light & Dark Parity)
- **Quiet Neutral Chrome + One Purposeful Accent**:
  - Step surfaces subtly using `window_bg` → `subtle_bg` → `surface_bg` with crisp `1px` hairline dividers (`border_soft` / `border`).
  - Keep **one** primary brand accent (`primary` teal) for the main CTA, active tab underline/indicator, and focused input ring.
- **Information Density & Alignment**:
  - Use a disciplined `4px / 8px / 12px / 16px` spacing grid.
  - Keep toolbars compact (`32–40px` height) with icon-first secondary actions and concise verb labels.
  - Use crisp typography hierarchy: `13–14pt` semibold page titles, `10pt` section headers, `9–9.5pt` dense controls/table cells, and right-aligned tabular/monospace numbers for energies (`kcal/mol`), `RMSD (Å)`, `Ki`, `LE/LLE/BEI/SEI`, and `InChIKey`.
- **Clean Layout Anatomy**:
  - Prefer flat hairline `QFrame` separators and subtle active left-border indicators over heavy boxed grids.
  - Give **data tables and the 3Dmol.js viewport** the majority of screen real estate; tuck secondary settings into collapsible inspector drawers.
  - Ensure every interactive widget carries a descriptive `objectName` (e.g., `results_btn_export`, `step3_chk_chain_A`).

## 3. Redesign & Verification Checklist
1. Centralize all new styles inside `src/carbondock/gui/theme.py` using semantic QSS property selectors (`[variant="..."]`, `[surface="..."]`, `[pill="..."]`)—zero inline color strings.
2. Check both **Light** and **Dark** themes for contrast (WCAG AA for body & muted text), crisp active/hover/disabled states, and zero clipped labels at `1280×720` and `1440×900`.
3. Capture and visually inspect screenshots via `/ui-verify` before marking any UI change done.
4. Keep `gui/` free of scientific logic and run `QT_QPA_PLATFORM=offscreen pytest tests/test_gui.py tests/test_phase2b_ui.py -v`.
