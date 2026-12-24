set -u
for seed in 11 12 13 14; do python -B mine/fuzz.py scripts $seed 1500 > mine/out-$seed.txt 2>&1 & done
wait
for seed in 11 12 13 14; do echo "== seed $seed"; cut -c1-700 mine/out-$seed.txt | tail -40; done
