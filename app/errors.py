"""The only domain error types exposed to the assistant."""


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)

    def response(self) -> dict:
        return {"ok": False, "error": {"code": self.code, "message": self.message}}
