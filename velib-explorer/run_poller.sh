#!/usr/bin/env bash
# Background collector for Paris and Lyon -> data/snapshots/<city>/<date>.parquet.
#
#   ./run_poller.sh           start it (same as: ./run_poller.sh start)
#   ./run_poller.sh status
#   ./run_poller.sh stop
#
# It runs detached, so no trailing & is needed and closing this terminal,
# refreshing the browser or restarting Streamlit does not stop it. It polls
# every 60s: the GBFS feed refreshes about once a minute, so faster is wasted.
cd "$(dirname "$0")"
PYTHON=python3
[ -x .venv/bin/python ] && PYTHON=.venv/bin/python
exec "$PYTHON" -m velib.poller "${1:-start}" "${@:2}"
