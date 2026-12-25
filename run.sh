#!/bin/sh
# Start Mizan and open it in the browser.
#   ./run.sh --window                  its own window (Mac with the Xcode command line tools)
#   ./run.sh --port 8200 --no-browser  options for the server
# Set MIZAN_PYTHON to use another Python, for example MIZAN_PYTHON=/path/to/python ./run.sh
cd "$(dirname "$0")" || exit 1
PY="${MIZAN_PYTHON:-python3}"
if [ ! -f data/db_tt.npy ]; then
    echo "First run: building the transistor tables with ngspice. This takes about 5 minutes."
    "$PY" -m mizan.characterize || exit 1
fi
if [ "$1" = "--window" ]; then
    [ data/MizanWindow -nt mac/MizanWindow.swift ] || swiftc -O -o data/MizanWindow mac/MizanWindow.swift || exit 1
    "$PY" -m mizan.server --no-browser &
    SERVER=$!
    trap 'kill $SERVER 2>/dev/null' EXIT INT TERM
    until curl -s -o /dev/null http://127.0.0.1:8130/; do
        kill -0 $SERVER 2>/dev/null || exit 1
        sleep 0.3
    done
    data/MizanWindow http://127.0.0.1:8130
    exit
fi
exec "$PY" -m mizan.server "$@"
