import sys
from pathlib import Path
import os
sys.path.insert(0, str(Path(os.getcwd()) / "scripts"))
def load():
    import projection_groups_dry_run as projection
    return projection.build_invented_inputs(73)[0].params
