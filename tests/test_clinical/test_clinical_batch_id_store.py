import pytest

from clinical.clinical_batch_id_store import ClinicalBatchIdStore


@pytest.fixture
def store(tmp_path):
    return ClinicalBatchIdStore(str(tmp_path / "ids.json"))


def test_same_request_finds_remembered_id(store):
    store.remember("c:\\a.csv", "fp-1", "batch-1")

    assert store.find("c:\\a.csv", "fp-1") == "batch-1"
    assert store.find("c:\\a.csv", "fp-2") is None


def test_forget_keeps_other_files(store):
    store.remember("c:\\a.csv", "fp-a", "batch-a")
    store.remember("c:\\b.csv", "fp-b", "batch-b")

    store.forget("c:\\a.csv")

    assert store.find("c:\\a.csv", "fp-a") is None
    assert store.find("c:\\b.csv", "fp-b") == "batch-b"


def test_unreadable_file_is_not_overwritten(store, monkeypatch, tmp_path):
    # 잠시 읽지 못한다고 빈 목록으로 덮어쓰면 다른 파일의 id까지 사라진다.
    store.remember("c:\\a.csv", "fp-a", "batch-a")
    real_open = open

    def locked(path, *args, **kwargs):
        if str(path).endswith("ids.json"):
            raise PermissionError(13, "locked")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", locked)
    assert store.find("c:\\a.csv", "fp-a") is None
    with pytest.raises(PermissionError):
        store.remember("c:\\b.csv", "fp-b", "batch-b")
    monkeypatch.undo()

    assert store.find("c:\\a.csv", "fp-a") == "batch-a"


def test_broken_file_is_set_aside_and_store_starts_over(store, tmp_path):
    (tmp_path / "ids.json").write_text("{not json", encoding="utf-8")

    store.remember("c:\\a.csv", "fp-a", "batch-a")

    assert store.find("c:\\a.csv", "fp-a") == "batch-a"
    assert (tmp_path / "ids.json.broken").read_text(encoding="utf-8") == "{not json"
