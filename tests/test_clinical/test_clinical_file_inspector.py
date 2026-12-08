import base64
import errno
import hashlib
import struct

import pytest

import clinical.clinical_file_inspector as inspector_module
from clinical.clinical_file_inspector import ClinicalFileInspector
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
from upload.file_checksum import LocalFileChangedError
from upload.upload_plan_request import UploadPlanRequestUtil

from .ole_fixtures import (
    BOF,
    EOF,
    FILEPASS,
    OLE_MAGIC,
    biff,
    corrupt_crc,
    make_ole,
    make_xlsx,
    set_zip_encrypted_flag,
)

inspector = ClinicalFileInspector()


@pytest.fixture
def write(tmp_path):
    def _write(name: str, data: bytes) -> str:
        path = tmp_path / name
        path.write_bytes(data)
        return str(path)

    return _write


def _sha256(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode()


@pytest.mark.parametrize(
    "name", ["noext", "trailingdot.", "report.hwp", "spectrum.raw", ".csv"]
)
def test_ext_outside_allow_list_is_rejected_before_reading(write, name, monkeypatch):
    path = write(name, b"id,name\n")
    monkeypatch.setattr(
        inspector_module,
        "compute_checksums",
        lambda *a, **k: pytest.fail("읽기 전에 거부해야 한다"),
    )

    with pytest.raises(ClinicalUploadFileExtNotAllowedException):
        inspector.inspect(path)


def test_file_name_is_trimmed_like_api_server(write):
    # 원본 키·meta.json에 들어가는 이름. api-server 검사기와 같이 앞뒤 공백을 뗀다.
    assert inspector.inspect(write(" visit.csv ", b"id\n")).file_name == "visit.csv"


def test_file_removed_after_existence_check_is_not_found(tmp_path):
    with pytest.raises(LocalFileNotFoundException):
        inspector.inspect(str(tmp_path / "visit.csv"))


def test_file_still_being_written_is_unreadable_not_500(write, monkeypatch):
    path = write("visit.csv", b"id,name\n1,a\n")

    def changing(*args, **kwargs):
        raise LocalFileChangedError("read 10 != size 12")

    monkeypatch.setattr(inspector_module, "compute_checksums", changing)
    with pytest.raises(LocalFileUnreadableException):
        inspector.inspect(path)


def test_file_locked_by_other_program_is_unreadable(write, monkeypatch):
    path = write("visit.csv", b"id,name\n1,a\n")

    def locked(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(ClinicalFileInspector, "_read_head", staticmethod(locked))
    with pytest.raises(LocalFileUnreadableException):
        inspector.inspect(path)


def test_workbook_locked_while_checking_is_unreadable_not_invalid(write, monkeypatch):
    path = write("visit.xlsx", make_xlsx())

    def locked(*args, **kwargs):
        raise PermissionError(13, "being saved by Excel")

    monkeypatch.setattr(inspector_module.zipfile, "ZipFile", locked)
    with pytest.raises(LocalFileUnreadableException):
        inspector.inspect(path)


def test_network_drive_dropping_during_zip_check_is_unreadable(write, monkeypatch):
    path = write("visit.xlsx", make_xlsx())

    def dropped(*args, **kwargs):
        raise OSError(errno.EIO, "The specified network name is no longer available")

    monkeypatch.setattr(inspector_module.zipfile, "ZipFile", dropped)
    with pytest.raises(LocalFileUnreadableException):
        inspector.inspect(path)


def test_ole_format_error_without_errno_is_content_invalid(write, monkeypatch):
    path = write("visit.xls", make_ole([("Workbook", biff([BOF, EOF]))]))

    def not_ole(*args, **kwargs):
        raise OSError("not an OLE2 structured storage file")

    monkeypatch.setattr(inspector_module.olefile, "OleFileIO", not_ole)
    with pytest.raises(ClinicalUploadFileContentInvalidException):
        inspector.inspect(path)


def test_ole_workbook_removed_while_checking_is_not_found(write, monkeypatch):
    path = write("visit.xls", make_ole([("Workbook", biff([BOF, EOF]))]))

    def removed(*args, **kwargs):
        raise FileNotFoundError(2, "No such file")

    monkeypatch.setattr(inspector_module.olefile, "OleFileIO", removed)
    with pytest.raises(LocalFileNotFoundException):
        inspector.inspect(path)


def test_file_over_s3_object_limit_is_rejected_as_too_large(write, monkeypatch):
    path = write("visit.csv", b"id,name\n1,a\n")
    monkeypatch.setattr(
        inspector_module.os.path,
        "getsize",
        lambda _: UploadPlanRequestUtil.MAX_OBJECT_SIZE + 1,
    )
    with pytest.raises(ClinicalUploadFileTooLargeException):
        inspector.inspect(path)


def test_empty_file_is_rejected(write):
    with pytest.raises(ClinicalUploadFileContentInvalidException):
        inspector.inspect(write("empty.csv", b""))


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("visit.csv", "id,name\n1,홍길동\n".encode()),
        ("bom.CSV", "﻿id,name\n".encode()),
        ("cp949.csv", "이름,나이\n".encode("cp949")),
        ("plain.txt", b"plain ascii\r\n"),
        ("tabs.tsv", b"id\tname\n1\ta\n"),
    ],
)
def test_text_file_passes_and_returns_size_and_checksum(write, name, data):
    result = inspector.inspect(write(name, data))

    assert result.file_name == name
    assert result.file_ext == name.rsplit(".", 1)[1].lower()
    assert result.size_bytes == len(data)
    assert result.checksums.sha256 == _sha256(data)
    assert result.checksums.part_size is None


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("renamed.csv", make_xlsx()),
        ("renamed.txt", OLE_MAGIC + b"x" * 8),
        ("nul.csv", b"a\x00b"),
        ("binary.txt", b"\xff\xfe\xfd\xfc"),
    ],
    ids=["zip-as-csv", "ole-as-txt", "nul-byte", "undecodable"],
)
def test_text_file_with_binary_content_is_rejected(write, name, data):
    with pytest.raises(ClinicalUploadFileContentInvalidException):
        inspector.inspect(write(name, data))


