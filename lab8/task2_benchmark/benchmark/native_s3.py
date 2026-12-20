"""Прямой S3 API через boto3. Только учебный MinIO, не AWS."""
from .base import BenchmarkBase

ENDPOINT = "http://127.0.0.1:9000"
BUCKET = "lab8-benchmark"
ACCESS_KEY = "lab8bench"
SECRET_KEY = "lab8-only-test-2026"


class NativeS3Benchmark(BenchmarkBase):
    def __init__(self):
        super().__init__("boto3")
        # Никаких пользовательских AWS credentials: явно указаны тестовые
        # учётные данные и endpoint на удалённой машине Codespaces.
        import boto3
        from botocore.config import Config
        self.client = boto3.client(
            "s3", endpoint_url=ENDPOINT, region_name="us-east-1",
            aws_access_key_id=ACCESS_KEY, aws_secret_access_key=SECRET_KEY,
            config=Config(signature_version="s3v4",
                          s3={"addressing_style": "path"},
                          retries={"max_attempts": 1},
                          connect_timeout=5, read_timeout=30,
                          request_checksum_calculation="when_required",
                          response_checksum_validation="when_required"),
        )

    def init_bucket(self):
        # Отдельный бакет только для лабораторной.
        from botocore.exceptions import ClientError
        try:
            self.client.head_bucket(Bucket=BUCKET)
        except ClientError as exc:
            status = exc.response["ResponseMetadata"]["HTTPStatusCode"]
            if status != 404:
                raise
            self.client.create_bucket(Bucket=BUCKET)

    def check_ready(self):
        self.client.head_bucket(Bucket=BUCKET)

    def put(self, key, data):
        self.client.put_object(Bucket=BUCKET, Key=key, Body=data)

    def _get(self, key, **kwargs):
        response = self.client.get_object(Bucket=BUCKET, Key=key, **kwargs)
        body = response["Body"]
        try:
            return body.read()
        finally:
            body.close()

    def get(self, key):
        return self._get(key)

    def read_range(self, key, offset, length):
        # HTTP Range запрашивает ровно нужный диапазон байтов.
        return self._get(key, Range=f"bytes={offset}-{offset + length - 1}")

    def remove_own_keys(self, keys):
        # Удаляем только явно перечисленные имена из текущего запуска.
        keys = list(dict.fromkeys(keys))
        for i in range(0, len(keys), 1000):
            batch = keys[i:i + 1000]
            result = self.client.delete_objects(
                Bucket=BUCKET, Delete={"Objects": [{"Key": k} for k in batch],
                                       "Quiet": True},
            )
            if result.get("Errors"):
                raise RuntimeError(f"Cleanup failed: {result['Errors']}")
