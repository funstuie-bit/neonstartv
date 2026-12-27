"""Measure warm gzip GETs. Run python3 tests/bench_serve.py dist [path ...].

Use the same built assets on both revisions. Only the server code is taken from
the current checkout. Each response is verified outside the timed interval.
"""

import gzip
import http.client
from pathlib import Path
import statistics
import sys
import threading
import time

sys.path.insert(0, str(Path.cwd()))
import serve


def measure(connection, root, path):
    expected = (root / path).read_bytes()
    times = []
    for _ in range(54):
        start = time.perf_counter_ns()
        connection.request("GET", "/" + path, headers={"Accept-Encoding": "gzip"})
        response = connection.getresponse()
        data = response.read()
        times.append((time.perf_counter_ns() - start) / 1000)
        assert response.status == 200 and gzip.decompress(data) == expected
    print(f"{path} ({len(expected)} bytes), median of 50 warm GETs {statistics.median(times[4:]):.1f} us")


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    with serve.Server(("127.0.0.1", 0), str(root)) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        conn = http.client.HTTPConnection(*server.server_address, timeout=10)
        try:
            for file in sys.argv[2:] or ["app.js", "data/lineup.json"]:
                measure(conn, root, file)
        finally:
            conn.close()
            server.shutdown()
