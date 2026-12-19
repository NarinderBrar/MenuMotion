"""Private S3-compatible development storage."""

from minio import Minio
from urllib3 import PoolManager, Timeout

from menumotion_api.config import Settings


def object_store(settings: Settings) -> Minio:
    return Minio(
        settings.s3_endpoint,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        secure=False,
        http_client=PoolManager(timeout=Timeout(connect=3, read=3), retries=1),
    )
