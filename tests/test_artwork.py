"""Cover files restored from the embedded pictures (artwork.py, bliss.py restore_artwork/removedirs)."""

import io
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from mutagen.flac import FLAC, Picture
from PIL import Image

import artwork
import bliss


def jpeg(colour: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), colour).save(buf, "JPEG")
    return buf.getvalue()


def make_flac(
    path: Path, disc: int = 1, pictures: dict[int, tuple[int, int, int]] | None = None
) -> Path:
    """A silent FLAC with a DISCNUMBER and one embedded picture per type in `pictures`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, np.zeros(8820, dtype="int16"), 44100, format="FLAC")
    audio = FLAC(path)
    if audio.tags is None:
        audio.add_tags()
    audio["DISCNUMBER"] = [str(disc)]
    for type_, colour in (pictures or {}).items():
        pic = Picture()
        pic.type, pic.mime, pic.data, pic.width, pic.height = (
            type_,
            "image/jpeg",
            jpeg(colour),
            64,
            64,
        )
        audio.add_picture(pic)
    audio.save()
    return path


PICTURES = {artwork.FRONT: (200, 0, 0), artwork.BACK: (0, 200, 0)}


def names(album: Path) -> set[str]:
    return {p.relative_to(album).as_posix() for p in album.rglob("*.jpg")}


@pytest.fixture
def album(tmp_path: Path) -> Path:
    folder = tmp_path / "Artist" / "Album"
    make_flac(folder / "01_01_One.flac", pictures=PICTURES)
    make_flac(folder / "01_02_Two.flac", pictures=PICTURES)
    return folder


def test_restore_writes_every_cover_file(album: Path) -> None:
    artwork.restore(album)
    assert names(album) == {"folder.jpg", "Artwork/00 front.jpg", "Artwork/01 back.jpg"}


def test_restore_never_overwrites_a_file(album: Path) -> None:
    (album / "folder.jpg").write_bytes(b"mine")
    artwork.restore(album)
    assert (album / "folder.jpg").read_bytes() == b"mine"
    assert (album / "Artwork" / "01 back.jpg").is_file()


def test_a_complete_album_is_not_read(album: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    artwork.restore(album)

    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("the album was read")

    monkeypatch.setattr(artwork, "read_files", boom)
    assert artwork.restore(album) == []


def test_every_disc_folder_gets_its_own_set(tmp_path: Path) -> None:
    box = tmp_path / "Artist" / "Box"
    make_flac(box / "Disc 1" / "01_01_A.flac", disc=1, pictures={artwork.FRONT: (1, 2, 3)})
    make_flac(box / "Disc 2" / "02_01_B.flac", disc=2, pictures={artwork.FRONT: (9, 8, 7)})
    artwork.restore(box)
    assert names(box) == {
        "folder.jpg",
        "Artwork/00 front.jpg",
        "Disc 1/folder.jpg",
        "Disc 1/Artwork/00 front.jpg",
        "Disc 2/folder.jpg",
        "Disc 2/Artwork/00 front.jpg",
    }


def test_removedirs_keeps_artwork_next_to_music(album: Path) -> None:
    artwork.restore(album)
    leftover = album.parent / "Old"
    (leftover / "Artwork").mkdir(parents=True)
    (leftover / "Artwork" / "00 front.jpg").write_bytes(b"x")
    (leftover / "notes.nfo").write_text("x")
    bliss.removedirs(str(album.parent.parent))
    assert names(album) == {"folder.jpg", "Artwork/00 front.jpg", "Artwork/01 back.jpg"}
    assert not leftover.exists()  # no music under it: its files and folders are removed as before


def test_restore_artwork_after_the_cleanup_deleted_the_folder(
    album: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artwork.restore(album)
    for f in (album / "Artwork").iterdir():
        f.unlink()
    (album / "Artwork").rmdir()
    bliss.restore_artwork(str(tmp_path), full=True)
    assert names(album) == {"folder.jpg", "Artwork/00 front.jpg", "Artwork/01 back.jpg"}