def test_text_check_runs_on_the_same_read_as_checksum(write, monkeypatch):
    # 큰 파일을 두 번 읽지 않는다. NUL 검사·인코딩 검사는 체크섬 청크를 그대로 본다.
    data = ("이름,나이\n" * 1000).encode("cp949")
    path = write("big.csv", data)
    reads = []
    real_open = open

    def counting_open(file, mode="r", *args, **kwargs):
        if file == path and "b" in mode:
            reads.append(1)
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr("builtins.open", counting_open)

    result = inspector.inspect(path)

    # 시그니처 8바이트 읽기 한 번 + 체크섬·내용 검사 한 번
    assert len(reads) == 2
    assert result.checksums.sha256 == _sha256(data)


def test_multibyte_split_across_chunks_is_still_valid(write, monkeypatch):
    # 청크 경계가 한글 글자 중간에 걸려도 incremental decoder가 이어 붙인다.
    data = "가나다라마바사\n".encode() * 3
    path = write("split.csv", data)
    original = inspector_module.compute_checksums
    monkeypatch.setattr(
        inspector_module,
        "compute_checksums",
        lambda p, s, ps, on_chunk=None: original(
            p, s, ps, chunk_size=5, on_chunk=on_chunk
        ),
    )

    assert inspector.inspect(path).checksums.sha256 == _sha256(data)


def test_large_text_file_gets_multipart_checksums(write, monkeypatch):
    monkeypatch.setattr(UploadPlanRequestUtil, "MULTIPART_THRESHOLD", 16)
    monkeypatch.setattr(UploadPlanRequestUtil, "DEFAULT_PART_SIZE", 16)
    data = b"id\tname\n" * 5  # 40바이트 → 조각 3개

    result = inspector.inspect(write("big.tsv", data))

    assert result.checksums.part_size == 16
    assert len(result.checksums.part_crc64) == 3
    assert result.checksums.crc64 is not None


