#!/usr/bin/env -S uv run
# /// script
# dependencies = [
#   "structlog",
#   "rich",
# ]
# ///
"""mp3sync.py — Sync a FLAC library into an MP3 mirror, focused on speed.

Mirrors <source> into <dest>: every FLAC at <source>/<rel> gets an MP3 at
<dest>/<rel with .mp3 suffix>, transcoded with ffmpeg (libmp3lame VBR q2, the
same encoding bliss.py uses). The diff is two directory walks and set arithmetic
on relative paths: no tag is ever read, existing MP3s are skipped without being
opened, and missing files are transcoded in parallel. MP3s under <dest> without
a FLAC counterpart are deleted (rsync-style); --no-prune keeps them.

    ./mp3sync.py /Volumes/FLAC /Volumes/mp3
    ./mp3sync.py SOURCE DEST --jobs 16 --dry-run

The FLAC directory structure is mirrored exactly as it is on disk; run bliss.py
first if the source still needs organising. No tags, no artwork, no config roots.
"""

import argparse
import os
import shutil
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from log import logger, success
from scan_progress import scan_progress


def _nfd(path: str) -> str:
    """Unicode NFD form of a path, for comparison on case/normalisation-insensitive volumes."""
    return unicodedata.normalize("NFD", path)


def scan_rel_files(root: Path, suffix: str) -> list[Path]:
    """All files under root ending in suffix (case-insensitive), as paths relative to root."""
    rels: list[Path] = []
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if name.lower().endswith(suffix):
                rels.append((Path(dirpath) / name).relative_to(root))
    return rels


def mp3_rel(rel: Path) -> Path:
    """Mirrored MP3 relative path for a source-relative FLAC path."""
    return rel.with_suffix(".mp3")


def transcode_one(flac_path: Path, target: Path) -> tuple[Path, str | None]:
    """Transcode one FLAC to its MP3 target; returns (target, error message or None).

    ffmpeg writes to a per-run temporary name (the .mp3 suffix matters: ffmpeg picks
    the output format from the extension), then os.replace() moves it into place, so an
    interrupted run never leaves a half-written file that counts as complete.
    Unlike bliss.py, no -vsync: it was dropped in ffmpeg 9 and does nothing for an
    audio-only FLAC input anyway.
    """
    tmp = target.with_name(f"{target.stem}.tmp{os.getpid()}.mp3")
    cmd = [
        "ffmpeg",
        "-loglevel",
        "error",
        "-i",
        str(flac_path),
        "-codec:a",
        "libmp3lame",
        "-qscale:a",
        "2",
        str(tmp),
    ]
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        ret = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as e:
        return target, str(e)
    if ret.returncode != 0:
        tmp.unlink(missing_ok=True)
        return target, ret.stderr.strip() or f"exit code {ret.returncode}"
    os.replace(tmp, target)
    return target, None


def prune_stale(dest_root: Path, stale: list[Path], dry_run: bool) -> int:
    """Delete MP3s under dest_root that have no FLAC counterpart; remove empty dirs left behind.

    Args:
        dest_root: Destination library root.
        stale: Destination-relative paths of the MP3s to delete.
        dry_run: When True, count instead of deleting.

    Returns:
        Number of MP3s deleted (or that would be deleted in dry-run mode).
    """
    deleted = 0
    for rel in stale:
        path = dest_root / rel
        if dry_run:
            deleted += 1
            continue
        try:
            path.unlink()
            deleted += 1
            logger.warning(f"Removed stale MP3 {path}")
        except OSError as e:
            logger.error(f"Could not remove {path}: {e}")
    if not dry_run:
        remove_empty_dirs(dest_root)
    return deleted


def remove_empty_dirs(dest_root: Path) -> None:
    """Recursively remove directories under dest_root that contain nothing (never the root)."""
    for dirpath, dirs, files in os.walk(dest_root, topdown=False):
        if Path(dirpath) == dest_root or dirs or files:
            continue
        try:
            os.rmdir(dirpath)
        except OSError as e:
            logger.warning(f"Could not remove empty directory {dirpath}: {e}")


