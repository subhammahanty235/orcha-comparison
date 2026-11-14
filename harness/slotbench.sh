#!/bin/bash
# Runs on the VM: raw llama-bench for both builds, then slotbench for
# {old, native} x {1, 2 slots} (2048 context per slot, same sampling flags as
# the live unit). Test servers use port 8090; the live server is untouched.
cd ~/minillm
M=models/orcha-run13-Q8_0.gguf
OUT=bench/results.txt
mkdir -p bench
: > $OUT
for b in build build-native; do
  echo "== llama-bench $b" >> $OUT
  llama.cpp/$b/bin/llama-bench -m $M -t 2 -p 512 -n 64 -r 2 >> $OUT 2>&1
done
for b in build build-native; do
  for np in 1 2; do
    ctx=$((2048 * np))
    llama.cpp/$b/bin/llama-server -m $M --host 127.0.0.1 --port 8090 -c $ctx -np $np -t 2 \
      --repeat-penalty 1.0 --top-k 0 --top-p 0.95 --min-p 0.0 > bench/server-$b-$np.log 2>&1 &
    pid=$!
    for i in $(seq 120); do curl -sf 127.0.0.1:8090/health > /dev/null && break; sleep 1; done
    echo "== slotbench $b np=$np" >> $OUT
    python3 bench/slotbench.py http://127.0.0.1:8090 bench/bench-prompts.json "$b np=$np" >> $OUT 2>&1
    kill $pid; wait $pid 2>/dev/null
    sleep 3
  done
done
echo BENCH_DONE >> $OUT
