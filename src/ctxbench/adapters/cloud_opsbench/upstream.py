"""Load the audited upstream tool implementation without changing sys.path."""
from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
import sys
from threading import Lock
from types import ModuleType

REVISION = "0a9faaa95371e5272c936908010bf257e455d776"
_lock = Lock()


def load_upstream(root: Path):
    root = root.resolve()
    revision = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    if revision != REVISION:
        raise ValueError("Cloud-OpsBench upstream revision differs from the approved pin")
    # Read only the three modules required by the official tool executor. Verify
    # their working-tree contents even when this checkout was loaded previously.
    sources = {}
    for name, relative in {
        "snapshot": "tools/snapshot.py", "cloudops": "tools/cloudops.py", "core": "runtime/core.py",
    }.items():
        path = "agents/cloudops_agent/" + relative
        source = (root / path).read_bytes()
        committed = subprocess.check_output(["git", "-C", str(root), "show", f"{REVISION}:{path}"])
        if source != committed:
            raise ValueError(f"Modified upstream module: {path}")
        sources[name] = (source, str(root / path))
    prefix = "_ctxbench_cloudops_" + hashlib.sha256(str(root).encode()).hexdigest()
    with _lock:
        if prefix + ".core" not in sys.modules:
            package = ModuleType(prefix)
            package.__path__ = []
            sys.modules[prefix] = package
            try:
                for name, (source, filename) in sources.items():
                    module = ModuleType(prefix + "." + name)
                    module.__file__ = filename
                    module.__package__ = prefix
                    sys.modules[module.__name__] = module
                    exec(compile(source, filename, "exec"), module.__dict__)
            except BaseException:
                for name in (prefix, *(prefix + "." + key for key in sources)):
                    sys.modules.pop(name, None)
                raise
        return sys.modules[prefix + ".cloudops"], sys.modules[prefix + ".core"]
