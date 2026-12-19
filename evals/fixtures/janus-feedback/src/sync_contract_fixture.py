"""Keep the illustrative contract's PDF anchors/hashes aligned after a fixture rebuild."""

import hashlib
import json
from pathlib import Path
from menumotion_specs import ProjectSpec, content_hash

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT.parents[2] / 'packages/spec-types/fixtures/project-v1.json'


def sync_contract_fixture():
    data = json.loads(CONTRACT.read_text())
    old = data['evidence']['items'][0]['source']['artifact_hash']
    current = 'sha256:' + hashlib.sha256((ROOT / 'package/manuscript.pdf').read_bytes()).hexdigest()

    def refresh(value):
        if isinstance(value, list):
            return [refresh(item) for item in value]
        if isinstance(value, dict):
            result = {key: refresh(item) for key, item in value.items()}
            if 'schema_version' in result and 'content_hash' in result:
                result['content_hash'] = content_hash({key: item for key, item in result.items()
                                                       if key != 'content_hash'})
            return result
        return current if value == old else value

    updated = refresh(data)
    ProjectSpec.model_validate(updated)
    CONTRACT.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    sync_contract_fixture()
