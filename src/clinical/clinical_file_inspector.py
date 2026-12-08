# 파일 전체를 메모리에 올리지 않는다. 텍스트 형식은 체크섬과 같은 1회 청크 읽기에서
# NUL·탭·인코딩을 함께 보고, xlsx·xls는 경로로 열어 컨테이너만 확인한다.
# 내용 검사는 "정말 그 형식의 파일인가"만 본다. 셀·행 파싱은 ETL의 몫이다.
# 검사 실패는 filePath 칸의 INVALID_REQUEST이고, reason은 api-server와 같은 규칙 식별자다.

from __future__ import annotations

import codecs
import errno
import os
import zipfile
import zlib
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree

import olefile
from python_library.logger.app_logger import AppLogger

from exceptions.clinical_upload_file_content_invalid_exception import (
    ClinicalUploadFileContentInvalidException,
)
from exceptions.clinical_upload_file_ext_not_allowed_exception import (
    ClinicalUploadFileExtNotAllowedException,
)
from exceptions.clinical_upload_file_protected_exception import (
    ClinicalUploadFileProtectedException,
)
from exceptions.clinical_upload_file_too_large_exception import (
    ClinicalUploadFileTooLargeException,
)
from exceptions.local_file_not_found_exception import LocalFileNotFoundException
from exceptions.local_file_unreadable_exception import LocalFileUnreadableException
from upload.file_checksum import FileChecksums, LocalFileChangedError, compute_checksums
from upload.upload_plan_request import UploadPlanRequestUtil
from utils.file_name_util import FileNameUtil


@dataclass(frozen=True)
class InspectedClinicalFile:
    file_name: str
    # 기록할 형식. 내용이 TSV인 .xls만 tsv고 나머지는 확장자 그대로다.
    file_ext: str
    size_bytes: int
    checksums: FileChecksums


