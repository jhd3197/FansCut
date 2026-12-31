"""A chapter plays from the source. It must neither borrow nor lose a shot at a cut."""

import subprocess

import pytest

from fanscut.virtual import mp4
from fanscut.virtual.chapters import chapter
from tests.conftest import needs_ffmpeg
from tests.test_virtual import frames, packets
from tests.test_virtual_mp4 import mp4_film


def test_unusable_chapter_is_an_explicit_fallback(tmp_path):
    source = tmp_path / "missing.mp4"
    for start, end in ((-1, 500), (0, 0), (20, 19)):
        with pytest.raises(ValueError, match="start or end"):
            chapter(source, start, end)
    with pytest.raises(ValueError, match="could not open"):
        chapter(source, 0, 500)
    source.write_bytes(b"another format")
    with pytest.raises(ValueError, match="MP4 or MOV"):
        chapter(source, 0, 500)
    source.write_bytes(b"\0\0\0\x08ftyp")
    with pytest.raises(ValueError, match="damaged"):
        chapter(source, 0, 500)


@needs_ffmpeg
def test_shared_cluster_splits_at_the_actual_picture_with_no_repeated_packets(tmp_path):
    source = mp4_film(tmp_path / "Overture.mp4", seconds=4, rate="24", audio=("aac",),
                      extra=("-force_key_frames", "1,1.125,2"))
    # At 1.125 seconds the new chapter starts inside the cluster at 1 second.
    pictures = mp4.film(str(source)).keys()
    keys = {ms: offset for offset, ms, _ in pictures}
    assert keys[1125] == keys[1000]
    edges = [0, 1108, 2006, 3990]  # chapter marks round to frames and to audio packets
    originals = frames(source)
    all_audio = []
    for i, (start, end) in enumerate(zip(edges[:-1], edges[1:], strict=True)):
        layout = chapter(source, start, end)
        assert abs(layout.duration - (end - start)) < 45
        assert chapter(source, start, end) is layout
        assert list(tmp_path.glob("*.mkv")) == []
        body = b"".join(layout.read(0, layout.size))
        assert len(body) == layout.size
        for offset in (0, 1, 80, len(body) // 2, len(body) - 1, len(body)):
            assert b"".join(layout.read(offset, 2048)) == body[offset:offset + 2048]
        # Only the test writes the virtual file, so ffmpeg can seek in it.
        episode = tmp_path / f"part-{i}.mkv"
        episode.write_bytes(body)
        left, right = (0, 27, 48)[i], (27, 48, 96)[i]
        expected = originals[left:right]
        assert frames(episode) == expected
        assert frames(episode, "0:v", "-ss", "0.5")[-1] == expected[-1]
        assert frames(episode, "0:a:0")
        all_audio.extend(packets(episode, "0:a:0"))
        if i < 2:
            lines = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(episode),
                                             "-map", "0:s:0", "-f", "srt", "-"])
            assert b"hello" in lines
        episode.unlink()
    # The MP4 may have one packet of encoder priming before time zero.
    audio = packets(source, "0:a:0")
    assert 0 <= len(audio) - len(all_audio) <= 1
    assert all_audio == audio[-len(all_audio):]


@needs_ffmpeg
def test_refuses_inexact_cuts_and_does_not_reuse_indices_after_replacement(tmp_path):
    source = mp4_film(tmp_path / "Stage.mp4", seconds=3, rate="24", audio=("aac",), subs=False)
    for start, end in ((500, 2000), (0, 1500)):
        with pytest.raises(ValueError, match="keyframe"):
            chapter(source, start, end)
    with pytest.raises(ValueError, match="after the film"):
        chapter(source, 0, 3100)
    layout = chapter(source, 1000, 2000)
    with pytest.raises(ValueError, match="negative"):
        list(layout.read(-1, 8))
    source.write_bytes(b"replacement")
    with pytest.raises(OSError, match="changed"):
        list(layout.read(0, 1024))
    with pytest.raises(ValueError, match="MP4 or MOV"):
        chapter(source, 1000, 2000)
