"""artwork.py: the cover files written beside an album, from the pictures embedded in its FLACs.

A copy of the cover-file part of Tagwright's `pipeline/artwork.py` (ADR 0090, 0091, 0098, 0104, 0105),
so that bliss.py, the command line version of Tagwright, writes `folder.jpg` and `Artwork/` exactly as
Tagwright does. The embedded pictures are the only source of artwork; the files are derived copies.

The functions and constants between the markers below are generated from the Tagwright file and must
stay equal to it; `check_artwork_sync.py` compares them. Change them in Tagwright first, then copy.
Only the three helpers before the marker (`tag`, `open_audio`, `flacs`) and `restore` are local.

No CLI.
"""

import hashlib
import io
import logging
import re
from pathlib import Path

from mutagen import MutagenError
from mutagen.flac import FLAC, Picture
from PIL import Image, UnidentifiedImageError

from disc_layout import album_flacs

log = logging.getLogger(__name__)

type Audio = FLAC
type Cover = Picture
type Tags = dict[str, list[str]]


def tag(t: Tags, *keys: str) -> str:
    """The first non-empty value of the keys, in order ('' if none)."""
    for k in keys:
        v = t.get(k)
        if v:
            return v[0]
    return ""


def open_audio(path: Path | str) -> Audio:
    """Open a FLAC file; mutagen's own errors are raised for a damaged file."""
    return FLAC(path)


def flacs(album: Path) -> list[Path]:
    """The FLAC files of an album: those in its own folder and those in its Disc N folders."""
    return [Path(p) for p in album_flacs(str(album))]


# --- begin copy of Tagwright pipeline/artwork.py ---
FRONT = 3

BACK = 4

LEAFLET = 5

MEDIA = 6

UNTYPED = 0

BOX = 100  # pseudo-type of the API: a front cover described BOX_DESC, never written as a picture type (ADR 0099)

BOX_DESC = "Box set"

TYPES = (FRONT, BACK, LEAFLET, MEDIA)

FRONT_COPY = "Artwork/00 front.jpg"

JPEG_MAGIC = b"\xff\xd8"


def is_box(pic: Cover) -> bool:
    """The box-set cover: a front picture described `Box set` (ADR 0099)."""
    return pic.type == FRONT and (pic.desc or "").strip().casefold() == BOX_DESC.casefold()


def kind(pic: Cover) -> int:
    """The group a picture belongs to: its type, or BOX for the box-set cover."""
    return BOX if is_box(pic) else pic.type


def disc_of(audio: Audio) -> int:
    """The disc of a file: the leading number of DISCNUMBER, else disc 1 (ADR 0098)."""
    m = re.match(r"\s*(\d+)", tag(audio.tags or {}, "DISCNUMBER"))
    return int(m[1]) if m else 1


def read_files(paths: list[Path], disc: int | None = None) -> dict[int, list[Cover]]:
    """The distinct pictures of these files by type; with `disc`, only the files of that disc."""
    out: dict[int, list[Cover]] = {t: [] for t in (*TYPES, UNTYPED, BOX)}
    seen: dict[int, set[str]] = {t: set() for t in out}
    for path in paths:
        try:
            audio = open_audio(path)
            if disc is not None and disc_of(audio) != disc:
                continue
            pictures = audio.pictures
        except (MutagenError, OSError, ValueError) as e:
            log.warning("Could not read the pictures of %s: %s", path, e)
            continue
        for pic in pictures:
            group = kind(pic)
            if group not in out or not pic.data:
                continue
            key = hashlib.sha256(pic.data).hexdigest()
            if key in seen[group]:
                continue
            seen[group].add(key)
            out[group].append(pic)
    return out


def front_picture(groups: dict[int, list[Cover]]) -> Cover | None:
    """The front cover: type 3, else an untyped picture from an older tagger (ADR 0090)."""
    return next(iter(groups[FRONT]), None) or next(iter(groups[UNTYPED]), None)


def sidecar_names(
    groups: dict[int, list[Cover]], front: Cover | None = None
) -> list[tuple[str, Cover]]:
    """The artwork files to write under an album: `folder.jpg` for the front (or `front`, ADR 0099) and its copy
    `Artwork/00 front.jpg` (ADR 0105), then numbered `Artwork/` files for back, leaflet and media in type order
    (ADR 0091)."""
    out: list[tuple[str, Cover]] = []
    if pic := front or front_picture(groups) or next(iter(groups.get(BOX, [])), None):
        out += [("folder.jpg", pic), (FRONT_COPY, pic)]
    counters = {BACK: 0, LEAFLET: 0, MEDIA: 0}
    names = {BACK: "back", LEAFLET: "booklet", MEDIA: "disc"}
    index = 0
    for type_ in (BACK, LEAFLET, MEDIA):
        for pic in groups[type_]:
            index += 1
            counters[type_] += 1
            n = counters[type_]
            stem = names[type_]
            suffix = f"-{n:02d}" if n > 1 or type_ == LEAFLET else ""
            out.append((f"Artwork/{index:02d} {stem}{suffix}.jpg", pic))
    return out


