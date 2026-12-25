export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1
python -m pytest -q -p no:cacheprovider tests/test_paper_text.py tests/test_paper_figures.py; echo "tests exit $?"
bash scripts/install-quarto.sh > /tmp/q.log 2>&1; echo "install exit $?"
export PATH=$PWD/.quarto-cli/bin:$PATH
quarto render paper/paper.qmd --to html > /tmp/r.log 2>&1; echo "html exit $?"; grep -i "warn\|error\|citation" /tmp/r.log | head -20; tail -3 /tmp/r.log
f=$(find . -name "paper.html" -not -path "./.quarto-cli/*" | head -1); echo "file $f"; [ -n "$f" ] && { wc -c "$f"; grep -o '?@[a-z0-9-]*' "$f" | sort | uniq -c | head; grep -c 'quarto-unresolved-ref' "$f" || true; grep -o '<table' "$f" | wc -l; }
quarto render docs > /tmp/d.log 2>&1; echo "site exit $?"; tail -2 /tmp/d.log; true
