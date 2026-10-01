#!/usr/bin/env bash
# Polls Paris and Lyon every 60s into data/snapshots/<city>/<date>.parquet.
# 60s is as fast as is useful: the GBFS feed refreshes about once a minute and
# the snapshot timestamp is minute-truncated, so sub-minute polls just dedupe.
# Stop with:  kill $(cat poller.pid)
cd "$(dirname "$0")"
echo $$ > poller.pid
exec python3 -m velib.poller --interval 60 >> poller.log 2>&1
