class ApiError(Exception):
    def __init__(self, status: int, code: str, title: str, detail: str | None = None):
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail
        super().__init__(title)
