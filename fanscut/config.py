"""config.yaml schema and loading, on marcarr.common's ConfigBase.

Everything has a default, so a missing or empty file still boots. Secrets
(Sonarr key, Plex token) can live in the file or come from the environment
(see ENV_FIELDS); the settings API masks them as "••••". Environment values are
applied on load and never written back by save(). ConfigBase does the secrets,
masking, merging, env handling, the file's versioned migrations and the backups
on save; what is FansCut's own here is the schema and the migration steps.
"""

from __future__ import annotations

import copy
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar, Literal

from marcarr import api
from marcarr.common.config import MASK, ConfigBase, FileMigration, Secret, dig, lookup
from marcarr.common.errors import ConfigError
from pydantic import BaseModel, Field, field_validator

__all__ = ["MASK", "ConfigError", "Secret"]

# The mask this API used before it moved to ConfigBase ("••••"). A value sent back as
# this one keeps the stored secret too, so an older page or script does not save it.
LEGACY_MASK = "***"

# env var -> dotted config path. NAME_FILE holds a path to a file with the value
# (Docker secrets); if both NAME and NAME_FILE are set, NAME wins.
ENV_FIELDS = {
    "FANSCUT_SONARR_URL": "library.sonarr.url",
    "FANSCUT_SONARR_API_KEY": "library.sonarr.api_key",
    "FANSCUT_RADARR_URL": "library.radarr.url",
    "FANSCUT_RADARR_API_KEY": "library.radarr.api_key",
    "FANSCUT_PLEX_URL": "library.plex.url",
    "FANSCUT_PLEX_TOKEN": "library.plex.token",
    "FANSCUT_JELLYFIN_URL": "library.jellyfin.url",
    "FANSCUT_JELLYFIN_API_KEY": "library.jellyfin.api_key",
    "FANSCUT_AI_API_KEY": "ai.api_key",
    "FANSCUT_GITHUB_TOKEN": "community.github_token",
    "FANSCUT_TMDB_API_KEY": "catalogues.tmdb_api_key",
    "FANSCUT_MARCARR_URL": "marcarr.url",
    "FANSCUT_MARCARR_API_KEY": "marcarr.api_key",
    "FANSCUT_MARCARR_REGISTER_KEY": "marcarr.register_key",
    # Standalone launchers and the release smoke test set this (data_dir_env).
    "FANSCUT_DATA_DIR": "paths.data_dir",
}

# Fields the settings API will not change: they name programs FansCut runs, or
# hold the keys that guard the API. Set them in config.yaml or the environment.
READ_ONLY_HTTP = ("ffmpeg.binary", "ffmpeg.probe_binary", "render.effectcraft_cli",
                  "sharpen.binary",
                  "server.api_key", "server.viewer_key", "server.auth",
                  "server.allowed_hosts", "server.trusted_proxies")


class ServerCfg(BaseModel):
    host: str = "127.0.0.1"
    port: int = 6464
    # "none": anyone who can reach the server may use it (keep it on a trusted
    # network). "api_key": every /api call needs the API key (or viewer_key, read-only).
    auth: Literal["none", "api_key"] = "none"
    api_key: str = Secret()  # generated on first start; webhooks always need it
    viewer_key: str = Secret()  # optional second key that may only read
    allowed_hosts: list[str] = Field(default_factory=list)  # extra Host names to serve
    trusted_proxies: list[str] = Field(default_factory=list)  # IPs whose X-Forwarded-* count


class NetworkCfg(BaseModel):
    timeout: float = 10.0  # seconds for Sonarr/Radarr/Plex calls (tests use 8)
    proxy: str = ""  # outbound HTTP(S) proxy for internet calls, e.g. http://proxy:3128
    proxy_bypass_local: bool = True  # LAN/loopback servers (Plex, *arr) skip the proxy
    check_updates: bool = True  # ask GitHub once a day if there is a newer FansCut


class PathsCfg(BaseModel):
    data_dir: str = "./data"
    output_dir: str = "./output"


class SonarrCfg(BaseModel):
    url: str = ""
    api_key: str = Secret()


class RadarrCfg(BaseModel):
    url: str = ""
    api_key: str = Secret()


