from datetime import UTC, datetime, timedelta

from utils.time_util import TimeUtil

EXPIRES = "2026-10-07T04:36:00Z"
AT_EXPIRY = datetime(2026, 10, 7, 4, 36, tzinfo=UTC)


def test_expiry_moment_itself_counts_as_past():
    # 만료 시각과 같은 순간부터는 URL·토큰을 쓰지 않는다.
    assert TimeUtil.is_past(EXPIRES, AT_EXPIRY)
    assert not TimeUtil.is_past(EXPIRES, AT_EXPIRY - timedelta(microseconds=1))


def test_offset_format_is_compared_in_utc():
    assert TimeUtil.is_past("2026-10-07T13:36:00+09:00", AT_EXPIRY)
    assert not TimeUtil.is_past("2026-10-07T13:36:01+09:00", AT_EXPIRY)
