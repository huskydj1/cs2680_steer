#!/bin/bash
# Type the command on stdin into window 0 of the job's "work" screen.
# Afterwards the window prints "__DONE_<TAG>_rc=<exit code>"; wait for that exact line.
# usage: scr.sh JOBID TAG <<< 'command'
J=$1; TAG=$2
ssh -o BatchMode=yes cs2680 "J=$J; TAG=$TAG; "'cmd=$(cat | sed "s/\\\$/\\\\\\$/g"); srun --jobid=$J --overlap screen -S work -p 0 -X stuff "$cmd; echo __DO\"\"NE_${TAG}_rc=\\\$?"$'"'"'\r'"'"''
