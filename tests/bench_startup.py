"""Optional cold-start benchmark. Pass a built dist tree from either revision.

    make dist
    uv run --with playwright python tests/bench_startup.py dist --chromium /path/to/chromium
    # Additional scenarios: --copies 10, --cpu 4, --delay 0, --drop-clock, --check-fallbacks

Reported time runs from navigation to the client's debug hook after standby setup.
The HTTP/1.1 server delays data and clock responses, with no bandwidth cap.
"""

import argparse
import copy
import json
from email.utils import formatdate
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from publish.bundle import bundle
from serve import Handler, Server


def expand(data, copies):
    """Give each copy a distinct manifest URL and a recent schedule anchor."""
    path = data / "lineup.json"
    lineup = json.loads(path.read_text(encoding="utf-8"))
    packed = lineup.pop("startup", None)
    channels = []
    epoch = int(time.time() * 1000) - 3600000
    for n in range(copies):
        for channel in copy.deepcopy(lineup["channels"]):
            channel["id"] += "-%d" % n
            channel["number"] = len(channels) + 1
            ptr = channel["versions"][0]
            ptr["epochMs"] = ptr["effectiveAtMs"] = epoch
            original = data / ptr["manifest"]
            ptr["manifest"] = "manifests/copy-%d.json" % channel["number"]
            shutil.copyfile(original, data / ptr["manifest"])
            channels.append(channel)
    lineup["channels"] = channels
    path.write_text(json.dumps(lineup), encoding="utf-8")
    if packed is not None:
        bundle(data)


def measure(browser, url, args):
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
    page.context.new_cdp_session(page).send("Emulation.setCPUThrottlingRate", {"rate": args.cpu})
    page.add_init_script("""
    performance.setResourceTimingBufferSize(10000);
    Object.defineProperty(window, "latv", {
        set(value) { window.ready = performance.now(); window.__startupState = value; },
        get() { return window.__startupState; }
    });""")
    page.goto(url + "?debug")
    page.wait_for_function("!!window.latv", timeout=60000)
    result = page.evaluate("""() => ({
        standbyMs: Math.round(window.ready), channels: latv.channels.length,
        scheduleRequests: performance.getEntriesByType('resource').filter(e =>
            e.name.includes('/data/') && !e.name.includes('/details/')).length,
    })""")
    page.close()
    assert not errors, errors
    print(result, flush=True)


def check_fallbacks(browser, url, root):
    """Verify split guides, interrupted downloads and GET-only clocks offline."""
    lineup = json.loads((root / "data/lineup.json").read_text(encoding="utf-8"))
    for case in ("split", "partial", "interrupted", "get-only", "empty"):
        page = browser.new_page()
        errors, clocks, loads = [], [], []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def intercept(route):
            request = route.request
            if not request.url.startswith(url):
                return route.abort()
            if request.url == url + "data/lineup.json":
                loads.append(request.url)
                if case == "split":
                    return route.fulfill(json={k: v for k, v in lineup.items() if k != "startup"})
                if case == "partial":
                    path = lineup["channels"][0]["versions"][0]["manifest"]
                    startup = {**lineup["startup"], path: {"items": []}}
                    return route.fulfill(json={**lineup, "startup": startup})
                if case == "interrupted" and len(loads) == 1:
                    return route.abort("connectionreset")
                if case == "empty":
                    return route.fulfill(json={"channels": []})
            if case == "get-only" and "?_clock=" in request.url:
                clocks.append(request.method)
                # Even error responses may carry a valid Date.
                head = request.method == "HEAD"
                date = formatdate(time.time() + (0 if head else 30), usegmt=True)
                return route.fulfill(status=405 if head else 200, headers={"Date": date})
            return route.continue_()

        page.route("**/*", intercept)
        page.goto(url + "?debug")
        if case == "empty":
            page.wait_for_function("document.querySelector('#tuneBtn').disabled", timeout=10000)
        else:
            page.wait_for_function("!!window.latv", timeout=10000)
            assert page.evaluate("latv.channels.length") == len(lineup["channels"])
        if case == "get-only":
            assert clocks == ["HEAD"] * 3 + ["GET"], clocks
            assert abs(page.evaluate("latv.nowMs() - Date.now()") - 30000) < 2000
        assert len(loads) == (2 if case == "interrupted" else 1)
        assert not errors, errors
        page.close()
        print(case, "OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("--chromium")
    parser.add_argument("--delay", type=int, default=200, help="milliseconds per data/clock request")
    parser.add_argument("--cpu", type=int, default=1)
    parser.add_argument("--copies", type=int, default=1)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--drop-clock", action="store_true")
    parser.add_argument("--check-fallbacks", action="store_true")
    args = parser.parse_args()

    class DelayedHandler(Handler):
        def _handle(self, head_only=False):
            clock = self.path.startswith("/?_clock=")
            if clock or self.path.startswith("/data/"):
                time.sleep(args.delay / 1000)
            if clock and args.drop_clock:
                self.close_connection = True
                return
            super()._handle(head_only)

    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = args.dist
        if args.copies > 1:
            root = shutil.copytree(root, Path(tmp) / "dist")
            expand(root / "data", args.copies)
        with Server(("127.0.0.1", 0), str(root.resolve())) as server:
            server.RequestHandlerClass = DelayedHandler
            threading.Thread(target=server.serve_forever, daemon=True).start()
            browser = pw.chromium.launch(executable_path=args.chromium)
            try:
                url = "http://127.0.0.1:%d/" % server.server_port
                if args.check_fallbacks:
                    check_fallbacks(browser, url, root)
                else:
                    for _ in range(args.runs):
                        measure(browser, url, args)
            finally:
                browser.close()
                server.shutdown()


if __name__ == "__main__":
    main()
