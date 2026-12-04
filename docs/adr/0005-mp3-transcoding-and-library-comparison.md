# ADR 0005: Library Organization, MP3 Mirror Sync, and Pipeline Orchestration Architecture

- **Status**: Accepted
- **Date**: 2026-08-01 (Updated)
- **Authors**: Discogs Project Maintainers

## Context

The Discogs Music Library Manager includes core tools for managing and organizing music collections across local and network storage volumes:
1. **Library & File Organization (`bliss.py`)**: Reorganizes FLAC files into canonical directory structures and track filename patterns.
2. **MP3 Mirror Sync (`bliss.py --mp3`)**: Transcodes FLAC tracks under `flacroot` to a mirrored MP3 tree under `mp3root` using `ffmpeg`.
3. **Pipeline Orchestration (`nzbfix.py`)**: Post-download enrichment pipeline for new album ingest.

---

## Decision

We establish the following architectural rules for library organization, MP3 mirror transcoding, and pipeline orchestration:

### 1. `bliss.py` File and Directory Organization Contract
* **Canonical Destination Path**:
  Every FLAC file is moved into the canonical structure:
  `<flacroot>/<Artist>/<Album_Version>/<disc_zz>_<track_zz>_<Title>.flac`
  and, for a multi-disc album (Roon box set, ADR 0008 §2):
  `<flacroot>/<Artist>/<Album_Version>/Disc <n>/<disc_zz>_<track_zz>_<Title>.flac`
  An album is multi-disc when, among the files of the run, any has `DISCNUMBER` > 1 or a disc
  total > 1 (`1/2`, `DISCTOTAL`, `TOTALDISCS`), or when its album directory already has `Disc N`
  subfolders. Single-disc albums stay flat. `--full` and the no-flag quick scan migrate existing flat multi-disc albums.
  Every other script treats a disc folder (`Disc N`, or `CD N` in any case, which Roon also accepts) as part of its parent album through the shared
  `disc_layout.py` (`fixtags.py`, `album_list.py`, `webui.py`, `lrc_count.py`, `migrate_tags.py`,
  `calculate_dr.py`, so `ALBUM_DR` is the mean over all discs).

* **Component Derivation & `clean()` Sanitization**:
  * **`<Artist>`**: Derived from `clean(ALBUMARTIST or ARTIST or "Unknown Artist")`. `ALBUM_ARTIST_OVERRIDE` is deliberately not consulted here — `fixtags.py` already writes it straight into `ALBUMARTIST` when set (see ADR 0002 §5), so every other consumer reads the corrected value from the real tag rather than checking the override itself.
  * **`<Album_Version>`**: Derived from `clean(f"{ALBUM} {VERSION}".strip())`. Combines clean master title and plain-text version tag. Since `VERSION` includes a `DR<xx>` score and a parenthesized catalog number when available (ADR 0002 §5), directory names change whenever `ALBUM_DR` is recalculated — an accepted trade-off for making that information visible in Roon.
  * **`Disc <n>`**: unpadded `DISCNUMBER`, only for multi-disc albums (see above).
  * **`<disc_zz>`**: 2-digit zero-padded `DISCNUMBER` (`01`, `02`). Splits total track strings (e.g. `1/2` $\rightarrow$ `01`). Defaults to `01`.
  * **`<track_zz>`**: 2-digit zero-padded `TRACKNUMBER` (`01`, `07`). Splits total track strings (e.g. `7/12` $\rightarrow$ `07`). Defaults to `00`.
  * **`<Title>`**: Derived from `clean(TITLE or "Unknown Title")`.

* **Sanitization Rules (`clean()`)**:
  * Transliterates German umlauts (`ä` $\rightarrow$ `ae`, `ö` $\rightarrow$ `oe`, `ü` $\rightarrow$ `ue`, `Ä` $\rightarrow$ `Ae`, `Ö` $\rightarrow$ `Oe`, `Ü` $\rightarrow$ `Ue`, `ß` $\rightarrow$ `ss`).
  * Strips non-alphanumeric punctuation via Unicode NFKD normalization.
  * Replaces whitespace runs with single underscores (`_`).

* **NFD Normalization & Collision Safety**:
  * Source vs destination path comparison MUST use `unicodedata.normalize('NFD', path)` (HFS+/macOS composes and decomposes names) and is **case-sensitive**: a path that differs from the tags only in case is wrong and is corrected. A case-insensitive share answers a plain mkdir or move of such a path with `[Errno 17]`, so the existing directory or file is renamed in place via a temporary name (`bliss.py` `_rename_case`) before directories are created. If two files of one run want different spellings of one folder, the first wins and the later ones are skipped with a warning (otherwise the folder would flip back and forth).
  * Snapshot file lists (`flac_files = [str(PurePosixPath(p)) for p in ...]`) MUST be pre-buffered before move loops to prevent live generator re-discovery of moved files.
  * Target collision protection: `bliss.py` refuses to move a file if `tobefullname` already exists.

