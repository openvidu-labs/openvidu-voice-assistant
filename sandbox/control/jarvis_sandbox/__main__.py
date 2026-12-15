import logging
import os

import uvicorn

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

uvicorn.run("jarvis_sandbox.app:app", host="0.0.0.0",
            port=int(os.environ.get("JARVIS_CONTROL_PORT", "8700")), log_level="info")
