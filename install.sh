#!/usr/bin/env bash
# Linux-Hantype installer.  Usage:  ./install.sh   (see ./install.sh --help)
#
# Finds the system Python and runs scripts/install.py, which does the work and
# asks before anything that needs administrator rights. Nothing is downloaded.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Refusing to run as root is done by the Python script (after --help).
# The distribution's Python is the one that sees the distribution's IBus bindings.
python=/usr/bin/python3
[ -x "$python" ] || python="$(command -v python3 || true)"

if [ -z "$python" ]; then
    family=""
    if [ -r /etc/os-release ]; then
        family="$(. /etc/os-release; echo " ${ID:-} ${ID_LIKE:-} ")"
    fi
    echo "Python 3 is required but was not found. Install it with:" >&2
    case "$family" in
        *" arch "*)                echo "    sudo pacman -S --needed python" >&2 ;;
        *" debian "*|*" ubuntu "*) echo "    sudo apt install python3" >&2 ;;
        *" fedora "*)              echo "    sudo dnf install python3" >&2 ;;
        *)                         echo "    your package manager (package: python3)" >&2 ;;
    esac
    echo "then run ./install.sh again." >&2
    exit 1
fi

exec "$python" -B "$here/scripts/install.py" "$@"
