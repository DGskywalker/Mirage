"""Dashboard screenshots (1440x900) and the Order Book Theatre GIF.

Serves the static export (dashboard/out) locally, drives it with Playwright (Chromium),
writes output/dashboard/<page>.png and output/dashboard/theatre.gif (frames -> ffmpeg).
Run after `npm run build` in dashboard/."""

from __future__ import annotations

import functools
import http.server
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dashboard" / "out"
IMG = ROOT / "output" / "dashboard"
PAGES = {"overview": "/", "theatre": "/theatre/", "fidelity": "/fidelity/", "tournament": "/tournament/",
         "rl": "/rl/", "calibration": "/calibration/", "performance": "/performance/", "data_quality": "/data-quality/"}


def serve() -> tuple[http.server.ThreadingHTTPServer, int]:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

    handler = functools.partial(Quiet, directory=str(OUT))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def main() -> None:
    if not (OUT / "index.html").exists():
        raise SystemExit("dashboard/out missing: run `cd dashboard && npm run build` first")
    IMG.mkdir(parents=True, exist_ok=True)
    srv, port = serve()
    base = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as p:
            br = p.chromium.launch()
            # 1440x900 viewport at 2x pixel density (crisp in the README); plus a full-page capture
            pg = br.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            (IMG / "full").mkdir(exist_ok=True)
            for name, path in PAGES.items():
                pg.goto(base + path, wait_until="networkidle")
                pg.wait_for_timeout(2500 if name == "theatre" else 1500)
                pg.screenshot(path=str(IMG / f"{name}.png"))
                pg.screenshot(path=str(IMG / "full" / f"{name}.png"), full_page=True, scale="css")
                print(f"[screenshots] {name}.png (+ full page)")
            pg.close()
            pg = br.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
            # Theatre GIF: play the 10-minute window at 60x and capture frames
            pg.goto(base + "/theatre/", wait_until="networkidle")
            pg.wait_for_selector("canvas")
            pg.wait_for_timeout(2000)
            pg.select_option("select", "60")
            slider = pg.locator('input[type="range"]')
            slider.fill("0")
            main = pg.locator("main")
            tmp = Path(tempfile.mkdtemp())
            pg.get_by_role("button", name="Play").click()
            for i in range(110):
                main.screenshot(path=str(tmp / f"f{i:04d}.png"))
                pg.wait_for_timeout(60)
            br.close()
            ff = imageio_ffmpeg.get_ffmpeg_exe()
            vf = "fps=10,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer"
            subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", "10", "-i", str(tmp / "f%04d.png"),
                            "-vf", vf, "-loop", "0", str(IMG / "theatre.gif")], check=True)
            shutil.rmtree(tmp)
            print("[screenshots] theatre.gif")
    finally:
        srv.shutdown()


if __name__ == "__main__":
    main()