class PlexCfg(BaseModel):
    url: str = ""
    token: str = Secret()
    sections: list[str] = Field(default_factory=list)  # empty = every show section
    movie_sections: list[str] = Field(default_factory=list)  # empty = every movie section


class JellyfinCfg(BaseModel):
    """Only for keeping categories there: FansCut doesn't read its films from Jellyfin."""

    url: str = ""
    api_key: str = Secret()


class FolderCfg(BaseModel):
    path: str = ""


class MoviesFolderCfg(BaseModel):
    path: str = ""  # one subfolder per movie; "{tmdb-123}" in the name sets the id


class PathMapping(BaseModel):
    remote: str
    local: str


class LibraryCfg(BaseModel):
    sonarr: SonarrCfg = Field(default_factory=SonarrCfg)
    radarr: RadarrCfg = Field(default_factory=RadarrCfg)
    plex: PlexCfg = Field(default_factory=PlexCfg)
    jellyfin: JellyfinCfg = Field(default_factory=JellyfinCfg)
    folder: FolderCfg = Field(default_factory=FolderCfg)
    movies: MoviesFolderCfg = Field(default_factory=MoviesFolderCfg)
    path_mappings: list[PathMapping] = Field(default_factory=list)


class ArtCfg(BaseModel):
    cache_remote: bool = False  # fetch TMDB/TVDB art through FansCut (offline/private setups)
    cache_mb: int = 1024  # the art cache folder is trimmed past this size


class CataloguesCfg(BaseModel):
    offline: bool = False
    cache_days: int = 14
    tmdb_api_key: str = Secret()  # cast for films outside Plex; prefer FANSCUT_TMDB_API_KEY


class FillersCfg(BaseModel):
    dir: str = ""  # defaults to <data_dir>/fillers
    url: str = "https://raw.githubusercontent.com/AniraTeam/AniFiller/main/anifiller.min.json"
    use_jikan: bool = True


class FingerprintCfg(BaseModel):
    sample_rate: int = 8000
    head_minutes: float = 5.0
    tail_minutes: float = 5.0
    min_segment_seconds: float = 15.0
    max_segment_seconds: float = 180.0
    threshold: float = 0.75


class FFmpegCfg(BaseModel):
    binary: str = "ffmpeg"
    probe_binary: str = "ffprobe"
    nvenc: bool = False
    crf: int = 20
    preset: str = "medium"
    audio_bitrate: str = "192k"
    container: Literal["mkv", "mp4"] = "mkv"
    # auto: HEVC 10-bit when a source is HDR (keeps PQ/HLG + mastering data), else H.264
    video_codec: Literal["auto", "h264", "hevc"] = "auto"


class SharpenCfg(BaseModel):
    """Better copies for virtual movies."""

    binary: str = ""  # realesrgan-ncnn-vulkan; "" = looked for in <data>/sharpen and on PATH
    folder: str = ""  # keeps the copies in <folder>/fanscut-sharper; "" = in the data folder


class CutCfg(BaseModel):
    preset: Literal["canon_only", "canon_mixed", "everything", "custom"] = "canon_only"
    unknown_policy: Literal["keep", "skip"] = "keep"
    keep_intro_first_episode: bool = True
    pad: float = 0.5
    merge_gap: float = 1.0
    min_segment: float = 5.0
    transition: Literal["none", "fade"] = "none"


class RenderCfg(BaseModel):
    keep: bool = True  # default for new renders; False = evict automatically
    ephemeral_days: int = 7  # sweep deletes non-kept renders older than this; 0 = never
    language: str = ""  # preferred audio language tag (e.g. jpn, eng); "" = first track
    effectcraft_cli: str = ""  # path to effectcraft-cli; "" = grades stay in ffmpeg
    effectcraft_grade: bool = True  # route segment grades through EffectCraft when it's set
    # "Add to Plex", after every build (Plex must be set up under library.plex)
    plex_review: bool = True  # pause for review if the finished cut may repeat a scene
    plex_refresh: bool = True  # rescan the Plex sections the output lands in
    plex_collection: str = "FansCut"  # add the result to this collection; "" = don't
    poster: bool = True  # write poster.jpg next to the output (the cut's, else a frame)
    # Series fan cuts: "folder" is a Plex movie folder (poster, .nfo); "flat" is the
    # legacy single file `Title - fan cut.<hash>.mkv` in the output directory.
    series_layout: Literal["folder", "flat"] = "folder"


