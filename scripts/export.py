import json
from pathlib import Path

from hub.main import app

path = Path("packages/contracts/openapi.json")
path.parent.mkdir(exist_ok=True, parents=True)
path.write_text(
    json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf8"
)
