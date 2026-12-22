#!/system/bin/sh
# December 11 tuning benchmark, recovered with a relative deployment directory.
set -e
directory=$(CDPATH= cd "$(dirname "$0")" && pwd)
cd "$directory"

case "${1-}" in
    qwen) model=qwen2.5-0.5b-q4_k_m.gguf ;;
    qwen3) model=qwen3-0.6b-iq3_xxs.gguf ;;
    *) echo 'Pass qwen or qwen3.' >&2; exit 2 ;;
esac
case "${2-}" in
    mmap) set_mmap='' ;;
    eager) set_mmap='--no-mmap' ;;
    *) echo 'Pass mmap or eager.' >&2; exit 2 ;;
esac
case "${4-}" in
    loss)
        note='Higher positive return loss indicates less reflected power.'
        question='Does a higher positive return loss mean more or less power is reflected?'
        ;;
    numeric)
        note='For a passive device, a signed S11 log magnitude of -10 dB means 10 dB return loss and 10% incident power reflected.'
        question='An S11 reading is -10 dB. What is the return loss and reflected power?'
        ;;
    compact)
        note='Return loss is 10 dB and reflected power is 10%.'
        question='What are the return loss and reflected power?'
        ;;
    *) echo 'Pass loss, numeric, or compact after the thread count.' >&2; exit 2 ;;
esac

prompt=$(printf '%s\n' \
    '<|im_start|>system' \
    'Answer the question in one short sentence using the RF note.' \
    '<|im_end|>' \
    '<|im_start|>user' \
    "RF note: $note" "Question: $question" \
    '<|im_end|>' '<|im_start|>assistant')
if [ "$1" = qwen3 ]; then
    prompt="$prompt
<think>

</think>

"
else
    prompt="$prompt
"
fi

log="rf-tune-$1-$2-$3-$4.log"
set -- ./llama-tune -m "$model" -ngl 0 -n 24 -t "$3" $set_mmap "$prompt"
if [ "${RF_TUNE_LIVE:-0}" = 1 ]; then
    exec timeout 100 "$@"
fi
if timeout 100 "$@" > "$log" 2>&1; then
    tail -n 22 "$log"
else
    tail -n 35 "$log" >&2
    exit 1
fi
