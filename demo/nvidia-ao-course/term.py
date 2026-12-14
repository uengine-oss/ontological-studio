"""터미널 장면 녹화 도우미 — 따로 둔 tmux 서버(-L aoc)의 창을 term-live.mjs(:7731)로 그려 정지 화면으로 찍는다.

    from term import Term
    t = Term("api", title="~/ax-school/nvidia-auto-ontology")   # 새 tmux 세션(120×32)
    t.type("python3 ask_api.py"); t.enter()
    t.wait(r"\\$ $", 120); t.snap("api-01")                   # capture/term/api-01.png (1920×1080)
    t.close()

다른 세션의 tmux·term-live(:7710)는 건드리지 않는다. 키를 화면에 띄우지 않도록 명령은 파일에서 값을 읽게 짠다.
"""
import os
import re
import subprocess
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "capture", "term")
SOCK = "aoc"
PORT = 7731
_live = None


def tmux(*a, check=True):
    return subprocess.run(["tmux", "-L", SOCK, *a], check=check, capture_output=True, text=True).stdout


def ensure_live():
    global _live
    try:
        import urllib.request
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).read()
        return
    except Exception:  # noqa: BLE001
        pass
    env = dict(os.environ, TMUX_SOCKET=SOCK)
    _live = subprocess.Popen(["node", os.path.join(HERE, "term-live.mjs"), str(PORT)], env=env,
                             stdout=open(os.path.join(HERE, "capture", "term-live.log"), "w"), stderr=subprocess.STDOUT)
    time.sleep(1.5)


class Term:
    def __init__(self, name, title="", cols=118, rows=31, cwd=None, env=None, browser=None):
        os.makedirs(CAP, exist_ok=True)
        self.name = name
        tmux("kill-session", "-t", name, check=False)
        cmd = ["new-session", "-d", "-s", name, "-x", str(cols), "-y", str(rows)]
        if cwd:
            cmd += ["-c", cwd]
        # tmux -e 로는 PATH 가 바뀌지 않는다(2026-11-15 확인) → 세션마다 rc 파일에 export 해 두고 bash 가 읽게 한다
        import shlex
        rc = os.path.join(CAP, f".{name}.bashrc")
        with open(rc, "w") as f:
            f.write("PS1='$ '\nexport TERM=xterm-256color BASH_SILENCE_DEPRECATION_WARNING=1\n")
            for k, v in (env or {}).items():
                f.write(f"export {k}={shlex.quote(v)}\n")
        cmd += ["/bin/bash", "--noprofile", "--rcfile", rc, "-i"]
        tmux(*cmd)
        tmux("set", "-t", name, "status", "off")
        ensure_live()
        self._pw = None
        self.browser = browser
        if browser is None:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            self.browser = self._pw.chromium.launch()
        self.page = self.browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        q = urllib.parse.urlencode({"t": name, "title": title, "fs": "17"})
        self.page.goto(f"http://127.0.0.1:{PORT}/?{q}")
        self.page.wait_for_timeout(1200)

    def type(self, text, rate=40):
        for ch in text:
            # tmux 는 인자 끝의 ";" 를 명령 구분자로 먹는다 → "\;" 로 보낸다
            tmux("send-keys", "-t", self.name, "-l", "\\;" if ch == ";" else ch)
            time.sleep(1 / rate)

    def keys(self, *keys):
        tmux("send-keys", "-t", self.name, *keys)

    def enter(self):
        self.keys("Enter")

    def screen(self):
        return tmux("capture-pane", "-p", "-t", self.name)

    def wait(self, pattern, timeout=120, quiet=0):
        """화면에 정규식이 나오면(또는 quiet 초 동안 그대로면) True."""
        t0, last, same = time.time(), None, 0
        while time.time() - t0 < timeout:
            s = self.screen()
            if pattern and re.search(pattern, s, re.M):
                return True
            if quiet:
                same = same + 1 if s == last else 0
                last = s
                if same >= quiet:
                    return True
            time.sleep(1)
        return False

    def snap(self, name):
        self.page.wait_for_timeout(500)
        path = os.path.join(CAP, name + ".png")
        self.page.screenshot(path=path)
        return path

    def close(self, kill=True):
        if kill:
            tmux("kill-session", "-t", self.name, check=False)
        self.page.close()
        if self._pw:
            self.browser.close()
            self._pw.stop()
