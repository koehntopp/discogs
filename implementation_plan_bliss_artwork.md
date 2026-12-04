# Implementation plan: one rule for cover sidecars, shared by bliss.py and Tagwright

## Rule (decided by the owner)

The pictures embedded in the FLAC files are the only source of artwork (artwork types, Tagwright ADR
0090). `folder.jpg` and `Artwork/` are copies derived from them. `bliss.py` is the CLI version of
Tagwright: after it has moved or renamed an album it restores the copies the same way Tagwright does
(`pipeline/artwork.py`: `sidecar_names`, `rebuild`, ADR 0091/0098/0104/0105), from the embedded pictures,
with the same names. Nothing is "moved along"; a copy is recreated where it is missing.

## Problem

`bliss.py --full` ends with `removedirs()`, which deletes every directory without FLAC/MP3 and every
file in it. That removed the `Artwork/` folder of all 830 library albums on 2026-12-04, including ones
Tagwright had just written into the freshly renamed folder (the watcher writes `folder.jpg` and
`Artwork/` when tracks land in a folder; bliss then deleted `Artwork/`, `folder.jpg` survived because
the folder has tracks). Tagwright can only repair a partial set: its full pass (ADR 0104/0105) writes
`folder.jpg` and `Artwork/00 front.jpg` only, not the back, leaflet and media files; those come back
only through `artwork.rebuild`, which runs after an inspector edit or a run on one album.

## Changes

### 1. Discogs repository: `bliss.py` restores the copies

- After the move loops of `movefiles()` and `ingestfiles()` and after `removedirs()`, every album touched
  in the run (and with `--full`, every album) gets its missing cover files written from the embedded
  pictures: per folder with tracks (album folder, each `Disc N`), `folder.jpg`, `Artwork/NN type.jpg`
  as in Tagwright ADR 0098, `Artwork/00 front.jpg`, the box cover in the box folder. Nothing existing
  is overwritten (ADR 0091 rule); a complete album is not read.
- `removedirs()` runs first and may delete copies; restoring after it makes the run end complete, and
  it also skips an `Artwork/` whose parent has music so it does not delete and rewrite on every run.
- Code source (decision needed, see below): the artwork functions of Tagwright's `pipeline/artwork.py`.
- Docs, same commit: `SPEC.md`, `docs/adr/0005-...md` section 1, `README.md`, `docs/tag-schema.md` not
  affected. Tests in a temp directory with synthetic FLACs carrying pictures.

### 2. Tagwright repository: no change needed (checked 2026-12-04)

An earlier version of this plan proposed an ADR 0122 because the full pass was thought to restore only
the front cover. It does not: `_backfill_art` (`library/watcher.py`) calls `artwork.export`, which
writes every missing file of every type, and skips only an album that has `folder.jpg` and
`Artwork/00 front.jpg` in every folder with tracks. `TestCoverBackfill` already covers an album whose
`folder.jpg` stays while `Artwork/` is missing. bliss.py uses the same completeness check (`restore`),
so the two behave the same. The one gap both share: an album with `folder.jpg` and `00 front.jpg` but a
missing back or booklet file is not detected without reading the pictures.

### 3. One-off repair

Run `bliss.py --full` (or Re-analyze in Tagwright) to restore the deleted `Artwork/` folders; check
two albums (one single disc, one box) against their embedded pictures before and after.

## Open points

- **How bliss gets the artwork code** (the Discogs repository has none; Tagwright's `pipeline/artwork.py`
  is 307 lines and needs `audio.py`, `covers.py`, `layout.py`, Pillow, mutagen):
  a. copy the needed functions into a new `artwork.py` here, with a sync check like `tagwright-macos`
     has (duplicated code, drifts without the check);
  b. bliss imports Tagwright's `pipeline` package from a configured path (one implementation, but couples
     the repositories and the Docker image needs the checkout);
  c. bliss asks the running Tagwright (`tagwright_url`, already a setting) to rebuild an album (needs a
     new endpoint; one implementation, bliss needs Tagwright running).
  Recommendation: a, with a sync check, because both programs stay standalone.

- Cost of the pass: it opens the audio files of albums whose cover-file set is incomplete; for the 830
  deleted albums that is one full read of the library's embedded pictures, as the 2026-11 backfill did.
