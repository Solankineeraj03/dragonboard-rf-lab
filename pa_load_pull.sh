#!/system/bin/sh
# Select the best converged Falcomm load-pull point using local SQLite.
set -eu

usage() {
    printf 'Usage: sh %s FREQUENCY_GHZ INPUT_DBM SUPPLY_V MIN_OUTPUT_DBM [--explain]\n' "$0" >&2
    exit 2
}

[ "$#" -eq 4 ] || { [ "$#" -eq 5 ] && [ "$5" = "--explain" ]; } || usage
for value in "$1" "$2" "$3" "$4"; do
    case "$value" in
        ''|*[!0-9.+-]*) usage ;;
    esac
    printf '%s\n' "$value" | grep -Eq '^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)$' || usage
done

frequency=$1
input=$2
supply=$3
minimum=$4
explain=${5-}
directory=$(CDPATH= cd "$(dirname "$0")" && pwd)
database=${PA_LOAD_PULL_DB:-"$directory/ihp_load_pull.sqlite"}
if [ ! -r "$database" ]; then
    printf 'Load-pull database is missing or unreadable: %s\n' "$database" >&2
    exit 2
fi

result=$(sqlite3 -init /dev/null -batch -bail -noheader -separator '|' "$database" "
    WITH candidates AS (
        SELECT * FROM sweep
        WHERE frequency_ghz BETWEEN ($frequency) - 1e-9 AND ($frequency) + 1e-9
          AND ABS(input_power_dbm - ($input)) <= 1e-9
          AND ABS(supply_v - ($supply)) <= 1e-9
    ), eligible AS (
        SELECT * FROM candidates WHERE output_power_dbm >= ($minimum)
    ), best AS (
        SELECT * FROM eligible
        ORDER BY pae_pct DESC, output_power_dbm DESC, point_id
        LIMIT 1
    )
    SELECT dataset_id, simulator, reference_ohm,
           (SELECT COUNT(*) FROM candidates), (SELECT COUNT(*) FROM eligible), point_id,
           printf('%.4f', load_r_ohm), printf('%+.4f', load_x_ohm),
           printf('%.4f', pae_pct), printf('%.4f', output_power_dbm), printf('%.4f', gain_db)
    FROM source LEFT JOIN best ON 1;
")
original_ifs=$IFS
IFS='|'
set -f
set -- $result
IFS=$original_ifs
if [ "$#" -ne 11 ]; then
    printf 'Load-pull database returned an invalid source record.\n' >&2
    exit 2
fi
dataset=$1 simulator=$2 reference=$3
sampled=$4 feasible=$5 point=$6
load_r=$7 load_x=$8 pae=$9 output=${10} gain=${11}

printf 'Dataset: %s (%s simulation, %s ohm reference)\n' "$dataset" "$simulator" "$reference"
printf 'Operating point: %s GHz, %s dBm input, %s V supply\n' "$frequency" "$input" "$supply"
if [ "$sampled" -eq 0 ]; then
    printf 'No converged sweep rows at this operating point. Use a sampled frequency, input power and supply.\n'
    exit 1
fi
printf 'Feasible loads: %s/%s at or above %s dBm output\n' "$feasible" "$sampled" "$minimum"
if [ "$feasible" -eq 0 ]; then
    printf 'No sampled load met the output power requirement.\n'
    exit 1
fi

printf 'Selected source row: %s\n' "$point"
printf 'Load: %s %sj ohm\n' "$load_r" "$load_x"
printf 'PAE: %s%% | Output: %s dBm | Gain: %s dB\n' "$pae" "$output" "$gain"
printf 'Selection: highest PAE among sampled loads meeting the output requirement.\n'
[ "$explain" = "--explain" ] || exit 0

prompt=$(printf '%s\n' \
    '<|im_start|>system' \
    'Answer in one short sentence using the simulation note.' \
    '<|im_end|>' \
    '<|im_start|>user' \
    'Simulation note: This load meets the output power requirement and has the highest power-added efficiency among loads that meet it.' \
    'Question: Why was this load selected?' \
    '<|im_end|>' \
    '<|im_start|>assistant')
prompt="$prompt
"
if answer=$(
    cd "$directory" &&
        timeout 60 ./llama-tune -m qwen2.5-0.5b-q4_k_m.gguf \
            -ngl 0 -n 32 -t 4 --no-mmap "$prompt" 2>/dev/null
); then
    answer=$(printf '%s\n' "$answer" | sed '1,/^<|im_start|>assistant$/d')
    if [ -n "$answer" ]; then
        printf 'Qwen explanation: %s\n' "$answer"
        exit 0
    fi
fi
printf 'Local Qwen explanation unavailable.\n' >&2