class TestXlsx:
    def test_real_workbook_passes(self, write):
        data = make_xlsx(
            '<workbook xmlns="x"><sheets><sheet name="a"/></sheets></workbook>'
        )

        result = inspector.inspect(write("visit.xlsx", data))

        assert result.file_ext == "xlsx"
        assert result.checksums.sha256 == _sha256(data)

    @pytest.mark.parametrize(
        "data",
        [
            b"id,name\n1,a\n",
            OLE_MAGIC + b"\x00" * 64,
            make_ole([("Workbook", biff([BOF, EOF]))]),
            make_xlsx(workbook_xml=None),
            b"PK\x03\x04garbage",
            make_xlsx("<workbook><sheets>"),
            corrupt_crc(make_xlsx("<workbook/>" * 200)),
        ],
        ids=[
            "csv-renamed",
            "broken-ole",
            "xls-renamed",
            "no-workbook",
            "broken-zip",
            "broken-xml",
            "crc-corrupt",
        ],
    )
    def test_non_workbook_is_rejected(self, write, data):
        with pytest.raises(ClinicalUploadFileContentInvalidException):
            inspector.inspect(write("x.xlsx", data))

    def test_zip_encrypted_flag_is_protected(self, write):
        with pytest.raises(ClinicalUploadFileProtectedException):
            inspector.inspect(write("x.xlsx", set_zip_encrypted_flag(make_xlsx())))

    def test_oversized_workbook_xml_is_rejected(self, write, monkeypatch):
        monkeypatch.setattr(ClinicalFileInspector, "_XLSX_MAX_WORKBOOK_XML_BYTES", 64)
        with pytest.raises(ClinicalUploadFileContentInvalidException):
            inspector.inspect(
                write("x.xlsx", make_xlsx("<workbook>" + " " * 128 + "</workbook>"))
            )

    def test_zip_bomb_is_rejected_by_uncompressed_size(self, write, monkeypatch):
        # 정상 통합문서도 풀린 크기가 상한을 넘으면 거절한다. 손상으로 오해하지 않게 크기 사유로 알린다.
        monkeypatch.setattr(ClinicalFileInspector, "_XLSX_MAX_UNCOMPRESSED_BYTES", 1024)
        with pytest.raises(ClinicalUploadFileTooLargeException):
            inspector.inspect(write("x.xlsx", make_xlsx("<w/>" + " " * 4096)))


ENCRYPTED_XLSX = make_ole([("EncryptionInfo", b"x"), ("EncryptedPackage", b"x")])


class TestXls:
    def test_ole_workbook_passes_as_xls(self, write):
        data = make_ole([("Workbook", biff([BOF, EOF]))])

        result = inspector.inspect(write("legacy.XLS", data))

        assert result.file_ext == "xls"
        assert result.checksums.sha256 == _sha256(data)

    @pytest.mark.parametrize(
        ("name", "data"),
        [
            ("x.xls", make_ole([("Workbook", biff([BOF, FILEPASS, EOF]))])),
            ("x.xlsx", ENCRYPTED_XLSX),
            ("x.xls", ENCRYPTED_XLSX),
        ],
        ids=["xls-filepass", "encrypted-xlsx", "encrypted-xlsx-named-xls"],
    )
    def test_password_protected_is_rejected_as_protected(self, write, name, data):
        with pytest.raises(ClinicalUploadFileProtectedException):
            inspector.inspect(write(name, data))

    def test_filepass_after_globals_eof_is_not_protection(self, write):
        workbook = biff([BOF, EOF]) + biff([FILEPASS])
        assert (
            inspector.inspect(
                write("x.xls", make_ole([("Workbook", workbook)]))
            ).file_ext
            == "xls"
        )

    def test_only_workbook_head_is_scanned_for_password(self, write, monkeypatch):
        # 통합문서 스트림이 커도 앞부분(암호 레코드가 오는 자리)만 읽는다.
        # 앞부분 밖에 둔 암호 레코드는 보지 않으므로, 읽는 범위를 줄이면 판정이 바뀐다.
        long_record = struct.pack("<HH", 0x00FC, 2000) + b"\x00" * 2000
        workbook = biff([BOF]) + long_record + biff([FILEPASS, EOF])
        path = write("big.xls", make_ole([("Workbook", workbook)]))

        with pytest.raises(ClinicalUploadFileProtectedException):
            inspector.inspect(path)

        monkeypatch.setattr(ClinicalFileInspector, "_XLS_GLOBALS_SCAN_BYTES", 1024)
        assert inspector.inspect(path).file_ext == "xls"

    @pytest.mark.parametrize(
        "data",
        [
            make_ole([("Other", b"x")]),
            make_ole([], storages=("Workbook",)),
            make_xlsx(),
            b"<html><body><table><tr><td>id</td></tr></table></body></html>",
            "﻿  <table>\t</table>".encode(),
            b"id,name\n1,a\n",
        ],
        ids=[
            "ole-without-workbook",
            "workbook-is-storage",
            "zip",
            "html",
            "html-after-bom",
            "csv-in-xls",
        ],
    )
    def test_non_workbook_is_rejected(self, write, data):
        with pytest.raises(ClinicalUploadFileContentInvalidException):
            inspector.inspect(write("x.xls", data))

    def test_tsv_in_xls_is_recorded_as_tsv(self, write):
        # 병원 시스템이 내보낸 ".xls"는 실제로 TSV인 경우가 흔하다. 제목 행에는 탭이 없다.
        data = "환자 목록\r\n환자번호\t진단일\r\n00123\t2026-01-02\r\n".encode("cp949")

        result = inspector.inspect(write("EMR_export.xls", data))

        assert result.file_name == "EMR_export.xls"
        assert result.file_ext == "tsv"
