"""本机同源联调入口。只挂载库存应用的静态资源。"""

import mimetypes
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from hub.main import app

mimetypes.add_type("text/javascript", ".js")
app.mount("/game", StaticFiles(directory=Path("packages/game-data")))
app.mount("/", StaticFiles(directory=Path("apps/inventory"), html=True))
