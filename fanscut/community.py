"""Community catalogue: an index of cut repos, install by repo URL, pull updates. FansCut has no
cuts of its own: every one it offers comes from this list.

The index (index.json in the fanscut-community repo) only links to repos:

    {"schema": 1, "cuts": [{
        "name": "Both Tides", "repo": "https://github.com/somebody/both-tides",
        "kind": "merge", "category": "Fantasy", "tagline": "Three films as one",
        "sources": [{"tmdb": 901, "title": "Tide Pool", "edition": "Extended"},
                    {"tmdb": 902, "title": "Tide Pool Two", "optional": true}],
        "variants": ["Book cut", "Long cut"],
        "poster": "https://…/poster.jpg"}],
     "joined": [{"file": "joined/tides.json", "about": "Both films with an intermission."}]}

It stores no media. A cut repo holds fanscut.json (a schema-2 timeline) at
its root; installing fetches it at a pinned commit and records the SHA so a
later update can tell whether anything changed.

A repo can hold more cuts that go with it, such as a trailer, a song or a short. Each is a cut
file of its own, cuts/<name>.cut.json, whose `type` says what it is; fanscut.json lists
them under `extras`. They are offered on the page of the main cut and never added unasked.
An optional TV listing in tv/episodes.json offers episodes as independent cuts.

`joined` are movies that play whole films or episodes one after the other (virtual/readymade.py).
Each is one small cut file next to the list.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse, urlsplit

import requests
from marcarr.common.clients import read_capped as _read_capped
from marcarr.common.errors import AppError, ClientError, NotFoundError

from .catalogues.http import CachedHttp
from .library import known

REPO_RE = re.compile(r"^https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)"
                     r"(?:\.git)?/?$")
MAIN = "fanscut.json"  # the main cut of a repo
MAX_INDEX = 2_000_000
MAX_RECIPE = 2_000_000
MAX_POSTER = 10_000_000
MAX_CUTS = 2_000
MAX_JOINED = 50
JOINED_RE = re.compile(r"joined/([a-z0-9][a-z0-9-]{0,39})\.json")
# Hosts that may see the GitHub token. Anything else (a cut's poster URL) gets no auth.
TOKEN_HOSTS = {"api.github.com", "raw.githubusercontent.com"}
KINDS = {"merge", "supercut", "order", "canon", "character", "chronological", "cut"}


class CommunityError(AppError):
    pass


@dataclass
class Repo:
    owner: str
    name: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def url(self) -> str:
        return f"https://github.com/{self.slug}"


def parse_repo(url: str) -> Repo:
    m = REPO_RE.match((url or "").strip())
    if not m:
        raise CommunityError("want a GitHub repo URL like https://github.com/owner/repo")
    return Repo(m.group(1), m.group(2))


def read_cut(raw: bytes, repo: Repo, path: str, fill: Callable[[Any], Any], *,
             collection: dict[str, Any] | None = None) -> dict[str, Any]:
    """The repo's listing decides which files are episodes and which are extras."""
    from . import tvcollection
    from .timeline import recipe

    try:
        doc = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise CommunityError(f"{path} is not valid JSON") from exc
    clean = recipe.validate(fill(doc))
    clean.pop("extra_of", None)
    if path == MAIN:
        return clean
    clean.pop("extras", None)
    clean.pop("collection", None)
    if tvcollection.PATH_RE.fullmatch(path):
        row = tvcollection.entry(collection, path)
        if clean["series"].get("tvdb_id") != row["tvdb_id"]:
            raise CommunityError(f"{path}: TVDB id differs from the listing")
        if (recipe.cut_type(clean) != "movie" or len(clean["parts"]) != 1
                or not clean["parts"][0]["segments"]
                or any(s.get("kind") == "movie" for s in clean["sources"].values())):
            raise CommunityError(f"{path}: expected a single part using TV episodes")
        clean.pop("poster", None)
        if row["poster"]:
            clean["poster"] = row["poster"]
    elif recipe.EXTRA_RE.fullmatch(path):
        clean["extra_of"] = repo.slug
    else:
        raise CommunityError("want a file like cuts/first-song.cut.json")
    return clean


def _text(v: Any, limit: int) -> str:
    if not isinstance(v, str) or any(ord(c) < 32 for c in v) or len(v) > limit:
        raise CommunityError("index: bad text field")
    return v.strip()


def _https(v: Any) -> str:
    url = _text(v, 500)
    if urlparse(url).scheme != "https":
        raise CommunityError("index: only https URLs")
    return url


def local_index_path(url: str) -> Path | None:
    """The file behind a local index_url ("C:\\x\\index.json", "/x/index.json" or
    "file:///x/index.json"); None for a web address."""
    if url.startswith("file://"):
        from urllib.parse import unquote, urlsplit
        from urllib.request import url2pathname

        return Path(url2pathname(unquote(urlsplit(url).path)))
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", url):
        return None
    return Path(url).expanduser()


