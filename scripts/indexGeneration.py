from modules.buildtime import build_datetime
from modules.defaults import DOCS_DIR


def generation_stamp(date):
    day = date.isoformat()
    return f'<time id="index-generation" datetime="{day}">{day}</time>'


def index_is_current(path, date):
    return path.is_file() and generation_stamp(date) in path.read_text(encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(not index_is_current(DOCS_DIR / "index.html", build_datetime().date()))
