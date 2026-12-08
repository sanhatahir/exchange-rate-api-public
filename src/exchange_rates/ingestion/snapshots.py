"""Immutable, single-object source bundles; reading a bundle never calls upstream APIs."""
import json
from pathlib import Path
from urllib.parse import urlparse

from google.cloud import storage


def _blob(uri):
    parsed = urlparse(uri)
    if parsed.scheme != "gs" or not parsed.netloc or not parsed.path.strip("/"):
        raise ValueError("Expected gs://bucket/object")
    return storage.Client().bucket(parsed.netloc).blob(parsed.path.lstrip("/"))


def save_snapshot(snapshot, uri):
    payload = json.dumps(snapshot, ensure_ascii=False, allow_nan=False)
    if uri.startswith("gs://"):
        _blob(uri).upload_from_string(payload, content_type="application/json", if_generation_match=0)
    else:
        path = Path(uri)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(payload)


def read_snapshot(uri):
    payload = (_blob(uri).download_as_text() if uri.startswith("gs://")
               else Path(uri).read_text(encoding="utf-8"))
    return json.loads(payload)
