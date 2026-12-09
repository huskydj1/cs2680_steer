#!/bin/bash
# Shared helpers for A5 dev runs (run on the Mac). Source it: . "$(dirname "$0")/lib.sh"
# Cluster layout per run: ~/a4/runs/<run_id>/{flags.txt,server.log,metrics.txt}
# The GPU job is the user's running job named "work"; it holds a screen session whose window 0 we type into.

DT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
A5DIR="$(cd "$DT/.." && pwd)"  # steer repo root
RUNS="$A5DIR/runs"
SCR="$DT/scr.sh"

log() { echo "$(date '+%F %T') $*"; }
die() { log "ERROR: $*"; exit 1; }

job_id() { ssh -o BatchMode=yes cs2680 'squeue -u $USER --name=work -h -t R -o %i | head -1'; }
job_node() { ssh -o BatchMode=yes cs2680 "squeue -j $1 -h -o %N"; }
job_left_min() {   # minutes left in the job
  ssh -o BatchMode=yes cs2680 "squeue -j $1 -h -o %L" | awk -F'[-:]' '{ if (NF==4) print $1*1440+$2*60+$3; else if (NF==3) print $1*60+$2; else print $1 }'
}

# Type a command into the job's screen and wait for its end marker (or time out). Prints the exit code.
screen_run() {   # screen_run JOB TAG MAX_S <<< 'cmd'
  local job=$1 tag=$2 max=$3 end
  "$SCR" "$job" "$tag"
  end=$((SECONDS + max))
  while [ $SECONDS -lt $end ]; do
    rc=$(ssh -o BatchMode=yes -o ConnectTimeout=15 cs2680 "grep -ao '__DONE_${tag}_rc=[0-9]*' ~/a4/screen-work.log | tail -1 | cut -d= -f2" 2>/dev/null)
    [ -n "$rc" ] && { echo "$rc"; return 0; }
    sleep 10
  done
  echo TIMEOUT
}

gpu_mem_used() { ssh -o BatchMode=yes cs2680 "srun --jobid=$1 --overlap nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits" 2>/dev/null | tr -d ' '; }

stop_server() {   # stop_server JOB: kill the server's process group and wait until the GPU is free
  local job=$1 tag="stop$(date +%s)"
  screen_run "$job" "$tag" 120 <<< '[ -f ~/a4/server.pid ] && kill -TERM -- -$(cat ~/a4/server.pid) 2>/dev/null; rm -f ~/a4/server.pid' >/dev/null
  for i in $(seq 1 40); do
    m=$(gpu_mem_used "$job"); [ -n "$m" ] && [ "$m" -lt 1500 ] && { log "GPU free (${m} MiB used)"; return 0; }
    sleep 5
  done
  log "GPU still busy (${m} MiB); killing every sglang process in the job"
  ssh -o BatchMode=yes cs2680 "srun --jobid=$job --overlap pkill -u \$USER -f sglang" >/dev/null 2>&1; sleep 15
  m=$(gpu_mem_used "$job"); [ -n "$m" ] && [ "$m" -lt 1500 ] || die "GPU not free after stop (${m} MiB)"
}

