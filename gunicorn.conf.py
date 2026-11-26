"""Gunicorn settings. Override with env vars; defaults suit a small (512 MB) instance.

The LangChain stack is memory-hungry, so we default to 1 worker with many threads (the work is
I/O-bound: waiting on Groq/Gemini/Postgres). Raise WEB_CONCURRENCY if you have more RAM.
"""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"
worker_class = "gthread"
workers = int(os.environ.get("WEB_CONCURRENCY", 1))
threads = int(os.environ.get("GUNICORN_THREADS", 8))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", 120))  # LLM calls can take 30-60 s
graceful_timeout = 30
keepalive = 5
max_requests = 1000           # recycle workers periodically to bound memory growth
max_requests_jitter = 100
forwarded_allow_ips = "*"     # we sit behind the platform's proxy; Django's NUM_PROXIES handles client IPs
accesslog = "-"
errorlog = "-"
