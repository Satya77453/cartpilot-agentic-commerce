"""Run the richer offline storefront in a separate persistent demo database."""
import os
from .server import main

if __name__ == "__main__":
    os.environ.update(CATALOG="showcase",DB_PATH="./data/showcase.db",HOST="127.0.0.1",PORT="8000",
                      LLM_PROVIDER="offline",DEMO_MODE="true",CONTENT_SAFETY_ENDPOINT="",CONTENT_SAFETY_KEY="")
    main()
