
from memory import MemoryStore
from backend_client import BackendClient

class PlannerAgent:

    def __init__(self, backend: BackendClient, memory: MemoryStore):
        self.backend = backend
        self.memory = memory

    def plan(self, app_name: str, task: str, ui_element_names: list[str],
             current_url: str = "", page_title: str = "",
             web_context: str = "") -> dict:
        if not web_context:
            template = self.memory.get_task_template(app_name, task)
            if template and template.get("success_rate", 0) > 0.8:
                steps = template.get("steps", [])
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

        failures = self.memory.get_known_failures(app_name)
        task_with_hints = task
        if failures:
            hints = [f"Before '{f['element']}': {f.get('fix', f['reason'])}" for f in failures[:3] if f.get("fix") or f.get("reason")]
            if hints:
                task_with_hints = task + " Known issues: " + "; ".join(hints)

        source_tag = "api+web" if web_context else "api"
        print(f"[planner] Calling API for '{task}' (source: {source_tag})...", flush=True)
        result = self.backend.search_steps(
            app_name, task_with_hints,
            ui_element_names=ui_element_names,
            current_url=current_url,
            page_title=page_title,
            web_context=web_context,
        )

        steps = result.get("steps", [])
        targets = result.get("target_elements", [])

        valid_steps = [s for s in steps if s and not s.lower().startswith("the user")]
        valid_targets = targets[:len(valid_steps)]

        return {"steps": valid_steps, "target_elements": valid_targets, "source": source_tag}
