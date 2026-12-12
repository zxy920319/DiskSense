"""ComfyUI graph inspection, file metadata, user-supplied benchmarks."""

import collections
import json
import re
from pathlib import Path


from . import Review, Studio
from .engine import DATA, M, safe, size


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, (list, dict)):
        for y in x.values() if isinstance(x, dict) else x:
            yield from strings(y)


def graphs(obj):
    if not isinstance(obj, dict):
        return
    nodes = {}
    edges = collections.defaultdict(set)
    if isinstance(obj.get("nodes"), list):
        for x in obj["nodes"]:
            if isinstance(x, dict) and "id" in x:
                nodes[str(x["id"])] = (x.get("type", "?"), x)
        for link in obj.get("links", []):
            if isinstance(link, list) and len(link) >= 4:
                u, v = link[1], link[3]
            elif isinstance(link, dict):
                u, v = link.get("origin_id"), link.get("target_id")
            else:
                continue
            edges[str(u)].add(str(v))
    else:
        for i, x in obj.items():
            if isinstance(x, dict) and "class_type" in x:
                inputs = x.get("inputs", {})
                nodes[str(i)] = (x["class_type"], inputs)
                for val in inputs.values():
                    if isinstance(val, list) and len(val) == 2 and str(val[0]) in obj:
                        edges[str(val[0])].add(str(i))
    if nodes:
        yield nodes, edges
    for k in ("prompt", "workflow"):
        if k in obj:
            yield from graphs(obj[k])
    for g in obj.get("definitions", {}).get("subgraphs", []):
        yield from graphs(g)


def graph_info(folders, items):
    mapping = collections.defaultdict(list)
    evidence = collections.defaultdict(set)
    unmatched = set()
    errors = []
    count = 0
    for r in items:
        if not r["blob"]:
            mapping[r["name"].removesuffix(Review.SUFFIX).lower()].append(r["path"])
    for folder in folders:
        if not safe(folder):
            errors.append(str(folder))
            continue
        for p in folder.rglob("*.json"):
            try:
                if not safe(p) or p.stat().st_size >= 16 * M:
                    errors.append(str(p))
                    continue
                obj = json.loads(p.read_text(encoding="utf-8-sig"))
                count += 1
                for nodes, edges in graphs(obj):
                    mentions = collections.defaultdict(set)
                    for i, (typ, params) in nodes.items():
                        for text in strings(params):
                            name = text.replace("\\", "/").rsplit("/", 1)[-1].lower()
                            if name in mapping:
                                mentions[i].add(name)
                            elif name.endswith(tuple(Review.WEIGHTS)) and len(name) < 220:
                                unmatched.add((p.name, typ, name))
                    for src, values in mentions.items():
                        seen = set()
                        todo = [src]
                        while todo:
                            k = todo.pop()
                            if k not in seen:
                                seen.add(k)
                                todo.extend(edges.get(k, ()))
                        dest = ", ".join(
                            sorted(set(str(nodes[i][0]) for i in seen if i != src and i in nodes))
                        )
                        peers = set().union(*mentions.values()) - values
                        for name in values:
                            line = f"{p.name} · #{src} {nodes[src][0]} → {dest or '未解析到下游'}"
                            if peers:
                                line += "\n同图组件：" + "、".join(sorted(peers))
                            if len(mapping[name]) > 1:
                                line += "\n同名多路径，需核对加载顺序。"
                            for path in mapping[name]:
                                evidence[path].add(line)
            except (OSError, ValueError, TypeError, AttributeError, RecursionError):
                errors.append(str(p))
    return count, evidence, unmatched, errors


def metadata(path):
    if path.suffix.lower() != ".safetensors" or not safe(path):
        return ""
    try:
        with path.open("rb") as f:
            length = int.from_bytes(f.read(8), "little")
            if not 0 < length <= 24 * M:
                return "头部超过读取上限或格式异常"
            h = json.loads(f.read(length))
        counts = collections.Counter()
        for k, r in h.items():
            if k != "__metadata__":
                counts[r["dtype"]] += r["data_offsets"][1] - r["data_offsets"][0]
        return "张量存储  " + " / ".join(f"{k} {size(n)}" for k, n in counts.most_common(5))
    except (OSError, KeyError, ValueError, IndexError, TypeError, AttributeError):
        return "头部未解析"


def identity(name):
    stem = Path(name).stem.lower()
    q = re.search(
        r"(?:^|[_.-])(q[2-8](?:_k_[sml]|_[01])?|iq\d\w*|bf16|f16|fp(?:4|8|16|32)|int[48]|nvfp4|w4a8)(?:[_.-]|$)",
        stem,
    )
    base = stem[: q.start()] if q else stem
    v = re.search(r"(?<![0-9])v?(\d{1,2})[.](\d{1,2})(?![0-9])", base)
    return (
        base[: v.start()] + "@" + base[v.end() :] if v else base,
        tuple(map(int, v.groups())) if v else (),
        q[1] if q else "未知",
    )


def rules():
    cat = Path(__file__).parent / "catalog.json"
    obj = json.loads(cat.read_text(encoding="utf8"))
    extra = DATA / "catalog.json"
    if extra.exists():
        obj.update(json.loads(extra.read_text(encoding="utf8")))
    return obj


def check_catalog(obj):
    if not isinstance(obj, dict) or not obj:
        raise ValueError("需要按文件名索引的 JSON 字典")
    for k, v in obj.items():
        if (
            not isinstance(v, dict)
            or not all(
                isinstance(v.get(x), str) and v[x].strip() for x in ("alternative", "note", "source")
            )
            or not v["source"].startswith("https://huggingface.co/")
        ):
            raise ValueError("每项需包含 alternative、note 和官方模型卡 source")
    return obj