def sync(
    source: str,
    dest: str,
    jobs: int = 8,
    force: bool = False,
    prune: bool = True,
    dry_run: bool = False,
) -> None:
    """Sync the FLAC library at source into the MP3 mirror at dest.

    Walks both trees once, diffs the mirrored relative paths (NFD-normalised), deletes
    stale MP3s unless prune is off, and transcodes missing files with up to jobs
    parallel ffmpeg workers. Existing MP3s are neither read nor rewritten unless force.

    Args:
        source: FLAC library root.
        dest: MP3 mirror root.
        jobs: Number of parallel ffmpeg workers.
        force: Re-transcode even when the MP3 exists.
        prune: Delete MP3s without a FLAC counterpart (and empty directories).
        dry_run: Report what would happen without creating or deleting anything.
    """
    src = Path(source)
    dst = Path(dest)
    if not src.is_dir():
        logger.error(f"Source is not a directory: {source}")
        sys.exit(1)
    if dst.exists() and not dst.is_dir():
        logger.error(f"Destination is not a directory: {dest}")
        sys.exit(1)

    flacs = scan_rel_files(src, ".flac")
    if not flacs:
        logger.warning(f"No FLAC files under {source}")
        return

    # One walk of each tree; the diff is set arithmetic on NFD-normalised relative paths.
    expected = {mp3_rel(rel) for rel in flacs}
    expected_keys = {_nfd(str(rel)) for rel in expected}
    existing_rels = scan_rel_files(dst, ".mp3") if dst.is_dir() else []
    existing = {rel: _nfd(str(rel)) for rel in existing_rels}
    existing_keys = set(existing.values())

    missing = [rel for rel in flacs if force or _nfd(str(mp3_rel(rel))) not in existing_keys]
    stale = [rel for rel, key in existing.items() if key not in expected_keys] if prune else []

    if dry_run:
        success(f"Dry run: would create {len(missing)} MP3(s), delete {len(stale)} stale MP3(s)")
        return

    total = len(flacs) + len(stale)
    created = failed = deleted = 0
    with scan_progress(total, "Syncing MP3s", Created=0, Failed=0, Deleted=0) as tick:
        if stale:
            deleted = prune_stale(dst, stale, dry_run)
            tick(len(stale), Deleted=deleted)
        dst.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = [pool.submit(transcode_one, src / rel, dst / mp3_rel(rel)) for rel in missing]
            for future in as_completed(futures):
                target, err = future.result()
                if err:
                    failed += 1
                    logger.error(f"MP3 transcoding failed for {target}: {err}")
                else:
                    created += 1
                tick(Created=created, Failed=failed)

    logger.info(f"Scanned {len(flacs)} FLAC(s) in {source}")
    if created or failed or deleted:
        success(
            f"Synced {dest}: created {created}, deleted {deleted}, failed {failed}, "
            f"skipped {len(flacs) - len(missing)}"
        )
    else:
        success(f"{dest} already up to date ({len(flacs)} FLACs, nothing to do)")


def main() -> None:
    """Entry point: parse arguments and run the FLAC to MP3 sync."""
    parser = argparse.ArgumentParser(
        description="Sync a FLAC library into an MP3 mirror (parallel ffmpeg transcoding)"
    )
    parser.add_argument("source", help="FLAC library root")
    parser.add_argument("dest", help="MP3 mirror root")
    parser.add_argument("--jobs", type=int, default=8, help="parallel ffmpeg workers (default 8)")
    parser.add_argument(
        "--no-prune",
        action="store_true",
        help="keep MP3s that have no FLAC counterpart (default: delete them)",
    )
    parser.add_argument(
        "--force", action="store_true", help="re-transcode even when the MP3 exists"
    )
    parser.add_argument("--dry-run", action="store_true", help="report only, change nothing")
    args = parser.parse_args()

    if shutil.which("ffmpeg") is None:
        logger.error("ffmpeg not found in PATH")
        sys.exit(1)
    if args.jobs < 1:
        logger.error(f"--jobs must be at least 1, got {args.jobs}")
        sys.exit(1)

    sync(
        args.source,
        args.dest,
        jobs=args.jobs,
        force=args.force,
        prune=not args.no_prune,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
