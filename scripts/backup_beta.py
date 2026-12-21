"""Create or verify a local beta backup. Store archives encrypted off-host.

Usage: python scripts/backup_beta.py --data-dir runs --output /secure/path/backup.zip
       python scripts/backup_beta.py --verify /secure/path/backup.zip
"""
import argparse
import os
import pathlib
import sqlite3
import tempfile
import zipfile
from contextlib import closing


def verify(archive):
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(archive) as z:
        if z.testzip(): raise ValueError("Archive CRC failure")
        for name in z.namelist():
            p = pathlib.PurePosixPath(name)
            if p.is_absolute() or ".." in p.parts: raise ValueError("Unsafe archive path")
            if name.endswith((".db", ".sqlite3")):
                path = os.path.join(tmp, "check.sqlite3")
                with open(path, "wb") as f: f.write(z.read(name))
                with closing(sqlite3.connect(path)) as c:
                    if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("Invalid database: " + name)
    return True


def backup(data_dir, output):
    root = pathlib.Path(data_dir).resolve()
    output = pathlib.Path(output).resolve()
    if not root.is_dir(): raise ValueError("Data directory missing")
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmpname = tempfile.mkstemp(prefix=".qra-backup-", dir=output.parent)
    os.close(fd)
    try:
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(tmpname, "w", zipfile.ZIP_DEFLATED) as z:
            for path in root.rglob("*"):
                if not path.is_file() or path.is_symlink() or "backups" in path.relative_to(root).parts or path.resolve() in (output, pathlib.Path(tmpname)):
                    continue
                if path.name.endswith(("-wal", "-shm", "-journal")): continue
                name = str(path.relative_to(root))
                if path.name.endswith((".db", ".sqlite3")):
                    copy = os.path.join(tmp, "copy.sqlite3")
                    with closing(sqlite3.connect("file:" + str(path) + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(copy)) as dst:
                        src.backup(dst)
                    z.write(copy, name)
                    os.remove(copy)
                else: z.write(path, name)
        verify(tmpname)
        os.replace(tmpname, output)
    finally:
        if os.path.exists(tmpname): os.remove(tmpname)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", default="runs"); p.add_argument("--output"); p.add_argument("--verify")
    args = p.parse_args()
    if args.verify: verify(args.verify); print("Backup integrity verified")
    elif args.output: backup(args.data_dir, args.output); print("Backup created and verified")
    else: p.error("--output or --verify is required")
