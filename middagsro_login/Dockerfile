# A headless Chromium with Playwright for Python (the image has the browser and its libraries).
ARG BUILD_FROM
FROM mcr.microsoft.com/playwright/python:v1.49.1-noble

RUN pip install --no-cache-dir "aiohttp>=3.10,<4"

COPY app /app
WORKDIR /app
CMD ["python3", "-u", "/app/server.py"]
