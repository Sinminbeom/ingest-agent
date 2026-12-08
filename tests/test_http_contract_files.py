"""공통 틀(``src/http_contract/``)과 공통 테스트·스크립트가 바뀌면 깨지는 테스트.

- ``src/http_contract/``는 서버 공통 응답 규격을 옮긴 사본이다. DB를 쓰지 않으므로
  ``http_contract/db/``는 두지 않는다.
- 서버별 내용은 업무 code(``response/error_code.py``), DB 제약 표(``exception/db_constraint_codes.py``),
  앱 조립(``main.py``)에만 둔다. 공통 틀은 python-library 3.x 이상(``AppLogger.error(exc_info=...)``)을 전제한다.
- 여기 파일을 고쳤으면 아래 명령으로 해시를 다시 뽑아 바꾼다.

    uv run python tests/test_http_contract_files.py
"""

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "src/http_contract"

PACKAGE_FILES = {
    "src/http_contract/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "src/http_contract/api_error_code.py": "0f0320f2ce11fc5bcc968f4d63d50759dfa50c9d037d6d64a0f268d095ea45e2",
    "src/http_contract/api_exception.py": "07741d344cac4ef035dc871419301fc769c6b976ee8561e22f2772a68298b029",
    "src/http_contract/api_response.py": "b170d6c08b8ae068cb954d7375f855aa9572e4eda670f91f9b146f55fbdec225",
    "src/http_contract/authentication_required_exception.py": "2229106c3c721b54690d849655989f4a5db9df9f40b1526af484235372d251f6",
    "src/http_contract/camel_model.py": "a768a4ce5f6a96183d75d30c549e0ea3a2a5ea8f611b9de1b7fa230f2c9c1536",
    "src/http_contract/camel_request_model.py": "aa852f08d1ede33352d42f3b1322e87359c445f611f0bfd1389200d4205b10fe",
    "src/http_contract/common_error_code.py": "8ee82f4eb1e20710cc264c585120e024655779e58454f6bf464a0acf8a98b53e",
    "src/http_contract/cursor_page.py": "14ed144a8e27e0d31e28dd80dabb2e70bad526a841be2b196905173dfbb9fce7",
    "src/http_contract/deleted.py": "8f8aefc0c66b4ae65b39025030e391589890f56e97236908727c4206edf875f9",
    "src/http_contract/deleted_count.py": "09e5a2e1f6c27392e0f892b7688cd6fa9deb0574e151d0acafcf1c336eecae79",
    "src/http_contract/deleted_public_ids.py": "248bcd41eeba5c41d1cf660468cd4375d944b29998d2b23f5e5b4b670afb5d21",
    "src/http_contract/error_code_declaration.py": "7ace9496fab69f21f9d30b11afd609183c8da055917cc597f74f473acb9ded64",
    "src/http_contract/error_handling_installer.py": "dc89b1be53b05096525072a871a91b3babf2678037e897c275ce6a32a12427dc",
    "src/http_contract/error_response.py": "6e2abdd93fdf8c9dfda44267deab51effc243a69b290c232c24a76d799bd80d7",
    "src/http_contract/error_response_translator.py": "2f1ec32efce3d1e99e1c3badaf8fe6b69e4e08d522b052052c96501f4fe086da",
    "src/http_contract/error_translation_middleware.py": "c369b58098956ddf4bbb8d32ebd1315f20c5c02227661b404a557e4c4493ef80",
    "src/http_contract/expired_token_exception.py": "833610185298e491868521469e5b2f5d98167024f1a84d3ca9d0b9b5583a2aaf",
    "src/http_contract/field_error.py": "1c3a7c9a41bbceb435f1ff0f125c90e93d2df09adb88f95027e2d73f7c3e3564",
    "src/http_contract/invalid_request_details.py": "09a746b4898f9df3268f317342bda7d55786377d4aa51de3b78bd7db7d29c29f",
    "src/http_contract/invalid_request_exception.py": "2d419f43f203e862789ef86a9d661ddf5e7024bd83bea2532695979e13984462",
    "src/http_contract/invalid_token_exception.py": "7da55dc07d0080927dc1d8cec48fe0347f748a3323de467956389e1a70584ab5",
    "src/http_contract/item_list.py": "2ca997c7824b1bfe9ea97a3f01fc78aac40913254a58e8b7831e275f15a009af",
    "src/http_contract/member_reference.py": "5d4b66bd8b9af29f553c475d15451b9fd879770f7ffcdeaa70f221cc98b76fb0",
    "src/http_contract/not_active_tenant_member_exception.py": "66e8ff6731965a32fdd823d2347b464bbd37c331f8816375f2358c5cb2834684",
    "src/http_contract/openapi_error_responses.py": "b30a17092a4c02259b4b2dd0f2231c5531be4a2e84b8c42708f81511255265b5",
    "src/http_contract/openapi_operation_naming.py": "9a9cfb6bf0c393f5581f5ebf4c29256c8fe3c5d805dbb0f8e0321c1f66f89304",
    "src/http_contract/page.py": "e386bfce2fa7f2f36916498dc94bd9d4ff7abfe36b2f0aaa9543758c7eca5894",
    "src/http_contract/permission_denied_exception.py": "e7ec4c8d1cc9e2fa658d3a0eb8924707ff6c55a02fa41a4697205217847928c6",
    "src/http_contract/request_logging.py": "adf6a4befe85a876084c9f8d55ca5e4140fee5401af1d9494c3c6f73ae55195b",
    "src/http_contract/request_rule.py": "a142f0aa92676ce18ad6ff234b919d3cfeb59b65452499ed5c19635e38c6430a",
    "src/http_contract/service_unavailable_exception.py": "5119c098519c6e22fd980ba591be0d33589d8b5f7ab9f9fb9e75f15f062f67ae",
    "src/http_contract/utc_datetime.py": "8501ae71e144e7a382319985e19720b03b0da323193349066f83cf42fc131fce",
}

SHARED_FILES = {
    "tests/oas_contract.py": "c2bc34e8441884ae9165fdda76a07cebe3f63d1a23e4d9a3f74abffe3a162b59",
    "tests/test_openapi_snapshot.py": "870688bd166257b4578b762012d0509bea29f83804354bc17d23e0aaa9b4e0c7",
    "scripts/export_openapi.py": "35270e5dde609b4edde9abea1b7b97d4111c19bade753a173e28cbe3f3e17a36",
}


def _sha256(path: str) -> str:
    # 체크아웃 설정(core.autocrlf)에 따라 줄바꿈만 달라지는 것은 같은 파일로 본다.
    return hashlib.sha256(
        (ROOT / path).read_bytes().replace(b"\r\n", b"\n")
    ).hexdigest()


def _package_paths() -> list[str]:
    return sorted(
        str(path.relative_to(ROOT))
        for path in (ROOT / PACKAGE).rglob("*.py")
        if "__pycache__" not in path.parts
    )


def test_package_files_are_unchanged() -> None:
    assert {path: _sha256(path) for path in _package_paths()} == PACKAGE_FILES


def test_shared_files_are_unchanged() -> None:
    assert {path: _sha256(path) for path in SHARED_FILES} == SHARED_FILES


if __name__ == "__main__":
    for path in [*_package_paths(), *SHARED_FILES]:
        print(f'    "{path}": "{_sha256(path)}",')
