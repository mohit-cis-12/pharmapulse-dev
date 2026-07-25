"""S3 / MinIO client for raw HTML, PDFs and screenshots.

At this scale (~10k documents/day) raw payloads never live in Postgres — only
the object path is stored in the DB. This module owns that object storage.
"""
from __future__ import annotations

import logging

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.config import settings

logger = logging.getLogger(__name__)


class S3Client:
    """Thin wrapper over boto3 for the three Pharma CI buckets.

    All configuration is read from the environment (see app.config.Settings).
    Buckets are created on first use if they do not already exist.
    """

    def __init__(self) -> None:
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            config=Config(signature_version="s3v4"),
            region_name="us-east-1",
        )
        self.bucket_raw = settings.s3_bucket_raw
        self.bucket_pdfs = settings.s3_bucket_pdfs
        self.bucket_screenshots = settings.s3_bucket_screenshots
        self.bucket_alerts = settings.s3_bucket_alerts
        # CI Scientists Live — slides, thumbs, final audio, artifact snapshots.
        self.bucket_live = settings.s3_bucket_live
        self._ensure_buckets()

    # ------------------------------------------------------------------
    # Bucket lifecycle
    # ------------------------------------------------------------------
    def _ensure_buckets(self) -> None:
        """Create any missing buckets — idempotent."""
        for bucket in (
            self.bucket_raw, self.bucket_pdfs,
            self.bucket_screenshots, self.bucket_alerts, self.bucket_live,
        ):
            try:
                self._client.head_bucket(Bucket=bucket)
            except ClientError:
                logger.info("Creating bucket %s", bucket)
                try:
                    self._client.create_bucket(Bucket=bucket)
                except ClientError as exc:  # noqa: BLE001
                    logger.warning("Could not create bucket %s: %s", bucket, exc)

    def ping(self) -> bool:
        """Lightweight connectivity check used by the /health endpoint."""
        self._client.list_buckets()
        return True

    # ------------------------------------------------------------------
    # Path construction
    # ------------------------------------------------------------------
    @staticmethod
    def build_path(bucket: str, source_id: str, url_hash: str, ext: str) -> str:
        """Return a structured object key.

        The two-char ``url_hash`` prefix shards keys evenly across the bucket
        keyspace, which keeps S3/MinIO listing and indexing fast at scale.
        """
        return f"{source_id}/{url_hash[:2]}/{url_hash}.{ext}"

    # ------------------------------------------------------------------
    # Uploads
    # ------------------------------------------------------------------
    def upload_raw_html(self, source_id: str, url_hash: str, html_content: str) -> str:
        """Upload raw HTML and return ``s3://bucket/key``."""
        key = self.build_path(self.bucket_raw, source_id, url_hash, "html")
        self._client.put_object(
            Bucket=self.bucket_raw,
            Key=key,
            Body=html_content.encode("utf-8"),
            ContentType="text/html; charset=utf-8",
        )
        return f"s3://{self.bucket_raw}/{key}"

    def upload_pdf(self, source_id: str, url_hash: str, pdf_bytes: bytes) -> str:
        """Upload a PDF and return ``s3://bucket/key``."""
        key = self.build_path(self.bucket_pdfs, source_id, url_hash, "pdf")
        self._client.put_object(
            Bucket=self.bucket_pdfs,
            Key=key,
            Body=pdf_bytes,
            ContentType="application/pdf",
        )
        return f"s3://{self.bucket_pdfs}/{key}"

    def upload_screenshot(
        self, source_id: str, url_hash: str, image_bytes: bytes
    ) -> str:
        """Upload a PNG screenshot and return ``s3://bucket/key``."""
        key = self.build_path(self.bucket_screenshots, source_id, url_hash, "png")
        self._client.put_object(
            Bucket=self.bucket_screenshots,
            Key=key,
            Body=image_bytes,
            ContentType="image/png",
        )
        return f"s3://{self.bucket_screenshots}/{key}"

    _DOCX_CT = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )

    def upload_alert_docx(
        self, article_id: str, skill_id: str, docx_bytes: bytes
    ) -> str:
        """Upload a branded CI-alert ``.docx`` and return ``s3://bucket/key``.

        Keyed by article + skill so re-triggering the same skill overwrites,
        while a different skill on the same article keeps its own object.
        """
        key = f"{article_id}/{skill_id}.docx"
        self._client.put_object(
            Bucket=self.bucket_alerts,
            Key=key,
            Body=docx_bytes,
            ContentType=self._DOCX_CT,
        )
        return f"s3://{self.bucket_alerts}/{key}"

    def upload_alert_pdf(
        self, article_id: str, skill_id: str, pdf_bytes: bytes
    ) -> str:
        """Upload the branded CI-alert ``.pdf`` and return ``s3://bucket/key``.

        The PDF is the second half of the Stemline deliverable (the builders render
        it from the same .docx via LibreOffice). Same key convention as the .docx.
        """
        key = f"{article_id}/{skill_id}.pdf"
        self._client.put_object(
            Bucket=self.bucket_alerts,
            Key=key,
            Body=pdf_bytes,
            ContentType="application/pdf",
        )
        return f"s3://{self.bucket_alerts}/{key}"

    # ------------------------------------------------------------------
    # CI Scientists Live — generic bucket-live object put/get (slides, thumbs,
    # final audio, artifact snapshots). Keys are plain paths (no s3:// prefix).
    # ------------------------------------------------------------------
    def put_live_object(self, key: str, body: bytes, content_type: str) -> str:
        """Upload bytes to the live bucket under ``key``; return the key."""
        self._client.put_object(
            Bucket=self.bucket_live, Key=key, Body=body, ContentType=content_type,
        )
        return key

    def get_live_object(self, key: str) -> tuple[bytes, str]:
        """Return ``(bytes, content_type)`` for a live-bucket object."""
        resp = self._client.get_object(Bucket=self.bucket_live, Key=key)
        return resp["Body"].read(), resp.get("ContentType", "application/octet-stream")

    def delete_live_prefix(self, prefix: str) -> int:
        """Delete every live-bucket object under ``prefix``; return the count."""
        paginator = self._client.get_paginator("list_objects_v2")
        n = 0
        for page in paginator.paginate(Bucket=self.bucket_live, Prefix=prefix):
            objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if objs:
                self._client.delete_objects(Bucket=self.bucket_live, Delete={"Objects": objs})
                n += len(objs)
        return n

    # ------------------------------------------------------------------
    # Downloads
    # ------------------------------------------------------------------
    def download_raw_html(self, s3_path: str) -> str:
        """Download raw HTML given an ``s3://bucket/key`` path."""
        bucket, key = self._split_path(s3_path)
        response = self._client.get_object(Bucket=bucket, Key=key)
        return response["Body"].read().decode("utf-8")

    def download_bytes(self, s3_path: str) -> bytes:
        """Download raw bytes (e.g. a ``.docx``) given an ``s3://bucket/key`` path."""
        bucket, key = self._split_path(s3_path)
        response = self._client.get_object(Bucket=bucket, Key=key)
        return response["Body"].read()

    @staticmethod
    def _split_path(s3_path: str) -> tuple[str, str]:
        """Split an ``s3://bucket/key`` path into ``(bucket, key)``."""
        if not s3_path.startswith("s3://"):
            raise ValueError(f"Not an s3:// path: {s3_path}")
        bucket, _, key = s3_path[len("s3://") :].partition("/")
        return bucket, key
