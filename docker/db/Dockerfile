# Postgres 16 with pgvector (base) + PostGIS for store geography.
FROM pgvector/pgvector:pg16

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        postgresql-16-postgis-3 \
        postgresql-16-postgis-3-scripts; \
    rm -rf /var/lib/apt/lists/*
