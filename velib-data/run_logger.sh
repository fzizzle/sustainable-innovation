#!/usr/bin/env bash
# Polls the Velib GBFS feed on the quarter hour, matching the cadence of the
# upstream GitHub Action. Stop with:  kill $(cat velib_logger.pid)
cd "$(dirname "$0")"
echo $$ > velib_logger.pid
while true; do
  python3 velib_fetch.py >> velib_logger.log 2>&1
  # keep the log from growing without bound
  if [ "$(wc -c < velib_logger.log)" -gt 1048576 ]; then
    tail -c 262144 velib_logger.log > velib_logger.log.tmp
    mv velib_logger.log.tmp velib_logger.log
  fi
  # sleep to the next quarter hour rather than drifting by the runtime
  now=$(date +%s)
  sleep $(( 900 - (now % 900) ))
done
