"""启动服务：python run.py（默认 http://127.0.0.1:8000）。"""
from __future__ import annotations

import uvicorn

from app import config

if __name__ == "__main__":
    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, reload=False)