* **Cover Files (`folder.jpg`, `Artwork/`)**: `bliss.py` is the command line version of Tagwright and handles cover files as Tagwright does (Tagwright ADR 0090, 0091, 0098, 0104, 0105). Embedded pictures are the only source of artwork; the files are derived copies and are never moved. After the moves and `removedirs`, `restore_artwork()` writes the missing files from the pictures (the albums touched in the run, every album with `--full`), never overwriting one and not reading an album that has `folder.jpg` and `Artwork/00 front.jpg` in each folder with tracks. `removedirs` skips an `Artwork/` whose parent still has music. The code is `artwork.py`, a copy of Tagwright's `pipeline/artwork.py` (each repository stays self-contained); `check_artwork_sync.py` fails when the copy drifts. This replaced the cleanup deleting every `Artwork/` folder of the library on 2026-12-04.

* **Subcommand Execution Modes**:
  * `--ingest DIR`: Ingests files from `DIR` into `flacroot`, reorganizes them, and cleans up empty source directories.
  * `--full`: Scans entire `flacroot` recursively.
  * `--mp3`: Syncs MP3 mirror tree under `mp3root`.
  * Default (`bliss.py` with no flags): Quick scan of root-level files inside `flacroot`, plus existing flat multi-disc albums (found from the `<disc_zz>_` filename prefix, no tag reads), which are moved into `Disc N` subfolders without `--full`.

### 2. Post-Download Pipeline Orchestration (`nzbfix.py`)
* **Sequential 6-Step Processing Order**:
  When `nzbfix.py <directory>` is executed (via CLI or Web UI reprocess button), it MUST execute the following 6 stages sequentially:
  1. **`dot_clean`**: Strips macOS `._*` resource fork sidecar files.
  2. **`calculate_dr.py`**: Computes track and album Dynamic Range scores (`DYNAMIC_RANGE`, `ALBUM_DR`).
  3. **`rsgain`**: Computes EBU R 128 ReplayGain tags (`REPLAYGAIN_TRACK_GAIN`, `REPLAYGAIN_ALBUM_GAIN`, etc.) using a temporary `rsgain.ini` preset (`TagMode=i`).
  4. **`calculate_fp.py`**: Computes AcoustID acoustic fingerprints (`ACOUSTID_FINGERPRINT`).
  5. **`fixtags.py`**: Queries Discogs API, enriches metadata, and resizes embedded cover art (`cover_max_size`).
  6. **`update_lyrics.py`**: Queries `lrclib.net` for synced/unsynced lyrics, embeds `LYRICS` tags, and exports sidecar files.
* **Signal Handling & Temporary Cleanup**:
  * Installs a `signal.SIGINT` (Ctrl+C) handler to terminate active `rsgain` child processes and unlink temporary `rsgain.ini` preset files on interrupt.

### 3. MP3 Mirror Sync (`bliss.py --mp3`)
* **Relative Path Resolution**: MP3 target paths MUST be resolved using `os.path.relpath(flacfilename, flacroot)` under `mp3root`.
* **Explicit Parent Directory Creation**: `mp3_path.parent.mkdir(parents=True, exist_ok=True)` MUST be called immediately before invoking `ffmpeg`, guaranteeing output directories exist.
* **Captured `ffmpeg` Stderr & Explicit Error Logging**:
  * `subprocess.run(flac2mp3, capture_output=True, text=True)` captures `ffmpeg` error output.
  * On non-zero exit codes, `bliss.py` logs an explicit `logger.error` containing track filename, album title, and `ffmpeg` error text.
* **Rich Progress Bar & Per-Album Success**:
  * Renders a Rich progress bar (`Progress(..., disable=not _is_tty)`) in TTY mode.
  * Emits `success(f'Transcoded {count} MP3 track(s) for album {album_name}')` upon completing each album.

---

## Consequences

### Positive
* **Deterministic Disk Layout**: `bliss.py` guarantees uniform `<Artist>/<Album_Version>/<disc_zz>_<track_zz>_<Title>.flac` path structures across the entire library.
* **Predictable 6-Step Ingest**: Every newly ingested album undergoes identical, deterministic enrichment (`dot_clean` $\rightarrow$ `DR` $\rightarrow$ `ReplayGain` $\rightarrow$ `AcoustID` $\rightarrow$ `Discogs` $\rightarrow$ `Lyrics`).
* **HFS+ Unicode Safety**: NFD normalization prevents re-move loops on macOS/HFS+ filesystems; case-only name differences are renamed in place instead of being ignored.
* **100% Reliability for MP3 Mirror Sync**: Destination directories exist before `ffmpeg` runs.
