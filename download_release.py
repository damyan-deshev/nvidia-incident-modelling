"""Download project/model archives from GitHub with SHA-256 verification (Python stdlib)."""
import argparse,hashlib,json,urllib.request
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--models',nargs='*',choices=['large','small','mini','tiny'],default=[])
p.add_argument('--all',action='store_true',help='Include all additional model sizes')
p.add_argument('--output',default='download')
a=p.parse_args();out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
base='https://github.com/damyan-deshev/nvidia-incident-modelling/releases/download/transport-v1/'
checks=urllib.request.urlopen(base+'SHA256SUMS').read().decode();(out/'SHA256SUMS').write_text(checks)
models=['large','small','mini','tiny'] if a.all else a.models
for line in checks.splitlines():
 expected,name=line.split(None,1);name=name.strip()
 if not (name.startswith('project.') or any(name.startswith('chronos-3-'+m+'.') for m in models)):continue
 dest=out/name
 if not dest.exists() or hashlib.file_digest(dest.open('rb'),'sha256').hexdigest()!=expected:
  print('Downloading',name,flush=True)
  partial=dest.with_suffix(dest.suffix+'.partial');urllib.request.urlretrieve(base+name,partial)
  assert hashlib.file_digest(partial.open('rb'),'sha256').hexdigest()==expected,name
  partial.replace(dest)
 print('Verified',name,flush=True)
print('Download complete. Extract using the commands in README.md.')