def listed(index_url: str, http: CachedHttp, name: str = "", ttl: float = 600) -> Any:
    """The list, or a file next to it, as JSON. `ttl`: seconds until it is asked for again; what
    was read last stays when nobody answers."""
    local = local_index_path(index_url)
    if local is None:
        return http.request("GET", urljoin(index_url, name), ttl=ttl, transform=_fits)
    file = local.parent / name if name else local  # a draft on disk
    if file.stat().st_size > MAX_INDEX:
        raise CommunityError(f"{file.name} is too large")
    return json.loads(file.read_text(encoding="utf-8"))


def _fits(doc: Any) -> Any:
    if len(json.dumps(doc)) > MAX_INDEX:
        raise ClientError("the file is too large")
    return doc


def stars_url(index_url: str) -> str | None:
    """Where the stars of the listed cuts are counted: on the `stars` branch of the list's own
    GitHub repository. None for a list that is somewhere else."""
    m = re.fullmatch(r"https://raw\.githubusercontent\.com/([\w.-]+/[\w.-]+)/[^/]+/index\.json",
                     index_url)
    return f"https://raw.githubusercontent.com/{m[1]}/stars/stars.json" if m else None


def validate_stars(doc: Any) -> dict[str, int]:
    """{"owner/repo" in lower case: stars}; anything else in the file is left out."""
    counts = doc.get("stars") if isinstance(doc, dict) else None
    return {slug.lower(): n for slug, n in (counts if isinstance(counts, dict) else {}).items()
            if isinstance(n, int) and not isinstance(n, bool) and n > 0}


def validate_index(doc: Any) -> list[dict[str, Any]]:
    """Clean index entries; a bad entry is dropped, not fatal (one typo can't hide the rest)."""
    if not isinstance(doc, dict) or doc.get("schema") != 1 or not isinstance(doc.get("cuts"), list):
        raise CommunityError("index.json: want {\"schema\": 1, \"cuts\": [...]}")
    out = []
    for raw in doc["cuts"][:MAX_CUTS]:
        try:
            out.append(_entry(raw))
        except (CommunityError, TypeError, ValueError):
            continue
    return out


def validate_joined(doc: Any) -> list[dict[str, str]]:
    """The joined movies of the list: {"id", "file", "about"} each. A bad entry is dropped."""
    out = []
    listed_here = doc.get("joined")
    for raw in (listed_here if isinstance(listed_here, list) else [])[:MAX_JOINED]:
        try:
            m = JOINED_RE.fullmatch(raw["file"])
            if m:
                out.append({"id": m[1], "file": m[0], "about": _text(raw.get("about", ""), 200)})
        except (CommunityError, KeyError, TypeError):
            continue
    return out


