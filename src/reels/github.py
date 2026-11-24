"""GitHub REST API: repo metadata, README, latest release. Repos are inspected, never cloned or run."""

import base64

import httpx

# Keeps README summaries well under Haiku's higher-priced long-prompt tier
README_CHAR_LIMIT = 150_000


class NotFound(Exception):
    pass


class GitHub:
    def __init__(self, token: str = ""):
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx.Client(base_url="https://api.github.com", headers=headers, timeout=30, follow_redirects=True)

    def _get(self, path: str, **params) -> dict | list:
        r = self.http.get(path, params=params)
        if r.status_code == 404:
            raise NotFound(path)
        if r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0":
            raise RuntimeError("GitHub rate limit hit; set GITHUB_TOKEN or wait an hour")
        r.raise_for_status()
        return r.json()

    def repo(self, owner: str, name: str) -> dict:
        data = self._get(f"/repos/{owner}/{name}")
        meta = {
            "full_name": data["full_name"],
            "description": data.get("description"),
            "homepage": data.get("homepage") or None,
            "stars": data["stargazers_count"],
            "forks": data["forks_count"],
            "open_issues": data["open_issues_count"],
            "language": data.get("language"),
            "license": (data.get("license") or {}).get("spdx_id"),
            "topics": data.get("topics", []),
            "created_at": data["created_at"],
            "pushed_at": data["pushed_at"],
            "archived": data["archived"],
            "fork": data["fork"],
        }
        try:
            rel = self._get(f"/repos/{data['full_name']}/releases/latest")
            meta["latest_release"] = {"tag": rel["tag_name"], "published_at": rel["published_at"]}
        except NotFound:
            meta["latest_release"] = None
        return meta

    def readme(self, full_name: str) -> str:
        try:
            data = self._get(f"/repos/{full_name}/readme")
        except NotFound:
            return ""
        text = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
        return text[:README_CHAR_LIMIT]

    def search_repo(self, name: str) -> str | None:
        """Best-effort resolution of a bare project name; only accepts an exact repo-name match."""
        data = self._get("/search/repositories", q=f"{name} in:name", sort="stars", per_page=5)
        wanted = name.lower().replace(" ", "-")
        for item in data.get("items", []):
            if item["name"].lower() == wanted:
                return item["full_name"]
        return None
