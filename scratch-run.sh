set -euo pipefail
curl -LsSf https://astral.sh/uv/install.sh | sh > /dev/null
export PATH="$HOME/.local/bin:$PATH"
uv venv -q --python 3.13 /tmp/five
uv pip install -q --python /tmp/five/bin/python "policyengine-us @ https://github.com/PolicyEngine/policyengine-us/archive/bd88355ea8b29d965e38ef7fcfede8cbbc1d2ca1.tar.gz"
/tmp/five/bin/python scratch/ssi_support.py
