#!/usr/bin/env bash
# Record the demo to an animated GIF: asciinema captures the run, agg renders it.
# The pipeline and settings of samyama-graph/case_studies/_lib/record_gif.sh, as
# used by ai-research-kg and dbms-research-kg.
#
#   demo/record.sh
#
# Needs the three public sources in data/raw (python -m etl.download_data); the
# graph is built in process, so no server is needed. Tools: asciinema
# (pip install asciinema) and agg (github.com/asciinema/agg); AGG=/path/to/agg
# overrides the binary looked up on PATH.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
CAST="$HERE/freight-audit.cast"
OUT="$HERE/freight-audit.gif"
PYTHON="${PYTHON:-python}"
AGG="${AGG:-agg}"
# Seconds the finished transcript is held before the GIF loops.
HOLD="${GIF_HOLD:-14}"

command -v asciinema >/dev/null || { echo "[gif] 'asciinema' is not installed (pip install asciinema)"; exit 1; }
command -v "$AGG" >/dev/null || { echo "[gif] agg not found: install it or set AGG=/path/to/agg"; exit 1; }
cd "$ROOT" || exit 1

# One tall terminal, so the whole transcript stands in a single image and no
# scene scrolls away: a question and its answer are always on screen together.
# The height is measured from an unpaced run rather than guessed, so a scene
# added to the demo cannot push the first one off the top.
LINES_NEEDED=$(COLUMNS=100 "$PYTHON" -m demo.demo --no-pause | wc -l | tr -d ' ')
[ "$LINES_NEEDED" -gt 100 ] || { echo "[gif] the demo printed only $LINES_NEEDED lines; did it fail?"; exit 1; }
ROWS="${GIF_ROWS:-$((LINES_NEEDED + 3))}"

echo "[gif] recording $ROWS rows -> $CAST"
rm -f "$CAST"
# asciinema 2.x takes the terminal size as options; the demo's own width comes from COLUMNS.
# -i 6 keeps the demo's read pauses in the cast while capping the build's dead air.
TERM=xterm-256color asciinema rec --overwrite -q -i 6 --cols 100 --rows "$ROWS" \
  --title "Freight audit: invoice line to contract clause to dispute file" \
  -c "env COLUMNS=100 LINES=$ROWS TERM=xterm-256color PYTHONUNBUFFERED=1 $PYTHON -m demo.demo" \
  "$CAST" || { echo "[gif] asciinema failed"; exit 1; }

echo "[gif] rendering -> $OUT"
# Real time, with the read pauses kept: a looping GIF cannot be paused, so the
# reading time has to be in the frames. The 4s idle cap trims the graph build.
"$AGG" --speed 1.0 --idle-time-limit 4.0 --last-frame-duration "$HOLD" \
  --font-size 18 --theme asciinema "$CAST" "$OUT" \
  || { echo "[gif] agg failed"; exit 1; }

"$PYTHON" -m demo.demo --write-cypher >/dev/null
echo "[gif] wrote $OUT ($(du -h "$OUT" | cut -f1)), held ${HOLD}s at the end"
