#!/usr/bin/env bash
# Polls Paris and Lyon every 2 minutes into data/snapshots/<city>/<date>.parquet.
# Stop with:  kill $(cat poller.pid)
cd "$(dirname "$0")"
echo $$ > poller.pid
exec python3 -m velib.poller --interval 120 >> poller.log 2>&1
