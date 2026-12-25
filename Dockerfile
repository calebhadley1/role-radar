# One full run: ingest, evaluate and notify, then exit. See docs/deployment.md.
FROM python:3.13-slim

# The app finds private/ and data/ here by their default paths.
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install --no-cache-dir .

ENTRYPOINT ["role-radar"]
CMD ["run"]
