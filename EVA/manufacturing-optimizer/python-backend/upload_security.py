"""Server-side validation and resource limits for uploaded operation files."""
from pathlib import Path
import zipfile
from io import BytesIO

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 50_000
MAX_IMPORT_COLUMNS = 100
MAX_ARCHIVE_ENTRIES = 1_000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_COMPRESSION_RATIO = 100

_ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls", ".xlsm", ".xlsb"}
_OLE_SIGNATURE = bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1")
_ZIP_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")


class UploadValidationError(ValueError):
    """Raised when an uploaded file is invalid or exceeds resource limits."""


def _validate_zip_archive(payload: bytes, extension: str) -> None:
    try:
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            entries = archive.infolist()
            if not entries:
                raise UploadValidationError("Архив Excel пуст.")
            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise UploadValidationError("В Excel-файле слишком много элементов.")
            total_uncompressed = 0
            for entry in entries:
                if entry.flag_bits & 0x1:
                    raise UploadValidationError("Зашифрованные Excel-файлы не поддерживаются.")
                total_uncompressed += entry.file_size
                if total_uncompressed > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
                    raise UploadValidationError("Внутренний размер Excel-файла превышает допустимый предел.")
                if entry.file_size and entry.compress_size == 0:
                    raise UploadValidationError("Некорректная структура Excel-архива.")
                if entry.compress_size:
                    ratio = entry.file_size / entry.compress_size
                    if ratio > MAX_ARCHIVE_COMPRESSION_RATIO:
                        raise UploadValidationError("Слишком высокая степень сжатия Excel-архива.")
            names = set(archive.namelist())
            if extension == ".xlsb":
                valid_workbook = "xl/workbook.bin" in names
            else:
                valid_workbook = "xl/workbook.xml" in names
            if "[Content_Types].xml" not in names or not valid_workbook:
                raise UploadValidationError("Файл не является корректной книгой Excel указанного формата.")
    except UploadValidationError:
        raise
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        raise UploadValidationError("Не удалось проверить структуру Excel-архива.") from None


def validate_upload_payload(filename: str, payload: bytes) -> str:
    """Validate filename, byte size and basic file structure; return extension."""
    if not isinstance(filename, str) or not filename.strip():
        raise UploadValidationError("Не указано имя файла.")
    extension = Path(filename).suffix.lower()
    if extension not in _ALLOWED_EXTENSIONS:
        raise UploadValidationError("Неподдерживаемый формат. Используйте CSV, XLS, XLSX, XLSM или XLSB.")
    if not isinstance(payload, bytes) or not payload:
        raise UploadValidationError("Загруженный файл пуст.")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise UploadValidationError(f"Размер файла превышает допустимые {MAX_UPLOAD_BYTES // (1024 * 1024)} МБ.")

    if extension == ".csv":
        if b"\x00" in payload:
            raise UploadValidationError("CSV содержит недопустимые бинарные данные.")
        try:
            payload.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise UploadValidationError("CSV должен быть сохранён в кодировке UTF-8.") from None
        return extension

    if extension == ".xls":
        if not payload.startswith(_OLE_SIGNATURE):
            raise UploadValidationError("Содержимое файла не соответствует формату XLS.")
        return extension

    if not payload.startswith(_ZIP_SIGNATURES):
        raise UploadValidationError("Содержимое файла не соответствует формату Excel.")
    _validate_zip_archive(payload, extension)
    return extension
