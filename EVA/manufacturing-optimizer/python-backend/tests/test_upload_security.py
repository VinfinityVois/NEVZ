"""Unit tests for server-side upload validation and resource limits."""
import io
import zipfile
import unittest

from upload_security import (
    MAX_UPLOAD_BYTES,
    MAX_ARCHIVE_COMPRESSION_RATIO,
    UploadValidationError,
    validate_upload_payload,
)


def make_xlsx(payload=b"<workbook/>"):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", payload)
    return stream.getvalue()


class UploadSecurityTests(unittest.TestCase):
    def test_accepts_utf8_csv(self):
        self.assertEqual(validate_upload_payload("operations.csv", "Номер операции,Наименование\n1,Сборка".encode()), ".csv")

    def test_rejects_empty_file(self):
        with self.assertRaises(UploadValidationError):
            validate_upload_payload("operations.csv", b"")

    def test_rejects_unsupported_extension(self):
        with self.assertRaises(UploadValidationError):
            validate_upload_payload("operations.exe", b"data")

    def test_rejects_size_over_limit(self):
        with self.assertRaises(UploadValidationError):
            validate_upload_payload("operations.csv", b"a" * (MAX_UPLOAD_BYTES + 1))

    def test_rejects_invalid_csv_encoding_and_binary_content(self):
        for payload in (b"\xff\xfe", b"header\x00value"):
            with self.subTest(payload=payload):
                with self.assertRaises(UploadValidationError):
                    validate_upload_payload("operations.csv", payload)

    def test_accepts_well_formed_xlsx_container(self):
        self.assertEqual(validate_upload_payload("operations.xlsx", make_xlsx()), ".xlsx")

    def test_rejects_fake_xlsx_extension(self):
        with self.assertRaises(UploadValidationError):
            validate_upload_payload("operations.xlsx", b"not an excel file")

    def test_rejects_corrupt_xlsx_archive(self):
        with self.assertRaises(UploadValidationError):
            validate_upload_payload("operations.xlsx", b"PK\\x03\\x04broken")

    def test_rejects_archive_without_workbook(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("readme.txt", "not a workbook")
        with self.assertRaises(UploadValidationError):
            validate_upload_payload("operations.xlsx", stream.getvalue())

    def test_rejects_high_compression_ratio_archive(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("xl/workbook.xml", b"A" * (MAX_ARCHIVE_COMPRESSION_RATIO * 1024))
        with self.assertRaises(UploadValidationError):
            validate_upload_payload("operations.xlsx", stream.getvalue())

    def test_rejects_xls_with_wrong_signature(self):
        with self.assertRaises(UploadValidationError):
            validate_upload_payload("operations.xls", b"not an OLE document")


if __name__ == "__main__":
    unittest.main()
