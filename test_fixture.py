import io
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from witchup_vault import ops as o
from witchup_vault import projects as pj
from witchup_vault import services as sv


def passed(label):
    print("PASS", label, flush=True)


def reject(f):
    try:
        f()
    except Exception as e:
        print("BLOCK", str(e)[:110], flush=True)
        return
    raise AssertionError("unsafe operation not blocked")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(
        prefix="witchup_vault-fixture-", dir=Path.cwd() if os.getenv("GITHUB_ACTIONS") == "true" else None
    ) as name:
        root = Path(name).resolve(strict=True)
        o.ROOT = root / "data"
        o.H = root / "profile"
        o.D = root / "other"
        o.L = root / "local"
        sv.DATA = o.ROOT
        pj.store_root = lambda p: root / "store"
        # Only for the synthetic local fixture. No external project is accessed.
        pj.busy = lambda *args: ""
        tmp = o.L / "Temp"
        tmp.mkdir(parents=True)
        file = tmp / "sample.tmp"
        file.write_bytes(b"old")
        stamp = time.time() - 45 * 86400
        os.utime(file, (stamp, stamp))
        t = o.candidates()[0]
        assert t["bytes"] == 3
        o.rule(tmp, "保护")
        reject(lambda: o.hold(t))
        o.rule(tmp, "移除")
        with patch.object(o, "VAULT", ".disksense-hold"):
            uid = o.hold(t)
        assert not file.exists()
        reject(lambda: o.release(uid, True, True))
        file.write_bytes(b"conflict")
        reject(lambda: o.release(uid))
        file.rename(tmp / "other")
        o.release(uid)
        assert file.read_bytes() == b"old"
        uid = o.hold(t)
        o.sql("update vault set t=? where id=?", stamp, uid)
        o.expire()
        assert next(x for x in o.vault() if x["id"] == uid)["state"] == "已清除"
        passed("policy, hold, collision protection, restore, 30 days")
        file.write_bytes(b"old")
        os.utime(file, (stamp, stamp))
        t = o.candidates()[0]
        file.write_bytes(b"edited")
        reject(lambda: o.hold(t))
        os.utime(file, (stamp, stamp))
        msg = o.low_cleanup(o.candidates())
        assert not file.exists(), msg
        passed("file identity and low-risk purge")
        weight = root / "sample.gguf"
        weight.write_bytes(b"weights")
        src = {"sha": o.sha(weight), "url": "https://huggingface.co/example/dummy/resolve/main/sample.gguf"}
        uid = o.hold(o.ticket(weight, "模型", src))
        o.release(uid, True)
        rec = o.vault()[0]
        reject(lambda: sv.download(rec, lambda *a, **k: io.BytesIO(b"invalid")))
        assert not weight.exists()
        sv.download(rec, lambda *a, **k: io.BytesIO(b"weights"))
        assert weight.read_bytes() == b"weights"
        reject(lambda: sv.source_url("https://example.com/abc"))
        passed("model restore and SHA-256 fail-closed")
        a = sv.note_observed([weight], set(), 1)
        sv.note_observed([weight], a, 2)
        sv.note_observed([weight], set(), 3)
        assert list(o.pref("usage").values())[0]["count"] == 2
        assert len(sv.alert(90 * o.engine.G, 130 * o.engine.G)) == 2
        with patch.object(sv, "DATA", o.ROOT):
            pp = sv.reports(dict(disks=[], jobs=[], growth=[]))
            assert len(pp) == 3 and all(Path(x).exists() for x in pp)
        passed("usage, alerts, daily weekly monthly reports")
        with patch.object(sv, "docker", return_value="busy") as api:
            reject(lambda: sv.docker_remove(("卷", "data", "data", "", "", "")))
            reject(lambda: sv.docker_remove(("容器", "abc", "container", "", "running", "")))
            assert not any("rm" in c.args for c in api.call_args_list)
        passed("Docker protected objects")
        main = root / "repo"
        remote = root / "origin.git"
        wt = root / "trees" / "sample"
        main.mkdir()
        wt.parent.mkdir()

        def g(p, *args):
            return pj.git(p, *args)

        g(root, "init", "--bare", str(remote))
        g(main, "init", "-b", "main")
        g(main, "config", "user.name", "Local Test")
        g(main, "config", "user.email", "test@example.invalid")
        (main / "a").write_text("v1")
        (main / ".gitignore").write_text("ignored.tmp\n")
        g(main, "add", ".")
        g(main, "commit", "-m", "init")
        g(main, "remote", "add", "origin", str(remote))
        g(main, "worktree", "add", "-b", "feature", str(wt))
        reject(lambda: pj.inspect_tree(wt))
        g(wt, "push", "-u", "origin", "feature")
        state = pj.inspect_tree(wt)
        assert state["branch"] == "feature"
        (wt / "ignored.tmp").write_text("x")
        reject(lambda: pj.inspect_tree(wt))
        (wt / "ignored.tmp").rename(root / "ig")
        (wt / "new").write_text("new")
        reject(lambda: pj.inspect_tree(wt))
        g(wt, "add", "new")
        g(wt, "commit", "-m", "new")
        reject(lambda: pj.inspect_tree(wt))
        g(wt, "push", "origin", "feature")
        state = pj.inspect_tree(wt)
        first = wt.parent / "staged"
        pj.relocate(wt, first, state)
        assert pj.inspect_tree(first)["head"] == state["head"]
        wt = first
        target = wt.parent / "relocated"
        pj.migrate_tree(wt, target)
        assert target.exists() and not wt.exists()
        state = pj.enroll(target)
        pj.W = wt.parent
        reject(lambda: pj.recycle(state, True, {}))
        refs = {pj.key(target): {"id": [stamp, {"测试"}]}}
        reject(lambda: pj.recycle(state, True, refs))
        with patch.object(pj, "latest", return_value=stamp):
            pj.recycle(state, True, refs)
        assert not target.exists() and g(main, "rev-parse", "feature") == state["head"]
        passed("local Git push, ignored/untracked, stale state, move, automatic removal preserving commit")
        cache = o.L / "uv/cache"
        cache.mkdir(parents=True)
        (cache / "a.bin").write_bytes(b"demo")
        dest = root / "destination"
        pj.L = o.L
        pj.cache_copy(cache, dest)
        assert cache.is_junction() and (cache / "a.bin").read_bytes() == b"demo"
        assert list(cache.parent.glob("cache.witchup-vault-backup-*"))
        passed("cache junction and preserved backup")
        test = root / "demo"
        test.mkdir()
        (test / "package.json").write_text('{"name":"demo","version":"1.0.0","private":true}')
        (test / "package-lock.json").write_text(
            '{"name":"demo","version":"1.0.0","lockfileVersion":3,"packages":{"":{"name":"demo","version":"1.0.0"}}}'
        )
        print(pj.deps(test, "pnpm", True))
        assert (test / "pnpm-lock.yaml").is_file()
        (test / "requirements.txt").write_text("")
        print(pj.deps(test, "uv", True))
        assert (test / ".venv").is_dir()
        passed("pnpm and uv fixture import")
