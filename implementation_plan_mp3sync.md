# Implementation Plan: mp3sync.py

## Goal

A standalone, speed-focused script that mirrors a FLAC library into an MP3 library.
Source and destination are CLI parameters (no `config.py` roots, no `--full` modes).
It creates missing MP3 files, skips existing ones without re-reading anything, and
deletes MP3s at the destination that have no FLAC counterpart (rsync-style; `--no-prune`
opts out). It never touches tags or artwork.

## Command line (decided with user)

```
./mp3sync.py SOURCE DEST [--jobs N] [--no-prune] [--force] [--dry-run]
```

- `SOURCE`: FLAC library root (recursive scan for `*.flac`).
- `DEST`: exactly one MP3 library root. Mirror: `<DEST>/<relative path from SOURCE>.mp3`.
- `--jobs N`: parallel ffmpeg workers (default 8).
- Deletion is the default (rsync-style): MP3s under DEST without a FLAC counterpart
  in SOURCE are deleted, and directories left empty are removed. `--no-prune` keeps
  them (additive-only run).
- `--force`: re-transcode even when the MP3 exists (default: skip existing files).
- `--dry-run`: report what would be created/deleted, transcode nothing.

## Behaviour (mirrors bliss.py createMP3, minus config and tags)

- Path mapping is pure mirroring, exactly like `bliss.createMP3`: relative path under the
  source root, suffix swapped to `.mp3`. No tag is ever read, so no `mutagen`, `artwork`,
  `pathvalidate`, or `slugify` dependency; the MP3 directory structure follows the FLAC
  directory structure as it already is on disk.
- Encoding: `ffmpeg -loglevel error -i <flac> -codec:a libmp3lame -qscale:a 2 -vsync 2`
  (same as bliss.py: LAME VBR quality 2, ~190 kbps).
- `scan_progress` bar per destination pass (label "Syncing MP3s", counters Created/Skipped/Failed).
- `log.py` logging, ruff-clean, PEP 723 header, `#!/usr/bin/env -S uv run` shebang.
- Dependencies: `rich` (via scan_progress/log), `structlog` only. No mutagen.

## Speed measures (vs bliss.py --mp3)

1. **Parallel transcoding.** bliss.py runs ffmpeg serially, one track at a time. mp3sync
   submits `(flac, dest)` pairs to a `ThreadPoolExecutor` (default 8 workers; ffmpeg is an
   external process, so threads suffice and the GIL is irrelevant during subprocess waits).
   The scan itself stays serial (it is cheap: one `os.scandir` walk).
2. **Existence-only diff, zero tag reads.** The existing-file check is `os.path.isfile()`
   on the mirrored target, exactly what bliss.py does for skipping. bliss.py additionally
   reads the FLAC header of every missing file just to log the album name; mp3sync drops
   that (the album name comes from the path, which is already known). Tag reading is
   O(0) instead of O(missing files).
3. **Two walks total.** bliss.py's `--mp3` walks the MP3 tree for `checkMP3()` and then the
   FLAC tree again for `createMP3()`. mp3sync walks the source once and the destination
   once (the destination walk both feeds the skip check and finds stale MP3s to delete);
   the diff is set arithmetic on relative paths, no per-file stat.
4. **NFD-normalised comparison.** Paths are compared after Unicode NFD normalisation
   (like bliss.py's `_nfd`) so a macOS HFS+ destination does not report every file as
   missing and stale.
5. **Atomic writes.** ffmpeg writes to `<stem>.tmp<pid>.mp3` (the `.mp3` suffix matters:
   ffmpeg picks the output format from the extension), then `os.replace()` moves it into
   place, so an interrupted run cannot leave a half-written MP3 that the next run treats
   as complete. A leftover `.tmp<pid>.mp3` from a crash has no FLAC counterpart and is
   removed by the prune walk.
6. **Fresh scan per run, no cache.** Speed comes from parallelism and a cheap diff, not
   from state; re-running is idempotent and fast (all-exists run is just a stat walk).

## Files

- New: `mp3sync.py` (single file, ~200 lines).
- `README.md`: new section for the script and its CLI (required by CLAUDE.md when a new
  script/CLI is added).
- `SPEC.md`: entry for `mp3sync.py` (script overview + CLI reference).
- No ADR needed (no tag contract, no new architectural decision beyond bliss reuse).
- Not imported by anything; `bliss.py` untouched.

## Tests

- No production-data runs (CLAUDE.md rule). Verify on a small fixture under a temp dir:
  a fake FLAC tree (a few files, one multi-disc `Disc 1/` folder), an extra MP3 at the
  destination with no FLAC counterpart, and a leftover `.tmp` file. Check:
  - files created with correct mirrored paths,
  - second run is a no-op (everything skipped, nothing deleted),
  - the stale MP3 and the leftover tmp are deleted by default and kept with `--no-prune`,
  - `--dry-run` creates and deletes nothing,
  - `--force` re-transcodes existing files.

## Decisions (approved by user)

1. Exactly one destination: `SOURCE DEST`.
2. Delete-by-default (rsync-style); `--no-prune` for additive-only runs.
3. Default `--jobs 8`.