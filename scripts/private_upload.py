"""Runs inside the one-shot private container, not on the operator's laptop."""
import hashlib
import ipaddress
import json
import os
import re
import socket
from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def metadata_for(entry):
    call_id = entry["id"]
    match = re.fullmatch(r"FY(\d{2})Q[1-4]", call_id)
    if not match or entry["file"] != f"{call_id}.txt":
        raise ValueError(f"invalid transcript identity in manifest: {entry}")
    return {"fiscal_year": str(2000 + int(match.group(1))), "call_id": call_id}


def dated(headers):
    return {**headers, "x-ms-date": format_datetime(datetime.now(timezone.utc), usegmt=True)}


def blob_metadata(headers):
    return {key.lower().removeprefix("x-ms-meta-"): value for key, value in headers.items()
            if key.lower().startswith("x-ms-meta-")}


def set_metadata(url, headers, current, desired):
    metadata = {**current, **desired}
    request = Request(url + "?comp=metadata", method="PUT", data=b"", headers={
        **dated(headers), "Content-Length": "0",
        **{f"x-ms-meta-{key}": value for key, value in metadata.items()},
    })
    with urlopen(request, timeout=60) as response:
        if response.status != 200:
            raise RuntimeError(f"Metadata update failed: HTTP {response.status}")
    with urlopen(Request(url, method="HEAD", headers=dated(headers)), timeout=30) as response:
        observed = blob_metadata(response.headers)
    if any(observed.get(key) != value for key, value in desired.items()):
        raise RuntimeError(f"Blob metadata readback mismatch for {url}")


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
    uploaded = metadata_updated = 0
    for entry in manifest["transcripts"]:
        name, expected = entry["file"], entry["sha256"]
        desired = metadata_for(entry)
        url = f"https://{host}/{os.environ['CONTAINER_NAME']}/{name}"
        current_metadata = {}
        try:
            with urlopen(Request(url, headers=dated(headers)), timeout=30) as resp:
                data = resp.read()
                current_metadata = blob_metadata(resp.headers)
        except HTTPError as exc:
            if exc.code != 404 or exc.headers.get("x-ms-error-code") != "BlobNotFound":
                raise
            data = None
        if data is not None and hashlib.sha256(data).hexdigest() == expected:
            if any(current_metadata.get(key) != value for key, value in desired.items()):
                set_metadata(url, headers, current_metadata, desired)
                metadata_updated += 1
                print(f"{name}: verified; metadata updated", flush=True)
            else:
                print(f"{name}: verified; content and metadata unchanged", flush=True)
            continue
        with urlopen(f"{source['raw_base_url']}/{source['transcripts_path']}/{name}", timeout=60) as resp:
            data = resp.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError(f"Upstream checksum mismatch: {name}")
        put = Request(url, method="PUT", data=data,
                      headers={**dated(headers), "x-ms-blob-type": "BlockBlob", "Content-Type": "text/plain",
                               **{f"x-ms-meta-{key}": value for key, value in desired.items()}})
        with urlopen(put, timeout=60) as resp:
            if resp.status != 201:
                raise RuntimeError(f"Upload failed: {name}: HTTP {resp.status}")
        with urlopen(Request(url, headers=dated(headers)), timeout=30) as resp:
            readback = resp.read()
            observed = blob_metadata(resp.headers)
            if hashlib.sha256(readback).hexdigest() != expected:
                raise RuntimeError(f"Blob readback checksum mismatch: {name}")
            if any(observed.get(key) != value for key, value in desired.items()):
                raise RuntimeError(f"Blob metadata readback mismatch: {name}")
        uploaded += 1
        print(f"{name}: uploaded with metadata and verified", flush=True)
    print(f"{len(manifest['transcripts'])} verified; {uploaded} uploaded; "
          f"{metadata_updated} metadata updated", flush=True)


if __name__ == "__main__":
    main()