def evaluate(a, folders, gpu, bench):
    items = a["items"]
    count, ev, missing, errors = graph_info(folders, items)
    for r in items:
        if not r.get("disabled") and ev[r["path"]]:
            r["refs"] = sorted(set(r["refs"]) | {t.split(" · #")[0] for t in ev[r["path"]]})
    Studio.assess(a)
    cat = rules()
    for r in items:
        path = r["path"]
        p = Path(path)
        family, version, quant = identity(r["name"])
        r["graph"] = sorted(ev[path])
        lines = []
        if r.get("disabled"):
            r["analysis"] = "暂时停用，可恢复。"
            continue
        rec = cat.get(r["name"].lower())
        if rec:
            r.update(url=rec["source"])
            lines.append("候选方案  " + rec["alternative"] + " · " + rec["note"] + "\n" + rec["source"])
            if "换代提醒" not in r["tags"]:
                r["tags"].append("换代提醒")
        if not r["blob"] and not r["part"]:
            lines.append("命名精度  " + quant.upper() + " · " + metadata(p))
            if gpu:
                total = int(gpu[1]) * M
                free = int(gpu[2]) * M
                lines.append(
                    "以文件大小粗估单权重占显存总量 %.0f%%，%s。分块加载、解量化和上下文都会改变需求。"
                    % (
                        100 * r["size"] / total,
                        "大于当前空闲显存" if free < r["size"] else "小于当前空闲显存",
                    )
                )
            for v in items:
                if (
                    v is r
                    or v["part"]
                    or v.get("disabled")
                    or v["kind"] != r["kind"]
                    or v["name"] == r["name"]
                ):
                    continue
                f2, v2, q2 = identity(v["name"])
                if f2 != family or len(family) < 4:
                    continue
                if version and version < v2:
                    lines.append("同用途命名出现更高版本  " + v["name"] + "，需要单独验证。")
                    if "换代提醒" not in r["tags"]:
                        r["tags"].append("换代提醒")
                if version == v2 and quant != q2:
                    lines.append(
                        "对照 " + v["name"] + " · 换用后文件大小变化 " + size(v["size"] - r["size"])
                    )
                    if "精度对比" not in r["tags"]:
                        r["tags"].append("精度对比")
                    if v["path"] in bench:
                        lines.append("对照记录 " + str(bench[v["path"]]))
        if path in bench:
            lines.append("本项实测 " + str(bench[path]))
        r["analysis"] = "\n".join(lines)
    return count, missing, errors


# Only these public publishers are queried. No local metadata is sent.
PUBLISHERS = ("Wan-AI", "black-forest-labs", "Qwen", "stabilityai", "Lightricks")


def update_sources():
    import http.client

    output = {}
    errors = []
    for org in PUBLISHERS:
        conn = http.client.HTTPSConnection("huggingface.co", timeout=6)
        try:
            conn.request("GET", "/api/models?author=" + org + "&sort=createdAt&direction=-1&limit=80")
            res = conn.getresponse()
            if res.status != 200:
                raise ValueError("HTTP " + str(res.status))
            entries = json.loads(res.read(4 * M))
            candidates = []
            for e in entries:
                name = e.get("id", "")
                if not re.fullmatch(re.escape(org) + r"/[\w.\-]{1,140}", name, re.I):
                    continue
                candidates.append(
                    [name, str(e.get("pipeline_tag", ""))[:60], str(e.get("createdAt", ""))[:10]]
                )
            if candidates:
                output[org] = candidates
            else:
                errors.append(org)
        except (ValueError, OSError, AttributeError, http.client.HTTPException):
            errors.append(org)
        finally:
            conn.close()
    return output, errors


def public_matches(r, source):
    key = (r["repo"] or r["name"]).casefold()
    if (
        r["part"]
        or r["disabled"]
        or any(t in key for t in ("lora", "controlnet", "vae", "encoder", "noise", "projector"))
    ):
        return []
    if key.startswith(("wan", "wan-ai/")) and ("t2v" in key or "i2v" in key):
        org = "Wan-AI"
        token = "t2v" if "t2v" in key else "i2v"
        prefix = "wan"
    elif key.startswith(("flux", "black-forest-labs/")):
        org = "black-forest-labs"
        token = ""
        prefix = "flux"
    elif key.startswith(("qwen", "qwen/")) and not any(
        x in key for x in ("asr", "tts", "minimax", "dflash", "mmproj")
    ):
        org = "Qwen"
        prefix = "qwen"
        token = next((x for x in ("vl", "image", "coder") if x in key), "")
    elif key.startswith(("ltx", "lightricks/")):
        org = "Lightricks"
        prefix = "ltx"
        token = ""
    elif key.startswith(("stable-diffusion", "stabilityai/")):
        org = "stabilityai"
        prefix = "stable-diffusion"
        token = ""
    else:
        return []

    def ver(s):
        v = re.search(re.escape(prefix) + r"[-_. ]?(\d+)(?:\.(\d+))?", s.rsplit("/", 1)[-1])
        return (int(v[1]), int(v[2] or 0)) if v else ()

    if not ver(key):
        return []
    result = []
    for name, pipeline, date in source.get(org, []):
        short = name.split("/")[-1].lower()
        if token not in short or not short.startswith(prefix) or ver(short) <= ver(key):
            continue
        if (
            org == "Qwen"
            and not token
            and any(x in short for x in ("coder", "vl", "omni", "asr", "tts", "image", "embed", "rerank"))
        ):
            continue
        if any(x in short for x in ("controlnet", "inpaint", "lora", "vae")):
            continue
        result.append(f"发布方的更高版本号候选（未实测） {date}  {pipeline}  https://huggingface.co/{name}")
    return result[:3]
