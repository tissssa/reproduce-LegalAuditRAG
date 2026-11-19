#!/usr/bin/env bash
set -euo pipefail

# Minimal bootstrap script for GraphDB.
#
# 1. Starts a `legal-auditor` repository (if it does not already exist).
# 2. Uploads the core ontology file `LegalRuleOntology.ttl`.
#
# Requirements:
# - GraphDB container running and listening on $GRAPHDB_URL (default http://localhost:7200)
# - `curl` installed on the host

GRAPHDB_URL="${GRAPHDB_URL:-http://localhost:7200}"
REPOSITORY_ID="${GRAPHDB_REPOSITORY_ID:-legal-auditor}"
CONFIG_FILE="${CONFIG_FILE:-docker/graphdb/repository-config.ttl}"
ONTOLOGY_FILE="${ONTOLOGY_FILE:-LegalRuleOntology.ttl}"

echo "Using GraphDB at: ${GRAPHDB_URL}"
echo "Repository ID: ${REPOSITORY_ID}"

if [ ! -f "${CONFIG_FILE}" ]; then
  echo "Repository config file not found: ${CONFIG_FILE}" >&2
  exit 1
fi

if [ ! -f "${ONTOLOGY_FILE}" ]; then
  echo "Ontology file not found: ${ONTOLOGY_FILE}" >&2
  exit 1
fi

echo "Creating repository (if needed)..."
curl -sS -X POST "${GRAPHDB_URL}/rest/repositories" \
  -H "Content-Type: multipart/form-data" \
  -F "config=@${CONFIG_FILE}" || true

echo "Waiting for GraphDB to become ready..."
for i in {1..30}; do
  if curl -s "${GRAPHDB_URL}/rest/repositories" >/dev/null 2>&1; then
    echo "GraphDB is up."
    break
  fi
  echo "  GraphDB not ready yet, retrying in 2s..."
  sleep 2
done

if ! curl -s "${GRAPHDB_URL}/rest/repositories" >/dev/null 2>&1; then
  echo "GraphDB does not appear to be reachable at ${GRAPHDB_URL}; aborting bootstrap." >&2
  exit 1
fi

echo "Uploading ontology (Turtle): ${ONTOLOGY_FILE}"
curl -sS -X POST "${GRAPHDB_URL}/repositories/${REPOSITORY_ID}/statements" \
  -H "Content-Type: text/turtle" \
  --data-binary @"${ONTOLOGY_FILE}"

echo "Bootstrap completed."
