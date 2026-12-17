"""Content-addressed stage reuse without weakening the producer's ready checks."""
import hashlib
import json
import os
from pathlib import Path


SCHEMA = "climbing_stage_cache_v1"


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fingerprint(inputs, parameters, engines):
    identity = {
        "inputs": {name: {"path": os.path.abspath(str(path)), "sha256": sha256_file(path)}
                   for name, path in sorted(inputs.items())},
        "parameters": parameters,
        "engines": {name: sha256_file(path) for name, path in sorted(engines.items())},
    }
    raw = json.dumps(identity, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def load_valid(path, expected_fingerprint):
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
        if document.get("schema") != SCHEMA or document.get("fingerprint") != expected_fingerprint:
            return None
        for output in document["outputs"]:
            if sha256_file(output["path"]) != output["sha256"]:
                return None
        return document
    except (OSError, ValueError, TypeError, KeyError):
        return None


def write(path, expected_fingerprint, outputs):
    document = {
        "schema": SCHEMA,
        "fingerprint": expected_fingerprint,
        "outputs": [{"path": os.path.abspath(str(output)),
                     "sha256": sha256_file(output)} for output in outputs],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(".%s.%s.tmp" % (path.name, os.getpid()))
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n",
                         encoding="utf-8", newline="\n")
    os.replace(temporary, path)
