import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_paired_campaign import _validate_local_ollama_url


def test_accepts_owner_scoped_loopback_endpoint():
    assert _validate_local_ollama_url("http://127.0.0.1:11437") == "http://127.0.0.1:11437"
    assert _validate_local_ollama_url("http://localhost:11437/") == "http://localhost:11437"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:11434",
        "https://127.0.0.1:11437",
        "http://example.com:11437",
        "http://127.0.0.1:11437/api",
        "http://user@127.0.0.1:11437",
    ],
)
def test_rejects_non_owner_scoped_endpoint(url):
    with pytest.raises(ValueError):
        _validate_local_ollama_url(url)
