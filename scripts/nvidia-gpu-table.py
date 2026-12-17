#!/usr/bin/env python3
"""Write data/nvidia-gpus.json from NVIDIA's supported-gpus.json (spec 0010).

NVIDIA ships the file with its driver, e.g. /usr/share/doc/nvidia-kernel-common-<ver>/
supported-gpus.json on Ubuntu or the `supported-gpus/` folder of the .run installer.
Only the exceptions are kept: GPUs whose last driver is the 580 branch (`legacy`) and
GPUs left on older branches (`unsupported`). Anything else, including IDs newer than the
file, uses the current driver.

    scripts/nvidia-gpu-table.py /path/to/supported-gpus.json > data/nvidia-gpus.json
"""

import json
import sys
from pathlib import Path

LEGACY_BRANCH = "580.xx"  # the last branch for Maxwell, Pascal and Volta


def main(path: str, version: str = "") -> None:
    chips = json.loads(Path(path).read_text())["chips"]
    legacy = sorted({c["devid"] for c in chips if c.get("legacybranch") == LEGACY_BRANCH})
    unsupported = sorted({c["devid"] for c in chips if c.get("legacybranch") not in (None, LEGACY_BRANCH)})
    source = f"NVIDIA supported-gpus.json{f' ({version})' if version else ''}"
    json.dump({"source": source, "legacy": legacy, "unsupported": unsupported}, sys.stdout, indent=0)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main(*sys.argv[1:3])
