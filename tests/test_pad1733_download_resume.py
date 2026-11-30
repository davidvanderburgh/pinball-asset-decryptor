"""PAD-1733: a self-update download cut off mid-stream resumes.

A Pinsider stuck on v1.566.2 had every background update fail with
"installer download failed integrity check (sha256 3e23... != published
31a5...)".  The published digests are right (v1.628.0's exe hashes to
them); his downloads were cut short.  Python's http.client answers a
connection that closes before its Content-Length with an EMPTY read, not an
error, so download_installer took the half file as finished and only the
hash noticed.

These tests run a real HTTP server on 127.0.0.1 that sends part of the file
and hangs up, through the app's own net.urlopen, so the silent short read
is the real one, not a fake.
"""

import hashlib
import http.server
import re
import threading

import pytest

from pinball_decryptor.core import updater

PAYLOAD = bytes(range(256)) * 8192          # 2 MiB, many chunks


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True


def _serve(cut_after, ranges=True):
    """A server for PAYLOAD that, on each of the first len(cut_after)
    requests, sends that many bytes of its answer and closes."""
    log = []

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            n = len(log)
            rng = self.headers.get("Range")
            log.append(rng)
            start = 0
            m = re.match(r"bytes=(\d+)-$", rng or "")
            if m and ranges:
                start = int(m.group(1))
                self.send_response(206)
                self.send_header("Content-Range", "bytes %d-%d/%d" % (
                    start, len(PAYLOAD) - 1, len(PAYLOAD)))
            else:
                self.send_response(200)
            body = PAYLOAD[start:]
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            if n < len(cut_after):
                body = body[:cut_after[n]]
            self.wfile.write(body)
            self.wfile.flush()
            self.close_connection = True

    srv = _Server(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/setup.exe" % srv.server_address[1]
    return srv, url, log


SHA = hashlib.sha256(PAYLOAD).hexdigest()


def test_cut_off_download_resumes_and_verifies(tmp_path):
    srv, url, log = _serve([700_000, 300_000])
    try:
        dest = tmp_path / "setup.exe"
        seen = []
        n = updater.download_installer(url, dest, expected_sha256=SHA,
                                       expected_size=len(PAYLOAD),
                                       progress_cb=seen.append)
    finally:
        srv.shutdown()
    assert n == len(PAYLOAD)
    assert dest.read_bytes() == PAYLOAD
    # two hang-ups, two resumes from exactly where each one stopped
    assert log == [None, "bytes=700000-", "bytes=1000000-"]
    assert seen == sorted(seen) and seen[-1] == len(PAYLOAD)


def test_cut_off_download_resumes_without_a_published_size(tmp_path):
    """The Content-Length tells it the file was short even when the release
    published no size."""
    srv, url, log = _serve([500_000])
    try:
        dest = tmp_path / "setup.exe"
        updater.download_installer(url, dest, expected_sha256=SHA)
    finally:
        srv.shutdown()
    assert dest.read_bytes() == PAYLOAD
    assert log == [None, "bytes=500000-"]


def test_server_ignoring_range_starts_over(tmp_path):
    """A 200 to a range request is the whole file from byte 0: start the
    file over rather than append it to the half already in."""
    srv, url, log = _serve([600_000], ranges=False)
    try:
        dest = tmp_path / "setup.exe"
        updater.download_installer(url, dest, expected_sha256=SHA,
                                   expected_size=len(PAYLOAD))
    finally:
        srv.shutdown()
    assert dest.read_bytes() == PAYLOAD


def test_connection_that_keeps_dying_says_it_ended_early(tmp_path):
    """Every answer cut off: it gives up after its tries with a message
    that says the download was cut short (not a misleading hash error),
    and leaves no file behind."""
    srv, url, log = _serve([100_000] * 100)
    try:
        dest = tmp_path / "setup.exe"
        with pytest.raises(EOFError, match="ended early"):
            updater.download_installer(url, dest, expected_sha256=SHA,
                                       expected_size=len(PAYLOAD))
    finally:
        srv.shutdown()
    assert not dest.exists()
    assert not (tmp_path / ("setup.exe" + updater.PART_SUFFIX)).exists()
    assert len(log) == updater.DOWNLOAD_TRIES


def test_whole_download_still_one_request(tmp_path):
    srv, url, log = _serve([])
    try:
        dest = tmp_path / "setup.exe"
        updater.download_installer(url, dest, expected_sha256=SHA,
                                   expected_size=len(PAYLOAD))
    finally:
        srv.shutdown()
    assert dest.read_bytes() == PAYLOAD
    assert log == [None]
