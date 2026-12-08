"""Respect Cloud Run's PORT and run one worker per instance."""
import logging
import os

import uvicorn


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # Cloud Run requires all container interfaces; local Compose binds localhost.
    uvicorn.run("exchange_rates.api.app:app", host="0.0.0.0", port=int(os.getenv("PORT", "8080")),  # nosec B104
                workers=1, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
