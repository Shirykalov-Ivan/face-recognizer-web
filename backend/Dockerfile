FROM python:3.14-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0t64 libgomp1 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 12000 archive && useradd --uid 12000 --gid archive --no-create-home archive \
 && install -d -o archive -g archive -m 700 /private /journal
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY backend/ ./
COPY manifest.sha256 /app/
USER archive
CMD ["gunicorn","config.wsgi:application","--bind","0.0.0.0:8000","--workers","2","--threads","3","--timeout","90","--no-control-socket","--error-logfile","/dev/null"]
