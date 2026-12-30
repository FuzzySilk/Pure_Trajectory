"""Brave Web Search. Provider results are short-lived and never part of the export."""
import html
import threading
import time
from collections import OrderedDict
from urllib.parse import urlsplit

import httpx

from .engine import EngineError
from .storage import now, uid
from .operations import reservations


class DailySearchLimit(EngineError):
    pass


def public_url(value):
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() or ord(c) < 32 or c == "\\" for c in value):
        return False
    try:
        parts = urlsplit(value)
        return bool(parts.scheme in ("https", "http") and parts.hostname and parts.username is None
                    and parts.password is None and "." in parts.hostname and parts.port in (None, 80, 443))
    except ValueError:
        return False


def clean_text(value, limit):
    return " ".join(html.unescape(value).split())[:limit] if isinstance(value, str) else ""


def brave_search(key, query):
    if not key:
        raise EngineError("Add BRAVE_SEARCH_API_KEY to the local .env file and restart Pure Trajectory.", 422)
    if not query or len(query) > 240 or len(query.split()) > 75:
        raise EngineError("Search needs a query of up to 240 characters and 75 words.", 422)
    try:
        response = httpx.get("https://api.search.brave.com/res/v1/web/search",
                             headers={"X-Subscription-Token": key, "Accept": "application/json"},
                             params={"q": query, "count": 5, "result_filter": "web",
                                     "text_decorations": "false", "safesearch": "moderate"},
                             follow_redirects=False, timeout=httpx.Timeout(20, connect=5))
        if response.status_code != 200:
            code = response.status_code
            reason = {401: "Check the search key.", 403: "Check access to Web Search.",
                      429: "The search rate or quota limit was reached."}.get(code, "Check the search connection.")
            raise EngineError(f"Brave Search returned HTTP {code}. {reason}")
        data = response.json()
        if not isinstance(data, dict) or not ("web" in data or "query" in data):
            raise ValueError()
        rows = (data.get("web") or {}).get("results", [])
        if not isinstance(rows, list):
            raise ValueError()
        results = []
        seen = set()
        for row in rows[:5]:
            if not isinstance(row, dict):
                continue
            url = row.get("url")
            if not public_url(url) or url in seen:
                continue
            seen.add(url)
            results.append({"url": url, "title": clean_text(row.get("title"), 240) or urlsplit(url).hostname,
                            "description": clean_text(row.get("description"), 600)})
        return results
    except (httpx.HTTPError, ValueError, AttributeError, TypeError, UnicodeError):
        raise EngineError("Brave Search could not return a readable response. Check the connection and retry.") from None


class Research:
    def __init__(self, settings):
        self.settings = settings
        self._cache = OrderedDict()
        self._lock = threading.Lock()

    @property
    def available(self):
        return bool(self.settings and self.settings.brave_key)

    def reserve(self, conn, run, action_id):
        if not self.available:
            raise EngineError("Brave Search is not configured.", 422)
        stamp = now()
        calls = reservations(conn, stamp[:10], "search")
        if calls >= self.settings.search_limit:
            raise DailySearchLimit("Daily Brave Search limit reached.")
        conn.execute("INSERT INTO search_calls VALUES(?,?,?,?,?)",
                     (uid("search"), run["trajectory_id"], run["id"], action_id, stamp))

    def remember(self, tid, aid, results):
        with self._lock:
            self._cache[(tid, aid)] = (time.monotonic() + 900, results)
            if len(self._cache) > 32:
                self._cache.popitem(last=False)

    def get(self, tid, aid):
        with self._lock:
            self._prune()
            match = self._cache.get((tid, aid))
            if match is None:
                raise EngineError("This search preview expired. Add a new search to refresh the results.", 410)
            return match[1]

    def _prune(self):
        for key, (deadline, _) in list(self._cache.items()):
            if time.monotonic() >= deadline:
                del self._cache[key]

    def clear(self):
        with self._lock:
            self._cache.clear()

    def prune(self, tid=None):
        with self._lock:
            self._prune()
            for key in list(self._cache):
                if key[0] == tid:
                    del self._cache[key]
