"""Build an audited semantic preview using an installed model and the local dev stack."""

import argparse
import json
from uuid import UUID

from menumotion_api.config import Settings
from menumotion_api.evidence.loopback import create_local_preview
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectStore


def local_store() -> ProjectStore:
    return ProjectStore(
        Settings(
            database_url="postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
            s3_endpoint="127.0.0.1:9000",
            s3_access_key="menumotion-local",
            s3_secret_key="local-development-only",
            s3_bucket="menumotion-private",
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=UUID)
    parser.add_argument("--intake", required=True, type=UUID)
    parser.add_argument("--model", default="qwen3:4b-instruct")
    parser.add_argument("--media-job", type=UUID, action="append", default=[])
    args = parser.parse_args()
    result = create_local_preview(
        args.project, args.intake, LOCAL_USER_ID, local_store(), args.model, args.media_job
    )
    print(
        json.dumps(
            {
                "pack_id": str(result["id"]),
                "planning_ready": result["document"]["planning_ready"],
                "approved": False,
                "mode": "local_semantic_preview",
                "external_provider_calls": False,
            }
        )
    )


if __name__ == "__main__":
    main()
