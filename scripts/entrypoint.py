"""Container entrypoint: fix ownership of the mounted data volume, then drop root and start the server.

Platform volumes (Railway, Docker named volumes) are usually mounted root-owned, which made the non-root user fail with
"attempt to write a readonly database". Starting as root only long enough to chown the data directories, then running
as UID 10001, keeps both the persistence and the reduced privileges."""
import os
import sys

UID = GID = 10001
DATA = [d for d in ("/app/runs", "/app/.cache") if os.path.isdir(d)]


def chown_tree(path):
    for root, dirs, files in os.walk(path):
        for name in [""] + dirs + files:
            try: os.chown(os.path.join(root, name) if name else root, UID, GID, follow_symlinks=False)
            except OSError: pass


def main():
    if os.getuid() == 0:
        for d in DATA: chown_tree(d)
        os.setgroups([]); os.setgid(GID); os.setuid(UID)
    port = os.getenv("PORT", "8000")
    os.execvp("uvicorn", ["uvicorn", "server:app", "--no-access-log", "--host", "0.0.0.0", "--port", port])


if __name__ == "__main__": main()
