"""Narration Studio keep-alive: keeps server.py running.

Started windowless at logon by the scheduled task "Narration Studio" (see README). One copy at a time (a lock port).
Every 15 seconds: nobody answers /api/ping on the port -> start server.py; a hung one is replaced after ~3 minutes.
To restart the server after a code change: stop the process running server.py; a new one is up within 15 seconds.
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

import config

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = config.port()
LOCK_PORT = PORT + 1000
LOG = os.path.join(config.data_dir(), 'keepalive.log')
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def log(msg):
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 256 * 1024:
            os.replace(LOG, LOG + '.old')
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(f'{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n')
    except OSError:
        pass


def state():
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/ping', timeout=10) as r:
            return 'ok' if r.status == 200 and b'narration-studio' in r.read() else 'other'
    except Exception:  # noqa: BLE001
        pass
    try:
        socket.create_connection(('127.0.0.1', PORT), timeout=3).close()
        return 'hung'
    except OSError:
        return 'down'


def pythonw():
    exe = sys.executable
    alt = os.path.join(os.path.dirname(exe), 'pythonw.exe')
    return alt if os.path.exists(alt) else exe


def start_server():
    p = subprocess.Popen([pythonw(), 'server.py'], cwd=HERE, creationflags=NOWIN | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0))
    log(f'started server.py (pid {p.pid})')
    return p


def main():
    try:
        lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            lock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        lock.bind(('127.0.0.1', LOCK_PORT))
        lock.listen(1)
    except OSError:
        return                                        # another keep-alive is already watching
    log('keep-alive running')
    child = None
    fails = 0
    while True:
        s = state()
        if s == 'ok':
            fails = 0
        elif s == 'down':
            child = start_server()
            time.sleep(8)
            continue
        elif s == 'other':
            log(f'port {PORT} is taken by another program; not starting')
        else:
            fails += 1
            if fails >= 12 and child is not None and child.poll() is None:
                log('server not answering for ~3 min, restarting it')
                child.kill()
                fails = 0
        time.sleep(15)


if __name__ == '__main__':
    main()
