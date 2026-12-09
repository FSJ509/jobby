#!/bin/sh
# Starts Jobby. Run:  sh start_jobby.sh   (or make it executable and double-click it)
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then exec python3 app.py; fi
if command -v python >/dev/null 2>&1; then exec python app.py; fi
echo "Python is not installed. Get Python 3.9 or newer from https://www.python.org/downloads/ and run this again."
exit 1
