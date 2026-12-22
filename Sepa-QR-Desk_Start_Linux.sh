#!/bin/sh
# Start Sepa-QR-Desk from any working directory.
CDPATH= cd -P "$(dirname "$0")" || exit 1
if [ -x .venv/bin/python ]; then
    exec .venv/bin/python sepa_qr.py "$@"
fi
if command -v python3 >/dev/null 2>&1; then
    exec python3 sepa_qr.py "$@"
fi
printf '%s\n' 'Python 3 was not found. See README.md for installation instructions.' >&2
exit 1
