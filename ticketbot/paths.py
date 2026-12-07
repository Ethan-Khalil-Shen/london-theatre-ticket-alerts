"""程序用到的文件位置，全部在项目文件夹里。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
LOG_DIR = ROOT / "logs"

STATE_FILE = DATA_DIR / "state.json"
PRICE_HISTORY_FILE = DATA_DIR / "price_history.csv"
LOCK_FILE = DATA_DIR / "ticketbot.lock"
