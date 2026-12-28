"""Read-only check of the original or applied 39-path source manifest."""
from pathlib import Path
import argparse
import hashlib
import json
import zipfile

p = argparse.ArgumentParser()
p.add_argument("--project", required=True, type=Path)
p.add_argument("--manifest", type=Path, default=Path(__file__).with_name("stage7-final-source-manifest.json"))
p.add_argument("--bundle", type=Path, help="Optional local source bundle, not tracked")
p.add_argument("--state", choices=("before", "after"), default="after")
a = p.parse_args()
root = a.project.resolve()
assert root.is_dir() and (root / "pom.xml").is_file()
m = json.loads(a.manifest.read_text(encoding="utf8"))
names = {r["path"] for r in m}
assert len(names) == len(m) == 39
for row in m:
    rel = Path(row["path"])
    assert not rel.is_absolute() and ".." not in rel.parts
    assert not any(x in (".env", ".secrets", "target", "node_modules", "logs", "__pycache__") for x in rel.parts)
    f = root / rel
    assert f.resolve().is_relative_to(root)
    sha = hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None
    assert sha == row[a.state], str(rel) + " does not match exact source bytes"
if a.bundle:
    with zipfile.ZipFile(a.bundle) as z:
        assert json.loads(z.read("stage7-final-source-manifest.json")) == m
        assert set(z.namelist()) == names | {"stage7-final-source-manifest.json"}
        for row in m:
            assert hashlib.sha256(z.read(row["path"])).hexdigest() == row["after"], row["path"]
print("READ_ONLY_39_PATHS_VERIFIED", a.state)
