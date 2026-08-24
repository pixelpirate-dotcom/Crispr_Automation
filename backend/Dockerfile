FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive \
    CHOPTOP_DATA_DIR=/data \
    CHOPTOP_FRONTEND_DIR=/app/frontend

RUN apt-get update -qq && apt-get install -y -qq \
        bowtie \
        python3 python3-pip \
        wget curl unzip git build-essential \
        libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf2.0-0 libffi-dev \
        shared-mime-info fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt .
RUN pip3 install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY backend/scripts ./scripts
COPY backend/docker-entrypoint.sh ./docker-entrypoint.sh
RUN chmod +x ./docker-entrypoint.sh

COPY frontend ./frontend

EXPOSE 8000
VOLUME ["/data"]

ENTRYPOINT ["./docker-entrypoint.sh"]
