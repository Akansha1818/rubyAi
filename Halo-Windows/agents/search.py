"""Agent 5 — Search: Triggered when Planner can't generate good steps."""

from backend_client import BackendClient


class SearchAgent:
    """Uses expert knowledge to generate steps for unfamiliar apps/tasks."""

    def __init__(self, backend: BackendClient):
        self.backend = backend

    def search(self, app_name: str, task: str, ui_element_names: list[str]) -> dict:
        """
        Triggered when: Planner returns < 2 steps OR app is unrecognized.
        Returns same format as Planner.
        Output: {"steps": [str], "target_elements": [str]}
        """
        print(f"[search] Searching for '{task}' in '{app_name}'...", flush=True)

        result = self.backend.search_steps(app_name, task, ui_element_names=ui_element_names)
        steps = result.get("steps", [])
        targets = result.get("target_elements", [])

        if steps:
            print(f"[search] Found {len(steps)} steps", flush=True)
        else:
            print(f"[search] No results found", flush=True)

        return {"steps": steps, "target_elements": targets}
