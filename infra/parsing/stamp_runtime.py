"""Include exact algorithm bytes in the model/dependency cache identity."""
import hashlib
import json
from pathlib import Path
path=Path('/models/runtime.json')
data=json.loads(path.read_text())
data.pop('runtime_version',None)
data['dependency_lock_sha256']=hashlib.sha256(Path('/app/uv.lock').read_bytes()).hexdigest()
data['algorithm_sha256']=hashlib.sha256(Path('/app/parsing.py').read_bytes()).hexdigest()
data['runtime_version']='sha256:'+hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
path.write_text(json.dumps(data,indent=2)+'\n')
