"""Detection pipeline subpackage.

Decomposes the monolithic detect.py into focused modules:
  - constants: State taxonomy, thresholds, Claude prompt
  - frames: Frame extraction (interval-based and fps-based) + scene change detection
  - classify: Claude Vision classification + feedback-driven prompt enhancement
  - assembly: Anchor-based game assembly + orphan detection
  - refinement: Dense boundary refinement, long-game splitting, end extension
  - calibration: Correction stats loading + calibration + adaptive thresholds
  - pipelines: detect_claude_direct, detect_scene_change, detect_game_states orchestrators

Modules are imported on demand to avoid pulling in heavy dependencies
(e.g., anthropic) when only a subset of functionality is needed.
"""
