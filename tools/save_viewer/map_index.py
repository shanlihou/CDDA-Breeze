#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""存档地图数据层：扫描 maps/**/*.map，建立「地形 / 家具 / 物品 / 载具」的空间索引，
并按需读取单个 OMT 的完整 tile 数据，供搜索页与地图查看器使用。

只依赖标准库。索引会缓存到 %LOCALAPPDATA%\\CDDA_Save_Viewer\\cache\\，
存档没变化时秒开；maps 文件一变（指纹不同）就重建。

关键坐标换算（与 src 一致）：
  1 submap = 12x12 tile，2x2 submap = 1 OMT = 24x24 tile
  submap 存档里的 terrain 是 RLE，下标 = j * 12 + i（y 在外层）
  overmap 文件 o.X.Y 覆盖 OMT (X*180 .. X*180+179, Y*180 .. Y*180+179)
  layers 数组下标 = z + OVERMAP_DEPTH(10)，每层 180x180，下标 = y * 180 + x
"""
from __future__ import annotations

import fnmatch
import gzip
import hashlib
import json
import math
import os
import time

OMT_TILES = 24
SUBMAP_TILES = 12
OVERMAP_SIZE = 180
OVERMAP_DEPTH = 10
OVERMAP_LAYERS = 1 + OVERMAP_DEPTH + 10

INDEX_VERSION = 1

KIND_KEYS = {"terrain": "t", "furniture": "f", "item": "i"}
KIND_LABELS = {"terrain": "地形", "furniture": "家具", "item": "物品", "vehicle": "载具"}

DIRS = ["东", "东南", "南", "西南", "西", "西北", "北", "东北"]


# ------------------------------------------------------------------ 基础工具

def maps_dir(world_path: str) -> str:
    return os.path.join(world_path, "maps")


def omt_key(ox: int, oy: int, z: int) -> str:
    return "%d,%d,%d" % (ox, oy, z)


def parse_omt_key(key: str):
    a, b, c = key.split(",")
    return int(a), int(b), int(c)


def tile_to_omt(tx: int, ty: int):
    return tx // OMT_TILES, ty // OMT_TILES


def expand_rle(seq, total: int):
    """terrain 的 RLE：元素是 "id" 或 ["id", count]。"""
    out = []
    for item in seq or []:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, list) and item:
            name = item[0]
            count = int(item[1]) if len(item) > 1 else 1
            out.extend([name] * count)
    if len(out) < total:
        out.extend([""] * (total - len(out)))
    return out[:total]


def distance_dir(px: int, py: int, tx: int, ty: int):
    """返回 (切比雪夫距离, 八方向中文)。"""
    dx, dy = tx - px, ty - py
    dist = max(abs(dx), abs(dy))
    if dist == 0:
        return 0, "此处"
    angle = (math.degrees(math.atan2(-dy, dx)) + 360) % 360
    idx = int((angle + 22.5) // 45) % 8
    return dist, DIRS[idx]


def human_distance(tiles: int) -> str:
    if tiles < 1000:
        return "%d 格" % tiles
    return "%.1f km" % (tiles / 1000.0)


def cache_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME")
    if not base:
        import tempfile
        base = os.path.join(tempfile.gettempdir(), "CDDA_Save_Viewer")
    else:
        base = os.path.join(base, "CDDA_Save_Viewer")
    path = os.path.join(base, "cache")
    os.makedirs(path, exist_ok=True)
    return path


def _safe_name(name: str) -> str:
    keep = [c if (c.isalnum() or c in "-_." ) else "_" for c in name]
    return "".join(keep)[:60] or "world"


def fingerprint(world_path: str) -> str:
    """maps 目录的廉价指纹：文件数 + 总字节 + 最新 mtime。"""
    root = maps_dir(world_path)
    count = 0
    size = 0
    latest = 0.0
    if not os.path.isdir(root):
        return "empty"
    stack = [root]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.name.endswith(".map"):
                        st = e.stat()
                        count += 1
                        size += st.st_size
                        latest = max(latest, st.st_mtime)
        except OSError:
            continue
    return "%d-%d-%d" % (count, size, int(latest))


def iter_map_files(world_path: str):
    root = maps_dir(world_path)
    if not os.path.isdir(root):
        return
    stack = [root]
    files = []
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.name.endswith(".map"):
                        files.append(e.path)
        except OSError:
            continue
    files.sort()
    yield from files


def read_json_file(path: str):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        first = fh.readline()
        body = fh.read()
    return json.loads(body if first.lstrip().startswith("#") else first + body)


# ------------------------------------------------------------------ 建索引

def _item_ids(stack) -> list:
    """submap.items 是扁平三元组 [i, j, [item, ...]]，item 可能是 str / dict / [item, count]。"""
    out = []
    for entry in stack or []:
        if isinstance(entry, str):
            out.append(entry)
        elif isinstance(entry, dict):
            iid = entry.get("typeid") or entry.get("id")
            if iid:
                out.append(str(iid))
        elif isinstance(entry, list) and entry:
            # [item, count] 包装
            inner = entry[0]
            if isinstance(inner, str):
                out.append(inner)
            elif isinstance(inner, dict):
                iid = inner.get("typeid") or inner.get("id")
                if iid:
                    out.append(str(iid))
    return out


def build_index(world_path: str, world_name: str = "", progress=None,
                should_cancel=None) -> dict:
    """扫描全部 .map。progress(done, total, message) -> None；should_cancel() -> bool。"""
    files = list(iter_map_files(world_path))
    total = len(files) or 1
    counts: dict[str, dict] = {}
    vehicles = []
    paths: dict[str, str] = {}
    tiles_total = 0

    for done, path in enumerate(files, 1):
        if should_cancel and should_cancel():
            raise InterruptedError("索引构建已取消")
        try:
            data = read_json_file(path)
        except Exception:
            continue
        rel = os.path.relpath(path, maps_dir(world_path)).replace("\\", "/")
        for sm in data if isinstance(data, list) else []:
            if not isinstance(sm, dict):
                continue
            coords = sm.get("coordinates") or []
            if len(coords) < 3:
                continue
            sx, sy, sz = int(coords[0]), int(coords[1]), int(coords[2])
            ox, oy = sx // 2, sy // 2
            key = omt_key(ox, oy, sz)
            paths.setdefault(key, rel)
            bucket = counts.get(key)
            if bucket is None:
                bucket = counts[key] = {"t": {}, "f": {}, "i": {}}

            ter = expand_rle(sm.get("terrain"), SUBMAP_TILES * SUBMAP_TILES)
            tiles_total += len(ter)
            for tid in ter:
                if tid:
                    bucket["t"][tid] = bucket["t"].get(tid, 0) + 1

            for f in sm.get("furniture") or []:
                if isinstance(f, list) and len(f) >= 3:
                    fid = str(f[2])
                    bucket["f"][fid] = bucket["f"].get(fid, 0) + 1

            items = sm.get("items") or []
            for i in range(0, len(items) - 2, 3):
                stack = items[i + 2]
                if isinstance(stack, list):
                    for iid in _item_ids(stack):
                        bucket["i"][iid] = bucket["i"].get(iid, 0) + 1

            for v in sm.get("vehicles") or []:
                if not isinstance(v, dict):
                    continue
                vx = sx * SUBMAP_TILES + int(v.get("posx") or 0)
                vy = sy * SUBMAP_TILES + int(v.get("posy") or 0)
                vehicles.append({
                    "x": vx, "y": vy, "z": sz,
                    "type": str(v.get("type") or ""),
                    "name": v.get("name") or "",
                    "parts": len(v.get("parts") or []),
                    "damaged": v.get("damaged") if isinstance(v.get("damaged"), int) else None,
                })
        if progress and (done % 200 == 0 or done == total):
            progress(done, total, "解析 %s" % os.path.basename(path))

    totals = {"t": {}, "f": {}, "i": {}}
    for bucket in counts.values():
        for k in totals:
            for iid, n in bucket[k].items():
                totals[k][iid] = totals[k].get(iid, 0) + n

    if progress:
        progress(total, total, "汇总完成")

    return {
        "version": INDEX_VERSION,
        "world": world_name,
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "fingerprint": fingerprint(world_path),
        "files": len(files),
        "tiles": tiles_total,
        "counts": counts,
        "totals": totals,
        "vehicles": vehicles,
        "paths": paths,
    }


def index_cache_path(world_path: str, world_name: str) -> str:
    name = "%s_%s.json.gz" % (_safe_name(world_name or os.path.basename(world_path)),
                              fingerprint(world_path).replace("-", ""))
    return os.path.join(cache_dir(), name)


def load_index(world_path: str, world_name: str = "", progress=None,
               should_cancel=None, refresh: bool = False) -> dict:
    path = index_cache_path(world_path, world_name)
    if not refresh and os.path.isfile(path):
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("version") == INDEX_VERSION:
                data["cached"] = True
                return data
        except Exception:
            pass
    data = build_index(world_path, world_name, progress, should_cancel)
    try:
        tmp = path + ".tmp"
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as fh:
            json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
        data["cache_path"] = path
    except OSError:
        pass
    data["cached"] = False
    return data


def clear_cache(world_path: str, world_name: str = "") -> bool:
    path = index_cache_path(world_path, world_name)
    try:
        os.remove(path)
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ 检索

def match_text(query: str, *texts: str) -> bool:
    """支持 * ? 通配符，否则子串匹配（大小写不敏感）。"""
    q = (query or "").strip().lower()
    if not q:
        return True
    glob = any(ch in q for ch in "*?")
    for t in texts:
        if not t:
            continue
        low = str(t).lower()
        if glob:
            if fnmatch.fnmatchcase(low, q):
                return True
        elif q in low:
            return True
    return False


def id_display_names(index: dict, kind: str, names: dict) -> dict:
    """把索引里出现过的 id 映射到「可读名字」（names 由调用方提供 id→名字）。"""
    key = KIND_KEYS.get(kind)
    if not key:
        return {}
    return {iid: names.get(iid) or "" for iid in index["totals"][key]}


def search_groups(index: dict, kind: str, query: str, names=None,
                  limit: int = 400) -> list[dict]:
    """只按总量扫描（很快），返回 [{kind,id,name,total}]；具体位置用 spots_for() 懒加载。"""
    names = names or {}
    kinds = [k for k in KIND_KEYS if kind in (None, "", "all") or k == kind]
    with_vehicles = kind in (None, "", "all", "vehicle")
    out = []
    for k in kinds:
        key = KIND_KEYS[k]
        for iid, total in index["totals"][key].items():
            label = names.get(iid) or ""
            if match_text(query, iid, label):
                out.append({"kind": k, "id": iid, "name": label or iid, "total": total})
    if with_vehicles:
        groups: dict[str, dict] = {}
        for v in index.get("vehicles") or []:
            vtype = v.get("type") or ""
            label = v.get("name") or vtype
            if not match_text(query, vtype, label):
                continue
            g = groups.setdefault(vtype, {"kind": "vehicle", "id": vtype,
                                          "name": label, "total": 0})
            g["total"] += 1
        out.extend(groups.values())
    out.sort(key=lambda r: (-r["total"], r["kind"]))
    return out[:limit]


def spots_for(index: dict, kind: str, iid: str, player=None,
              limit: int = 400) -> list[dict]:
    """某个 id 的具体位置。地形/家具/物品按 OMT 聚合，载具按实例。"""
    spots = []
    if kind == "vehicle":
        for v in index.get("vehicles") or []:
            if (v.get("type") or "") != iid:
                continue
            ox, oy = tile_to_omt(v.get("x", 0), v.get("y", 0))
            spot = {"ox": ox, "oy": oy, "z": v.get("z", 0), "count": 1,
                    "tx": v.get("x"), "ty": v.get("y"),
                    "omt": omt_key(ox, oy, v.get("z", 0)),
                    "parts": v.get("parts")}
            if player:
                dist, dirn = distance_dir(player[0], player[1], v.get("x", 0), v.get("y", 0))
                spot.update({"dist": dist, "dir": dirn, "dz": spot["z"] - player[2]})
            spots.append(spot)
        spots.sort(key=lambda s: s.get("dist", 0))
        return spots[:limit]

    key = KIND_KEYS.get(kind)
    if not key:
        return []
    for omt, bucket in index["counts"].items():
        n = bucket[key].get(iid)
        if not n:
            continue
        ox, oy, z = parse_omt_key(omt)
        spot = {"omt": omt, "ox": ox, "oy": oy, "z": z, "count": n}
        if player:
            px_omt, py_omt = tile_to_omt(player[0], player[1])
            dist, dirn = distance_dir(px_omt, py_omt, ox, oy)
            # 统一换算成 tile 距离，界面上才能和载具共用「格 / km」显示
            spot.update({"dist": dist * OMT_TILES, "dir": dirn, "dz": z - player[2]})
        spots.append(spot)
    spots.sort(key=lambda e: (-e["count"], e.get("dist", 0)))
    return spots[:limit]


# ------------------------------------------------------------------ 读单个 OMT

def read_omt(world_path: str, index: dict, ox: int, oy: int, z: int) -> dict:
    """返回 {(tx,ty): {"t":地形,"f":家具,"i":{物品:数量},"tr":陷阱}}，绝对 tile 坐标。"""
    rel = (index.get("paths") or {}).get(omt_key(ox, oy, z))
    if not rel:
        return {}
    path = os.path.join(maps_dir(world_path), rel.replace("/", os.sep))
    try:
        data = read_json_file(path)
    except Exception:
        return {}
    tiles: dict[tuple, dict] = {}
    for sm in data if isinstance(data, list) else []:
        if not isinstance(sm, dict):
            continue
        coords = sm.get("coordinates") or []
        if len(coords) < 3 or int(coords[2]) != z:
            continue
        sx, sy = int(coords[0]), int(coords[1])
        bx, by = sx * SUBMAP_TILES, sy * SUBMAP_TILES
        ter = expand_rle(sm.get("terrain"), SUBMAP_TILES * SUBMAP_TILES)
        for i, tid in enumerate(ter):
            if not tid:
                continue
            tiles[(bx + i % SUBMAP_TILES, by + i // SUBMAP_TILES)] = {"t": tid}
        for f in sm.get("furniture") or []:
            if isinstance(f, list) and len(f) >= 3:
                t = tiles.setdefault((bx + int(f[0]), by + int(f[1])), {})
                t["f"] = str(f[2])
        for t in sm.get("traps") or []:
            if isinstance(t, list) and len(t) >= 3:
                tiles.setdefault((bx + int(t[0]), by + int(t[1])), {})["tr"] = str(t[2])
        items = sm.get("items") or []
        for i in range(0, len(items) - 2, 3):
            x, y, stack = items[i], items[i + 1], items[i + 2]
            if not isinstance(stack, list):
                continue
            cell = tiles.setdefault((bx + int(x), by + int(y)), {})
            bag = cell.setdefault("i", {})
            for iid in _item_ids(stack):
                bag[iid] = bag.get(iid, 0) + 1
        for v in sm.get("vehicles") or []:
            if not isinstance(v, dict):
                continue
            vx = bx + int(v.get("posx") or 0)
            vy = by + int(v.get("posy") or 0)
            tiles.setdefault((vx, vy), {})["v"] = {
                "type": str(v.get("type") or ""),
                "name": v.get("name") or "",
                "parts": len(v.get("parts") or []),
                "face": v.get("faceDir"),
                "velocity": v.get("velocity"),
                "engine_on": v.get("engine_on"),
            }
    return tiles


def overmap_coords(ox: int, oy: int):
    return ox // OVERMAP_SIZE, oy // OVERMAP_SIZE


def read_overmap(world_path: str, ox: int, oy: int) -> dict:
    """读取包含该 OMT 的 overmap 文件，展开所有层的 RLE。"""
    omx, omy = overmap_coords(ox, oy)
    path = os.path.join(world_path, "o.%d.%d" % (omx, omy))
    if not os.path.isfile(path):
        return {}
    try:
        data = read_json_file(path)
    except Exception:
        return {}
    layers = []
    for layer in data.get("layers") or []:
        cells = expand_rle(layer, OVERMAP_SIZE * OVERMAP_SIZE)
        layers.append(cells)
    return {
        "om": (omx, omy),
        "origin": (omx * OVERMAP_SIZE, omy * OVERMAP_SIZE),
        "layers": layers,
        "cities": data.get("cities") or [],
    }
