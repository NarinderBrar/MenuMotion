"""Explicit public-weight download at image build; runtime stays offline."""

import hashlib
import importlib.metadata
import json
from pathlib import Path

from docling.utils.model_downloader import download_models
from huggingface_hub import snapshot_download

root=Path('/models')
root.mkdir(exist_ok=True)
lock=json.loads(Path('/app/models.lock.json').read_text())
download_models(output_dir=root/'docling',with_layout=True,with_tableformer=True,
                with_tableformer_v2=False,with_code_formula=False,with_picture_classifier=False,
                with_rapidocr=False,with_easyocr=False)
snapshot_download('Systran/faster-whisper-tiny.en',revision=lock['whisper_revision'],
                  token=False,local_dir=root/'whisper',
                  allow_patterns=['model.bin','config.json','tokenizer.json','vocabulary.*','preprocessor_config.json'])
files={}
for path in sorted(root.rglob('*')):
    if not path.is_file() or '.cache' in path.parts or path==root/'runtime.json':
        continue
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        while chunk:=stream.read(1024*1024):
            digest.update(chunk)
    files[str(path.relative_to(root))]=digest.hexdigest()
report={'dependencies':{name:importlib.metadata.version(name) for name in ['docling','duckdb','faster-whisper','torch','torchvision','av']},
        'whisper_revision':lock['whisper_revision'],'model_files':files}
report['runtime_version']='sha256:'+hashlib.sha256(json.dumps(report,sort_keys=True).encode()).hexdigest()
(root/'runtime.json').write_text(json.dumps(report,indent=2)+'\n')
