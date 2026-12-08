import json
import os

import pytest

from upload.upload_state_store import UploadStateStore


@pytest.fixture
def new_state(make_batch_state, make_file_state):
    return lambda batch_public_id: make_batch_state(
        [make_file_state()], batch_public_id=batch_public_id
    )


class TestUploadStateStore:
    def test_save_and_load_round_trip(self, tmp_path, new_state):
        store = UploadStateStore(str(tmp_path))
        state = new_state("b-1")

        store.save(state)

        assert store.load("b-1") == state

    def test_load_missing_returns_none(self, tmp_path):
        store = UploadStateStore(str(tmp_path))

        assert store.load("nope") is None

    def test_delete_removes_state(self, tmp_path, new_state):
        store = UploadStateStore(str(tmp_path))
        store.save(new_state("b-1"))

        store.delete("b-1")

        assert store.load("b-1") is None
        store.delete("b-1")  # 없는 파일 삭제는 no-op

    def test_load_all_skips_broken_file(self, tmp_path, new_state):
        store = UploadStateStore(str(tmp_path))
        store.save(new_state("b-1"))
        store.save(new_state("b-2"))
        (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")

        states = store.load_all()

        assert [s.batch_public_id for s in states] == ["b-1", "b-2"]

    def test_load_all_skips_wrong_typed_file(self, tmp_path, new_state):
        # JSON은 맞지만 칸 모양이 틀린 파일 하나 때문에 다른 배치의 재개가 막히지 않는다.
        store = UploadStateStore(str(tmp_path))
        store.save(new_state("b-1"))
        (tmp_path / "odd.json").write_text('{"files": null}', encoding="utf-8")

        assert [s.batch_public_id for s in store.load_all()] == ["b-1"]

    def test_briefly_locked_file_is_read_again(self, tmp_path, new_state, monkeypatch):
        # 잠깐 잠긴 파일을 없는 것으로 보면 진행 중인 배치를 놓친다.
        store = UploadStateStore(str(tmp_path))
        store.save(new_state("b-1"))
        monkeypatch.setattr(UploadStateStore, "READ_RETRY_SECONDS", 0.0)
        real_open = open
        failures = [PermissionError(13, "locked by antivirus")]

        def flaky(path, *args, **kwargs):
            if str(path).endswith("b-1.json") and failures:
                raise failures.pop()
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr("builtins.open", flaky)

        assert [s.batch_public_id for s in store.load_all()] == ["b-1"]

    def test_experiment_state_without_detail_file_id_is_skipped(
        self, tmp_path, new_state
    ):
        # 완료 표시가 하나로 묶여 첫 파일에서 보고가 나가지 않게 읽을 때 거른다.
        store = UploadStateStore(str(tmp_path))
        broken = new_state("b-2").to_dict()
        for f in broken["files"]:
            f["plan"].pop("detailFilePublicId", None)
        (tmp_path / "b-2.json").write_text(json.dumps(broken), encoding="utf-8")

        assert store.load_all() == []

    def test_save_waits_for_file_briefly_held_by_other_program(
        self, tmp_path, new_state, monkeypatch
    ):
        # Windows는 백신이 연 파일을 바꾸지 못한다. 잠깐 기다렸다 다시 바꿔 저장 실패로 업로드를 망치지 않는다.
        store = UploadStateStore(str(tmp_path))
        monkeypatch.setattr(UploadStateStore, "READ_RETRY_SECONDS", 0.0)
        real_replace = os.replace
        failures = [PermissionError(5, "Access is denied")]

        def held(src, dst):
            if failures:
                raise failures.pop()
            real_replace(src, dst)

        monkeypatch.setattr(os, "replace", held)
        store.save(new_state("b-1"))

        assert store.load("b-1") is not None

    def test_save_overwrites_atomically(self, tmp_path, new_state):
        store = UploadStateStore(str(tmp_path))
        state = new_state("b-1")
        store.save(state)
        state.files[0].record_part(1, '"etag1"')

        store.save(state)

        loaded = store.load("b-1")
        assert loaded is not None
        assert loaded.files[0].completed_etags == {1: '"etag1"'}
        assert not (tmp_path / "b-1.json.tmp").exists()
