"""Runs inside the one-shot private container, not on the operator's laptop."""
import hashlib
import ipaddress
import json
import os
import socket
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def main():
    manifest = json.loads(os.environ["CORPUS_MANIFEST"])
    host = os.environ["STORAGE_NAME"] + ".blob.core.windows.net"
    subnet = ipaddress.ip_network(os.environ["ENDPOINT_SUBNET"])
    addresses = {info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    if not addresses or not all(ipaddress.ip_address(ip) in subnet for ip in addresses):
        raise RuntimeError(f"{host} must resolve inside {subnet}, got {addresses}")
    print(f"Blob DNS: {host} -> {sorted(addresses)}", flush=True)

    query = urlencode({"api-version": "2018-02-01", "resource": "https://storage.azure.com/",
                       "client_id": os.environ["CLIENT_ID"]})
    token_req = Request("http://169.254.169.254/metadata/identity/oauth2/token?" + query, headers={"Metadata": "true"})
    with urlopen(token_req, timeout=30) as resp:
        token = json.load(resp)["access_token"]
    headers = {"Authorization": f"Bearer {token}", "x-ms-version": "2023-11-03"}
    source = manifest["source"]
    uploaded = 0
    for entry in manifest["transcripts"]:
        name, expected = entry["file"], entry["sha256"]
        url = f"https://{host}/{os.environ['CONTAINER_NAME']}/{name}"
        try:
            with urlopen(Request(url, headers=headers), timeout=30) as resp:
                if hashlib.sha256(resp.read()).hexdigest() == expected:
                    print(f"{name}: verified, unchanged", flush=True)
                    continue
        except HTTPError as exc:
            if exc.code != 404 or exc.headers.get("x-ms-error-code") != "BlobNotFound":
                raise
        with urlopen(f"{source['raw_base_url']}/{source['transcripts_path']}/{name}", timeout=60) as resp:
            data = resp.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError(f"Upstream checksum mismatch: {name}")
        put = Request(url, method="PUT", data=data,
                      headers={**headers, "x-ms-blob-type": "BlockBlob", "Content-Type": "text/plain"})
        with urlopen(put, timeout=60) as resp:
            if resp.status != 201:
                raise RuntimeError(f"Upload failed: {name}: HTTP {resp.status}")
        with urlopen(Request(url, headers=headers), timeout=30) as resp:
            if hashlib.sha256(resp.read()).hexdigest() != expected:
                raise RuntimeError(f"Blob readback checksum mismatch: {name}")
        uploaded += 1
        print(f"{name}: uploaded and verified", flush=True)
    print(f"{len(manifest['transcripts'])} verified; {uploaded} uploaded", flush=True)


if __name__ == "__main__":
    main()
