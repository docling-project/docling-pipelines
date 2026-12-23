#!/bin/sh
(
  set -eu

  psql -v ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    -v marquez_db="$MARQUEZ_DB_NAME" \
    -v marquez_user="$MARQUEZ_DB_USER" \
    -v marquez_pass="$MARQUEZ_DB_PASSWORD" <<'EOSQL'
CREATE ROLE :"marquez_user" WITH LOGIN PASSWORD :'marquez_pass';
CREATE DATABASE :"marquez_db" OWNER :"marquez_user";
EOSQL
)
