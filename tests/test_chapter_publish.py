"""Fallback, playback order and file safety for the chapter-show publisher."""

import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
from marcarr.common.errors import AppError

from fanscut.virtual import chapter_plex, drive
from fanscut.virtual import chapter_publish as publish
from fanscut.virtual import chapter_shows as shows


def test_register_folder_keeps_number_order_and_reserved_places(tmp_path, cfg):
    folder = tmp_path / "Harbor Lights"
    folder.mkdir()
    for name in ("10", "2", "1"):
        (folder / f"{name}.mp4").write_bytes(name.encode())
    show = shows.register(cfg, folder)
    assert show.id == "harbor-lights"
    assert [v.title for v in show.volumes] == ["1", "2", "10"]
    order = folder / "Harbor Lights.m3u8"
    order.write_text("#EXTM3U\n10.mp4\n3.mp4\n1.mp4")
    show = shows.register(cfg, folder)
    assert [v.title for v in show.volumes] == ["10", "3", "1"]
    assert [c.mode for c in shows.plan(cfg, show, "offline")] == ["full", "missing", "full"]
    for invalid in ("../outside.mp4", "https://other.test/1.mp4", "1.mp4\n1.mp4"):
        order.write_text(invalid)
        with pytest.raises(AppError):
            shows.register(cfg, folder)


@pytest.fixture
def local(client, tmp_path, monkeypatch):
    core = client.app_ref.state.core
    folder = tmp_path / "Harbor"
    folder.mkdir()
    (folder / "Dawn.mp4").write_bytes(b"source")
    (folder / "Harbor.m3u8").write_text("Noon.mp4\nDawn.mp4")
    show = shows.register(core.cfg, folder)
    synced = []
    monkeypatch.setattr(chapter_plex, "library", lambda core: "17")
    monkeypatch.setattr(chapter_plex, "sync", lambda *args: synced.append(args[1:]))
    monkeypatch.setattr(core.in_plex.chapter_drive, "problem", lambda: "The drive is offline")
    return core, show, synced


def test_full_only_then_add_a_missing_volume(local, client):
    core, show, synced = local
    endpoint = "/api/chapter-shows/harbor/publish"
    assert client.post(endpoint).is_success
    section, root, titles, playlist, shelf, _ = synced[0]
    assert (section, titles, playlist, shelf) == (
        "17", {0: "Full Volumes"}, "Harbor · Full Volumes", "Harbor · Volumes")
    full = root / "Season 00"
    assert (full / "Harbor - S00E02.mp4").samefile(show.volumes[1].file)
    assert not (full / "Harbor - S00E01.mp4").exists()
    assert not shows.active(core.cfg, show.id).exists()
    show.volumes[0].file.write_bytes(b"later")
    assert client.post(endpoint).is_success
    assert client.post(endpoint).is_success
    assert len(list(full.glob("*.mp4"))) == 2
    assert (full / "Harbor - S00E01.mp4").samefile(show.volumes[0].file)
    assert client.get("/api/chapter-shows").json()["shows"][0]["published"]
    (show.volumes[0].file.parent / "Harbor.m3u8").write_text("Dawn.mp4\nNoon.mp4")
    with pytest.raises(AppError, match="original order"):
        shows.register(core.cfg, show.volumes[0].file.parent)


def test_refuses_unmanaged_show_and_busy_publisher(local):
    core, show, synced = local
    with core.in_plex.chapter_drive.publish_lock, pytest.raises(AppError, match="already being"):
        publish.publish(core, show.id)
    root = core.cfg.output_dir / "FansCut shows" / show.title
    root.mkdir(parents=True)
    existing = root / "tvshow.nfo"
    existing.write_text("keep this")
    with pytest.raises(AppError, match="already uses"):
        publish.publish(core, show.id)
    assert not synced and existing.read_text() == "keep this"


def test_mount_failure_leaves_only_full_playback(local, monkeypatch):
    core, show, synced = local
    monkeypatch.setattr(core.in_plex.chapter_drive, "problem", lambda: "")
    monkeypatch.setattr(shows, "_probe", lambda *a: (shows.Episode("A", 0, 1000),
                                                    shows.Episode("B", 1000, 2000)))

    def fail():
        raise AppError("No drive letter")

    monkeypatch.setattr(core.in_plex.chapter_drive, "start", fail)
    message = publish.publish(core, show.id)
    assert "Check the chapter drive" in message and "No drive letter" not in message
    assert synced[0][2] == {0: "Full Volumes"}
    assert not shows.active(core.cfg, show.id).exists()