def _write_image(path: Path, pic: Cover, overwrite: bool = False) -> None:
    """Write one sidecar as JPEG; an existing file is replaced only with `overwrite` (ADR 0091, 0098)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = pic.data
    if not data.startswith(JPEG_MAGIC):
        try:
            with Image.open(io.BytesIO(data)) as im:
                buf = io.BytesIO()
                im.convert("RGB").save(buf, "JPEG", quality=90)
                data = buf.getvalue()
        except (OSError, ValueError, UnidentifiedImageError):
            pass  # keep the original bytes rather than lose the art
    with path.open("wb" if overwrite else "xb") as out:
        out.write(data)


def folder_sets(album_dir: Path, by_dir: dict[Path, list[Path]]) -> list[tuple[Path, Cover]]:
    """The cover files of an album whose audio files sit in the folders of `by_dir` (ADR 0098): every folder gets
    the set of its own files; when the album folder itself holds no audio (disc folders), it gets only folder.jpg.
    The album folder's folder.jpg is the box cover, else the first disc's front; a disc folder without a front of
    its own gets the box cover (ADR 0099)."""
    out: list[tuple[Path, Cover]] = []
    per_dir = {d: read_files(by_dir[d]) for d in sorted(by_dir)}
    box = next((g[BOX][0] for g in per_dir.values() if g[BOX]), None)
    first_front = None
    for d, groups in per_dir.items():
        # the album folder shows the box cover; a disc folder its own front, else the box (ADR 0099)
        front = box if d == album_dir and box else front_picture(groups) or box
        out += [(d / name, pic) for name, pic in sidecar_names(groups, front)]
        if first_front is None:
            first_front = front_picture(groups)
    if album_dir not in by_dir and (top := box or first_front) is not None:
        out[:0] = [(album_dir / "folder.jpg", top), (album_dir / FRONT_COPY, top)]
    return out


def _by_dir(album_dir: Path) -> dict[Path, list[Path]]:
    by_dir: dict[Path, list[Path]] = {}
    for path in flacs(album_dir):
        by_dir.setdefault(path.parent, []).append(path)
    return by_dir


def export(album_dir: Path) -> list[str]:
    """Create the missing cover files of an album in place from its embedded art; existing files stay (ADR 0091)."""
    return _write_all(album_dir, folder_sets(album_dir, _by_dir(album_dir)), overwrite=False)


def rebuild(album_dir: Path) -> list[str]:
    """Make a library album's cover files match its embedded art (ADR 0098): rewrite every file, delete folder.jpg
    and Artwork/ files no picture backs any more, and remove an emptied Artwork/ folder."""
    by_dir = _by_dir(album_dir)
    items = folder_sets(album_dir, by_dir)
    wanted = {path for path, _ in items}
    for d in {album_dir, *by_dir}:
        art = d / "Artwork"
        stale = [d / "folder.jpg", *(art.iterdir() if art.is_dir() else [])]
        for path in stale:
            if path not in wanted and path.is_file():
                try:
                    path.unlink()
                    log.info("Removed the stale artwork file %s", path)
                except OSError as e:
                    log.warning("Could not remove %s: %s", path, e)
        if art.is_dir() and not any(art.iterdir()):
            art.rmdir()
    return _write_all(album_dir, items, overwrite=True)


def _write_all(base: Path, items: list[tuple[Path, Cover]], overwrite: bool) -> list[str]:
    written: list[str] = []
    for dst, pic in items:
        if dst.exists() and not overwrite:
            continue
        try:
            _write_image(dst, pic, overwrite)
            written.append(dst.relative_to(base).as_posix())
        except OSError as e:
            log.warning("Could not write %s: %s", dst, e)
    if written:
        log.info("Wrote %d artwork file(s) for %s", len(written), base.name)
    return written


# --- end copy ---


def restore(album_dir: Path) -> list[str]:
    """Write the cover files an album is missing; an album that has them all is not read.

    Complete means every folder with tracks has `folder.jpg` and `Artwork/00 front.jpg` (the check of
    Tagwright's full pass, ADR 0104, 0105). Nothing existing is overwritten (ADR 0091).
    """
    by_dir = _by_dir(album_dir)
    if by_dir and all((d / "folder.jpg").is_file() and (d / FRONT_COPY).is_file() for d in by_dir):
        return []
    return export(album_dir)
