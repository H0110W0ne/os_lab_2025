"""COLD: отдельный учебный S3-бакет, имитирующий архив Glacier."""
import os
import time
from .backends import validate_name


def make_client():
    import boto3
    from botocore.config import Config
    # Запрещаем случайное обращение к настоящему облаку AWS.
    endpoint = os.environ.get("LAB_S3_ENDPOINT", "http://minio:9000")
    if endpoint != "http://minio:9000":
        raise ValueError("Only the internal MinIO endpoint is allowed")
    return boto3.client(
        "s3", endpoint_url=endpoint, region_name="us-east-1",
        aws_access_key_id=os.environ.get("LAB_ACCESS_KEY", "lab8hybrid"),
        aws_secret_access_key=os.environ.get("LAB_SECRET_KEY", "lab8-hybrid-test-2026"),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                      connect_timeout=3, read_timeout=15, retries={"max_attempts": 1}),
    )


def ensure_bucket(client, bucket):
    from botocore.exceptions import ClientError
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise
        client.create_bucket(Bucket=bucket)


class S3ArchiveStorage:
    def __init__(self, client, bucket):
        if bucket != "hybrid-archive":
            raise ValueError("Only the dedicated archive bucket is allowed")
        self.client, self.bucket = client, bucket

    def exists(self, name):
        from botocore.exceptions import ClientError
        try:
            self.client.head_object(Bucket=self.bucket, Key=validate_name(name))
            return True
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                return False
            raise

    def read(self, name):
        response = self.client.get_object(Bucket=self.bucket, Key=validate_name(name))
        body = response["Body"]
        try:
            return body.read()
        finally:
            body.close()

    def write(self, name, data):
        if self.exists(name):
            raise FileExistsError(name)
        self.client.put_object(Bucket=self.bucket, Key=validate_name(name), Body=data)

    def delete(self, name):
        self.client.delete_object(Bucket=self.bucket, Key=validate_name(name))


def initialize():
    client = make_client()
    warm = os.environ.get("LAB_WARM_BUCKET", "hybrid-warm")
    cold = os.environ.get("LAB_COLD_BUCKET", "hybrid-archive")
    if (warm, cold) != ("hybrid-warm", "hybrid-archive"):
        raise ValueError("Unexpected bucket names")
    for attempt in range(30):
        try:
            ensure_bucket(client, warm)
            ensure_bucket(client, cold)
            print("MinIO READY:", warm, cold, flush=True)
            return
        except Exception as exc:
            print(f"Waiting for MinIO ({attempt + 1}/30): {exc}", flush=True)
            time.sleep(2)
    raise RuntimeError("MinIO not ready")


if __name__ == "__main__":
    initialize()
