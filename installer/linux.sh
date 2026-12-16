#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    echo 'This installer targets x86-64 Linux.' >&2
    exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
    uv venv --python 3.12 .venv
fi
py=.venv/bin/python
"$py" -c 'import sys; assert sys.version_info[:2] == (3, 12), "Use Python 3.12"'
uv pip install --python "$py" -r installer/requirements.txt
"$py" -B -u -m installer "$@"
"$py" -B -m unittest discover
echo "Setup checks passed."
