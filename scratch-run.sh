export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1
python -m pytest -q -p no:cacheprovider tests/test_paper_text.py tests/test_paper_figures.py; echo "tests exit $?"
cat scripts/install-quarto.sh | head -20
bash scripts/install-quarto.sh > /tmp/q.log 2>&1; echo "install exit $?"; tail -3 /tmp/q.log
export PATH=$HOME/.local/bin:$HOME/bin:$PWD/.quarto-bin:$PATH; which quarto || ls -d ~/quarto* /tmp/quarto* 2>/dev/null
quarto render paper/paper.qmd --to html > /tmp/r.log 2>&1; echo "html exit $?"; grep -i "warn\|error\|citation" /tmp/r.log | head -20; tail -3 /tmp/r.log
f=$(find . -name "paper.html" | head -1); [ -n "$f" ] && { wc -c "$f"; grep -o '?@[a-z0-9-]*' "$f" | sort | uniq -c | head; grep -c 'quarto-unresolved-ref' "$f"; }
