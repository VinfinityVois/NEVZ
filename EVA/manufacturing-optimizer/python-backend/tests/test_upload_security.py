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

    def test_api_reads_only_one_byte_over_upload_limit_and_enforces_table_limits(self):
        from pathlib import Path
        import ast

        api_source = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")
        tree = ast.parse(api_source)
        handler = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "import_excel"
        )
        segment = ast.get_source_segment(api_source, handler)
        self.assertIn("await file.read(MAX_UPLOAD_BYTES + 1)", segment)
        self.assertIn("MAX_IMPORT_ROWS", segment)
        self.assertIn("MAX_IMPORT_COLUMNS", segment)
        self.assertIn("except HTTPException:", segment)
        self.assertIn('status_code=400, detail=str(exc)', segment)
        self.assertIn('detail="Не удалось обработать файл импорта. Проверьте формат и содержимое."', segment)


if __name__ == "__main__":
    unittest.main()
