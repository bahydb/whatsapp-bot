"""
How the web server runs. gunicorn reads this file by itself when it starts.

"Workers" are copies of the bot that share the work. More workers can do more at the same moment,
fewer workers need less memory. Change the number with WEB_WORKERS in .env.
"""

import gc
import os

bind = f"{os.getenv('HOST', '0.0.0.0')}:{os.getenv('PORT', '8080')}"
worker_class = "uvicorn.workers.UvicornWorker"
workers = int(os.getenv("WEB_WORKERS") or 4)

# Load the program once, before the workers are made: they start faster and share this memory.
preload_app = True

timeout = 120
keepalive = 65
max_requests = 10_000  # now and then a worker is replaced by a fresh one
max_requests_jitter = 1_000
accesslog = "-"
errorlog = "-"


def when_ready(server):
    """Tells Python not to tidy up the shared memory. Otherwise every worker would soon have its own copy."""
    gc.collect()
    gc.freeze()
