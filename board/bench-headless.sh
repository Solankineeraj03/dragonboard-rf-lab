#!/system/bin/sh
# Benchmark a GGUF on the DragonBoard with the Android framework stopped to free RAM.
# Runs detached and logs to a file so results survive a Wi-Fi drop. Needs adb root.
# Usage: sh bench-headless.sh MODEL.gguf [THREADS] [EXTRA llama-bench args...]
# If the board cannot reach its gateway afterwards, the framework is restarted
# so Wi-Fi comes back; otherwise it stays headless for further work.

directory=$(CDPATH= cd "$(dirname "$0")" && pwd)
model=${1:?model file required}
threads=${2:-3}
shift 2 2>/dev/null || shift $#
log="$directory/bench-$(basename "$model" .gguf)-t$threads.log"
exec > "$log" 2>&1

memory() { grep -E '^(MemFree|Cached|SwapFree):' /proc/meminfo | tr -s ' ' | tr '\n' ' '; echo; }

echo "== start $(date)"; memory
if [ "$(getprop init.svc.zygote)" = running ]; then
    stop
    sleep 8
fi
echo "== framework stopped"; memory

( while :; do echo "mon $(date +%T) $(memory)"; sleep 5; done ) &
monitor=$!

cd "$directory"
timeout 1200 ./llama-bench -m "$model" -p 64 -n 32 -t "$threads" -r 2 -lm none "$@"
echo "== bench exit=$?"
kill "$monitor"
memory

# Android keeps the default route in per-interface tables, not the main table.
gateway=$(ip route show table all | awk '/^default via/ {print $3; exit}')
if [ -n "$gateway" ] && ping -c 2 -W 3 "$gateway" >/dev/null 2>&1; then
    echo "== network ok via $gateway; staying headless"
else
    echo "== network lost; restarting framework"
    start
fi
echo "== end $(date)"
