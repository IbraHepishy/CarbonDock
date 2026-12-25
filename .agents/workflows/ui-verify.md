---
description: Visually inspect CarbonDock's Start Lobby, Basic Autopilot, and Advanced 8-Step Workbench in Light and Dark themes using pyside6-mcp (or offscreen fallback).
---

# /ui-verify

Verify widget trees, runtime Qt warnings, and visual layout across themes and UI modes.

## Steps
1. Ensure temporary captures write to `ui-verify-shots/` (gitignored).
2. **Preferred (`pyside6-mcp` enabled)**:
   - Launch `carbondock` via `pyside6-mcp` (use `Xvfb` on headless Linux).
   - Inspect the live widget tree for descriptive `objectName` attributes on all interactive controls.
   - Capture screenshots for:
     - Start Lobby (Light & Dark) — *(once Phase 2B lands)*
     - Basic Autopilot 3 screens (Light & Dark) — *(once Phase 2B lands)*
     - Advanced 8-Step Workbench key steps including Step 8 + `3Dmol.js` (Light & Dark)
   - Collect stdout/stderr and flag any Qt warnings, Python tracebacks, WebGL/JS console errors, or DBus messages.
3. **Fallback (no `pyside6-mcp` yet)**:
   - Run an offscreen `PySide6` capture script with `QT_QPA_PLATFORM=offscreen` in the `carbondock` Conda env saving PNGs to `ui-verify-shots/`.
4. Check images for clipped labels, overlapping controls, unreadable contrast, missing icons, or collapsed panes.
5. Report pass/fail per screen and theme with concrete fixes for any issues found.
