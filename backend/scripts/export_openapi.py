"""Export public API metadata only; no lifespan, SDK, Auth or provider calls."""

import json

from app.main import create_app


def main():
    print(json.dumps(create_app().openapi(), ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
