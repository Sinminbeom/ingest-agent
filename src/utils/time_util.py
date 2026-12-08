from datetime import UTC, datetime


class TimeUtil:
    @classmethod
    def now_iso(cls) -> str:
        return cls.iso_of(datetime.now(UTC))

    @classmethod
    def iso_of_timestamp(cls, timestamp: float) -> str:
        return cls.iso_of(datetime.fromtimestamp(timestamp, UTC))

    @staticmethod
    def iso_of(value: datetime) -> str:
        # api-server가 받는 형식(YYYY-MM-DDTHH:MM:SS.mmmZ). tz-aware 값만 받는다.
        return (
            value.astimezone(UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )

    @staticmethod
    def datetime_of(iso_utc: str) -> datetime:
        value = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
        # 시간대 없는 값은 UTC 비교에서 TypeError가 난다. 읽는 시점에 거절해 상태 파일 단위로 건너뛰게 한다.
        if value.tzinfo is None:
            raise ValueError(f"Timestamp without timezone: {iso_utc}")
        return value

    @classmethod
    def checked(cls, iso_utc: str) -> str:
        cls.datetime_of(iso_utc)
        return iso_utc

    @classmethod
    def normalized(cls, iso_utc: str | None) -> str | None:
        # 이전 버전이 마이크로초로 남긴 값도 api-server가 받는 밀리초 형식으로 맞춘다.
        return None if iso_utc is None else cls.iso_of(cls.datetime_of(iso_utc))

    @classmethod
    def is_past(cls, iso_utc: str, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        return now >= cls.datetime_of(iso_utc)
