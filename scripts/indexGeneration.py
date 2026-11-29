from modules.buildtime import build_datetime
from modules.defaults import DOCS_DIR


def generation_stamp(date):
    day = date.isoformat()
    return (
        f'<small id="index-generation">Gegenereerd op '
        f'<time datetime="{day}">{day}</time></small>'
    )


def index_is_current(path, date):
    return path.is_file() and generation_stamp(date) in path.read_text(encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(not index_is_current(DOCS_DIR / "index.html", build_datetime().date()))
