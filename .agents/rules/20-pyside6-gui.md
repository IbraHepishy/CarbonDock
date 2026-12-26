---
trigger: glob
globs: "src/carbondock/gui/**"
---

# PySide6 GUI & Dual-UI Rules

- **Code-First Modular Widgets & Theme Tokens**: Build pure-Python PySide6 panels styled exclusively via centralized QSS design tokens and property selectors in `gui/theme.py` (`get_palette(...)`, e.g., `surface_bg`). Never hardcode inline hex colors outside `theme.py`/`icons.py` and avoid proliferating inline `.setStyleSheet()` calls; maintain Light & Dark theme parity. Avoid `.ui` files for dynamic Basic/Advanced panels.
- **Modern Native Craft (Anti-AI-Slop)**: Follow the `modern-desktop-ui` skill—restrained neutral chrome with hairline dividers, one primary accent color, disciplined 4/8px spacing grid, flat uncluttered layouts (no giant gradient hero banners or nested card-inside-card boxes), consistent SVG icons from `gui/icons.py` (no emoji/unicode arrow clutter), and right-aligned tabular numeric formatting for scientific metrics.
- **Descriptive `objectName` Requirement**: Assign a unique, descriptive `objectName` to every interactive widget (e.g., `header_mode_toggle`, `lobby_btn_new_project`, `step3_btn_fetch_pdb`, `basic_preset_selector`) so `pyside6-mcp` and `pytest-qt` can target widgets deterministically.
- **Zero Scientific Algorithms in `gui/`**: Keep chemistry, docking, scoring, consensus, and auditing outside `gui/`. Delegate work through service APIs and `gui/workers.py` with cancellation and progress reporting.
- **Qt Signal Typing Safety**: Never pass Python `Enum` instances inside `Signal(list)` (prevents Qt string coercion bugs). Emit typed dataclasses, primitives, or explicit string values.
- **Offline Embedded `3Dmol.js` (`gui/viewer_3d.py`)**:
  - Load bundled `src/carbondock/data/3Dmol-min.js` via `<script src="3Dmol-min.js">` and `QUrl.fromLocalFile` `baseUrl`—never inline the >600 KB script into a `data:` URL (Chromium 2 MB limit).
  - Use ABI-safe `_load_qwebengineview_cls()` import probing and preserve clean fallback behavior for `QT_QPA_PLATFORM=offscreen` and standalone `Open 3D in Browser`.
  - Keep the 3D viewer always visible in Advanced Mode (Step 8) and toggleable in Basic (Autopilot) Mode.
- **Preferences vs. Project State**: Store only UI preferences and global defaults in `QSettings` / `config.json`. Scientific run parameters always live in `<project>.cdock` / `project.carbondock.json` (`parameter_provenance`) so global defaults never silently overwrite project settings.
- **Visual Verification**: Verify GUI changes using `/ui-verify` across Start Lobby / Basic Autopilot / Advanced Workbench in both Light and Dark themes.
