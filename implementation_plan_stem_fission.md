# Plan: experiment, stem-fission vs demucs as the vocal separator for lrc_fix.py

Experiment only. No repository source file changes; nothing is written to the library.

## Question

Does stem-fission (facebookresearch, v1.0.0) give whisperx a vocal stem from which more lyric
lines match than the current `demucs --two-stems vocals` (htdemucs), enough to move tracks past
the quality gate (`--min-match` 0.6, `--min-sung` 0.5)? At what cost in time?

## Setup

- stem-fission installed as its own `uv tool` (Python 3.12, torch >= 2.11), separate from the
  lrc_fix environment (torch < 2.6). Weights go to `~/.cache/torch/hub/checkpoints`.
- Test set: tracks from `lrc_suspects_audit.csv` where the text is sung but alignment failed or
  was marginal: `text_ok_not_alignable`, and `text_partial` close to the gate; live tracks for
  the dereverb model. `text_mismatch` (wrong lyrics) is excluded, separation cannot fix it.
- The FLACs are copied from `/Volumes/flac` into the session scratchpad; only the copies are read.
- A scratch harness (PEP 723, same pins as `lrc_fix.py`, imports `lrc_fix` read-only) runs per
  track: demucs -> whisperx, and stem-fission (v1-Small and v1-Large, vocals only; dereverb on
  live tracks) -> whisperx, with the same whisper model, compute type and language as the
  cached run. It scores each transcript with `match_line_times`, `sung_ratio` and
  `alignment_rejection`, and records the separation time.
- The harness has no cache and no tag writes.

## Output

A table per track and variant: line match, sung ratio, gate pass/fail, separation seconds.
A summary with a recommendation. No docs update is needed unless a change to `lrc_fix.py`
follows, which would get its own plan.

## Results (2027-01-01)

Run on an Apple M5 Pro. stem-fission 1.0.0 (git 5f4ab8b), v1-Small, `--stems vocals
--quality medium --device mps`; demucs htdemucs `--two-stems vocals` on CPU, 4 jobs; whisperx
medium int8 on CPU for both. 15 tracks, all failing the gate in the audit. demucs was run twice
because it varies between runs (mean |difference| in line match 0.05, max 0.15); stem-fission once.

Line match / sung ratio, `*` = passes the gate:

| Track | cache | demucs 1 | demucs 2 | stem-fission |
|---|---|---|---|---|
| Springsteen, I'm A Rocker | 0.39/0.53 | 0.48/0.57 | 0.46/0.63 | 0.86/0.74* |
| Cyndi Lauper, Maybe He'll Know (Live) | 0.27/0.60 | 0.24/0.54 | 0.24/0.50 | 0.58/0.54 |
| Don Henley, Dirty Laundry | 0.52/0.88 | 0.49/0.88 | 0.49/0.89 | 0.51/0.90 |
| Eurythmics, Paint A Rumour | 0.42/0.73 | 0.40/0.63 | 0.44/0.60 | 0.40/0.73 |
| Joe Jackson, Throw It Away | 0.52/0.63 | 0.62/0.64* | 0.69/0.67* | 0.66/0.68* |
| Madonna, Into The Groove | 0.53/0.76 | 0.69/0.85* | 0.58/0.87 | 0.61/0.89* |
| Manfred Mann, Blinded By The Light | 0.52/0.55 | 0.53/0.55 | 0.53/0.57 | 0.58/0.58 |
| Queen, Sheer Heart Attack | 0.31/0.60 | 0.31/0.48 | 0.41/0.55 | 0.38/0.53 |
| Roxy Music, Avalon | 0.59/0.58 | 0.59/0.57 | 0.44/0.50 | 0.70/0.62* |
| Tears For Fears, Year Of The Knife | 0.54/0.58 | 0.64/0.67* | 0.61/0.73* | 0.83/0.63* |
| Bryan Adams, Underwear (Unplugged) | 0.50/0.51 | 0.43/0.52 | 0.50/0.52 | 0.47/0.54 |
| Chris Rea, Look Out For Me | 0.83/0.47 | 0.83/0.48 | 0.83/0.52* | 0.83/0.48 |
| Queen, The Loser In The End | 0.61/0.48 | 0.61/0.49 | 0.65/0.49 | 0.61/0.54* |
| Joe Cocker, Sticks And Stones (Live) | 0.64/0.30 | 0.52/0.38 | 0.64/0.28 | 0.52/0.41 |
| Huey Lewis, (Too) Hip To Be Square | 0.58/0.41 | 0.56/0.37 | 0.56/0.37 | 0.60/0.54* |
| Mean, passing | 0.52/0.58, 0 | 0.53/0.58, 3 | 0.54/0.58, 3 | 0.61/0.62, 7 |

- stem-fission is above both demucs runs on 7 tracks, below both on none; +0.075 line match.
- The dereverb model (3 live tracks, after v1-Small) gave no gain at 138-949 s per track.
- Separation: stem-fission about 85 s per track on MPS (401 s on CPU for one track), demucs about
  55 s on CPU. whisperx time is the same on either stem (about 46 s).
- Cost: own `uv tool` environment (torch 2.16, 638 MB) and 1.8 GB of v1-Small weights in
  `~/.cache/torch/hub/checkpoints`; it cannot share the lrc_fix environment (torch < 2.6).
- torchcodec refuses a FLAC with a damaged frame, which demucs decodes past; converting with
  ffmpeg to WAV first works. Found on `Tears_For_Fears/The_Seeds_Of_Love_.../01_07_Year_Of_The_Knife.flac`
  (`flac -t` fails).
- Not measured: stem-fission run-to-run variance, and whether passing timestamps are correct.

Possible follow-up (needs its own plan): an optional stem-fission separator in `lrc_fix.py`
(subprocess, WAV intermediate, separator in the cache key), then a re-run of the audit's
`text_partial` and `text_ok_not_alignable` tracks.
