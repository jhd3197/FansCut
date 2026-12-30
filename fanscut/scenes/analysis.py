"""A film's analysis as four steps (shots, faces, speech, tags), for the film page.

Marcarr runs the analysis (link.py) in the steps of ``marcarr.api.STEPS``; the film
page shows four (``SHOWN``, checked against them in the tests): shots = Marcarr's
shots and scenes, faces = its measured signals and face matches, speech = its
subtitles, tags = its tags step. ``start`` queues what is missing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .link import title_id

if TYPE_CHECKING:
    from ..core import Core

# Marcarr's step state -> the film page's
STATE = {
    "done": "done",
    "rerun": "todo",
    "failed": "failed",
    "run": "running",
    "queued": "queued",
    "notrun": "todo",
    "none": "off",
    "off": "off",
}
# the film page's step -> the Marcarr steps (of api.STEPS) it is made of; cast has none
SHOWN: dict[str, tuple[str, ...]] = {
    "shots": ("shots", "scenes"),
    "faces": ("signals", "faces"),
    "speech": ("subtitles",),
    "tags": ("tags",),
}
# the film page's step -> the Marcarr modules (of registry.needs) that must run for it
MODULES: dict[str, tuple[str, ...]] = {
    "shots": ("shots", "scenes"),
    "faces": ("signals", "faces"),
    "speech": ("subtitles",),
    "tags": ("tags",),
}
TODO = {"signals": "Not measured", "faces": "Not looked at"}
ORDER = ("failed", "running", "queued", "todo", "off", "done")  # a merged step shows the first


def _step(sid: str, state: str, detail: str) -> dict[str, Any]:
    return {"id": sid, "state": state, "detail": detail, "job": None}


def _merge(sid: str, parts: list[tuple[str, str]]) -> dict[str, Any]:
    """Several Marcarr steps as one: the state that most needs attention, its detail."""
    state, detail = min(parts, key=lambda p: ORDER.index(p[0]))
    return _step(sid, state, detail)


def _hold(step: dict[str, Any], modules: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Say so when Marcarr will not run a module this step needs (registry.py): tags
    wait for its owner's OK, a module may be switched off there. A finished step keeps
    its result."""
    if step["state"] == "done":
        return step
    for name in MODULES[step["id"]]:
        m = modules.get(name)
        if m and not m["enabled"]:
            step["detail"] = m["detail"] or f"Marcarr is not running {name} ({m['state']})"
            step["module"] = {"name": name, "state": m["state"]}
            break
    return step


def _alone(core: Core, film: Any) -> dict[str, Any]:
    """The same steps without a Marcarr: FansCut finds the scenes and the lines itself."""
    own = core.scenes.own
    doc, job = own.read(film), own.job(film.key)
    shots = _step("shots", "todo", "Not found yet")
    speech = _step("speech", "todo", "Found with the scenes")
    if doc:
        n, lines = len(doc["scenes"]), len(doc["lines"])
        shots = _step("shots", "done", f"{n} scene{'s' if n != 1 else ''}")
        speech = (_step("speech", "done", f"{lines} line{'s' if lines != 1 else ''}") if lines
                  else _step("speech", "off", "No text subtitles"))
    elif job and job["status"] in ("queued", "running", "failed"):
        detail = job["error"] if job["status"] == "failed" else job["message"]
        shots = {**_step("shots", job["status"], detail or ""), "job": job}
    return {
        "key": film.key,
        "title": film.title,
        "on_disk": bool(film.file),
        "analysed": False,
        "alone": True,
        "ai": False,
        "video": None,
        "title_id": title_id(film),
        "steps": [shots, _step("faces", "off", "Needs Marcarr"), speech,
                  _step("tags", "off", "Needs Marcarr")],
        "marcarr": core.scenes.registry.status(),
    }


def status(core: Core, key: str) -> dict[str, Any]:
    film = core.scenes.film(key)
    if core.scenes.link.absent:
        return _alone(core, film)
    vid = core.scenes.link.video(film)
    info: dict[str, Any] = core.scenes._info(vid) if vid else {}
    steps = info.get("step_info") or {}

    def get(step: str, todo: str) -> tuple[str, str]:
        i = steps.get(step)
        if not i:
            return "todo", todo if vid else "Not in Marcarr yet: it picks films up from Plex"
        state = STATE.get(i["state"], "todo")
        return state, i.get("detail") or ("Done" if state == "done" else todo)

    shots = _merge("shots", [get(s, "Not found yet") for s in SHOWN["shots"]])
    n = int(info.get("scenes") or 0)
    if shots["state"] == "done" and n:
        shots["detail"] = f"{shots['detail']}, {n} scene{'s' if n != 1 else ''}"
    speech_state, speech_detail = get("subtitles", "Found with the scenes")
    if speech_state == "off":
        speech_state, speech_detail = "todo", "No subtitles: transcribe the audio in Marcarr"
    faces = _merge("faces", [get(s, TODO[s]) for s in SHOWN["faces"]])
    tags_state, tags_detail = get("tags", "Not tagged")
    ai = tags_state != "off"
    tags = _step("tags", tags_state, tags_detail if ai else "Set an AI model in Marcarr's Settings")
    reg = core.scenes.registry.status()
    steps_out = [_hold(x, reg["modules"]) for x in
                 (shots, faces, _step("speech", speech_state, speech_detail), tags)]
    return {
        "key": key,
        "title": film.title,
        "on_disk": bool(film.file),
        "analysed": shots["state"] == "done" and tags["state"] == "done",
        "alone": False,
        "ai": ai,
        "video": vid,
        "title_id": title_id(film),
        "steps": steps_out,
        # FansCut's registration with Marcarr (state, error, and per module: enabled,
        # state, detail), so the page can say why a step is waiting
        "marcarr": reg,
    }


def start(core: Core, key: str) -> dict[str, Any]:
    """Queue every step Marcarr has left to do for this film; without one, FansCut's own."""
    if core.scenes.link.absent:
        now = status(core, key)
        if now["steps"][0]["state"] in ("done", "queued", "running"):
            return {"queued": [], **now}
        return {"queued": [core.scenes.submit_index(key)], **status(core, key)}
    job = core.scenes._run(key, None)  # nothing left: no job
    return {"queued": [job] if job["id"] else [], **status(core, key)}