class AutomationCfg(BaseModel):
    sonarr_webhook: bool = False  # accept POST /api/webhooks/sonarr (no auth: keep local)
    auto_detect: bool = True  # run OP/ED detection on affected seasons before rendering
    keep: bool = True  # keep flag for webhook-triggered renders


class ScheduleCfg(BaseModel):
    """Cron (minute hour day month weekday, local time) per task; "" = off."""

    prune: str = "0 5 * * *"  # art cache, finished jobs, old catalogue replies
    sweep_renders: str = "30 4 * * *"  # delete non-kept renders past render.ephemeral_days
    library_refresh: str = "*/10 * * * *"  # re-list sources in the background
    fillers_refresh: str = "0 6 * * 1"  # AniFiller snapshot, weekly (skipped when offline)
    cut_updates: str = "0 7 * * *"  # look for new commits of installed community cuts
    categories: str = "30 5 * * *"  # new films into the categories kept in Plex and Jellyfin
    library_check: str = "0 3 * * 0"  # the Health page's whole-library check, weekly

    @field_validator("*")
    @classmethod
    def _cron(cls, v: str) -> str:
        from .scheduler import Cron, CronError

        v = (v or "").strip()
        if v:
            try:
                Cron.parse(v)
            except CronError as exc:
                raise ValueError(str(exc)) from exc
        return v


class NotifyTarget(BaseModel):
    url: str
    format: Literal["json", "discord", "ntfy"] = "json"
    events: list[Literal["done", "failed"]] = Field(
        default_factory=lambda: ["done", "failed"])  # type: ignore[arg-type]


class NotifyCfg(BaseModel):
    targets: list[NotifyTarget] = Field(default_factory=list)


class CommunityCfg(BaseModel):
    # the community list (github.com/jhd3197/fanscut-community); a local path or a
    # file:// URL works too, to try entries before they're published
    index_url: str = "https://raw.githubusercontent.com/jhd3197/fanscut-community/main/index.json"
    github_token: str = Secret()  # secret, for private cut repos; prefer FANSCUT_GITHUB_TOKEN
    # where cuts are shared (community/ in this repo is that service); empty = nowhere
    share_url: str = "https://community.fanscut.com"
    ask: bool = True  # "Want to share it?" once a cut plays in Plex or is built
    offline: bool = False  # neither the list nor sharing


class AICfg(BaseModel):
    # A Prompture model string ("claude/claude-opus-5-5", "ollama/qwen3-vl:8b",
    # "google/gemini-2.5-flash"), or a bare name for the OpenAI-compatible
    # endpoint in base_url (e.g. http://localhost:11434/v1 for Ollama).
    model: str = ""
    vision_model: str = ""  # model that looks at frames when tagging; empty = model
    base_url: str = ""
    # The key for base_url, and for a provider that has none in `keys`; secret, prefer
    # FANSCUT_AI_API_KEY over the config file.
    api_key: str = Secret()
    # One key per Prompture provider ("openai", "claude", "google"), so the two models may
    # come from different ones. Masked like any secret (SECRET_MAPS).
    keys: dict[str, str] = Field(default_factory=dict)
    timeout: int = 120


# The tag families of Marcarr's shared tag list (the one it ships), in its order.
FAMILIES = tuple(api.vocab.families())


class MarcarrCfg(BaseModel):
    """The Marcarr server that analyses the films (fanscut/scenes/link.py)."""

    url: str = "http://127.0.0.1:7470"
    # Marcarr > Settings > Connected apps; empty when it needs none. Scopes: read, propose,
    # review, run (add apps:register here to let FansCut register itself with it).
    api_key: str = Secret()
    timeout: float = 30.0
    # Tell Marcarr at start which analysis FansCut needs (POST /apps/register, then a
    # heartbeat), so its Settings > Connected apps lists FansCut and turns those modules on.
    register_app: bool = True
    # A key with only the apps:register scope, when api_key's key has not got it
    register_key: str = Secret()
    app_url: str = ""  # where Marcarr can reach FansCut (shown there); empty = not sent


