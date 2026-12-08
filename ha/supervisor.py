#!/usr/bin/env python3
# shortcut: cold standby only; add durable NF state before session-preserving failover.
"""Single-host, cold-standby process group experiment. Does not restore NF state."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import time


def load_commands(path):
    commands = json.loads(path.read_text())
    if not isinstance(commands, dict) or not commands:
        raise ValueError("config must be a nonempty object mapping NF names to argument lists")
    for name, argv in commands.items():
        if not isinstance(name, str) or not name or not isinstance(argv, list) or not argv:
            raise ValueError("each NF needs a name and a nonempty argument list")
        if not all(isinstance(arg, str) and arg and "\0" not in arg for arg in argv):
            raise ValueError(f"invalid command for {name}")
    return commands


def stop_children(children, grace):
    # Keep ownership until every directly supervised NF has exited.
    for child in children:
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + grace
    for child in children:
        try:
            child.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
    for child in children:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    for child in children:
        child.wait()


def run(commands, cwd, lock_path, member, stopped, grace=5.0):
    def event(kind, **fields):
        print(json.dumps(dict(event=kind, member=member, time=time.time(), **fields)), flush=True)

    # Both members must use the same local inode. Never unlink the lock file.
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    children = []
    try:
        event("standby")
        while not stopped.is_set():
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                stopped.wait(0.1)
        else:
            return 0

        event("owner_acquired")
        try:
            for name, argv in commands.items():
                if stopped.is_set():
                    return 0
                # Children retain the lock if the supervisor is killed. This
                # intentionally blocks takeover while old NFs might still run.
                child = subprocess.Popen(argv, cwd=cwd, start_new_session=True, pass_fds=(fd,))
                children.append(child)
                event("started", nf=name, pid=child.pid)
            while not stopped.wait(0.1):
                for name, child in zip(commands, children):
                    code = child.poll()
                    if code is not None:
                        event("nf_exited", nf=name, code=code)
                        return 1
            return 0
        finally:
            stop_children(children, grace)
            event("group_stopped")
    finally:
        # Close instead of LOCK_UN: inherited descriptors must continue to
        # exclude the backup if a surviving process still holds this lock.
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--member", required=True)
    args = parser.parse_args()
    stopped = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopped.set())
    try:
        commands = load_commands(args.config)
        if not args.cwd.is_dir():
            raise ValueError("working directory does not exist")
        return run(commands, args.cwd, args.lock, args.member, stopped)
    except (ValueError, OSError) as error:
        parser.exit(1, f"HA supervisor: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
