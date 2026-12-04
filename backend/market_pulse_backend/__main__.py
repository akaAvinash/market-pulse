import uvicorn

from .api import create_app
from .config import Config
from .kite import KiteClient
from .live import LiveFeed, Sessions


def main() -> None:
    config = Config.from_environment()
    live = None
    if config.mode == "LIVE":
        sessions = Sessions.from_file(config.session_file)
        live = LiveFeed(KiteClient(config.key, config.token), sessions)
    uvicorn.run(create_app(live=live), host=config.host, port=config.port)


if __name__ == "__main__":
    main()