class ScenesCfg(BaseModel):
    families_off: list[str] = Field(default_factory=list)  # tag families left out of analysis
    signals: bool = True  # measure faces, shots, brightness and sound after indexing
    extend: Literal["none", "ambient", "filler"] = "ambient"  # what may lengthen a cut
    custom_tags: list[str] = Field(default_factory=list)  # local only, never shared
    # AI moments this sure count as tags straight away (1 = a person accepts everything)
    auto_accept: float = Field(default=0.75, ge=0, le=1)
    # tags (occasions) searched closely after labelling. Default is empty, matching
    # Marcarr: occasions TMDB names, or that are said aloud, are still searched for.
    # The close-search window and occasion_floor live in Marcarr; this list is a
    # leftover local setting and is not sent when FansCut asks Marcarr to tag a film.
    search_closely: list[str] = Field(default_factory=list)

    @field_validator("families_off")
    @classmethod
    def _families(cls, v: list[str]) -> list[str]:
        bad = [f for f in v if f not in FAMILIES]
        if bad:
            raise ValueError(f"unknown tag family: {', '.join(bad)}")
        return list(dict.fromkeys(v))

    @field_validator("search_closely")
    @classmethod
    def _closely(cls, v: list[str]) -> list[str]:
        from .scenes import vocab

        # The list comes from Marcarr; before it has been read once there is nothing
        # to check against, and Marcarr ignores a tag it does not know.
        known = {t["id"] for t in [*vocab.content_tags(), *vocab.custom_tags()]}
        bad = [t for t in v if t not in known] if known else []
        if bad:
            raise ValueError(f"unknown tag: {', '.join(bad)}")
        return list(dict.fromkeys(v))

    @field_validator("custom_tags")
    @classmethod
    def _custom(cls, v: list[str]) -> list[str]:
        out = [t.strip() for t in v if t and t.strip()]
        if any(len(t) > 60 for t in out):
            raise ValueError("a tag is at most 60 characters")
        return list(dict.fromkeys(out))


class MarkersCfg(BaseModel):
    check: bool = True  # look for newer community markers daily
    auto_install: bool = False
    share: bool = False  # offer ours to the community index
    reviewed_only: bool = True
    share_people: bool = False  # include who is on screen
    index_url: str = "https://raw.githubusercontent.com/jhd3197/fanscut-community/main/index.json"


class PosterWeights(BaseModel):
    exposure: int = Field(default=30, ge=0, le=50)
    contrast: int = Field(default=25, ge=0, le=50)
    color: int = Field(default=25, ge=0, le=50)
    detail: int = Field(default=20, ge=0, le=50)


class PostersCfg(BaseModel):
    layout: Literal["frame", "strip", "grid"] = "frame"
    title: bool = True  # title on the poster
    stills: Literal[2, 4, 6] = 4  # stills per scene
    weights: PosterWeights = Field(default_factory=PosterWeights)
    ai_model: str = "openai/gpt-image-2"  # draws posters from stills; empty = off
    ai_quality: Literal["low", "medium", "high"] = "medium"


# -- versioned migrations of the raw file ------------------------------------------
# Each step takes the raw dict at version N-1 and returns it at version N, so a
# renamed or moved key keeps the user's value. Append a step; never edit a released one.
# ConfigBase runs the missing steps on load, keeps the old file as
# <name>.pre-migrate.bak and refuses a file from a newer FansCut.
def _m1(raw: dict[str, Any]) -> dict[str, Any]:
    return raw  # version 1: the first versioned layout (files before it had no number)


