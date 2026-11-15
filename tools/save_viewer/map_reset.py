# -*- coding: utf-8 -*-
"""地块重置：把一个已探索的 OMT 还原成「未探索」，让游戏重新 mapgen 生成。

原理（已在 src/ 里核对过）：
  * map.cpp:8798-8826  ``map::loadn`` 找不到 submap 时打印 "Missing mapbuffer data.
    Regenerating." 并调用 ``tmp_map.generate(OMT 对齐坐标, calendar::turn)``。
  * mapbuffer.cpp:257-291  四边形文件不存在 → ``unserialize_submaps`` 返回 nullptr。
  * mapbuffer.cpp:36-48    一个 ``<omt.x>.<omt.y>.<omt.z>.map`` 恰好覆盖一个 OMT 的一层。

所以要「重新刷新」只要删掉那个 .map 文件；「转为未探索」还要清三处记录：
  * ``<角色>.seen.<omx>.<omy>``  大地图 visible / explored / notes / extras
  * ``<角色>.mm1/<rx>.<ry>.<z>.mmr``  玩家记忆地图（8x8 submap = 4x4 OMT 一块）
  * 同一 seen 文件里的 notes（地图标记）

本模块只动这三类文件，全部先备份到 ``<存档>/_reset_backup/<时间戳>/``，可一键还原。
"""

import datetime as dt
import json
import os
import shutil
import subprocess

import map_index as X
import save_model as M

OMT_TILES = X.OMT_TILES          # 24
SM_PER_OMT = 2                   # 一个 OMT = 2x2 submap
SEEN_SIZE = X.OVERMAP_SIZE       # 180
OM_DEPTH = X.OVERMAP_DEPTH       # 10
OM_LAYERS = X.OVERMAP_LAYERS     # 21
MM_REG = 8                       # src/game_constants.h: MM_REG_SIZE

BACKUP_DIR = "_reset_backup"

# 检查等级
BLOCK, WARN, OK = "block", "warn", "ok"


# --------------------------------------------------------------------------- 路径

