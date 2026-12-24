set -euo pipefail
curl -LsSf https://astral.sh/uv/install.sh | sh > /dev/null
export PATH="$HOME/.local/bin:$PATH"
uv venv -q --python 3.13 /tmp/five
uv pip install -q --python /tmp/five/bin/python policyengine-us==2.273.3
/tmp/five/bin/python scratch/ssi_five.py
