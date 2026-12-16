"""本机同源联调入口。只挂载库存应用的静态资源。"""

import mimetypes
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from hub.main import app

mimetypes.add_type("text/javascript", ".js")


@app.middleware("http")
async def revalidate(request, call_next):
    # 与生产 Caddy 一致：静态资源每次校验，改动后刷新即可生效。
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


app.mount("/game", StaticFiles(directory=Path("packages/game-data")))
app.mount("/", StaticFiles(directory=Path("apps/inventory"), html=True))
