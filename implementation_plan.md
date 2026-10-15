# Implementation Plan: Touchscreen UI Single Responsibility Principle (SRP) Refactoring

## Context & Objectives
Address architectural violations of the Single Responsibility Principle (SRP) in `pi4b/touchscreen/static/index.html`. The monolithic HTML file previously combined DOM structuring, inline styling (~408 inline style attributes), zombie backward-compatibility markup, and multiple application subviews in a single 1,100+ line file.

## Scope Containment
- **Target Files**:
  - `pi4b/touchscreen/static/index.html` (DOM structure & cleanup)
  - `pi4b/touchscreen/static/styles.css` (Style extraction & semantic component classes)
  - `pi4b/touchscreen/static/js/ui.js` (Dead query cleanup & DOM update integrity)
  - `pi4b/touchscreen/static/js/app.js` (Dead event listener removal)
- **Out of Scope**:
  - Robot backend daemon (`pi4b/daemon/`)
  - Motion / Choreography engines
  - Hardware locks, serial protocols, or network configuration files

---

## Phase 1: Zombie Element Cleanup & Stylesheet Separation
1. **Zombie DOM & Dead Code Removal**:
   - Remove `<div class="left-rail">` compatibility block and dead button hooks (`#railBtnGantry`, `#railBtnControls`, `#railBtnApps`, `#railBtnPower`) from `index.html`.
   - Remove dead `<div id="appsGridContainer">` compatibility container from `index.html`.
   - Remove dead rail button queries from `switchTab()` in `ui.js`.
   - Eliminate redundant legacy carousel generation loop in `renderApps()` in `ui.js` to conserve CPU cycles on Pi 4B.
   - Clean up dead telemetry LED queries (`railVoskDot`, `railVoskLabel`) in `ui.js`.
   - Remove dead rail button event listeners from `app.js`.

2. **Inline Stylesheet Extraction**:
   - Extract all inline `style="..."` attributes (~408 occurrences across Top Bar, Gantry, Teleop, App Carousel, Clacker, Studio, Beat Bandit, Listener, Backend/Power, AI Director Modal, and Quick Controls Drawer) into semantic CSS classes in `styles.css`.
   - Establish dedicated component classes for each subview with consistent nomenclature.
   - Maintain zero behavioral breakage: dynamic inline styles set programmatically by `ui.js` (`style.display = 'flex'/'none'`, `style.left`, `style.width`) maintain higher specificity over class rules.
   - Bump asset cache buster to `v=4.0` in `index.html` (`styles.css?v=4.0`, `app.js?v=4.0`).

---

## Phase 2: Modular Subview Partial Decomposition
1. **Subviews Decomposition**:
   - Decompose monolithic subview containers inside `#panelApps` and `#panelPower` into discrete, reusable HTML partial components or templates.
   - Establish a clean, minimal `index.html` serving solely as the application shell and mounting container.
   - Preserve all existing DOM element IDs to maintain strict contract compliance with `ui.js` and `app.js`.

---

## Quality Gate & Verification Criteria
- **Zero Style Attributes**: Verify `index.html` contains 0 instances of `style=`.
- **HTML Tree Integrity**: Run automated tag validation to guarantee balanced opening/closing tags.
- **Syntax Validation**: Run `node -c` on all modified JavaScript files (`app.js`, `ui.js`) to ensure zero syntax or parser errors.
- **DOM ID Contract Continuity**: Verify all `getElementById` references in `ui.js` and `app.js` match static IDs in HTML or dynamic component definitions.
- **Hardware & Fail-Fast Safety**: Adhere strictly to existing project rules (no swallowed exceptions, no hardcoded ticks, fail-fast schema adherence).
