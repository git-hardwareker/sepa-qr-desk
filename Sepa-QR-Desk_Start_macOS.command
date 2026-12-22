#!/bin/sh
# Finder opens .command files in Terminal. Keep errors visible.
CDPATH= cd -P "$(dirname "$0")" || exit 1
if [ -x .venv/bin/python ]; then
    .venv/bin/python sepa_qr.py "$@"
elif command -v python3 >/dev/null 2>&1; then
    python3 sepa_qr.py "$@"
else
    printf '%s\n' 'Python 3 was not found. See README.md for installation instructions.' >&2
    exit 1
fi
sepa_qr_status=$?
if [ "$sepa_qr_status" -ne 0 ] && [ -t 0 ]; then
    printf '%s' 'Sepa-QR-Desk could not start. Press Enter to close... '
    read -r sepa_qr_answer
fi
exit "$sepa_qr_status"
