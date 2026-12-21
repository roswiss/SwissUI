#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 install.py --check
exec npm --prefix app run dev
