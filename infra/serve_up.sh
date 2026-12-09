#!/bin/bash
# Runs on the Mac. Gets a GPU job on the course cluster, serves the A4 model (nvidia/Qwen3.6-35B-A3B-NVFP4,
# the course default) with SGLang as cs2680-model, then opens the tunnel Mac 127.0.0.1:30100 -> node:30000 (30000 is taken by an old A5 tunnel script).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/lib.sh"
J=$(ensure_job 240)
NODE=$(job_node "$J")
log "job $J on $NODE"
start_server "$J" steer_$(date +%Y%m%d_%H%M) "$HERE/flags.txt"
pkill -f "ssh -f -N .* -L 30100:" || true; sleep 1
ssh -f -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 30100:$NODE:30000 cs2680
KEY=$(ssh cs2680 cat a4/serve.key)
curl -s -H "Authorization: Bearer $KEY" localhost:30100/v1/models
echo; log "serving on localhost:30100 (job $J, node $NODE)"
