"""在 Windows 本机启动独立课程演示环境，检查两个端口的演示标记。"""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / ".local"
SITE = "http://127.0.0.1:5188"


def listening(port):
    """检查本机 port 是否已在监听。"""
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def launch(name, folder, args):
    """在 folder 启动局限于本机的 args 服务，按 name 记录进程和日志。"""
    with (LOCAL / (name + ".log")).open("ab") as output:
        task = subprocess.Popen(
            args,
            cwd=folder,
            stdout=output,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    (LOCAL / (name + ".pid")).write_text(str(task.pid), encoding="ascii")
    return task


def verify(url, task):
    """等待 task 的 url 返回明确的课程演示标志。"""
    for _ in range(60):
        if task and task.poll() is not None:
            raise RuntimeError(f"服务退出，请查看 {LOCAL} 中的日志")
        try:
            with urlopen(url, timeout=2) as response:
                state = json.load(response)
        except (URLError, TimeoutError):
            time.sleep(0.3)
            continue
        if state.get("data", {}).get("demo") is not True:
            raise RuntimeError(f"端口被其他服务占用，请检查 {url}")
        return
    raise RuntimeError(f"等待服务超时，请检查 {url} 与 {LOCAL} 中的日志")


def main():
    """准备课程库，复用已启动的服务并按需打开网页。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    options = parser.parse_args()
    os.environ["QINGYE_DEMO"] = "1"
    os.chdir(ROOT)
    LOCAL.mkdir(exist_ok=True)
    api = ui = None
    if not listening(8018):
        from demo import main as setup
        from course_access import setup_access
        from experiments import RESULTS, run_experiments

        setup()
        if not RESULTS.exists():
            run_experiments()
        setup_access()
        api = launch(
            "api",
            ROOT,
            [
                sys.executable,
                "-X",
                "utf8",
                "-m",
                "uvicorn",
                "main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8018",
            ],
        )
        del os.environ["DATABASE_URL"], os.environ["QINGYE_LAB_URL"]
    verify("http://127.0.0.1:8018/environment", api)
    if not listening(5188):
        ui = launch(
            "ui",
            ROOT.parent / "frontend",
            [
                "node",
                "node_modules/vite/bin/vite.js",
                "--mode",
                "course",
                "--host",
                "127.0.0.1",
                "--port",
                "5188",
                "--strictPort",
            ],
        )
    verify(SITE + "/api/environment", ui)
    print(SITE, SITE + "/admin/login", LOCAL / "accounts.json", sep="\n")
    if not options.no_browser:
        webbrowser.open(SITE)


if __name__ == "__main__":
    main()
