import os
import time

M = 1024**2


def collect(root, observe=None, listing=os.scandir):
    rows = []

    def visit(path, depth):
        # bytes, count, small bytes, small count, tiny bytes, tiny count, newest, errors, skipped
        a = [0] * 9
        try:
            with listing(path) as entries:
                for e in entries:
                    try:
                        s = e.stat(follow_symlinks=False)
                        if e.name.lower() in (
                            ".witchup-vault-hold",
                            ".disksense-hold",
                        ) or s.st_file_attributes & (0x400 | 0x1000 | 0x40000 | 0x400000):
                            a[8] += 1
                        elif e.is_dir(follow_symlinks=False):
                            b = visit(e.path, depth + 1)
                            for i in (0, 1, 2, 3, 4, 5, 7, 8):
                                a[i] += b[i]
                            a[6] = max(a[6], b[6])
                        elif e.is_file(follow_symlinks=False):
                            if observe:
                                observe(e.path, s)
                            n = s.st_size
                            a[0] += n
                            a[1] += 1
                            a[6] = max(a[6], int(s.st_mtime))
                            if n < M:
                                a[2] += n
                                a[3] += 1
                            if n < 65536:
                                a[4] += n
                                a[5] += 1
                    except OSError:
                        a[7] += 1
        except (OSError, RecursionError):
            a[7] += 1
        if (
            depth < 2
            or a[0] >= 25 * M
            or a[1] >= 1000
            or a[0] >= 100 * M
            or a[1] >= 3000
            or (
                a[0] >= 10 * M
                and any(
                    k in os.path.basename(path).lower() for k in ("cache", "log", "temp", "crash", "backup")
                )
            )
        ):
            rows.append([path, *a])
        return a

    summary = visit(root, 0)
    return dict(rows=rows, summary=summary, now=time.time())
