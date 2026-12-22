FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Runs as a fixed non-root UID and needs no writable root filesystem, so it
# passes common admission policies (e.g. Kyverno require-non-root and
# require-ro-rootfs). Reports go to a mounted volume, not the image.
RUN useradd -u 10001 -m agent
USER 10001

EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
