#!/system/bin/sh
# Start a persistent llama-server on the DragonBoard (Android 6, 1 GB RAM). Needs adb root.
# Usage: sh serve.sh [MODEL.gguf] [THREADS]
# Stops the Android framework first: Qwen3.5-0.8B fully in RAM does not fit beside it
# (the board froze when we tried). `start` or a power cycle brings the UI back.
# The server binds to board loopback; reach it from the Mac with
#   adb forward tcp:8080 tcp:8080

directory=$(CDPATH= cd "$(dirname "$0")" && pwd)
model=${1:-qwen3.5-0.8b-q4_0.gguf}
threads=${2:-4}
log="$directory/server.log"

if [ "$(getprop init.svc.zygote)" = running ]; then
    stop
    sleep 8
fi
pkill -f llama-server 2>/dev/null
sleep 1

cd "$directory"
# -lm none: read weights into RAM (mmap paged from eMMC on every token).
# --cache-ram 0, -ub 128, -ctxcp 2: keep request-time memory small. With the 64 MiB cache and
# -ub 256 the first 171-token request pushed file cache below Android's lowmemorykiller limit.
# --reasoning off: Qwen3.5 would otherwise spend the token budget thinking.
setsid nohup ./llama-server -m "$model" --alias qwen3.5-0.8b \
    --host 127.0.0.1 --port 8080 -t "$threads" -c 1024 -np 1 -lm none \
    -b 256 -ub 128 -ctxcp 2 --cache-ram 0 --reasoning off --no-webui \
    </dev/null >"$log" 2>&1 &
server=$!
# Android's lowmemorykiller kills adj-0 processes when free cache drops under 72 MiB, even with
# the framework stopped. Exempt the server; the kernel OOM killer remains the last resort.
echo -1000 > "/proc/$server/oom_score_adj"
echo "llama-server pid $server oom_score_adj $(cat /proc/$server/oom_score_adj) log $log"
# Keep the adb session open briefly: closing it at once can kill the child before setsid detaches it.
sleep 3
