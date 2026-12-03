import uvicorn

from .api import create_app
from .config import Config


def main() -> None:
    config = Config.from_environment()
    uvicorn.run(create_app(), host=config.host, port=config.port)


if __name__ == "__main__":
    main()
