"""Populate a separate offline npm cache on Linux x86_64 without running package scripts."""

import base64
import hashlib
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

root = Path(__file__).resolve().parents[1]
folder = root / ".npm-offline"
folder.mkdir(exist_ok=True)
packages = json.loads((root / "frontend/package-lock.json").read_text())["packages"]


def download(package):
    if (
        "resolved" not in package
        or "linux" not in package.get("os", ["linux"])
        or "x64" not in package.get("cpu", ["x64"])
    ):
        return
    url = package["resolved"]
    if not url.startswith("https://registry.npmjs.org/"):
        raise ValueError("registry")
    algorithm, expected = package["integrity"].split("-", 1)
    if algorithm != "sha512":
        raise ValueError("integrity")
    dest = folder / (base64.b64decode(expected).hex() + ".tgz")
    if dest.exists() and hashlib.sha512(dest.read_bytes()).digest() == base64.b64decode(
        expected
    ):
        return
    with urllib.request.urlopen(url, timeout=45) as response:
        data = response.read()
    if hashlib.sha512(data).digest() != base64.b64decode(expected):
        raise ValueError(url)
    dest.write_bytes(data)
    print("OK", url.split("/")[-1], flush=True)


with ThreadPoolExecutor(4) as pool:
    list(pool.map(download, packages.values()))
print("Готово. Все архивы проверены.")