def _entry(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CommunityError("entry")
    repo = parse_repo(raw.get("repo", ""))
    sources = []
    for s in raw.get("sources", [])[:200]:
        if not isinstance(s, dict):
            raise CommunityError("source")
        ids = {k: s[k] for k in ("tmdb", "tvdb") if isinstance(s.get(k), int)
               and not isinstance(s.get(k), bool) and s[k] > 0}
        if len(ids) != 1:
            raise CommunityError("source needs exactly one of tmdb / tvdb")
        clean = {**ids, "title": known.called(ids, _text(s.get("title", ""), 200)),
                 "optional": bool(s.get("optional", False))}
        if s.get("edition"):
            clean["edition"] = _text(s["edition"], 50)
        if isinstance(s.get("episodes"), int) and s["episodes"] > 0:
            clean["episodes"] = s["episodes"]
        sources.append(clean)
    kind = raw.get("kind", "cut")
    entry = {"name": _text(raw.get("name"), 120), "repo": repo.url, "slug": repo.slug,
             "kind": kind if kind in KINDS else "cut",
             "category": _text(raw.get("category", "Community cuts"), 40),
             "tagline": _text(raw.get("tagline", ""), 80),
             "sources": sources,
             "variants": [_text(v, 60) for v in raw.get("variants", [])[:20]],
             "poster": _https(raw["poster"]) if raw.get("poster") else "",
             "season": raw["season"] if raw.get("season") in ("christmas", "halloween") else None}
    rules = _optional_tag_rules(raw.get("tag_rules"))
    if rules:
        entry["tag_rules"] = rules
    return entry


def _optional_tag_rules(raw: Any) -> dict[str, Any] | None:
    """Optional tag_rules on an index entry (a themed supercut). A typo is ignored."""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    for key in ("tags_any", "tags_all"):
        tags = raw.get(key)
        if isinstance(tags, list) and tags and all(isinstance(x, str) and x.strip() and len(x) <= 40
                                                   for x in tags):
            out[key] = [x.strip() for x in tags[:20]]
    if not out:
        return None
    status = raw.get("status", "accepted")
    if status in ("accepted", "proposed", "rejected", "any"):
        out["status"] = status
    if isinstance(raw.get("found_by"), str) and raw["found_by"].strip():
        out["found_by"] = raw["found_by"].strip()[:40]
    for key in ("min_segment", "max_segment"):
        n = raw.get(key)
        if isinstance(n, int | float) and not isinstance(n, bool) and n >= 0:
            out[key] = float(n)
    return out


class NotOnGitHub(CommunityError, NotFoundError):
    """GitHub answered 404."""


class GitHubBusy(CommunityError, ClientError):
    """GitHub can't be reached or refuses for now. Worth asking again later."""


class GitHub:
    """Just enough of GitHub: default branch, branch head SHA, raw file at a SHA."""

    def __init__(self, token: str = "", session: requests.Session | None = None,
                 timeout: float = 20):
        self.s = session or requests.Session()
        self.token = token
        self.timeout = timeout

    def _get(self, url: str, accept: str = "application/vnd.github+json",
             limit: int = MAX_RECIPE) -> requests.Response:
        headers = {"Accept": accept, "User-Agent": "FansCut"}
        # The token only ever goes to GitHub itself: poster URLs come from third-party
        # repos and must not receive it.
        if self.token and urlsplit(url).hostname in TOKEN_HOSTS:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            r = self.s.get(url, headers=headers, timeout=self.timeout, stream=True)
        except requests.RequestException as exc:
            raise GitHubBusy(f"GitHub unreachable: {exc.__class__.__name__}") from exc
        with r:
            if r.status_code == 404:
                raise NotOnGitHub("not found on GitHub (private repo? set a GitHub token "
                                  "in Settings)")
            if r.status_code in (403, 429):
                raise GitHubBusy("GitHub is not answering right now. It limits how often it "
                                 "can be asked: wait a few minutes and try again")
            if r.status_code >= 400:
                raise GitHubBusy(f"GitHub returned HTTP {r.status_code}")
            body = _read_capped(r, limit)  # stop reading at the cap, not after it
            if body is None:
                raise CommunityError("file too large")
            r._content = body
        return r

    def head(self, repo: Repo, ref: str | None = None) -> tuple[str, str]:
        """(branch, commit sha) of `ref`, or of the default branch."""
        api = f"https://api.github.com/repos/{repo.slug}"
        branch = ref or self._get(api).json().get("default_branch") or "main"
        # GitHub refuses /commits/ to anyone without a token (HTTP 429) far sooner than
        # /branches/. Only a tag or a commit still needs it.
        try:
            commit = self._get(f"{api}/branches/{branch}").json().get("commit") or {}
        except NotOnGitHub:
            commit = self._get(f"{api}/commits/{branch}").json()
        sha = commit.get("sha", "")
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise CommunityError("GitHub sent no commit SHA")
        return branch, sha

    def newest(self, repo: Repo, path: str) -> bytes:
        """A file as it is on the default branch. This host is not counted as an API call, so
        looking at a cut never uses up what adding it needs."""
        return self.at(repo, "HEAD", path)

    def at(self, repo: Repo, sha: str, path: str) -> bytes:
        """Read one file from the content host without spending another GitHub API call."""
        return self._get(f"https://raw.githubusercontent.com/{repo.slug}/{sha}/{path}").content

    def raw(self, repo: Repo, sha: str, path: str) -> bytes:
        url = f"https://api.github.com/repos/{repo.slug}/contents/{path}?ref={sha}"
        return self._get(url, accept="application/vnd.github.raw").content

    def _send(self, method: str, url: str, body: dict[str, Any]) -> dict[str, Any]:
        if not self.token:
            raise CommunityError("pushing to GitHub needs a token (Settings, Community)")
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "FansCut",
                   "Authorization": f"Bearer {self.token}"}
        try:
            r = self.s.request(method, url, json=body, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise CommunityError(f"GitHub unreachable: {exc.__class__.__name__}") from exc
        if r.status_code == 422:
            raise CommunityError("GitHub refused it (does that repo already exist?)")
        if r.status_code >= 400:
            raise CommunityError(f"GitHub returned HTTP {r.status_code}")
        data: dict[str, Any] = r.json() if r.content else {}
        return data

    def create_repo(self, name: str, private: bool = True, description: str = "") -> Repo:
        data = self._send("POST", "https://api.github.com/user/repos",
                          {"name": name, "private": private, "description": description[:300],
                           "auto_init": False})
        owner, _, repo = str(data.get("full_name", "")).partition("/")
        if not owner or not repo:
            raise CommunityError("GitHub did not return the new repo")
        return Repo(owner, repo)

    def put_file(self, repo: Repo, path: str, content: str, message: str) -> str:
        """Create a file; returns the commit SHA."""
        import base64

        data = self._send("PUT", f"https://api.github.com/repos/{repo.slug}/contents/{path}",
                          {"message": message,
                           "content": base64.b64encode(content.encode("utf-8")).decode()})
        return str((data.get("commit") or {}).get("sha", ""))

    def poster(self, url: str) -> tuple[bytes, str]:
        r = self._get(url, accept="image/*", limit=MAX_POSTER)
        ctype = r.headers.get("Content-Type", "").split(";")[0].strip()
        ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}.get(ctype)
        if not ext:
            raise CommunityError(f"poster is not an image ({ctype or 'no type'})")
        return r.content, ext


