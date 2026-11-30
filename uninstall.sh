#!/usr/bin/env bash
# Linux-Hantype uninstaller.  Usage:  ./uninstall.sh   (see ./uninstall.sh --help)
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Refusing to run as root is done by the Python script (after --help).
python=/usr/bin/python3
[ -x "$python" ] || python="$(command -v python3 || true)"
if [ -z "$python" ]; then
    echo "Python 3 was not found; it is needed to read the list of installed files." >&2
    exit 1
fi

exec "$python" -B "$here/scripts/uninstall.py" "$@"
