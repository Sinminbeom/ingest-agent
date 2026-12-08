class FileNameUtil:
    @staticmethod
    def name_of(path: str) -> str:
        # agent는 Windows에서 돌고, api-server가 S3 객체 이름을 만드는 규칙과 같아야 한다.
        return path.replace("\\", "/").rsplit("/", 1)[-1]

    @staticmethod
    def ext_of(file_name: str) -> str:
        stem, dot, ext = file_name.rpartition(".")
        return ext.lower() if dot and stem else ""