def lacking(sources: list[dict[str, Any]]) -> str:
    """What the user lacks for a cut, in a sentence. "" = nothing."""
    need = [s for s in sources if not s.get("optional")]
    show = next((s for s in need if "episodes" in s), None)
    if show and show["have"] < show["episodes"]:
        return (f"You have {show['have']} of its {show['episodes']} episodes" if show["have"]
                else f"You don't have {show['title']}")
    films = [s for s in need if "tmdb" in s]
    gone = [s["title"] for s in films if not s["have"]]
    if not gone:
        return ""
    if len(gone) == 1:
        return f"You don't have {gone[0]}"
    return (f"You have {len(films) - len(gone)} of its {len(films)} films" if len(gone) < len(films)
            else f"You have none of its {len(films)} films")


def availability(entry: dict[str, Any], tmdb_owned: set[int], tvdb_owned: set[int]
                 ) -> tuple[str, list[dict[str, str]]]:
    """ready | partly | missing against the library, with the missing sources named."""
    missing = []
    for s in entry["sources"]:
        have = (s.get("tmdb") in tmdb_owned) or (s.get("tvdb") in tvdb_owned)
        if not have:
            what = s.get("title") or (f"TMDB {s['tmdb']}" if "tmdb" in s else f"TVDB {s['tvdb']}")
            missing.append({"src": what, "reason": "optional — enables a variant"
                            if s["optional"] else "not in your library"})
    required = [s for s in entry["sources"] if not s["optional"]]
    gone = [m for m in missing if not m["reason"].startswith("optional")]
    if not gone:
        status = "ready"
    elif len(gone) >= len(required):
        status = "missing"
    else:
        status = "partly"
    return status, missing


def save_poster(data: bytes, ext: str, folder: Path, name: str) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}{ext}"
    path.write_bytes(data)
    return str(path)


def _plural(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def change_summary(old: dict[str, Any], new: dict[str, Any]) -> str:
    """What an update changes, in a few words: "2 episodes re-timed, 1 scene added".

    Segments are compared by position (part, index); a segment with the same source
    whose times moved counts its source as re-timed."""
    def segs(doc: dict[str, Any]) -> dict[tuple[int, int], dict[str, Any]]:
        return {(pi, si): s for pi, p in enumerate(doc.get("parts", []))
                for si, s in enumerate(p.get("segments", []))}

    a, b = segs(old), segs(new)
    retimed: set[str] = set()
    for k in a.keys() & b.keys():
        x, y = a[k], b[k]
        if x.get("src") == y.get("src") and (
                abs(x.get("start", 0) - y.get("start", 0)) >= 0.01
                or abs(x.get("end", 0) - y.get("end", 0)) >= 0.01):
            retimed.add(str(y.get("src")))
    swapped = sum(1 for k in a.keys() & b.keys() if a[k].get("src") != b[k].get("src"))
    added, removed = len(b.keys() - a.keys()), len(a.keys() - b.keys())
    out = []
    if retimed:
        movies = all((new.get("sources", {}).get(s) or {}).get("kind") == "movie"
                     for s in retimed)
        out.append(f"{_plural(len(retimed), 'film' if movies else 'episode')} re-timed")
    if added:
        out.append(f"{_plural(added, 'scene')} added")
    if removed:
        out.append(f"{_plural(removed, 'scene')} removed")
    if swapped:
        out.append(f"{_plural(swapped, 'scene')} replaced")
    dp = len(new.get("parts", [])) - len(old.get("parts", []))
    if dp:
        out.append(f"{_plural(abs(dp), 'part')} {'added' if dp > 0 else 'removed'}")
    more = set(new.get("extras", [])) - set(old.get("extras", []))
    if more:
        out.append(_plural(len(more), "extra") + " added")
    had = {v.get("id") for v in old.get("variants", [])}
    nv = {v.get("id") for v in new.get("variants", [])} - had
    if nv:
        out.append(_plural(len(nv), "new variant"))
    if new.get("title") != old.get("title"):
        out.append(f"renamed to “{new.get('title')}”")
    return ", ".join(out) or "details changed (notes, credits or anchors)"