class ClinicalFileInspector:
    ALLOWED_EXTS: tuple[str, ...] = ("xlsx", "xls", "csv", "tsv", "txt")
    TEXT_EXTS: tuple[str, ...] = ("csv", "tsv", "txt")

    _ZIP_MAGIC = b"PK\x03\x04"
    # 구형 xls와 암호가 걸린 xlsx는 둘 다 zip이 아니라 OLE 복합 문서다. 안의 스트림으로 구분한다.
    _OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    _OLE_ENCRYPTED_OOXML_STREAMS = ("EncryptionInfo", "EncryptedPackage")
    _XLS_WORKBOOK_STREAMS = ("Workbook", "Book")  # BIFF8 / BIFF5
    _BIFF_FILEPASS = 0x002F  # 통합문서 암호 레코드
    _BIFF_EOF = 0x000A
    # FILEPASS는 통합문서 전역 영역 맨 앞(BOF 바로 뒤)에 온다. 그 앞부분만 읽는다.
    _XLS_GLOBALS_SCAN_BYTES = 64 * 1024
    _XLSX_REQUIRED_MEMBERS = ("[Content_Types].xml", "xl/workbook.xml")
    _XLSX_WORKBOOK_MEMBER = "xl/workbook.xml"
    # 압축 해제 총량 상한. 압축 폭탄(작은 zip이 수 GB로 풀리는 파일) 방어.
    _XLSX_MAX_UNCOMPRESSED_BYTES = 1024**3
    # workbook.xml을 메모리로 읽기 전 크기 상한. 엔티티 확장은 expat(2.4.1+) 증폭 한도가 막는다.
    _XLSX_MAX_WORKBOOK_XML_BYTES = 16 * 1024**2
    _TEXT_ENCODINGS = ("utf-8-sig", "cp949")

    @classmethod
    def inspect(cls, path: str) -> InspectedClinicalFile:
        # api-server 검사기와 같이 앞뒤 공백을 뗀 이름을 원본 키·meta.json에 쓴다.
        file_name = FileNameUtil.name_of(path).strip()
        file_ext = cls._normalize_ext(file_name)
        # 존재 확인 뒤에도 파일이 지워지거나, 다른 프로그램이 잠그거나, 저장 중이라 크기가 바뀔 수 있다.
        try:
            return cls._inspect_content(path, file_name, file_ext)
        except FileNotFoundError:
            AppLogger.instance().warning(f"Clinical upload file disappeared : {path}")
            raise LocalFileNotFoundException() from None
        except (OSError, LocalFileChangedError) as e:
            AppLogger.instance().warning(
                f"Clinical upload file unreadable : {path} ({e!r})"
            )
            raise LocalFileUnreadableException() from e

    @classmethod
    def _inspect_content(
        cls, path: str, file_name: str, file_ext: str
    ) -> InspectedClinicalFile:
        size = os.path.getsize(path)
        if size == 0:
            raise ClinicalUploadFileContentInvalidException()
        try:
            part_size = UploadPlanRequestUtil.part_size_for(size)
        except ValueError:
            raise ClinicalUploadFileTooLargeException() from None

        head = cls._read_head(path)
        scan: _TextScan | None = None
        if file_ext == "xlsx":
            cls._validate_xlsx(path, head)
            stored_ext = file_ext
        elif file_ext == "xls":
            stored_ext, scan = cls._validate_xls(path, head)
        else:
            if head.startswith((cls._ZIP_MAGIC, cls._OLE_MAGIC)):
                raise ClinicalUploadFileContentInvalidException()
            stored_ext, scan = file_ext, _TextScan(cls._TEXT_ENCODINGS)

        checksums = compute_checksums(path, size, part_size, on_chunk=scan)
        if scan is not None:
            scan.finish()
        return InspectedClinicalFile(file_name, stored_ext, size, checksums)

    @classmethod
    def _normalize_ext(cls, file_name: str) -> str:
        ext = FileNameUtil.ext_of(file_name)
        if ext not in cls.ALLOWED_EXTS:
            raise ClinicalUploadFileExtNotAllowedException()
        return ext

    @staticmethod
    def _read_head(path: str) -> bytes:
        with open(path, "rb") as f:
            return f.read(8)

    @classmethod
    def _validate_xlsx(cls, path: str, head: bytes) -> None:
        # xlsx는 zip 컨테이너이며 xl/workbook.xml을 가진다. 이름만 보지 않고
        # zip 무결성(CRC)과 workbook.xml이 실제 XML인지까지 확인해 손상 파일을 거른다.
        if head.startswith(cls._OLE_MAGIC):
            encrypted, _ = cls._read_ole(path, read_workbook=False)
            if encrypted:
                raise ClinicalUploadFileProtectedException()
            raise ClinicalUploadFileContentInvalidException()
        # 표준 라이브러리 예외만 여기서 잡아 판정으로 바꾼다. 도메인 예외는 아래에서 던진다
        # (ApiException이 RuntimeError 하위라 try 안에서 던지면 같은 except에 잡힌다).
        encrypted = False
        too_large = False
        try:
            with zipfile.ZipFile(path) as zf:
                infos = zf.infolist()
                names = {info.filename for info in infos}
                encrypted = any(info.flag_bits & 0x1 for info in infos)
                # 풀린 크기가 상한을 넘으면 정상 통합문서여도 열지 않는다. 내용 오류가 아니라 크기 문제로 알린다.
                too_large = (
                    sum(info.file_size for info in infos)
                    > cls._XLSX_MAX_UNCOMPRESSED_BYTES
                )
                has_required = all(m in names for m in cls._XLSX_REQUIRED_MEMBERS)
                if not has_required or encrypted or too_large:
                    ok = False
                else:
                    workbook_info = zf.getinfo(cls._XLSX_WORKBOOK_MEMBER)
                    ok = (
                        zf.testzip() is None
                        and workbook_info.file_size <= cls._XLSX_MAX_WORKBOOK_XML_BYTES
                        and ElementTree.fromstring(zf.read(workbook_info)) is not None
                    )
        except OSError as e:
            # 검사 중에 지워졌거나, 잠겼거나, 네트워크 드라이브가 끊겼다. 내용 오류가 아니므로 inspect가 404·409로 바꾼다.
            if cls._is_io_failure(e):
                raise
            ok = False
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            zlib.error,  # 압축 스트림 손상
            RuntimeError,  # zipfile: 암호화·미지원 압축 방식
            EOFError,
            ValueError,
            ElementTree.ParseError,
        ):
            ok = False
        if encrypted:
            raise ClinicalUploadFileProtectedException()
        if too_large:
            raise ClinicalUploadFileTooLargeException()
        if not ok:
            raise ClinicalUploadFileContentInvalidException()

    @classmethod
    def _validate_xls(cls, path: str, head: bytes) -> tuple[str, _TextScan | None]:
        if head.startswith(cls._OLE_MAGIC):
            encrypted, workbook_head = cls._read_ole(path, read_workbook=True)
            if encrypted:
                raise ClinicalUploadFileProtectedException()
            if workbook_head is None:
                raise ClinicalUploadFileContentInvalidException()
            if cls._has_biff_filepass(workbook_head):
                raise ClinicalUploadFileProtectedException()
            return "xls", None
        if head.startswith(cls._ZIP_MAGIC):
            raise ClinicalUploadFileContentInvalidException()
        # 병원 시스템·웹 화면이 내보낸 ".xls"는 실제로 TSV나 HTML인 경우가 흔하다.
        # TSV면 ETL이 TSV로 읽도록 tsv로 기록하고, HTML·XML(마크업)은 거부한다.
        # 헤더 위에 제목 행이 붙은 파일이 흔해 첫 줄이 아니라 전체에서 탭을 찾는다. 구분자 확정은 ETL 몫이다.
        return "tsv", _TextScan(
            cls._TEXT_ENCODINGS, require_tab=True, reject_markup=True
        )

    @staticmethod
    def _is_io_failure(error: OSError) -> bool:
        # 실제 입출력 실패는 errno가 있다. olefile은 형식 오류를 errno 없는 OSError로 던지고,
        # 손상된 zip의 엉뚱한 오프셋은 EINVAL로 끝나므로 둘 다 내용 오류로 본다.
        return error.errno is not None and error.errno != errno.EINVAL

    @classmethod
    def _read_ole(cls, path: str, *, read_workbook: bool) -> tuple[bool, bytes | None]:
        # (암호화된 xlsx인가, xls 통합문서 스트림 앞부분 — 없거나 읽지 않으면 None)
        # olefile이 손상 파일에 던지는 예외 종류가 고정돼 있지 않아 전부 잡는다.
        try:
            with olefile.OleFileIO(path) as ole:
                encrypted = any(
                    ole.exists(name) for name in cls._OLE_ENCRYPTED_OOXML_STREAMS
                )
                stream = next(
                    (n for n in cls._XLS_WORKBOOK_STREAMS if ole.exists(n)), None
                )
                head = (
                    cls._read_stream_head(ole, stream)
                    if read_workbook and stream is not None
                    else None
                )
        except OSError as e:
            if cls._is_io_failure(e):
                raise
            raise ClinicalUploadFileContentInvalidException() from None
        except Exception:  # noqa: BLE001
            raise ClinicalUploadFileContentInvalidException() from None
        return encrypted, head

    @classmethod
    def _read_stream_head(cls, ole: Any, name: str) -> bytes:
        # 공개 API openstream()은 스트림 전체(통합문서면 파일 대부분)를 메모리로 복사한다.
        # 앞 64KB만 필요하므로 디렉터리 엔트리의 시작 섹터와 줄인 크기로 내부 _open을 부른다(olefile 0.47).
        # 스트림이 minisector cutoff 이상이면 FAT 체인에 있으므로 force_FAT으로 그 체인을 읽게 한다.
        entry = next(k for k in ole.root.kids if k.name.lower() == name.lower())
        # openstream()처럼 스트림이 아닌 항목(같은 이름의 storage)은 손상 파일로 본다.
        if entry.entry_type != olefile.STGTY_STREAM:
            raise ClinicalUploadFileContentInvalidException()
        size = min(entry.size, cls._XLS_GLOBALS_SCAN_BYTES)
        in_fat = entry.size >= ole.minisectorcutoff
        return ole._open(entry.isectStart, size, force_FAT=in_fat).read(size)

    @classmethod
    def _has_biff_filepass(cls, workbook_head: bytes) -> bool:
        # BIFF 레코드 = 종류(2바이트 LE) + 길이(2바이트 LE) + 본문. 전역 영역 EOF까지만 본다.
        pos = 0
        while pos + 4 <= len(workbook_head):
            record = int.from_bytes(workbook_head[pos : pos + 2], "little")
            if record == cls._BIFF_FILEPASS:
                return True
            if record == cls._BIFF_EOF:
                return False
            pos += 4 + int.from_bytes(workbook_head[pos + 2 : pos + 4], "little")
        return False


