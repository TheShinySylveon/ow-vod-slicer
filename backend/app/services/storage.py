"""S3/DigitalOcean Spaces storage service for file management.

Handles uploading, downloading, and managing video and thumbnail files in object storage.
Supports both MinIO and DigitalOcean Spaces backends.
"""

import logging
from typing import BinaryIO, Optional
from botocore.exceptions import ClientError

from app.config import settings
from app.services.storage_factory import StorageException

logger = logging.getLogger(__name__)


class S3StorageService:
    """Service for managing file storage in S3/DigitalOcean Spaces."""

    def __init__(self):
        """Initialize S3 client with configured credentials and endpoint."""
        try:
            import boto3
            self.boto3 = boto3

            self.s3_client = boto3.client(
                "s3",
                endpoint_url=settings.S3_ENDPOINT,
                aws_access_key_id=settings.S3_ACCESS_KEY,
                aws_secret_access_key=settings.S3_SECRET_KEY,
                region_name=settings.S3_REGION,
            )
            self.bucket = settings.S3_BUCKET

            # Separate client for presigned URLs when a public endpoint differs
            # (e.g. Docker internal minio:9000 vs browser-accessible localhost:9000)
            public_endpoint = settings.S3_PUBLIC_ENDPOINT or settings.S3_ENDPOINT
            if public_endpoint != settings.S3_ENDPOINT:
                self.presign_client = boto3.client(
                    "s3",
                    endpoint_url=public_endpoint,
                    aws_access_key_id=settings.S3_ACCESS_KEY,
                    aws_secret_access_key=settings.S3_SECRET_KEY,
                    region_name=settings.S3_REGION,
                )
                logger.info(f"Presigned URL endpoint: {public_endpoint}")
            else:
                self.presign_client = self.s3_client

            logger.info(f"S3 storage initialized: {settings.S3_ENDPOINT} / {self.bucket}")

            # Test connection
            self.s3_client.head_bucket(Bucket=self.bucket)
            logger.info(f"S3 bucket accessible: {self.bucket}")

        except Exception as e:
            logger.error(f"Failed to initialize S3 storage: {str(e)}")
            raise StorageException(f"Failed to initialize S3 storage: {str(e)}")

    def upload_file(
        self,
        file_obj: BinaryIO,
        key: str,
        content_type: str = "application/octet-stream",
    ) -> str:
        """Upload a file from file object to S3.

        Args:
            file_obj: File-like object to upload
            key: S3 object key (path)
            content_type: MIME type of the file

        Returns:
            S3 key of uploaded file

        Raises:
            StorageException: If upload fails
        """
        try:
            logger.info(f"Uploading file to S3: {key} ({content_type})")

            self.s3_client.upload_fileobj(
                file_obj,
                self.bucket,
                key,
                ExtraArgs={"ContentType": content_type},
            )

            logger.info(f"Successfully uploaded {key}")
            return key

        except ClientError as e:
            error_msg = str(e)
            logger.error(f"Failed to upload {key}: {error_msg}")
            raise StorageException(f"Upload failed: {error_msg}")
        except Exception as e:
            logger.error(f"Unexpected error uploading {key}: {str(e)}")
            raise StorageException(f"Upload error: {str(e)}")

    def upload_file_path(
        self,
        file_path: str,
        key: str,
        content_type: str = "application/octet-stream",
    ) -> str:
        """Upload a file from local path to S3.

        Args:
            file_path: Local file path
            key: S3 object key (path)
            content_type: MIME type of the file

        Returns:
            S3 key of uploaded file

        Raises:
            StorageException: If upload fails
        """
        try:
            logger.info(f"Uploading file to S3: {key} from {file_path}")

            self.s3_client.upload_file(
                file_path,
                self.bucket,
                key,
                ExtraArgs={"ContentType": content_type},
            )

            logger.info(f"Successfully uploaded {key}")
            return key

        except ClientError as e:
            error_msg = str(e)
            logger.error(f"Failed to upload {key}: {error_msg}")
            raise StorageException(f"Upload failed: {error_msg}")
        except Exception as e:
            logger.error(f"Unexpected error uploading {key}: {str(e)}")
            raise StorageException(f"Upload error: {str(e)}")

    def download_file(self, key: str, file_path: str) -> None:
        """Download a file from S3 to local path.

        Args:
            key: S3 object key
            file_path: Local destination path

        Raises:
            StorageException: If download fails
        """
        try:
            logger.info(f"Downloading file from S3: {key} -> {file_path}")

            self.s3_client.download_file(self.bucket, key, file_path)

            logger.info(f"Successfully downloaded {key} to {file_path}")

        except ClientError as e:
            error_msg = str(e)
            logger.error(f"Failed to download {key}: {error_msg}")
            raise StorageException(f"Download failed: {error_msg}")
        except Exception as e:
            logger.error(f"Unexpected error downloading {key}: {str(e)}")
            raise StorageException(f"Download error: {str(e)}")

    def file_exists(self, key: str) -> bool:
        """Check if a file exists in S3.

        Args:
            key: S3 object key

        Returns:
            True if file exists, False otherwise

        Raises:
            StorageException: On unexpected errors
        """
        try:
            self.s3_client.head_object(Bucket=self.bucket, Key=key)
            logger.debug(f"File exists: {key}")
            return True

        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")

            if error_code in ["404", "NoSuchKey"]:
                logger.debug(f"File does not exist: {key}")
                return False

            logger.error(f"Error checking file existence {key}: {str(e)}")
            raise StorageException(f"Check existence failed: {str(e)}")

        except Exception as e:
            logger.error(f"Unexpected error checking {key}: {str(e)}")
            raise StorageException(f"Check existence error: {str(e)}")

    # ── S3 multipart upload helpers ────────────────────────────────────

    def create_multipart_upload(
        self, key: str, content_type: str = "application/octet-stream"
    ) -> str:
        """Start a multipart upload and return the UploadId."""
        try:
            resp = self.s3_client.create_multipart_upload(
                Bucket=self.bucket, Key=key, ContentType=content_type
            )
            upload_id = resp["UploadId"]
            logger.info(f"Created multipart upload {upload_id} for {key}")
            return upload_id
        except Exception as e:
            logger.error(f"Failed to create multipart upload for {key}: {e}")
            raise StorageException(f"Create multipart upload failed: {e}")

    def generate_presigned_part_urls(
        self,
        key: str,
        upload_id: str,
        num_parts: int,
        expires_in: int = 7200,
    ) -> list[dict]:
        """Generate presigned PUT URLs for each part of a multipart upload.

        Uses the internal s3_client so the signature Host matches
        minio:9000 (nginx rewrites the browser URL to this).
        """
        urls = []
        for part_num in range(1, num_parts + 1):
            url = self.s3_client.generate_presigned_url(
                "upload_part",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                    "UploadId": upload_id,
                    "PartNumber": part_num,
                },
                ExpiresIn=expires_in,
            )
            urls.append({"part_number": part_num, "url": url})
        logger.info(f"Generated {num_parts} presigned part URLs for {key}")
        return urls

    def complete_multipart_upload(
        self, key: str, upload_id: str, parts: list[dict]
    ) -> None:
        """Finish a multipart upload.

        Args:
            parts: list of {"part_number": int, "etag": str}
        """
        try:
            self.s3_client.complete_multipart_upload(
                Bucket=self.bucket,
                Key=key,
                UploadId=upload_id,
                MultipartUpload={
                    "Parts": [
                        {"PartNumber": p["part_number"], "ETag": p["etag"]}
                        for p in sorted(parts, key=lambda x: x["part_number"])
                    ]
                },
            )
            logger.info(f"Completed multipart upload {upload_id} for {key}")
        except Exception as e:
            logger.error(f"Failed to complete multipart upload: {e}")
            raise StorageException(f"Complete multipart upload failed: {e}")

    def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        """Abort a multipart upload (cleanup on failure)."""
        try:
            self.s3_client.abort_multipart_upload(
                Bucket=self.bucket, Key=key, UploadId=upload_id
            )
            logger.info(f"Aborted multipart upload {upload_id} for {key}")
        except Exception as e:
            logger.warning(f"Failed to abort multipart upload: {e}")

    def generate_presigned_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        """Generate a presigned URL for downloading a file.

        Args:
            key: S3 object key
            expires_in: URL expiration time in seconds (default 1 hour)

        Returns:
            Presigned URL string

        Raises:
            StorageException: If URL generation fails
        """
        try:
            logger.info(f"Generating presigned URL for {key} (expires in {expires_in}s)")

            url = self.presign_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=expires_in,
            )

            logger.debug(f"Generated presigned URL for {key}")
            return url

        except ClientError as e:
            logger.error(f"Failed to generate presigned URL for {key}: {str(e)}")
            raise StorageException(f"Presigned URL generation failed: {str(e)}")
        except Exception as e:
            logger.error(f"Unexpected error generating URL for {key}: {str(e)}")
            raise StorageException(f"URL generation error: {str(e)}")

    def delete_file(self, key: str) -> None:
        """Delete a file from S3.

        Args:
            key: S3 object key

        Raises:
            StorageException: If deletion fails
        """
        try:
            logger.info(f"Deleting file from S3: {key}")

            self.s3_client.delete_object(Bucket=self.bucket, Key=key)

            logger.info(f"Successfully deleted {key}")

        except ClientError as e:
            logger.error(f"Failed to delete {key}: {str(e)}")
            raise StorageException(f"Deletion failed: {str(e)}")
        except Exception as e:
            logger.error(f"Unexpected error deleting {key}: {str(e)}")
            raise StorageException(f"Deletion error: {str(e)}")

    def list_files(self, prefix: str = "") -> list[str]:
        """List files in S3 bucket with optional prefix.

        Uses pagination to handle buckets with more than 1000 objects
        under the given prefix.

        Args:
            prefix: Optional prefix to filter results

        Returns:
            List of object keys

        Raises:
            StorageException: If listing fails
        """
        try:
            logger.info(f"Listing files in S3 with prefix: {prefix or '(none)'}")

            keys = []
            paginator = self.s3_client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    keys.append(obj["Key"])

            logger.info(f"Found {len(keys)} files with prefix: {prefix}")
            return keys

        except ClientError as e:
            logger.error(f"Failed to list files with prefix {prefix}: {str(e)}")
            raise StorageException(f"List files failed: {str(e)}")
        except Exception as e:
            logger.error(f"Unexpected error listing files: {str(e)}")
            raise StorageException(f"List files error: {str(e)}")

    def get_file_size(self, key: str) -> int:
        """Get file size in bytes.

        Args:
            key: S3 object key

        Returns:
            File size in bytes

        Raises:
            StorageException: If operation fails
        """
        try:
            logger.debug(f"Getting file size for {key}")

            response = self.s3_client.head_object(Bucket=self.bucket, Key=key)
            size = response.get("ContentLength", 0)

            logger.debug(f"File size for {key}: {size} bytes")
            return size

        except ClientError as e:
            logger.error(f"Failed to get file size for {key}: {str(e)}")
            raise StorageException(f"Get file size failed: {str(e)}")
        except Exception as e:
            logger.error(f"Unexpected error getting file size: {str(e)}")
            raise StorageException(f"Get file size error: {str(e)}")

    def cleanup_orphaned_multipart_uploads(self, max_age_hours: int = 24) -> int:
        """Abort multipart uploads older than max_age_hours.

        Orphaned uploads accumulate when a user starts uploading and
        closes their browser before calling confirm-vod or abort-vod.

        Args:
            max_age_hours: Abort uploads older than this many hours

        Returns:
            Number of uploads aborted
        """
        from datetime import datetime, timedelta, timezone

        cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
        aborted = 0

        try:
            paginator = self.s3_client.get_paginator("list_multipart_uploads")
            for page in paginator.paginate(Bucket=self.bucket):
                for upload in page.get("Uploads", []):
                    initiated = upload.get("Initiated")
                    if initiated and initiated < cutoff:
                        key = upload["Key"]
                        upload_id = upload["UploadId"]
                        try:
                            self.s3_client.abort_multipart_upload(
                                Bucket=self.bucket, Key=key, UploadId=upload_id
                            )
                            logger.info(
                                f"Aborted orphaned multipart upload: {upload_id} "
                                f"for {key} (initiated {initiated})"
                            )
                            aborted += 1
                        except Exception as e:
                            logger.warning(
                                f"Failed to abort orphaned upload {upload_id}: {e}"
                            )

            if aborted:
                logger.info(f"Cleaned up {aborted} orphaned multipart uploads")
            return aborted

        except ClientError as e:
            logger.error(f"Failed to list multipart uploads: {e}")
            return 0
        except Exception as e:
            logger.error(f"Unexpected error cleaning up multipart uploads: {e}")
            return 0

    def get_file_metadata(self, key: str) -> dict:
        """Get file metadata from S3.

        Args:
            key: S3 object key

        Returns:
            Dictionary with metadata:
                - size: int (bytes)
                - content_type: str
                - last_modified: str (ISO timestamp)

        Raises:
            StorageException: If operation fails
        """
        try:
            logger.debug(f"Getting metadata for {key}")

            response = self.s3_client.head_object(Bucket=self.bucket, Key=key)

            metadata = {
                "size": response.get("ContentLength", 0),
                "content_type": response.get("ContentType", "unknown"),
                "last_modified": response.get("LastModified", "unknown"),
            }

            logger.debug(f"Metadata for {key}: {metadata}")
            return metadata

        except ClientError as e:
            logger.error(f"Failed to get metadata for {key}: {str(e)}")
            raise StorageException(f"Get metadata failed: {str(e)}")
        except Exception as e:
            logger.error(f"Unexpected error getting metadata: {str(e)}")
            raise StorageException(f"Get metadata error: {str(e)}")
