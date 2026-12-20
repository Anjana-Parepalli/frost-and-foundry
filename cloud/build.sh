#!/usr/bin/env bash
# Assemble the deployable artifacts in .cloud-build/ (git-ignored):
#   lambda/  the function package: rules, engine, API helpers and cloud adapters
#            (standard library only; boto3 comes from the Lambda runtime), the Engine
#            Laboratory summary precomputed for this release, and the allowlisted evidence.
#   site/    the built frontend for the private S3 origin.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/.cloud-build"
PY="${PYTHON:-$ROOT/.venv/bin/python}"
rm -rf "$OUT"
mkdir -p "$OUT/lambda" "$OUT/site"
cd "$ROOT"
for pkg in core engine api cloud; do
  rsync -a --exclude '__pycache__' --exclude '*.pyc' --exclude '*.sh' --exclude '*.yaml' "$pkg" "$OUT/lambda/"
done
# The local FastAPI app and the lab's live analysis are not part of the functions.
rm "$OUT/lambda/api/app.py" "$OUT/lambda/api/lab.py"
"$PY" - "$OUT/lambda/cloud" <<'PY'
import json, shutil, sys
from pathlib import Path
from api.lab import EVIDENCE, evidence_path, lab_data
out = Path(sys.argv[1])
(out / "lab.json").write_text(json.dumps(lab_data(), separators=(",", ":")))
(out / "evidence").mkdir()
for name in sorted(EVIDENCE):
    path = evidence_path(name)
    if path is not None and path.is_file():
        shutil.copy(path, out / "evidence" / name)
print(f"lab.json and {len(list((out / 'evidence').iterdir()))} evidence files")
PY
(cd frontend && npm run build >/dev/null)
cp -R frontend/dist/. "$OUT/site/"
du -sh "$OUT/lambda" "$OUT/site"
