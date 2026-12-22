#!/system/bin/sh
# December 11 RF benchmark, recovered with a relative deployment directory.
set -e
directory=$(CDPATH= cd "$(dirname "$0")" && pwd)
cd "$directory"

case "${1-}" in
    qwen) model=qwen2.5-0.5b-q4_k_m.gguf ;;
    qwen3) model=qwen3-0.6b-iq3_xxs.gguf ;;
    smol) model=smollm2.gguf ;;
    *) echo 'Pass qwen, qwen3, or smol.' >&2; exit 2 ;;
esac

case "${2-}" in
    loss|guided)
        note='Higher positive return loss indicates less reflected power.'
        question='Does a higher positive return loss mean more or less power is reflected?'
        ;;
    numeric)
        note='For a passive device, a signed S11 log magnitude of -10 dB means 10 dB return loss and 10% incident power reflected.'
        question='An S11 reading is -10 dB. What is the return loss and reflected power?'
        ;;
    *) echo 'Pass loss, numeric, or guided.' >&2; exit 2 ;;
esac

prompt=$(
    printf '%s\n' \
        '<|im_start|>system' \
        'Answer the question in one short sentence using the RF note.' \
        '<|im_end|>'
    if [ "$2" = guided ]; then
        printf '%s\n' \
            '<|im_start|>user' \
            'RF note: A stronger mismatch has a larger reflection coefficient magnitude.' \
            'Question: What does a larger reflection coefficient magnitude indicate?' \
            '<|im_end|>' \
            '<|im_start|>assistant' \
            'It indicates a stronger impedance mismatch.' \
            '<|im_end|>'
    fi
    printf '%s\n' '<|im_start|>user' "RF note: $note" "Question: $question" \
        '<|im_end|>' '<|im_start|>assistant'
)
if [ "$1" = qwen3 ]; then
    prompt="$prompt
<think>

</think>

"
else
    prompt="$prompt
"
fi

log_file="rf-bench-$1-$2.log"
./llama-simple -m "$model" -ngl 0 -n 32 "$prompt" > "$log_file" 2>&1 &
model_pid=$!
peak_rss_kib=0
major_faults=0
samples=0
while kill -0 "$model_pid" 2>/dev/null; do
    if [ "$samples" -ge 75 ]; then
        kill "$model_pid" 2>/dev/null || true
        wait "$model_pid" 2>/dev/null || true
        printf 'Inference exceeded the 75-second limit. Log: %s\n' "$log_file" >&2
        exit 1
    fi
    rss_line=$(grep '^VmHWM:' "/proc/$model_pid/status" 2>/dev/null) || rss_line='VmHWM: 0'
    set -- $rss_line
    if [ "${2:-0}" -gt "$peak_rss_kib" ]; then
        peak_rss_kib=$2
    fi
    process_stat=$(cat "/proc/$model_pid/stat" 2>/dev/null) || process_stat=''
    if [ -n "$process_stat" ]; then
        set -- $process_stat
        major_faults=${12:-0}
    fi
    samples=$((samples + 1))
    sleep 1
done
if ! wait "$model_pid"; then
    tail -n 35 "$log_file"
    exit 1
fi
tail -n 22 "$log_file"
printf 'Sampled process RSS high-water mark: %s KiB\n' "$peak_rss_kib"
printf 'Major page faults at last live sample: %s\n' "$major_faults"
