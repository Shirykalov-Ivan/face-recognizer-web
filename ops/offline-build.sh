#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -r frontend/{package.json,package-lock.json,index.html,src,tsconfig.json,vite.config.mjs,tests} "$work/"
cd "$work"
python3 - "$root" <<'PY'
from pathlib import Path
import base64,json,sys
data=json.loads(Path('package-lock.json').read_text())
for p in data['packages'].values():
    if 'resolved' not in p:continue
    dest=Path(sys.argv[1])/'.npm-offline'/(base64.b64decode(p['integrity'].split('-')[1]).hex()+'.tgz')
    if dest.exists():p['resolved']=dest.as_uri()
Path('package-lock.json').write_text(json.dumps(data))
PY
npm ci --cache="$work/cache" --ignore-scripts --offline --no-audit --no-fund
npm run build
npm test
cp -r dist "$root/frontend/"