class Config(ConfigBase):
    ENV_FIELDS: ClassVar[dict[str, str]] = ENV_FIELDS
    READ_ONLY: ClassVar[tuple[str, ...]] = READ_ONLY_HTTP
    SECRET_MAPS: ClassVar[tuple[str, ...]] = ("ai.keys",)
    # Keys GET/PUT /api/settings add to the config; a PUT that sends them back is fine.
    ECHOED: ClassVar[tuple[str, ...]] = ("env_locked", "restart_required", "restart_fields")
    CONFIG_MIGRATIONS: ClassVar[Sequence[FileMigration]] = (_m1,)
    BACKUPS: ClassVar[int] = 5  # timestamped copies of config.yaml kept by every save

    server: ServerCfg = Field(default_factory=ServerCfg)
    paths: PathsCfg = Field(default_factory=PathsCfg)
    network: NetworkCfg = Field(default_factory=NetworkCfg)
    library: LibraryCfg = Field(default_factory=LibraryCfg)
    catalogues: CataloguesCfg = Field(default_factory=CataloguesCfg)
    art: ArtCfg = Field(default_factory=ArtCfg)
    fillers: FillersCfg = Field(default_factory=FillersCfg)
    fingerprint: FingerprintCfg = Field(default_factory=FingerprintCfg)
    ffmpeg: FFmpegCfg = Field(default_factory=FFmpegCfg)
    sharpen: SharpenCfg = Field(default_factory=SharpenCfg)
    cut: CutCfg = Field(default_factory=CutCfg)
    render: RenderCfg = Field(default_factory=RenderCfg)
    automation: AutomationCfg = Field(default_factory=AutomationCfg)
    notify: NotifyCfg = Field(default_factory=NotifyCfg)
    schedule: ScheduleCfg = Field(default_factory=ScheduleCfg)
    ai: AICfg = Field(default_factory=AICfg)
    community: CommunityCfg = Field(default_factory=CommunityCfg)
    scenes: ScenesCfg = Field(default_factory=ScenesCfg)
    marcarr: MarcarrCfg = Field(default_factory=MarcarrCfg)
    markers: MarkersCfg = Field(default_factory=MarkersCfg)
    posters: PostersCfg = Field(default_factory=PostersCfg)

    @property
    def data_dir(self) -> Path:
        return Path(self.paths.data_dir)

    @property
    def output_dir(self) -> Path:
        return Path(self.paths.output_dir)

    @property
    def fillers_dir(self) -> Path:
        return Path(self.fillers.dir) if self.fillers.dir else self.data_dir / "fillers"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "fanscut.db"


def default_path() -> Path:
    env = os.environ.get("FANSCUT_CONFIG")
    if env:
        return Path(env)
    for p in (Path("config.yaml"), Path("/config/config.yaml")):
        if p.is_file():
            return p
    return Path("config.yaml")


def env_overrides() -> dict[str, str]:
    """Dotted config path -> value for every field set through the environment."""
    return Config.env_overrides()


def parse(raw: dict[str, Any] | None) -> Config:
    return Config.parse(raw)


def load(path: Path | str | None = None) -> Config:
    """The file (missing = defaults), migrated, with the environment on top."""
    return Config.load(Path(path) if path else default_path())


def save(cfg: Config, path: Path | str) -> None:
    """Write the config (atomic, 0600, the old file kept as a timestamped backup).
    Environment-provided values are not persisted: those fields keep what the file
    already had (or empty)."""
    cfg.save(path)


# Every field declared with Secret(), as dotted paths. New secrets are masked by default.
SECRET_PATHS = Config.secret_paths()


def masked(cfg: Config) -> dict[str, Any]:
    """The settings as GET /api/settings shows them: secrets as MASK."""
    return cfg.masked()


def env_locked() -> list[str]:
    return sorted(env_overrides())


def shown(cfg: Config) -> dict[str, Any]:
    """What GET /api/settings returns: the settings plus the env-locked fields."""
    return masked(cfg) | {"env_locked": env_locked()}


def merge_update(current: Config, incoming: dict[str, Any]) -> Config:
    """Apply a settings payload (ConfigBase.merge_update): a masked secret keeps the
    stored value, unknown keys are refused and so is a change to a READ_ONLY_HTTP
    field (sending the current value back is fine: the settings page posts the
    whole object). The extras the settings API adds (ECHOED) are dropped, anything
    else that comes back exactly as GET showed it is ignored (`view`), and a secret
    sent back as the old mask ("***") counts as masked."""
    body = incoming
    if any(lookup(body, p) == LEGACY_MASK for p in SECRET_PATHS):
        body = copy.deepcopy(body)
        for p in SECRET_PATHS:
            if lookup(body, p) == LEGACY_MASK:
                d, leaf = dig(body, p)
                d[leaf] = MASK
    return current.merge_update(body, view=shown(current))
