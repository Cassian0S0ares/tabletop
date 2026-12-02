class BoardError(Exception):
    """Erro de domínio do tabuleiro. `code` é estável (contrato da §7.5 da especificação)."""

    DEFAULT_STATUS = {
        "forbidden": 403,
        "not_found": 404,
        "item_not_found": 404,
        "area_not_found": 404,
        "map_not_found": 404,
        "stale_version": 409,
        "item_locked": 409,
        "in_use": 409,
        "rate_limited": 429,
        "limit_reached": 400,
    }

    def __init__(self, code: str, message: str = "", *, status: int | None = None, detail=None):
        self.code = code
        self.message = message or code
        self.status = status or self.DEFAULT_STATUS.get(code, 400)
        self.detail = detail or {}
        super().__init__(self.message)

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "detail": self.detail}}
