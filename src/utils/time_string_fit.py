from datetime import datetime

from dateutil.relativedelta import relativedelta
from python_library.define.enum import IENUM


class TimeFormat(IENUM):
    YYYYMMDDHH24MISS = "yyyyMMddHHmmss"
    YYYYMMDDHH24MI = "yyyyMMddHHmm"
    YYYYMMDDHH24 = "yyyyMMddHH"
    YYYYMMDD = "yyyyMMdd"
    YYYYMM = "yyyyMM"
    YYYY = "yyyy"

    MM = "MM"
    DD = "dd"
    HH24 = "HH"
    MI = "mm"
    SS = "ss"


class CalendarType(IENUM):
    YEAR = 1
    MONTH = 2
    DAY = 3
    HOUR = 4
    MIN = 5
    SEC = 6


class TimeStringFit:
    def __init__(self) -> None:
        self.set_current()

    def set(self, time_string: str) -> None:
        if len(time_string) < len(TimeFormat.YYYY) or len(time_string) > len(
            TimeFormat.YYYYMMDDHH24MISS
        ):
            raise Exception(
                "TimeStringFit : SetTimeString not enaught  to time string length "
            )

        self.mvalue = self._pad_to_full_length(time_string)

    def _pad_to_full_length(self, _time_string: str) -> str:
        # TimeFormat.get( TimeFormat.YYYYMMDDHH24MISS )
        time_string = self._fill_missing_month_day(_time_string)

        rlen = len(TimeFormat.YYYYMMDDHH24MISS) - len(time_string)

        if rlen == 0:
            return time_string

        time_string += "0" * rlen

        return time_string

    def _fill_missing_month_day(self, time_string: str) -> str:
        if len(time_string) < len(TimeFormat.YYYY):
            raise Exception

        if len(time_string) < len(TimeFormat.YYYYMM):
            return time_string[: len(TimeFormat.YYYY)] + "0101"

        if len(time_string) < len(TimeFormat.YYYYMMDD):
            return time_string[: len(TimeFormat.YYYYMM)] + "01"
        return time_string

    def set_current(self) -> None:
        now = datetime.now()
        self.set(now.strftime("%Y%m%d%H%M%S"))

    def get(self, time_format: str = TimeFormat.YYYYMMDDHH24MISS) -> str:
        begin = 0
        last = 0
        if time_format == TimeFormat.MM:
            begin = len(TimeFormat.YYYY)
            last = len(TimeFormat.YYYYMM)
        elif time_format == TimeFormat.DD:
            begin = len(TimeFormat.YYYYMM)
            last = len(TimeFormat.YYYYMMDD)
        elif time_format == TimeFormat.HH24:
            begin = len(TimeFormat.YYYYMMDD)
            last = len(TimeFormat.YYYYMMDDHH24)
        elif time_format == TimeFormat.MI:
            begin = len(TimeFormat.YYYYMMDDHH24)
            last = len(TimeFormat.YYYYMMDDHH24MI)
        elif time_format == TimeFormat.SS:
            begin = len(TimeFormat.YYYYMMDDHH24MI)
            last = len(TimeFormat.YYYYMMDDHH24MISS)
        else:
            last = len(time_format)
        return self.mvalue[begin:last]

    def _build_relativedelta(
        self, calendar_type: int, calc_vaule: int
    ) -> relativedelta:
        if calendar_type == CalendarType.YEAR:
            return relativedelta(years=calc_vaule)
        elif calendar_type == CalendarType.MONTH:
            return relativedelta(months=calc_vaule)
        elif calendar_type == CalendarType.DAY:
            return relativedelta(days=calc_vaule)
        elif calendar_type == CalendarType.HOUR:
            return relativedelta(hours=calc_vaule)
        elif calendar_type == CalendarType.MIN:
            return relativedelta(minutes=calc_vaule)
        elif calendar_type == CalendarType.SEC:
            return relativedelta(seconds=calc_vaule)

        raise Exception("_build_relativedelta Not Found  calendar_type ")

    def calc_datetime(self, calendar_type: int, calc_vaule: int) -> "TimeStringFit":
        time = datetime.strptime(self.get(), "%Y%m%d%H%M%S")

        time_calc = (
            time + self._build_relativedelta(calendar_type, calc_vaule)
        ).strftime("%Y%m%d%H%M%S")

        ntime = TimeStringFit()
        ntime.set(time_calc)
        return ntime

    def next(self, calendar_type: int, calc_vaule: int) -> None:
        time = datetime.strptime(self.get(), "%Y%m%d%H%M%S")
        time_calc = (
            time + self._build_relativedelta(calendar_type, calc_vaule)
        ).strftime("%Y%m%d%H%M%S")
        self.set(time_calc)

    def equal(self, time_string_fit: "TimeStringFit") -> bool:
        return self.get() == time_string_fit.get()

    @staticmethod
    def diff_sec(time_string1: str, time_string2: str) -> int:
        start_time = TimeStringFit()
        start_time.set(time_string1)

        target_time = TimeStringFit()
        target_time.set(time_string2)

        time1 = datetime.strptime(start_time.get(), "%Y%m%d%H%M%S")
        time2 = datetime.strptime(target_time.get(), "%Y%m%d%H%M%S")
        diff = time2 - time1
        return int(diff.total_seconds())

    @staticmethod
    def diff_min(time_string1: str, time_string2: str) -> float:
        return TimeStringFit.diff_sec(time_string1, time_string2) / 60

    #
    # # print(  TimeFormat.get( TimeFormat.YYYYMMDDHH24MISS ))
    #
    # print( TimeStringFit.DiffSec("202306231335" ,"20230623133710" ) )
    # print( TimeStringFit.DiffMin("202306231335" ,"20230623133710" ) )
    #
    # print(TimeStringFit.DiffSec("202306231339", "20230623133710"))
    #
    #
    # cm = TimeStringFit()
    # print(cm.get())
    #
    # print("===================================")
    # print(cm.get(TimeFormat.YYYYMMDDHH24MISS))
    # print(cm.get(TimeFormat.YYYYMMDDHH24MI))
    # print(cm.get(TimeFormat.YYYYMMDDHH24))
    # print(cm.get(TimeFormat.YYYYMMDD))
    # print(cm.get(TimeFormat.YYYYMM))
    # print(cm.get(TimeFormat.YYYY))
    #
    # print("----------------------------------------")
    #
    # print(cm.get(TimeFormat.MM))
    # print(cm.get(TimeFormat.DD))
    # print(cm.get(TimeFormat.HH24))
    # print(cm.get(TimeFormat.MI))
    # print(cm.get(TimeFormat.SS))
    #
    # print("****************************************")
    #
    # cm.set("20230405011011")
    #
    # print(cm.get())
    #
    #
    # ncm = cm.CalcDateTime(  CalendarType.MIN , 10 )
    #
    # print(ncm.get() )
