
from backend_client import BackendClient

class SearchAgent:

    def __init__(self, backend: BackendClient):
        self.backend = backend

    def search(self, app_name: str, task: str, ui_element_names: list[str]) -> dict:
        print(f"[search] Searching for '{task}' in '{app_name}'...", flush=True)

        result = self.backend.search_steps(app_name, task, ui_element_names=ui_element_names)
        steps = result.get("steps", [])
        targets = result.get("target_elements", [])

        if steps:
            print(f"[search] Found {len(steps)} steps", flush=True)
        else:
            print(f"[search] No results found", flush=True)

        return {"steps": steps, "target_elements": targets}
