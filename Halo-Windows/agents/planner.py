"""Agent 1 — Planner: Generates structured step-by-step plans."""

from memory import MemoryStore
from backend_client import BackendClient


class PlannerAgent:
    """Takes a voice command + app context, returns structured steps."""

    def __init__(self, backend: BackendClient, memory: MemoryStore):
        self.backend = backend
        self.memory = memory

    def plan(self, app_name: str, task: str, ui_element_names: list[str]) -> dict:
        """
        Input:  app_name, task description, list of visible UI elements
        Output: {"steps": [str], "target_elements": [str], "source": "cache"|"api"}
        """
        # Check memory for cached template first
        template = self.memory.get_task_template(app_name, task)
        if template and template.get("success_rate", 0) > 0.8:
            steps = template.get("steps", [])
            # Normalize — steps might be dicts or strings
            clean_steps = []
            clean_targets = []
            for s in steps:
                if isinstance(s, dict):
                    clean_steps.append(s.get("instruction", str(s)))
                    clean_targets.append(s.get("target_element", ""))
                else:
                    clean_steps.append(str(s))
                    clean_targets.append("")
            print(f"[planner] Using cached template (success={template['success_rate']:.0%})", flush=True)
            return {"steps": clean_steps, "target_elements": clean_targets, "source": "cache"}

        # Add known failure hints to improve planning
        failures = self.memory.get_known_failures(app_name)
        task_with_hints = task
        if failures:
            hints = [f"Before '{f['element']}': {f.get('fix', f['reason'])}" for f in failures[:3] if f.get("fix") or f.get("reason")]
            if hints:
                task_with_hints = task + " Known issues: " + "; ".join(hints)

        # Call API
        print(f"[planner] Calling API for '{task}'...", flush=True)
        result = self.backend.search_steps(app_name, task_with_hints, ui_element_names=ui_element_names)

        steps = result.get("steps", [])
        targets = result.get("target_elements", [])

        # Validate — reject narration
        valid_steps = [s for s in steps if s and not s.lower().startswith("the user")]
        valid_targets = targets[:len(valid_steps)]

        return {"steps": valid_steps, "target_elements": valid_targets, "source": "api"}
