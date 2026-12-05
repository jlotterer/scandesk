"""Docker entrypoint: ensures /data ownership matches PUID/PGID, then drops privileges."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _ensure_owner(path: Path, uid: int, gid: int) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        st = path.stat()
        if st.st_uid != uid or st.st_gid != gid:
            os.chown(path, uid, gid)
    except OSError:
        pass


def main() -> None:
    os.umask(0o002)

    if os.geteuid() == 0:
        puid = int(os.environ.get("PUID", "1000"))
        pgid = int(os.environ.get("PGID", "1000"))

        if puid != 0 or pgid != 0:
            data_dir = Path(os.environ.get("SCANDESK_DATA_DIR", "/data"))
            _ensure_owner(data_dir, puid, pgid)
            os.setgid(pgid)
            os.setuid(puid)
            os.environ["HOME"] = "/tmp"

    cmd = sys.argv[1:] if len(sys.argv) > 1 else ["python", "run.py", "--no-browser"]
    os.execvp(cmd[0], cmd)


if __name__ == "__main__":
    main()
