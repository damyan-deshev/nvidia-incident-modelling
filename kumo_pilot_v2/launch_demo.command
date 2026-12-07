#!/bin/zsh
set -e
cd "$(dirname "$0")/.."
exec .venv/bin/python kumo_pilot_v2/serve_robust_demo.py
