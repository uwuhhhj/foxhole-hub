"""PyInstaller 入口。无参数打开界面，--once 等参数同 python -m hubsync。"""

import sys

from hubsync.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