def seg_dir(world_path: str, ox: int, oy: int, z: int) -> str:
    return os.path.join(X.maps_dir(world_path), "%d.%d.%d" % (ox // 32, oy // 32, z))


def quad_path(world_path: str, ox: int, oy: int, z: int) -> str:
    return os.path.join(seg_dir(world_path, ox, oy, z), "%d.%d.%d.map" % (ox, oy, z))


def quads(world_path: str, ox: int, oy: int, zs=None) -> list[dict]:
    """列出该 OMT 各层已存在的 .map（zs 为空则扫 -10..10）。"""
    out = []
    for z in (zs if zs is not None else range(-OM_DEPTH, OM_DEPTH + 1)):
        p = quad_path(world_path, ox, oy, z)
        if os.path.isfile(p):
            out.append({"z": z, "path": p, "size": os.path.getsize(p)})
    return out


def seen_paths(world_path: str, ox: int, oy: int) -> list[str]:
    """所有角色的 ``*.seen.<omx>.<omy>``（地形是共享的，知识按角色分开存）。"""
    omx, omy = X.overmap_coords(ox, oy)
    suffix = ".seen.%d.%d" % (omx, omy)
    out = []
    try:
        for name in os.listdir(world_path):
            if name.endswith(suffix) and os.path.isfile(os.path.join(world_path, name)):
                out.append(os.path.join(world_path, name))
    except OSError:
        pass
    return sorted(out)


def mmr_paths(world_path: str, ox: int, oy: int, z: int) -> list[str]:
    """所有角色的 ``*.mm1/<rx>.<ry>.<z>.mmr``。"""
    smx, smy = ox * SM_PER_OMT, oy * SM_PER_OMT
    fname = "%d.%d.%d.mmr" % (smx // MM_REG, smy // MM_REG, z)
    out = []
    try:
        for name in os.listdir(world_path):
            if not name.endswith(".mm1"):
                continue
            p = os.path.join(world_path, name, fname)
            if os.path.isfile(p):
                out.append(p)
    except OSError:
        pass
    return sorted(out)


def mmr_slots(ox: int, oy: int) -> list[int]:
    """该 OMT 的 4 个 submap 在 .mmr 数组里的下标（序列化顺序 y 外层 x 内层）。"""
    smx, smy = ox * SM_PER_OMT, oy * SM_PER_OMT
    return [((smy + dy) % MM_REG) * MM_REG + ((smx + dx) % MM_REG)
            for dy in (0, 1) for dx in (0, 1)]


def seen_index(ox: int, oy: int) -> int:
    omx, omy = X.overmap_coords(ox, oy)
    lx, ly = ox - omx * SEEN_SIZE, oy - omy * SEEN_SIZE
    if not (0 <= lx < SEEN_SIZE and 0 <= ly < SEEN_SIZE):
        raise ValueError("OMT (%d,%d) 落在大地图范围外" % (ox, oy))
    return ly * SEEN_SIZE + lx


# --------------------------------------------------------------------------- RLE

def rle_decode(seq) -> list:
    out = []
    for pair in seq or []:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            raise ValueError("RLE 片段格式异常: %r" % (pair,))
        out.extend([pair[0]] * int(pair[1]))
    return out


def rle_encode(arr) -> list:
    if not arr:
        return []
    out, last, n = [], arr[0], 1
    for v in arr[1:]:
        if v == last:
            n += 1
        else:
            out.append([last, n])
            last, n = v, 1
    out.append([last, n])
    return out


# --------------------------------------------------------------------------- 读文件

def _read_head(path: str):
    """返回 (首行, 解析后的 JSON)。首行是 ``# version NN`` 之类的注释。"""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        first = fh.readline()
        body = fh.read()
    if first.lstrip().startswith("#"):
        return first.rstrip("\r\n"), json.loads(body)
    return None, json.loads(first + body)


def _write_head(path: str, head, data) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        if head:
            fh.write(head + "\n")
        fh.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    json.loads(open(tmp, encoding="utf-8").read().split("\n", 1)[-1])
    os.replace(tmp, path)


# --------------------------------------------------------------------------- 单个 quad 的内容统计

def scan_quad(path: str) -> dict:
    """统计一个 .map 里的「产物」：物品、家具、陷阱、场域、载具。"""
    subs = X.read_json_file(path)
    if not isinstance(subs, list):
        return {"items": 0, "item_kinds": 0, "furniture": 0, "traps": 0,
                "fields": 0, "vehicles": [], "submaps": 0}
    items, kinds, furn, traps, fields = 0, {}, 0, 0, 0
    vehicles = []
    for sm in subs:
        if not isinstance(sm, dict):
            continue
        flat = sm.get("items") or []
        for i in range(0, len(flat) - 2, 3):
            for iid in X._item_ids(flat[i + 2]):
                items += 1
                kinds[iid] = kinds.get(iid, 0) + 1
        for entry in sm.get("furniture") or []:
            if isinstance(entry, list) and len(entry) >= 2:
                furn += int(entry[1])
        for entry in sm.get("traps") or []:
            if isinstance(entry, list) and len(entry) >= 2:
                traps += int(entry[1])
        for entry in sm.get("fields") or []:
            if isinstance(entry, list) and len(entry) >= 3:
                fields += 1
        for veh in sm.get("vehicles") or []:
            if isinstance(veh, dict):
                vehicles.append({"name": veh.get("name") or veh.get("type") or "?",
                                 "type": veh.get("type") or "",
                                 "tracking": bool(veh.get("tracking_on"))})
    return {"items": items, "item_kinds": len(kinds), "furniture": furn,
            "traps": traps, "fields": fields, "vehicles": vehicles,
            "submaps": len(subs), "top_items": sorted(kinds.items(), key=lambda kv: -kv[1])[:8]}


# --------------------------------------------------------------------------- 大地图 / NPC 信息（读 o 文件）

_OM_CACHE: dict = {}


def read_overmap_raw(world_path: str, ox: int, oy: int) -> dict | None:
    omx, omy = X.overmap_coords(ox, oy)
    key = (world_path, omx, omy)
    if key in _OM_CACHE:
        return _OM_CACHE[key]
    path = os.path.join(world_path, "o.%d.%d" % (omx, omy))
    if not os.path.isfile(path):
        _OM_CACHE[key] = None
        return None
    try:
        _, data = _read_head(path)
    except (OSError, ValueError):
        data = None
    _OM_CACHE[key] = data
    return data


def forget_overmap(world_path: str) -> None:
    for key in [k for k in _OM_CACHE if k[0] == world_path]:
        _OM_CACHE.pop(key, None)


def omt_facts(world_path: str, ox: int, oy: int, z: int) -> dict:
    """从 o 文件里捞出与该 OMT 相关的记录：地块类型、NPC、怪物、追踪载具、改造痕迹。"""
    omx, omy = X.overmap_coords(ox, oy)
    facts = {"oter": "", "oter_name": "", "npcs": [], "monsters": 0,
             "tracked": [], "predecessors": [], "mapgen_args": 0, "has_om": False}
    data = read_overmap_raw(world_path, ox, oy)
    if not data:
        return facts
    facts["has_om"] = True
    lx, ly = ox - omx * SEEN_SIZE, oy - omy * SEEN_SIZE
    layer_idx = z + OM_DEPTH
    layers = data.get("layers") or []
    if 0 <= layer_idx < len(layers) and 0 <= lx < SEEN_SIZE and 0 <= ly < SEEN_SIZE:
        cells = X.expand_rle(layers[layer_idx], SEEN_SIZE * SEEN_SIZE)
        if len(cells) > ly * SEEN_SIZE + lx:
            facts["oter"] = cells[ly * SEEN_SIZE + lx] or ""
    if facts["oter"]:
        try:
            facts["oter_name"] = M.oter_style(facts["oter"])[2] or facts["oter"]
        except Exception:
            facts["oter_name"] = facts["oter"]

    # NPC：location 是绝对地图格坐标
    x0, y0 = ox * OMT_TILES, oy * OMT_TILES
    for npc in data.get("npcs") or []:
        loc = npc.get("location")
        if not isinstance(loc, list) or len(loc) < 3:
            continue
        if (x0 <= loc[0] < x0 + OMT_TILES and y0 <= loc[1] < y0 + OMT_TILES
                and int(loc[2]) == z):
            facts["npcs"].append({"name": npc.get("name") or "?",
                                  "id": npc.get("id"),
                                  "pos": [int(loc[0]), int(loc[1]), int(loc[2])]})

    # 怪物：monster_map 是 [loc, monster, loc, monster, ...]，loc 为准 submap 坐标
    mm = data.get("monster_map") or []
    sx0, sy0 = ox * SM_PER_OMT, oy * SM_PER_OMT
    for i in range(0, len(mm) - 1, 2):
        loc = mm[i]
        if not isinstance(loc, list) or len(loc) < 3:
            continue
        if sx0 <= int(loc[0]) < sx0 + SM_PER_OMT and sy0 <= int(loc[1]) < sy0 + SM_PER_OMT \
                and int(loc[2]) == z:
            facts["monsters"] += 1

    # 追踪载具（OMT 坐标）
    for tv in data.get("tracked_vehicles") or []:
        if not isinstance(tv, dict):
            continue
        if int(tv.get("x", -99999)) == ox and int(tv.get("y", -99999)) == oy:
            facts["tracked"].append(tv.get("name") or tv.get("type") or "?")

    # 被 mapgen_update 改造过 / 有前置地形记录
    for item in data.get("predecessors") or []:
        if isinstance(item, list) and len(item) >= 2 and isinstance(item[0], list):
            p = item[0]
            if len(p) >= 3 and int(p[0]) == ox and int(p[1]) == oy and int(p[2]) == z:
                facts["predecessors"].append(item[1])
    for item in data.get("mapgen_arg_index") or []:
        if isinstance(item, list) and len(item) >= 2 and isinstance(item[0], list):
            p = item[0]
            if len(p) >= 3 and int(p[0]) == ox and int(p[1]) == oy and int(p[2]) == z:
                facts["mapgen_args"] += 1
    return facts


# --------------------------------------------------------------------------- 进程检查

def game_running() -> list[str]:
    """返回正在运行的游戏进程名。查不到就当没运行（不阻塞用户）。"""
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=8,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in (out.stdout or "").splitlines():
        name = line.split(",")[0].strip().strip('"').lower()
        if name.startswith("cataclysm") and name.endswith(".exe"):
            found.append(name)
    return sorted(set(found))


# --------------------------------------------------------------------------- 体检

def survey(world_path: str, ox: int, oy: int, z: int, data: dict | None = None) -> dict:
    """给出该 OMT 的重置前体检报告（只读，不改任何文件）。"""
    data = data or {}
    facts = omt_facts(world_path, ox, oy, z)
    layers = []
    for q in quads(world_path, ox, oy):
        info = scan_quad(q["path"])
        info["z"] = q["z"]
        info["size"] = q["size"]
        layers.append(info)

    tot = {"items": sum(l["items"] for l in layers),
           "furniture": sum(l["furniture"] for l in layers),
           "traps": sum(l["traps"] for l in layers),
           "vehicles": sum(len(l["vehicles"]) for l in layers),
           "submaps": sum(l["submaps"] for l in layers)}

    seen = seen_paths(world_path, ox, oy)
    mmrs = mmr_paths(world_path, ox, oy, z)
    seen_state = []
    for p in seen:
        try:
            _, d = _read_head(p)
            cells = rle_decode((d.get("visible") or [[]])[min(OM_LAYERS - 1, z + OM_DEPTH)])
            idx = seen_index(ox, oy)
            seen_state.append({"file": os.path.basename(p),
                               "visible": bool(cells[idx]) if idx < len(cells) else False,
                               "notes": sum(1 for layer in d.get("notes") or []
                                            for n in layer
                                            if isinstance(n, list) and len(n) >= 2
                                            and int(n[0]) == ox and int(n[1]) == oy)})
        except (OSError, ValueError, IndexError):
            seen_state.append({"file": os.path.basename(p), "visible": None, "notes": 0})

    # 冲突检查
    checks = []
    running = game_running()
    if running:
        checks.append({"level": BLOCK, "text": "游戏正在运行（%s），退出存档会用内存数据覆盖这里的改动"
                                               % "、".join(running)})
    else:
        checks.append({"level": OK, "text": "游戏未运行"})

    camps = [c for c in (data.get("camps") or [])
             if len(c.get("pos") or []) >= 3
             and int(c["pos"][0]) == ox and int(c["pos"][1]) == oy and int(c["pos"][2]) == z]
    if camps:
        checks.append({"level": BLOCK, "text": "这里有营地「%s」：建筑、储物、床位会随地块一起消失，"
                                               "但营地登记仍在 → 营地会变残废"
                                               % "、".join(c.get("name") or "?" for c in camps)})
    player = player_tile(data)
    if player and (player[0] // OMT_TILES, player[1] // OMT_TILES, player[2]) == (ox, oy, z):
        checks.append({"level": BLOCK, "text": "玩家存档位置就在这个地块（%d, %d, %d）："
                                               "重建后可能卡在墙里或掉层，请先在游戏里走开"
                                               % tuple(player)})
    if facts["npcs"]:
        checks.append({"level": WARN, "text": "这里有 %d 个 NPC（%s）：地形重建后可能卡墙"
                                              % (len(facts["npcs"]),
                                                 "、".join(n["name"] for n in facts["npcs"][:4]))})
    if tot["vehicles"]:
        names = [v["name"] for l in layers for v in l["vehicles"]]
        checks.append({"level": WARN, "text": "地块里有 %d 辆载具（%s），会一起消失"
                                              % (len(names), "、".join(names[:4]))})
    if facts["tracked"]:
        checks.append({"level": WARN, "text": "追踪列表里有 %d 辆车停在这里（%s）：车会没了，"
                                              "大地图上可能留下幽灵标记"
                                              % (len(facts["tracked"]), "、".join(facts["tracked"][:3]))})
    if facts["predecessors"]:
        checks.append({"level": WARN, "text": "这个地块被改造过（原为 %s）：重建会回到原始形态"
                                              % "、".join(facts["predecessors"][:2])})
    if facts["mapgen_args"]:
        checks.append({"level": WARN, "text": "地块带着 mapgen 参数记录（事件改造痕迹），重建后可能对不上"})
    if not layers:
        checks.append({"level": WARN, "text": "这个地块没有存档地图文件（未探索或均匀地形），"
                                              "没有可清除的内容"})
    else:
        checks.append({"level": OK, "text": "共 %d 层地图、%d 个 submap、%d 件物品、%d 处家具"
                                            % (len(layers), tot["submaps"], tot["items"],
                                               tot["furniture"])})
    if not seen:
        checks.append({"level": OK, "text": "没有大地图可见记录（本来就是未探索）"})

    return {
        "omt": [ox, oy, z],
        "oter": facts["oter"],
        "oter_name": facts["oter_name"],
        "has_map": bool(layers),
        "layers": layers,
        "totals": tot,
        "seen": seen_state,
        "mmr": [os.path.basename(p) for p in mmrs],
        "npcs": facts["npcs"],
        "monsters": facts["monsters"],
        "tracked": facts["tracked"],
        "checks": checks,
        "flags": {"game_running": bool(running), "camp": bool(camps),
                  "player_here": bool(player and (player[0] // OMT_TILES,
                                                  player[1] // OMT_TILES,
                                                  player[2]) == (ox, oy, z))},
        "blocked": any(c["level"] == BLOCK for c in checks),
        "warned": any(c["level"] == WARN for c in checks),
        "z_levels": [l["z"] for l in layers] or [z],
    }


def player_tile(data: dict):
    """从 world 数据里取玩家所在格（save_model 里叫 char['location']）。"""
    char = data.get("char") or {}
    for key in ("location", "pos", "player_pos"):
        pos = char.get(key) or data.get(key)
        if isinstance(pos, (list, tuple)) and len(pos) >= 3:
            try:
                return (int(pos[0]), int(pos[1]), int(pos[2]))
            except (TypeError, ValueError):
                continue
    return None


# --------------------------------------------------------------------------- 备份

def backup_root(world_path: str) -> str:
    return os.path.join(world_path, BACKUP_DIR)


def list_backups(world_path: str) -> list[dict]:
    root = backup_root(world_path)
    out = []
    if not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root), reverse=True):
        manifest = os.path.join(root, name, "manifest.json")
        if not os.path.isfile(manifest):
            continue
        try:
            with open(manifest, encoding="utf-8") as fh:
                info = json.load(fh)
        except (OSError, ValueError):
            continue
        info["stamp"] = name
        info["dir"] = os.path.join(root, name)
        out.append(info)
    return out


def _copy_into(src: str, dst_dir: str, rel: str) -> str:
    dst = os.path.join(dst_dir, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    return dst


# --------------------------------------------------------------------------- 执行

def reset(world_path: str, ox: int, oy: int, z: int, *,
          clear_content: bool = True, clear_seen: bool = True,
          clear_memory: bool = True, zs=None, data: dict | None = None,
          force: bool = False) -> dict:
    """执行地块重置。返回 {ok, stamp, backup_dir, removed, seen, mmr, warnings}。"""
    info = survey(world_path, ox, oy, z, data)
    flags = info.get("flags") or {}
    if not force:
        if flags.get("game_running"):
            raise ValueError("游戏正在运行，请先完全退出游戏")
        if clear_content and flags.get("camp"):
            raise ValueError("这个地块有营地，不能清除内容（会留下一个残废营地）")
        if clear_content and flags.get("player_here"):
            raise ValueError("玩家就在这个地块，先在游戏里走开再试")

    levels = list(zs) if zs else [l["z"] for l in info["layers"]] or [z]
    targets = [q for q in quads(world_path, ox, oy, levels)] if clear_content else []
    seen = seen_paths(world_path, ox, oy) if clear_seen else []
    mmrs = []
    if clear_memory:
        for lv in levels:
            mmrs.extend(mmr_paths(world_path, ox, oy, lv))

    if not targets and not seen and not mmrs:
        raise ValueError("这个地块没有任何可清除的内容")

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    bdir = os.path.join(backup_root(world_path), stamp)
    os.makedirs(bdir, exist_ok=True)

    manifest = {
        "stamp": stamp, "world": os.path.basename(world_path.rstrip("\\/")),
        "omt": [ox, oy, z], "oter": info["oter"], "oter_name": info["oter_name"],
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "options": {"clear_content": clear_content, "clear_seen": clear_seen,
                    "clear_memory": clear_memory, "levels": levels},
        "quads": [], "seen": [], "mmr": [],
    }
    # 1) 备份
    for q in targets:
        rel = os.path.relpath(q["path"], world_path)
        _copy_into(q["path"], bdir, rel)
        manifest["quads"].append(rel)
    for p in seen:
        _copy_into(p, bdir, os.path.basename(p))
        manifest["seen"].append(os.path.basename(p))
    for p in mmrs:
        rel = os.path.relpath(p, world_path)
        _copy_into(p, bdir, rel)
        manifest["mmr"].append(rel)

    warnings = []
    done = {"quads": [], "seen": [], "mmr": []}
    try:
        # 2) 删地块内容 → 游戏下次 loadn 重新生成
        for q in targets:
            os.remove(q["path"])
            done["quads"].append(os.path.relpath(q["path"], world_path))

        # 3) 大地图 visible / explored / notes / extras
        idx = seen_index(ox, oy)
        layer_idx = z + OM_DEPTH
        for p in seen:
            try:
                head, d = _read_head(p)
            except (OSError, ValueError) as exc:
                warnings.append("%s 解析失败，跳过：%s" % (os.path.basename(p), exc))
                continue
            touched = 0
            for key in ("visible", "explored"):
                layers = d.get(key)
                if not isinstance(layers, list):
                    continue
                for li, seq in enumerate(layers):
                    try:
                        cells = rle_decode(seq)
                    except ValueError:
                        continue
                    if idx < len(cells) and cells[idx]:
                        cells[idx] = False
                        layers[li] = rle_encode(cells)
                        touched += 1
            for key in ("notes", "extras"):
                layers = d.get(key)
                if not isinstance(layers, list):
                    continue
                for li, items in enumerate(layers):
                    if not isinstance(items, list):
                        continue
                    kept = [e for e in items
                            if not (isinstance(e, list) and len(e) >= 2
                                    and int(e[0]) == ox and int(e[1]) == oy)]
                    if len(kept) != len(items):
                        layers[li] = kept
                        touched += 1
            if touched:
                _write_head(p, head, d)
                done["seen"].append(os.path.basename(p))

        # 4) 玩家记忆
        slots = mmr_slots(ox, oy)
        for p in mmrs:
            try:
                head, d = _read_head(p)
            except (OSError, ValueError) as exc:
                warnings.append("%s 解析失败，跳过：%s" % (os.path.basename(p), exc))
                continue
            if not isinstance(d, list):
                continue
            changed = False
            for i in slots:
                if i < len(d) and d[i] is not None:
                    d[i] = None
                    changed = True
            if changed:
                _write_head(p, head, d)
                done["mmr"].append(os.path.basename(p))

        # 5) 校验
        for q in targets:
            if os.path.exists(q["path"]):
                raise RuntimeError("删除失败：%s" % q["path"])
        for p in seen:
            if os.path.basename(p) in done["seen"]:
                _, d = _read_head(p)
                cells = rle_decode((d.get("visible") or [[]])[min(OM_LAYERS - 1, layer_idx)])
                if idx < len(cells) and cells[idx]:
                    raise RuntimeError("大地图标记没有清掉：%s" % os.path.basename(p))
        for p in mmrs:
            if os.path.basename(p) in done["mmr"]:
                _, d = _read_head(p)
                if any(d[i] is not None for i in slots if i < len(d)):
                    raise RuntimeError("玩家记忆没有清掉：%s" % os.path.basename(p))
    except Exception:
        # 回滚：把备份原样放回去
        try:
            restore_files(world_path, stamp)
        except Exception as exc:          # 回滚失败要说出来
            warnings.append("回滚失败，请手动用备份还原：%s" % exc)
        raise

    manifest["removed"] = done
    manifest["warnings"] = warnings
    with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)

    forget_overmap(world_path)
    return {"ok": True, "stamp": stamp, "backup_dir": bdir, "removed": done,
            "warnings": warnings, "survey": info}


def restore_files(world_path: str, stamp: str) -> dict:
    """把某次备份原样放回（不删备份目录）。"""
    bdir = os.path.join(backup_root(world_path), stamp)
    manifest = os.path.join(bdir, "manifest.json")
    if not os.path.isfile(manifest):
        raise ValueError("找不到备份清单：%s" % manifest)
    with open(manifest, encoding="utf-8") as fh:
        info = json.load(fh)
    restored = []
    for rel in (info.get("quads") or []) + (info.get("seen") or []) + (info.get("mmr") or []):
        src = os.path.join(bdir, rel)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(world_path, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        restored.append(rel)
    forget_overmap(world_path)
    return {"ok": True, "stamp": stamp, "restored": restored}


def restore(world_path: str, stamp: str) -> dict:
    """还原（restore_files 的别名，语义上表示用户主动还原）。"""
    return restore_files(world_path, stamp)


def delete_backup(world_path: str, stamp: str) -> None:
    if not stamp or os.path.basename(stamp) != stamp:
        raise ValueError("非法备份目录名")
    shutil.rmtree(os.path.join(backup_root(world_path), stamp), ignore_errors=True)