start_server() {  # [SERVE_ENV="MODEL=<folder>"] start_server JOB RUN_ID LOCAL_FLAGS_FILE: fresh server, wait for ready; dies on failure
  local job=$1 id=$2 flags=$3 tag="serve$(date +%s)" end r
  ssh -o BatchMode=yes cs2680 "mkdir -p ~/a4/runs/$id" && scp -q "$flags" "cs2680:a4/runs/$id/flags.txt" || die "cannot copy flags"
  stop_server "$job"
  screen_run "$job" "$tag" 60 <<< "${SERVE_ENV:-} FLAGS_FILE=\$HOME/a4/runs/$id/flags.txt bash \$A5/bin/serve.sh > \$HOME/a4/runs/$id/server.log 2>&1 & echo \$! > ~/a4/server.pid; true" >/dev/null
  log "server starting for $id"
  end=$((SECONDS + ${SERVE_WAIT_S:-1200}))
  while [ $SECONDS -lt $end ]; do
    r=$(ssh -o BatchMode=yes -o ConnectTimeout=15 cs2680 "f=~/a4/runs/$id/server.log; if grep -q 'fired up and ready to roll' \$f; then echo READY; elif grep -qE 'Traceback|CUDA out of memory|RuntimeError|Killed|error: |No such file' \$f; then echo FAILED; else echo WAIT; fi" 2>/dev/null)
    case "$r" in
      READY) log "server ready ($((SECONDS - end + 1200)) s)"; return 0 ;;
      FAILED) ssh cs2680 "grep -nE 'Traceback|Error|error' ~/a4/runs/$id/server.log | tail -15"; die "server failed to start" ;;
    esac
    sleep 20
  done
  die "server not ready after 20 min"
}

new_job() {  # new_job: submit an 8 h GPU job, wait until it runs, set up screen logging and the node; prints the job id
  local j
  j=$(ssh -o BatchMode=yes cs2680 'sbatch -p gpu-g7-reserved --gres=gpu:rtxpro4500:1 -c 8 --mem=28G -t 8:00:00 -J work -o /dev/null --wrap '"'"'screen -dmS work; while screen -ls work | grep -q "\.work"; do sleep 30; done'"'"' | awk "{print \$4}"')
  [ -n "$j" ] || die "sbatch failed"
  log "submitted GPU job $j" >&2
  for i in $(seq 1 60); do
    st=$(ssh -o BatchMode=yes cs2680 "squeue -j $j -h -o %T"); [ "$st" = RUNNING ] && break; sleep 15
  done
  [ "$st" = RUNNING ] || die "job $j not running after 15 min (state $st)"
  sleep 20
  ssh -o BatchMode=yes cs2680 "for c in \"logfile \$HOME/a4/screen-work.log\" \"logfile flush 1\" \"log on\"; do srun --jobid=$j --overlap screen -S work -p 0 -X \$c; done" >&2
  rc=$(screen_run "$j" "setup$j" 1500 <<< "export A5=${COURSE_A5_DIR:?set COURSE_A5_DIR to the course serving kit folder on the cluster} SERVE_KEY=\$(cat ~/a4/serve.key); bash \$A5/bin/setup.sh")
  [ "$rc" = "0" ] || die "setup.sh on job $j failed ($rc)"
  log "job $j ready on $(job_node "$j")" >&2
  echo "$j"
}

end_job() {  # end_job JOB: stop the server, cleanup.sh, end the job
  local j=$1
  stop_server "$j" >&2 || true
  screen_run "$j" "cleanup$(date +%s)" 300 <<< 'bash $A5/bin/cleanup.sh' >/dev/null
  ssh -o BatchMode=yes cs2680 "srun --jobid=$j --overlap screen -S work -X quit; sleep 10; scancel $j 2>/dev/null; true"
  log "ended job $j (cleanup done)" >&2
}

ensure_job() {  # ensure_job MIN_MINUTES: print a running job id with at least MIN_MINUTES left, renewing if needed
  local need=$1 j left
  j=$(job_id)
  if [ -n "$j" ]; then
    left=$(job_left_min "$j")
    if [ "$left" -ge "$need" ]; then echo "$j"; return 0; fi
    log "job $j has $left min left (< $need): renewing" >&2
    end_job "$j"
  fi
  new_job
}

start_poller() {  # start_poller JOB RUN_ID
  screen_run "$1" "poll$(date +%s)" 60 <<< "bash ~/a4/dev_tools/metrics_poll.sh ~/a4/runs/$2 10 & true" >/dev/null
}
stop_poller() { ssh -o BatchMode=yes cs2680 "touch ~/a4/runs/$1/STOP"; sleep 12; }
