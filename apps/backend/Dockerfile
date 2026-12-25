FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && PLAYWRIGHT_BROWSERS_PATH=/ms-playwright playwright install --with-deps chromium && useradd -u 10001 -m seller
COPY --chown=seller:seller seller seller
COPY --chown=seller:seller alembic.ini .
COPY --chown=seller:seller migrations migrations
USER seller
EXPOSE 8000
CMD ["uvicorn","seller.main:app","--host","0.0.0.0","--port","8000"]
