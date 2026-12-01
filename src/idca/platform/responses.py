from fastapi.responses import JSONResponse


class UTF8JSONResponse(JSONResponse):
    """显式声明 charset，兼容 PowerShell 5 等默认按 ISO-8859-1 解码的客户端。"""

    media_type = "application/json; charset=utf-8"