def test_second_publish_keeps_working_links(local, monkeypatch, tmp_path):
    core, show, synced = local
    drive = tmp_path / "drive"

    def start():
        manifest = json.loads(shows.active(core.cfg, show.id).read_bytes())
        for name, contents in manifest.items():
            season = drive / show.id / name
            season.mkdir(exist_ok=True, parents=True)
            for fname in contents:
                (season / fname).write_bytes(b"\x1aE\xdf\xa3")
        return str(drive)

    monkeypatch.setattr(core.in_plex.chapter_drive, "start", start)
    monkeypatch.setattr(core.in_plex.chapter_drive, "problem", lambda: "")
    monkeypatch.setattr(shows, "_probe", lambda *a: (shows.Episode("A", 0, 1000),
                                                    shows.Episode("B", 1000, 2000)))
    publish.publish(core, show.id)
    publish.publish(core, show.id)
    assert synced[1][2] == {0: "Full Volumes", 2: "Dawn"}
    assert Path(synced[1][1], "Season 02").samefile(drive / "harbor/Season 02")
    monkeypatch.setattr(core.in_plex.chapter_drive, "problem", lambda: "Offline")
    with pytest.raises(AppError, match="left alone"):
        publish.publish(core, show.id)
    assert len(synced) == 2


def test_junction_target_does_not_require_resolving_a_virtual_drive(tmp_path, monkeypatch):
    dest = tmp_path / "Season 02"
    dest.mkdir()
    source = tmp_path / "drive" / "Season 02"
    with pytest.raises(AppError, match="already exists"):
        publish._link(source, dest)
    with monkeypatch.context() as m:
        m.setattr(publish.os, "readlink", lambda p: "\\\\?\\" + str(source))
        publish._link(source, dest)
        with pytest.raises(AppError, match="already exists"):
            publish._link(source.parent / "Season 03", dest)


def test_later_conflict_prevents_earlier_links(local):
    core, show, synced = local
    publish.publish(core, show.id)
    folder = synced[0][1] / "Season 00"
    show.volumes[0].file.write_bytes(b"new")
    spare = folder / "unrelated.mp4"
    spare.write_bytes(b"unrelated")
    spare.replace(folder / "Harbor - S00E02.mp4")
    with pytest.raises(AppError, match="different file"):
        publish.publish(core, show.id)
    assert not (folder / "Harbor - S00E01.mp4").exists()
    assert (folder / "Harbor - S00E02.mp4").read_bytes() == b"unrelated"
    assert show.volumes[1].file.read_bytes() == b"source"
    assert len(synced) == 1


def test_cross_device_volume_cannot_claim_a_show(local, monkeypatch):
    core, show, synced = local
    show.volumes[0].file.write_bytes(b"new")
    original = Path.stat

    def other_disk(path, **kwargs):
        info = original(path, **kwargs)
        if path != show.volumes[1].file:
            return info
        fields = list(info)
        fields[stat.ST_DEV] += 1
        return os.stat_result(fields)

    monkeypatch.setattr(Path, "stat", other_disk)
    with pytest.raises(AppError, match="same file system"):
        publish.publish(core, show.id)
    assert not synced
    assert not (core.cfg.output_dir / chapter_plex.LIBRARY / show.title).exists()
    assert not (shows.store(core.cfg) / "managed" / "harbor.json").exists()


def test_check_all_junctions_before_creating_any(local, tmp_path, monkeypatch):
    core, show, _ = local
    root = tmp_path / "new"
    (root / "Season 02").mkdir(parents=True)
    monkeypatch.setattr(core.in_plex.chapter_drive, "start", lambda: str(tmp_path / "mount"))
    monkeypatch.setattr(publish, "_link", lambda *args: pytest.fail("created a link"))
    with pytest.raises(AppError, match="Season 02 already exists"):
        publish._connect(core, show, root, {"Season 01": {}, "Season 02": {}})
    assert not shows.active(core.cfg, show.id).exists()
    assert (root / "Season 02").is_dir()


def test_chapter_drive_uses_its_own_accessible_mount(local, tmp_path, monkeypatch):
    core, _, _ = local
    monkeypatch.setattr(drive, "WINDOWS", False)
    monkeypatch.setattr(drive, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(drive, "_others_may_look", lambda: True)
    monkeypatch.setattr(drive, "open_to_all", lambda path: False)
    monkeypatch.setattr(drive.Drive, "_open_place", lambda self, path: tmp_path / path.parent.name)
    assert core.in_plex.chapter_drive._free_place() == str(tmp_path / "chapter-shows")
    assert core.in_plex.drive._free_place() != core.in_plex.chapter_drive._free_place()


@pytest.mark.skipif(os.name == "nt", reason="POSIX file permissions")
def test_sidecars_follow_media_permissions_but_records_are_private(local, tmp_path):
    core, show, synced = local
    show.poster.write_bytes(b"illustration")
    publish.publish(core, show.id)
    root = synced[0][1]
    reference = tmp_path / "normal.jpg"
    reference.write_bytes(b"normal")
    expected = stat.S_IMODE(reference.stat().st_mode) & 0o644
    for path in (root / "tvshow.nfo", root / "poster.jpg", root / "Season 00" / "season.nfo"):
        assert stat.S_IMODE(path.stat().st_mode) == expected
    for path in shows.store(core.cfg).rglob("*.json"):
        assert path.stat().st_mode & 0o077 == 0
