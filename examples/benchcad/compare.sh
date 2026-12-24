#!/bin/bash
# Opt-in local evaluation only. Run from a private folder outside the repository.
set -euo pipefail
umask 077
BENCH=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$BENCH/../.." && pwd)
[[ "$(uname -s)" == Darwin && -x /usr/bin/sandbox-exec ]] || { echo 'Requires macOS and sandbox-exec'; exit 1; }
case "$PWD/" in "$REPO/"*) echo 'Choose a private results folder outside the repository.'; exit 1;; esac
export PYTHONPATH="$REPO:$PWD/tools"
PY="$PWD/tools/.venv/bin/python"
cases=(T1-case00{1..5} T2-case00{1..5})
case "${1:-help}" in
 prepare|prepare-build|prepare-placement)
    if [[ ! -d tools ]]; then
        git clone --branch v2.1 --depth 1 https://github.com/BenchCAD-org/benchcad-2-main.git tools
    fi
    [[ "$(git -C tools rev-parse HEAD)" == b3e96f65c015d5d83e5163eaf0bfa15197a6db2b ]] || { echo 'Unexpected scorer revision'; exit 1; }
    (cd tools && uv sync --locked --python 3.12)
    uv pip install --python "$PY" 'mcp>=1.26,<2' 'pypdf>=6,<7' 'reportlab>=4,<5' 'opencv-python-headless>=4.10,<4.14' 'huggingface_hub>=1.0'
    npm install --prefix view_lib --ignore-scripts --no-fund --no-audit three@0.180.0 esbuild@0.25.12
    if [[ "$1" == prepare ]]; then
        "$PY" "$BENCH/fetch.py" public
        "$PY" "$BENCH/stage.py" public staged
    else
        "$PY" "$BENCH/holdout.py" "${1#prepare-}" prepare
    fi
    ;;
 verify)
    export NODE_PATH="$PWD/view_lib/node_modules${NODE_PATH:+:$NODE_PATH}"
    case "${2:-}" in
      seed)
        prior=$(cd "${3:?Supply the path of a previous quality lab}" && pwd)
        [[ ! -e runs && ! -e tools && -f "$prior/results.json" ]] || { echo 'Use a new private folder and a complete quality run'; exit 1; }
        ln -s "$prior/tools" tools
        ln -s "$prior/staged" staged
        ln -s "$prior/view_lib" view_lib
        "$PY" "$BENCH/blind_trial.py" "$prior"
        ;;
      run)
        test -f blind-review
        "$PY" "$BENCH/quality_trial.py"
        ;;
      grade)
        test -f blind-review
        "$PY" "$BENCH/blind_freeze.py"
        "$PY" "$BENCH/blind_post.py"
        prior=$(cd "${3:?Supply the same prior lab}" && pwd)
        if [[ ! -e public ]];then ln -s "$prior/public" public;fi
        if [[ ! -e before ]];then ln -s "$prior" before;fi
        if [[ -f "$prior/labels.json" ]];then cp "$prior/labels.json" labels.json;fi
        "$PY" "$BENCH/quality_grade.py"
        ;;
      report)
        test -f sealed.json
        bash "$BENCH/compare.sh" quality report
        "$PY" "$BENCH/blind_report.py"
        node "$BENCH/blind_shots.cjs"
        ;;
      *) echo 'Specify seed, run, grade or report'; exit 1;;
    esac
    ;;
 quality)
    export NODE_PATH="$PWD/view_lib/node_modules${NODE_PATH:+:$NODE_PATH}"
    case "${2:-}" in
      run)
        "$PY" "$BENCH/quality_trial.py"
        ;;
      grade)
        for d in runs/T2-case00{1..5}/{codex,claude,gemini}; do
            [[ -f "$d/chat.json" ]] || { echo "Missing completed turn in $d"; exit 1; }
        done
        "$PY" "$BENCH/quality_grade.py"
        ;;
      report)
        view_lib/node_modules/.bin/esbuild "$BENCH/quality-viewer.js" --bundle --minify --outfile=quality.min.js
        "$PY" "$BENCH/quality_report.py"
        node "$BENCH/quality_shots.cjs"
        "$PY" "$BENCH/quality_report.py"
        node "$BENCH/quality_shots.cjs" summary
        ;;
      *) echo "Specify run, grade or report"; exit 1;;
    esac
    ;;
 build|placement)
    case "${2:-}" in
      run)
        codex login status 2>&1 | grep -q 'Logged in using ChatGPT' || { echo "ChatGPT sign-in required"; exit 1; }
        "$PY" "$BENCH/holdout.py" "$1" run
        ;;
      grade) "$PY" "$BENCH/holdout.py" "$1" grade;;
      report)
        NODE_PATH="$PWD/view_lib/node_modules" view_lib/node_modules/.bin/esbuild "$BENCH/holdout-viewer.js" --bundle --minify --outfile=holdout.min.js
        "$PY" "$BENCH/holdout_report.py" "$1"
        ;;
      *) echo "Specify run, grade or report"; exit 1;;
    esac
    ;;
 run)
    codex login status 2>&1 | grep -q 'Logged in using ChatGPT' || { echo "ChatGPT sign-in required"; exit 1; }
    "$PY" "$BENCH/run.py" staged runs "${cases[@]}"
    ;;
 status)
    "$PY" "$BENCH/status.py"
    ;;
 grade)
    "$PY" "$BENCH/watch.py" --once
    "$PY" "$BENCH/measure.py" "${cases[@]}"
    "$PY" "$BENCH/poses.py"
    "$PY" "$BENCH/surface.py"
    ;;
 previews)
    NODE_PATH="$PWD/view_lib/node_modules${NODE_PATH:+:$NODE_PATH}" node "$BENCH/previews.cjs"
    bash "$BENCH/compare.sh" report
    ;;
 audit)
    "$PY" "$BENCH/audit.py"
    ;;
 report)
    NODE_PATH="$PWD/view_lib/node_modules" view_lib/node_modules/.bin/esbuild "$BENCH/viewer.js" --bundle --minify --outfile=viewer.min.js
    "$PY" "$BENCH/report.py"
    ;;
 *) echo "Usage: bash $BENCH/compare.sh prepare|run|status|grade|audit|report|previews|quality|verify";;
esac
