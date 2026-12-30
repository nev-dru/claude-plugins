"""Minimal Chrome DevTools Protocol client over --remote-debugging-pipe (stdlib only, test use)."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
ROOT = Path(__file__).resolve().parents[1]
_CLICK = (
    "(t => { const b = [...document.querySelectorAll('button')].find(x => x.textContent.trim() === t);"
    " if (!b) throw new Error('no button ' + t); b.click(); return true; })"
)


class Browser:
    """Headless Chrome driven over file descriptors 3 (commands in) and 4 (replies out)."""

    def __init__(self, profile: Path) -> None:
        to_chrome_r, self._to_chrome = os.pipe()
        self._from_chrome, from_chrome_w = os.pipe()

        def wire() -> None:  # runs in the child: put the pipe ends on fds 3 and 4
            os.dup2(to_chrome_r, 3)
            os.dup2(from_chrome_w, 4)

        self.proc = subprocess.Popen(
            [
                str(CHROME),
                "--headless=new",
                "--disable-gpu",
                "--remote-debugging-pipe",
                f"--user-data-dir={profile}",
                "--no-first-run",
                "about:blank",
            ],
            preexec_fn=wire,
            close_fds=False,  # close_fds would close the dup'd fds 3 and 4 after preexec_fn
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        os.close(to_chrome_r)
        os.close(from_chrome_w)
        self._buf = b""
        self._id = 0
        self.session = ""
        self.console: list[str] = []

    def _read_message(self) -> dict[str, Any]:
        while b"\0" not in self._buf:
            chunk = os.read(self._from_chrome, 65536)
            if not chunk:
                raise RuntimeError("chrome closed the pipe")
            self._buf += chunk
        raw, self._buf = self._buf.split(b"\0", 1)
        return json.loads(raw)

    def call(self, method: str, params: dict[str, Any] | None = None, session: bool = True) -> dict[str, Any]:
        self._id += 1
        msg: dict[str, Any] = {"id": self._id, "method": method, "params": params or {}}
        if session and self.session:
            msg["sessionId"] = self.session
        os.write(self._to_chrome, json.dumps(msg).encode() + b"\0")
        while True:
            reply = self._read_message()
            if reply.get("method") == "Runtime.consoleAPICalled":
                self.console.append(" ".join(str(a.get("value", "")) for a in reply["params"]["args"]))
            if reply.get("method") == "Log.entryAdded":
                self.console.append(reply["params"]["entry"]["text"])
            if reply.get("id") == self._id:
                if "error" in reply:
                    raise RuntimeError(f"{method}: {reply['error']}")
                return reply.get("result", {})

    def open(self, url: str, ready: str = "!!window.ExplainPlayer") -> None:
        """Load `url` and wait until `ready` holds: by default, until the lesson player has started."""
        target = self.call("Target.createTarget", {"url": "about:blank"}, session=False)["targetId"]
        self.session = self.call(
            "Target.attachToTarget", {"targetId": target, "flatten": True}, session=False
        )["sessionId"]
        for domain in ("Page.enable", "Runtime.enable", "Log.enable"):
            self.call(domain)
        self.call("Page.navigate", {"url": url})
        self.wait_for(f"document.readyState === 'complete' && ({ready})")

    def viewport(self, width: int, height: int) -> None:
        self.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
        )

    def color_scheme(self, scheme: str) -> None:
        features = [{"name": "prefers-color-scheme", "value": scheme}]
        self.call("Emulation.setEmulatedMedia", {"features": features})

    def js(self, expression: str) -> Any:
        res = self.call(
            "Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True}
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS error: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    def wait_for(self, condition: str, tries: int = 100) -> None:
        for _ in range(tries):
            if self.js(f"Boolean({condition})"):
                return
            self.js("new Promise(r => setTimeout(r, 50))")
        raise TimeoutError(condition)

    def close(self) -> None:
        self.proc.kill()
        self.proc.wait(timeout=10)
        os.close(self._to_chrome)
        os.close(self._from_chrome)


def click(b: Browser, text: str) -> None:
    """Click the button whose trimmed text is exactly `text`."""
    b.js(f"{_CLICK}({text!r})")


def answer(b: Browser, confidence: int) -> None:
    """Pick a confidence level (1-4) on the current question."""
    b.js(f"document.querySelector('input[name=conf][value=\"{confidence}\"]').click()")
