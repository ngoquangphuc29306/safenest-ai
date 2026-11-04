"""Phase 1E wrapper using isolated artifacts and the bounded Lite runner."""

from scripts import gemini_semantic_lite_phase1c as runner

runner.PREFIX = "planner_v2_lite_phase1e"


if __name__ == "__main__":
    runner.main()
