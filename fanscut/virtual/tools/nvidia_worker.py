"""Runs NVIDIA's video effects, in a process of its own: a driver that fails takes only this
one down. Started by nvidia.py as `python -I nvidia_worker.py <what> <where nvvfx is> ...` and
imports nothing of FansCut.

    draw <where> <quality> <scale>          each line of stdin is a job: {"before", "after",
                                            "kind"}, two folders; answers {} or {"error"}
    hdr <where> <width> <height> <peak>     pictures pass from stdin (gbrp) to stdout (x2bgr10le)

NVIDIA's examples hold pictures in PyTorch, which is several gigabytes. All it takes is memory
on the card and a note of what is in it (DLPack), which is what `Card` and `Held` are."""

from __future__ import annotations

import ctypes as c
import json
import os
import queue
import sys
import threading
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

HANDS = max(2, min(8, (os.cpu_count() or 4) // 2))
CUDA = 2  # DLPack's number for memory on the card
TO_CARD, FROM_CARD = 1, 2
LINES = 64


class _Device(c.Structure):
    _fields_ = [("type", c.c_int32), ("id", c.c_int32)]


class _Type(c.Structure):
    _fields_ = [("code", c.c_uint8), ("bits", c.c_uint8), ("lanes", c.c_uint16)]


class _Tensor(c.Structure):
    _fields_ = [("data", c.c_void_p), ("device", _Device), ("ndim", c.c_int32), ("dtype", _Type),
                ("shape", c.POINTER(c.c_int64)), ("strides", c.POINTER(c.c_int64)),
                ("offset", c.c_uint64)]


class _Managed(c.Structure):
    pass


_Deleter = c.CFUNCTYPE(None, c.POINTER(_Managed))
_Managed._fields_ = [("tensor", _Tensor), ("ctx", c.c_void_p), ("deleter", _Deleter)]
_capsule = c.pythonapi.PyCapsule_New
_capsule.restype, _capsule.argtypes = c.py_object, [c.c_void_p, c.c_char_p, c.c_void_p]
_pointer = c.pythonapi.PyCapsule_GetPointer
_pointer.restype, _pointer.argtypes = c.c_void_p, [c.py_object, c.c_char_p]


class Card:
    """The few functions of NVIDIA's CUDA runtime, which comes with the effects."""

    def __init__(self, libs: Path):
        lib = c.CDLL(str(next(libs.glob("cudart64_*.dll"))))
        lib.cudaMalloc.argtypes = [c.POINTER(c.c_void_p), c.c_size_t]
        lib.cudaMallocHost.argtypes = [c.POINTER(c.c_void_p), c.c_size_t]
        lib.cudaFree.argtypes = lib.cudaFreeHost.argtypes = [c.c_void_p]
        lib.cudaMemcpy.argtypes = [c.c_void_p, c.c_void_p, c.c_size_t, c.c_int]
        lib.cudaMemcpy2D.argtypes = [c.c_void_p, c.c_size_t, c.c_void_p, c.c_size_t, c.c_size_t,
                                     c.c_size_t, c.c_int]
        self.lib = lib

    @staticmethod
    def done(code: int) -> None:
        if code:
            raise RuntimeError(f"the graphics card gave error {code}")

    def fetch(self, image: Any, out: np.ndarray) -> np.ndarray:
        """A result, copied into `out`. Its lines can have a gap after each."""
        t = c.cast(_pointer(image.__dlpack__(), b"dltensor"),
                   c.POINTER(_Managed)).contents.tensor
        shape = tuple(t.shape[i] for i in range(t.ndim))
        if shape != out.shape:
            raise RuntimeError(f"the effect gave {shape} instead of {out.shape}")
        steps = ([t.strides[i] * out.itemsize for i in range(t.ndim)] if t.strides
                 else list(out.strides))
        planes = out if out.ndim == 3 else out[None]
        line = out.shape[-1] * out.itemsize
        for k, plane in enumerate(planes):
            self.done(self.lib.cudaMemcpy2D(
                plane.ctypes.data, line, t.data + t.offset + (k * steps[0] if out.ndim == 3 else 0),
                steps[-2], line, out.shape[-2], FROM_CARD))
        return out


class Room:
    """Memory for results, used again and again. The card fills this kind several times faster."""

    def __init__(self, card: Card, shape: tuple[int, ...], dtype: Any, many: int):
        self.card, self.shape = card, shape
        self.free: queue.Queue[np.ndarray] = queue.Queue()
        self._at = []
        size = int(np.prod(shape)) * np.dtype(dtype).itemsize
        for _ in range(many):
            at = c.c_void_p()
            card.done(card.lib.cudaMallocHost(c.byref(at), size))
            self._at.append(at)
            self.free.put(np.ctypeslib.as_array(c.cast(at, c.POINTER(c.c_uint8)), (size,))
                          .view(dtype).reshape(shape))

    def close(self) -> None:
        for at in self._at:
            self.card.lib.cudaFreeHost(at)


class Held:
    """A picture in the card's memory, as the effects take it: (3, height, width), 0 to 1."""

    def __init__(self, card: Card, height: int, width: int):
        self.card, self.shape = card, (3, height, width)
        self.bytes, self.at = 3 * height * width * 4, c.c_void_p()
        card.done(card.lib.cudaMalloc(c.byref(self.at), self.bytes))
        self._shape = (c.c_int64 * 3)(*self.shape)
        self._keep = _Deleter(lambda _: None)
        self._about = _Managed(_Tensor(self.at.value, _Device(CUDA, 0), 3, _Type(2, 32, 1),
                                       self._shape, None, 0), None, self._keep)

    def put(self, picture: np.ndarray) -> Held:
        self.card.done(self.card.lib.cudaMemcpy(self.at, picture.ctypes.data, self.bytes,
                                                TO_CARD))
        return self

    def free(self) -> None:
        self.card.lib.cudaFree(self.at)

    def __dlpack__(self, **_kw: Any) -> Any:
        return _capsule(c.addressof(self._about), b"dltensor", None)

    def __dlpack_device__(self) -> tuple[int, int]:
        return CUDA, 0


# A picture's numbers are turned into others a few lines at a time: those stay in the processor's
# own memory, where threads don't wait for each other.
def _pieces(a: np.ndarray, b: np.ndarray) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    for x, y in zip(a, b, strict=True):
        for at in range(0, x.shape[0], LINES):
            yield x[at:at + LINES], y[at:at + LINES]


def floats(planes: Sequence[np.ndarray]) -> np.ndarray:
    """Red, green and blue as the effects take them."""
    out = np.empty((3, *planes[0].shape), np.float32)
    for k, plane in enumerate(planes):
        for x, y in _pieces(plane[None], out[k:k + 1]):
            np.multiply(x, np.float32(1 / 255), out=y)
    return out


def levels(drawn: np.ndarray) -> np.ndarray:
    """And back."""
    out, some = np.empty(drawn.shape, np.uint8), np.empty((LINES, drawn.shape[2]), np.float32)
    for x, y in _pieces(drawn, out):
        t = some[:len(x)]
        np.multiply(x, 255, out=t)
        np.add(t, 0.5, out=t)
        np.clip(t, 0, 255, out=t)
        np.copyto(y, t, casting="unsafe")
    return out


# -- drawing folders of pictures -----------------------------------------------------------------
class Drawer:
    def __init__(self, card: Card, effects: Any, quality: str, scale: int):
        self.card, self.scale = card, scale
        self.effect = effects.VideoSuperRes(
            quality=effects.VideoSuperRes.QualityLevel[quality])
        self.held: Held | None = None
        self.room: Room | None = None

    def _sized(self, height: int, width: int) -> tuple[Held, Room]:
        if self.held is None or self.room is None or self.held.shape != (3, height, width):
            if self.held is not None and self.room is not None:
                self.held.free()
                self.room.close()
            self.held = Held(self.card, height, width)
            self.room = Room(self.card, (3, height * self.scale, width * self.scale), np.float32,
                             HANDS + 2)
            self.effect.output_width = width * self.scale
            self.effect.output_height = height * self.scale
            self.effect.load()
        return self.held, self.room

    def one(self, picture: np.ndarray) -> tuple[np.ndarray, Room]:
        held, room = self._sized(*picture.shape[1:])
        return self.card.fetch(self.effect.run(held.put(picture)).image, room.free.get()), room

    def folder(self, before: Path, after: Path, kind: str) -> None:
        # plane by plane: anything else has Python copy pixels, with the other threads waiting
        def read(path: Path) -> np.ndarray:
            with Image.open(path) as im:
                return floats([np.asarray(x) for x in im.convert("RGB").split()])

        def write(name: str, drawn: np.ndarray, room: Room) -> None:
            size = drawn.shape[2], drawn.shape[1]
            try:
                planes = levels(drawn)
            finally:
                room.free.put(drawn)
            im = Image.merge("RGB", [Image.frombuffer("L", size, x, "raw", "L", 0, 1)
                                     for x in planes])
            if kind == "png":
                im.save(after / f"{name}.png", compress_level=1)
            else:  # a video keeps colours at half the size
                im.save(after / f"{name}.jpg", quality=97, subsampling=0 if self.scale == 1 else 2)
        paths = sorted(before.iterdir())
        with ThreadPoolExecutor(HANDS) as ex:
            for at in range(0, len(paths), 2 * HANDS):  # so many are held at a time
                some = paths[at:at + 2 * HANDS]
                jobs = [ex.submit(write, path.stem, *self.one(picture))
                        for path, picture in zip(some, ex.map(read, some), strict=True)]
                for job in jobs:
                    job.result()


def draw(card: Card, effects: Any, quality: str, scale: str) -> None:
    drawer, answers = Drawer(card, effects, quality, int(scale)), sys.stdout
    for line in sys.stdin:
        job, said = json.loads(line), {}
        try:
            drawer.folder(Path(job["before"]), Path(job["after"]), job["kind"])
        except Exception as exc:  # noqa: BLE001 - it is said where the job came from
            said = {"error": f"{exc}" or type(exc).__name__}
        print(json.dumps(said), file=answers, flush=True)


# -- colours of the finished pictures -------------------------------------------------------------
def hdr(card: Card, effects: Any, width: str, height: str, peak: str) -> None:
    """Reading, the card and writing side by side."""
    w, h = int(width), int(height)
    effect, held = effects.TrueHDR(luminance=int(peak)), Held(card, h, w)
    room = Room(card, (h, w), np.uint32, 6)
    came: queue.Queue[np.ndarray | None] = queue.Queue(4)
    made: queue.Queue[np.ndarray | None] = queue.Queue(4)
    over = threading.Event()  # nobody reads what comes out any more

    def read() -> None:
        while not over.is_set():
            raw = sys.stdin.buffer.read(3 * w * h)
            if len(raw) < 3 * w * h:
                break
            green, blue, red = np.frombuffer(raw, np.uint8).reshape(3, h, w)
            came.put(floats((red, green, blue)))
        came.put(None)

    def write() -> None:
        while (picture := made.get()) is not None:
            try:
                if not over.is_set():
                    sys.stdout.buffer.write(picture.data)
                    sys.stdout.buffer.flush()
            except OSError:  # it stopped, and says why itself
                over.set()
            room.free.put(picture)
    threads = [threading.Thread(target=f, daemon=True) for f in (read, write)]
    for t in threads:
        t.start()
    while (picture := came.get()) is not None:
        if not over.is_set():
            made.put(card.fetch(effect.run(held.put(picture)).image, room.free.get()))
    made.put(None)
    threads[1].join()


def main(what: str, where: str, *more: str) -> None:
    sys.path.insert(0, where)
    import nvvfx  # noqa: PLC0415 - it is only there once its folder is known
    card = Card(Path(nvvfx.__file__).parent / "libs")
    if what == "draw":
        draw(card, nvvfx, *more)
    else:
        hdr(card, nvvfx, *more)
    sys.stdout.flush()
    os._exit(0)  # the driver's own threads sometimes hang while Python takes things down


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except Exception as exc:  # noqa: BLE001 - one line is enough for whoever reads it
        sys.exit(f"{type(exc).__name__}: {exc}")
