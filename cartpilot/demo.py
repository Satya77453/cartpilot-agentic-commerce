"""Isolated, zero-API, synthetic demo. Restart to return to the seeded state."""
import os
from .server import main

if __name__ == "__main__":
    os.environ.update(CATALOG="benchmark", DB_PATH=":memory:", HOST="127.0.0.1", PORT="8010",
                      LLM_PROVIDER="offline", DEMO_MODE="true", CONTENT_SAFETY_ENDPOINT="",
                      CONTENT_SAFETY_KEY="", MANDATE_SIGNING_SEED="", SESSION_SECRET="")
    main()
