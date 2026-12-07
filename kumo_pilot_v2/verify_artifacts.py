"""Verify the released code, model bundles, policies and prediction artifacts."""
import hashlib,json
from pathlib import Path
root=Path(__file__).resolve().parent
manifest=json.loads((root/'ARTIFACT_MANIFEST.json').read_text())
failures=[]
for name,expected in manifest['artifacts'].items():
 path=root/name
 if not path.is_file():failures.append({'path':name,'error':'missing'});continue
 with path.open('rb') as f:actual=hashlib.file_digest(f,'sha256').hexdigest()
 if actual!=expected['sha256'] or path.stat().st_size!=expected['bytes']:failures.append({'path':name,'error':'content changed'})
print(json.dumps({'passed':not failures,'checked_files':len(manifest['artifacts']),'failures':failures},indent=2))
raise SystemExit(1 if failures else 0)