class _TextScan:
    # 체크섬 읽기와 같은 청크로 텍스트 형식(바이너리 여부·인코딩·TSV로 된 xls)을 검사한다. 실패하면 바로 던져 읽기를 멈춘다.
    # 인코딩은 후보(UTF-8 BOM 허용·CP949)를 incremental decoder로 동시에 돌리다 깨지는 쪽을 떨군다.

    _MARKUP_PROBE_BYTES = 4096
    # BOM과 공백을 떼고 '<'로 시작하면 HTML·XML이다. UTF-8·CP949의 멀티바이트에 '<'·탭은 나오지 않아 bytes로 봐도 같다.
    _LEADING_STRIP = b"\xef\xbb\xbf \t\r\n"

    def __init__(
        self,
        encodings: tuple[str, ...],
        require_tab: bool = False,
        reject_markup: bool = False,
    ) -> None:
        self._decoders = [codecs.getincrementaldecoder(e)() for e in encodings]
        self._require_tab = require_tab
        self._reject_markup = reject_markup
        self._first = True
        self._has_tab = False

    def __call__(self, chunk: bytes) -> None:
        if self._first:
            self._first = False
            probe = chunk[: self._MARKUP_PROBE_BYTES].lstrip(self._LEADING_STRIP)
            if self._reject_markup and probe.startswith(b"<"):
                raise ClinicalUploadFileContentInvalidException()
        # NUL 바이트는 이름만 바꾼 바이너리다.
        if b"\x00" in chunk:
            raise ClinicalUploadFileContentInvalidException()
        if self._require_tab and not self._has_tab and b"\t" in chunk:
            self._has_tab = True
        self._decode(chunk, final=False)

    def finish(self) -> None:
        self._decode(b"", final=True)
        if self._require_tab and not self._has_tab:
            raise ClinicalUploadFileContentInvalidException()

    def _decode(self, chunk: bytes, final: bool) -> None:
        alive = []
        for decoder in self._decoders:
            try:
                decoder.decode(chunk, final)
            except UnicodeDecodeError:
                continue
            alive.append(decoder)
        if not alive:
            raise ClinicalUploadFileContentInvalidException()
        self._decoders = alive
