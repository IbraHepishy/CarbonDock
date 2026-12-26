---
name: parameter-registry
description: >-
  Add, modify, or audit declarative parameters in CarbonDock's central
  PARAMETER_REGISTRY so Basic (Autopilot), Advanced (8-Step Workbench), and
  carbondock-cli stay synchronized with full provenance tracking. Use when
  touching core/params.py, core/autopilot.py, config.py, or step settings UI.
---

# Parameter Registry Playbook

Every configurable scientific or workflow parameter must be defined once in `src/carbondock/core/params.py` so Basic Autopilot, Advanced Workbench, and `carbondock-cli` share identical validation, defaults, and provenance.

## Required `ParameterSpec` Fields
When adding an entry to `PARAMETER_REGISTRY`, supply:
- `key`: dotted namespace (e.g., `"project.ph"`, `"receptor.keep_waters"`, `"docking.exhaustiveness"`).
- `data_type`: `"float" | "int" | "str" | "bool" | "list[str]"`.
- `default_value`: optimal evidence-backed default.
- `unit`: physical unit (`"pH"`, `"Å"`, `"kcal/mol"`, etc.) or `""`.
- `basic_visibility`: `True` only for parameters bench chemists need in Basic Autopilot.
- `advanced_visibility`: `True` for Advanced Workbench inspection/editing.
- `auto_policy`: rule used by `core/autopilot.py` (e.g., `"physiological_ph"`, `"fixed_default"`).
- `validation_rule`: machine-checkable constraint (e.g., `"0.0<=x<=14.0"`, `"enum:AMBER,CHARMM"`).
- `dependencies`: tuple of prerequisite parameter keys.
- `rationale_template`: human-readable template explaining the value (used in `Methods` text and Autopilot summary).
- `source_of_default`: concise scientific/software justification.

## Wiring Steps
1. Add the `ParameterSpec` to `PARAMETER_REGISTRY` in `src/carbondock/core/params.py`.
2. Update `validate_parameter_value()` if introducing a new validation rule syntax.
3. Record resolved values through `ParameterTracker` with valid sources (`"autopilot"`, `"project_default"`, `"user_override"`, `"imported_workflow"`).
4. Persist provenance in `project.parameter_provenance` (`models.py` / `project_io.py` / `project_db.py`) with a safe default for backward compatibility with older manifests.
5. Wire `core/autopilot.py` if any preset (`quick_screen`, `balanced`, `protocol_validated`) alters the default.
6. Expose the control in `gui/step_settings.py` (Advanced) and, if `basic_visibility=True`, the Basic Autopilot panel (Phase 2B).
7. Verify `core/repro.py` auto-generated Methods text reflects important parameter changes.

## Verification
```bash
QT_QPA_PLATFORM=offscreen pytest tests/test_models_storage_cache.py tests/test_config_paths_installer.py -v
```
