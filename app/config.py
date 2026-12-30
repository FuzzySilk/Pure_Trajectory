"""Application-local settings. Never expose stored credentials through the API."""
import os
import threading
from pathlib import Path


class Settings:
    def __init__(self, root=None, data_dir=None):
        self.root = Path(root or Path(__file__).resolve().parent.parent)
        self.data_dir = Path(data_dir or os.environ.get("TRAJECTORY_DATA_DIR", self.root / "data"))
        self._lock = threading.Lock()
        self.reload()

    def reload(self):
        values = {}
        path = self.root / ".env"
        if path.exists():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
        self.api_key = os.environ.get("ANTHROPIC_API_KEY", values.get("ANTHROPIC_API_KEY", ""))
        self.brave_key = os.environ.get("BRAVE_SEARCH_API_KEY", values.get("BRAVE_SEARCH_API_KEY", ""))
        self.search_limit = int(os.environ.get("TRAJECTORY_DAILY_SEARCH_LIMIT", values.get("TRAJECTORY_DAILY_SEARCH_LIMIT", "20")))
        self.model = os.environ.get("TRAJECTORY_MODEL", values.get("TRAJECTORY_MODEL", "claude-sonnet-4-6"))
        self.daily_call_limit = int(os.environ.get("TRAJECTORY_DAILY_CALL_LIMIT", values.get("TRAJECTORY_DAILY_CALL_LIMIT", "50")))

    def public(self):
        return {"connected": bool(self.api_key), "provider": "Anthropic", "model": self.model,
                "search_connected": bool(self.brave_key), "search_limit": self.search_limit,
                "daily_call_limit": self.daily_call_limit, "data_directory": str(self.data_dir)}

    def save(self, request):
        with self._lock:
            key = request.api_key.strip() or self.api_key
            if any(c in key for c in "\r\n"):
                raise ValueError("The API key must be a single line.")
            path = self.root / ".env"
            original = path.read_text(encoding="utf-8-sig") if path.exists() else ""
            updates = {"TRAJECTORY_MODEL": request.model, "TRAJECTORY_DAILY_CALL_LIMIT": str(request.daily_call_limit)}
            if request.api_key.strip():
                updates["ANTHROPIC_API_KEY"] = key
            lines = [line for line in original.splitlines()
                     if "=" not in line or line.partition("=")[0].strip() not in updates]
            lines.extend(f"{name}={value}" for name, value in updates.items())
            text = "\n".join(lines) + "\n"
            temporary = self.root / ".env.tmp"
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(self.root / ".env")
            self.api_key, self.model, self.daily_call_limit = key, request.model, request.daily_call_limit
