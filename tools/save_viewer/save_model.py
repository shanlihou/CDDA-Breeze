#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CDDA-Breeze 存档数据层（纯 Python 标准库，无 GUI / 无 HTTP 依赖）。

职责：解析 master.gsav / o.* / *.sav，计算 NPC 态度与超期返回结算预测，
以及「字段级文本替换 + 自动备份」的安全写入。

被 app.py（PyQt5 桌面界面）引用；也可单独做脚本调用：
    python -c "import save_model as m; print(m.discover_worlds())"
"""
from __future__ import annotations

import base64
import datetime as dt
import glob
import json
import math
import os
import re
import shutil
import sys

DEFAULT_SAVE_ROOT = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
    "cataclysm-dda", "save",
)

# src/npc.h:92  npc_attitude 枚举
ATTITUDES = {
    0: ("NPCATT_NULL", "无感 / 忽略", "neutral"),
    1: ("NPCATT_TALK", "想交谈", "friendly"),
    2: ("NPCATT_LEGACY_1", "旧版值 1", "neutral"),
    3: ("NPCATT_FOLLOW", "跟随玩家", "friendly"),
    4: ("NPCATT_LEGACY_2", "旧版值 2", "neutral"),
    5: ("NPCATT_LEAD", "带路", "friendly"),
    6: ("NPCATT_WAIT", "原地等待", "friendly"),
    7: ("NPCATT_LEGACY_6", "旧版值 6", "neutral"),
    8: ("NPCATT_MUG", "打算抢劫", "hostile"),
    9: ("NPCATT_WAIT_FOR_LEAVE", "等你离开", "hostile"),
    10: ("NPCATT_KILL", "敌对 / 击杀", "hostile"),
    11: ("NPCATT_FLEE", "逃跑（弃用）", "fearful"),
    12: ("NPCATT_LEGACY_3", "旧版值 3", "neutral"),
    13: ("NPCATT_HEAL", "前来治疗", "friendly"),
    14: ("NPCATT_LEGACY_4", "旧版值 4", "neutral"),
    15: ("NPCATT_LEGACY_5", "旧版值 5", "neutral"),
    16: ("NPCATT_ACTIVITY", "执行任务", "neutral"),
    17: ("NPCATT_FLEE_TEMP", "暂时逃跑", "fearful"),
    18: ("NPCATT_RECOVER_GOODS", "追讨赃物", "hostile"),
}

# 走 basecamp::gathering_return -> finish_return(..., fixed_time=false, ...) 的任务。
# 这类任务超期会按「实际时长 - 预定时长」补扣营地粮食。src/faction_camp.cpp:3602,3643
GATHERING_MISSIONS = {
    "Camp_Gather_Materials", "Camp_Collect_Firewood", "Camp_Foraging",
    "Camp_Trapping", "Camp_Hunting", "Camp_Setup_Hide_Site",
    "Camp_Relay_Hide_Site", "Camp_Chop_Shop", "Camp_Plow", "Camp_Plant",
    "Camp_Harvest", "Camp_Scouting", "Camp_Survey_Expansion",
    "Camp_Cut_Logs", "Camp_Clearcut", "Camp_OM_Fortifications",
    "Camp_Recruiting", "Camp_Combat_Patrol", "Camp_Menial",
}

# 允许修改的派系字段（只限整数，避免误改结构）
FACTION_EDITABLE = (
    "likes_u", "respects_u", "trusts_u", "food_supply", "conquer_degree",
    "days_required_to_submit_resources", "today_contribution",
    "total_contribution", "size", "power", "wealth",
)

# 派系关系矩阵里的 7 个布尔 flag
RELATION_FLAGS = (
    "defends your space", "lets you in", "guard your stuff",
    "watch your back", "knows your voice", "share my stuff",
    "kill on sight",
)

MUTINY_THRESHOLD = -10          # npc.cpp:2726 guaranteed_hostile()
KCAL_PER_DAY = 2500             # faction_camp.cpp:5137 time_to_food()
SECONDS_PER_DAY = 86400         # calendar.h:201 time_duration 内部单位是秒

SAVE_ROOT = DEFAULT_SAVE_ROOT
_CACHE: dict[str, dict] = {}


# --------------------------------------------------------------------------- 基础读取

def set_save_root(path: str) -> None:
    global SAVE_ROOT
    SAVE_ROOT = os.path.abspath(path)
    _CACHE.clear()


def read_save_json(path: str):
    """CDDA 存档是「# version N」注释行 + JSON，解析时跳过首行。"""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        first = fh.readline()
        body = fh.read()
    return json.loads(body if first.lstrip().startswith("#") else first + body)


def read_raw(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        return fh.read()


def char_name_from_file(filename: str) -> str:
    """角色存档名是 base64(UTF-8 角色名)，形如 #5Lqo54m5...=.sav"""
    stem = filename[:-4] if filename.endswith(".sav") else filename
    if stem.startswith("#"):
        stem = stem[1:]
    try:
        return base64.b64decode(stem + "===").decode("utf-8")
    except Exception:
        return stem


def world_dir(name: str) -> str:
    # 防目录穿越：只允许 save root 的直接子目录
    if not name or name in (".", "..") or os.sep in name or "/" in name or "\\" in name:
        raise ValueError("非法世界名")
    path = os.path.join(SAVE_ROOT, name)
    if not os.path.isdir(path):
        raise ValueError("世界不存在: %s" % name)
    return path


def discover_worlds() -> list[dict]:
    out = []
    if not os.path.isdir(SAVE_ROOT):
        return out
    for name in sorted(os.listdir(SAVE_ROOT)):
        path = os.path.join(SAVE_ROOT, name)
        if not os.path.isdir(path):
            continue
        master = os.path.join(path, "master.gsav")
        if not os.path.isfile(master):
            continue
        chars = [f for f in os.listdir(path)
                 if f.endswith(".sav") and f != "master.gsav"]
        out.append({
            "name": name,
            "characters": [char_name_from_file(f) for f in chars],
            "overmaps": len(glob.glob(os.path.join(path, "o.*"))),
            "master_mtime": os.path.getmtime(master),
        })
    return out


def trunc_div(a: int, b: int) -> int:
    """C++ int/int 向零截断；Python 的 // 对负数向下取整，不能直接用于负数。"""
    if b == 0:
        return 0
    return int(a / b)


def attitude_info(value) -> dict:
    try:
        code = int(value)
    except (TypeError, ValueError):
        code = -1
    ident, label, group = ATTITUDES.get(code, ("UNKNOWN", "未知 %s" % value, "neutral"))
    return {"code": code, "id": ident, "label": label, "group": group}


def normalize_npc(raw: dict, om_file: str) -> dict:
    att = attitude_info(raw.get("attitude"))
    return {
        "id": raw.get("id"),
        "name": raw.get("name") or "",
        "play_name": raw.get("play_name") or "",
        "unique_id": raw.get("unique_id") or "",
        "myclass": raw.get("myclass") or "",
        "fac": raw.get("my_fac") or "",
        "attitude": att["code"],
        "attitude_id": att["id"],
        "attitude_label": att["label"],
        "attitude_group": att["group"],
        "om": os.path.basename(om_file),
        "assigned_camp": raw.get("assigned_camp") or None,
        "comp_mission_id": raw.get("comp_mission_id") or "",
        "comp_mission_role": raw.get("comp_mission_role") or "",
        "mission_start": raw.get("companion_mission_time"),
        "mission_ret": raw.get("companion_mission_time_ret"),
        "op_of_u": raw.get("op_of_u") or {},
        "known_to_u": raw.get("known_to_u"),
        "in_camp": bool(raw.get("assigned_camp")) or raw.get("comp_mission_role") == "FACTION_CAMP",
        "camp_name": "",
        "mission_days": None,
        "overdue_days": None,
        "reserve_hours": None,
        "fixed_time": None,
        "return_preview": None,
    }


def enrich_npc(rec: dict, now: int, followers: dict, camps: list[dict]) -> None:
    ms, mr = rec.get("mission_start"), rec.get("mission_ret")
    if not (isinstance(ms, int) and isinstance(mr, int) and ms > 0 and mr >= ms):
        return
    reserve = mr - ms
    overdue = max(0, now - mr)
    rec["mission_days"] = round((now - ms) / SECONDS_PER_DAY, 2)
    rec["overdue_days"] = round(overdue / SECONDS_PER_DAY, 2)
    rec["reserve_hours"] = round(reserve / 3600, 2)

    if rec["assigned_camp"]:
        pos = rec["assigned_camp"][:2]
        rec["camp_name"] = next((c["name"] for c in camps if c["pos"][:2] == pos), "")

    base = rec["comp_mission_id"].split("[")[0].split(" ")[0]
    non_fixed = base in GATHERING_MISSIONS
    rec["fixed_time"] = not non_fixed
    if not non_fixed or overdue <= 0:
        return

    # faction_camp.cpp:3431 need_food = time_to_food( mission_time - reserve_time )
    # time_to_food(work) = 2500 * to_hours<int>(work) / 24
    hours = trunc_div((now - ms) - reserve, 3600)
    need = trunc_div(KCAL_PER_DAY * hours, 24)
    if need <= 0:
        return
    fs = int(followers.get("food_supply") or 0)
    likes = int(followers.get("likes_u") or 0)
    after = fs - need
    # faction_camp.cpp:5118-5120
    d_like = trunc_div(after, 1250) if after < 0 else 0
    d_respect = trunc_div(after, 625) if after < 0 else 0
    likes_after = likes + d_like
    rec["return_preview"] = {
        "need_food": need,
        "food_after": after,
        "likes_delta": d_like,
        "respects_delta": d_respect,
        "likes_after": likes_after,
        "mutiny": likes_after < MUTINY_THRESHOLD,
        "safe_food": need + 1000,
        "note": "按非固定时长采集任务的 finish_return 公式估算",
    }


def relation_matrix(factions: list[dict]) -> dict[str, dict[str, dict]]:
    """返回 {源派系 id: {目标派系 id: flags dict}}，稀疏矩阵原样保留。"""
    return {f["id"]: (f.get("relations") or {}) for f in factions if isinstance(f, dict) and f.get("id")}


def build_world(name: str) -> dict:
    path = world_dir(name)
    master = read_save_json(os.path.join(path, "master.gsav"))
    factions = master.get("factions") or []
    followers = next((f for f in factions if f.get("id") == "your_followers"), {}) or {}

    chars = [f for f in os.listdir(path)
             if f.endswith(".sav") and f != "master.gsav"]
    char = {}
    char_data = {}
    game_start = 0
    if chars:
        chars.sort(key=lambda f: os.path.getmtime(os.path.join(path, f)), reverse=True)
        char_path = os.path.join(path, chars[0])
        char_data = read_save_json(char_path)
        turn = int(char_data.get("turn") or 0)
        game_start = int(char_data.get("game_start") or 0)
        char = {
            "file": chars[0],
            "name": (char_data.get("player") or {}).get("name") or char_name_from_file(chars[0]),
            "turn": turn,
            "game_start": game_start,
            "day": round((turn - game_start) / SECONDS_PER_DAY + 1, 1) if game_start else None,
            "season_index": int(char_data.get("initial_season") or 0),
            "location": (char_data.get("player") or {}).get("location")
                        or ([char_data.get("levx"), char_data.get("levy"),
                             char_data.get("levz")]
                            if char_data.get("levx") is not None else None),
        }
    else:
        turn = 0

    camps, npcs, errors = [], [], []
    for om_file in sorted(glob.glob(os.path.join(path, "o.*"))):
        if not os.path.isfile(om_file):
            continue
        try:
            om = read_save_json(om_file)
        except Exception as exc:
            errors.append("%s: %s" % (os.path.basename(om_file), exc))
            continue
        for c in om.get("camps") or []:
            camps.append({
                "name": c.get("name") or "",
                "pos": c.get("pos") or [],
                "om": os.path.basename(om_file),
                "dumping_spot": c.get("dumping_spot") or [],
                "expansions": len(c.get("expansions") or []),
                "hidden_missions": len(c.get("hidden_missions") or []),
                "raw": c,
            })
        for raw in om.get("npcs") or []:
            if isinstance(raw, dict):
                npcs.append(normalize_npc(raw, om_file))

    for rec in npcs:
        enrich_npc(rec, turn, followers, camps)

    # ---- 静态游戏数据 + 四类进度 ----
    game_data = load_game_data()
    blueprints = game_data.get("blueprints") or {}
    mission_defs = game_data.get("missions") or {}
    exp_groups = game_data.get("expansion_groups") or {}
    item_names = game_data.get("item_names") or {}
    npc_names = {n["id"]: n["name"] for n in npcs
                 if isinstance(n.get("id"), int) and n.get("name")}

    player_missions = build_player_missions(
        master, char_data, npc_names, turn, game_start, mission_defs)
    hidden_groups = ((camps[0].get("raw") or {}).get("hidden_missions") or []) if camps else []
    camp_missions = build_camp_missions(npcs, turn, hidden_groups)

    for c in camps:
        raw = c.get("raw") or {}
        c["details"] = build_camp_details(raw, blueprints, exp_groups, item_names)
        c["supplies"] = scan_camp_supplies(path, raw)

    risks = [n for n in npcs if (n.get("return_preview") or {}).get("mutiny")]
    return {
        "ok": True,
        "world": name,
        "root": path,
        "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "char": char,
        "now": turn,
        "factions": factions,
        "matrix": relation_matrix(factions),
        "followers": {
            "likes_u": followers.get("likes_u"),
            "respects_u": followers.get("respects_u"),
            "trusts_u": followers.get("trusts_u"),
            "food_supply": followers.get("food_supply"),
        },
        "npcs": npcs,
        "camps": camps,
        "player_missions": player_missions,
        "camp_missions": camp_missions,
        "game_data": {
            "loaded": bool(game_data.get("loaded")),
            "generated": game_data.get("generated"),
            "blueprints": len(blueprints),
            "missions": len(mission_defs),
            "item_names": len(item_names),
        },
        "missions": len(master.get("active_missions") or []),
        "next_npc_id": master.get("next_npc_id"),
        "master_mtime": os.path.getmtime(os.path.join(path, "master.gsav")),
        "errors": errors,
        "risks": [{"name": n["name"], "id": n["id"],
                   "mission": n["comp_mission_id"],
                   "overdue_days": n.get("overdue_days"),
                   "preview": n["return_preview"]} for n in risks],
        "overdue": [{"name": n["name"], "id": n["id"],
                     "mission": n["comp_mission_id"],
                     "overdue_days": n.get("overdue_days"),
                     "fixed_time": n.get("fixed_time")}
                    for n in npcs if (n.get("overdue_days") or 0) > 0],
    }


def get_world(name: str, refresh: bool = False) -> dict:
    if not refresh and name in _CACHE:
        return _CACHE[name]
    data = build_world(name)
    _CACHE[name] = data
    return data


# --------------------------------------------------------------------------- 安全写入

def patch_numeric_fields(text: str, array_key: str, predicate, changes: dict):
    """在 JSON 数组的某个对象内做字段级数字替换，其余字节保持原样。"""
    m = re.search(r'"%s"\s*:\s*\[' % re.escape(array_key), text)
    if not m:
        raise ValueError("找不到数组 %s" % array_key)
    idx, dec = m.end(), json.JSONDecoder()
    while idx < len(text):
        while idx < len(text) and (text[idx].isspace() or text[idx] == ","):
            idx += 1
        if idx >= len(text) or text[idx] == "]":
            break
        obj, end = dec.raw_decode(text, idx)
        if isinstance(obj, dict) and predicate(obj):
            seg = text[idx:end]
            applied = {}
            for key, val in changes.items():
                pattern = r'("%s"\s*:\s*)(-?\d+)' % re.escape(key)
                new_seg, count = re.subn(
                    pattern, lambda mo: mo.group(1) + str(val), seg, count=1
                )
                if count:
                    applied[key] = val
                    seg = new_seg
            if not applied:
                raise ValueError("目标对象里没有可修改的字段")
            return text[:idx] + seg + text[end:], applied, obj
        idx = end
    raise ValueError("找不到匹配的对象")


def list_backups(name: str) -> list[str]:
    path = world_dir(name)
    return sorted(glob.glob(os.path.join(path, "master.gsav.bak.*")), reverse=True)


def save_faction(name: str, fid: str, changes: dict) -> dict:
    if not isinstance(changes, dict) or not changes:
        raise ValueError("没有要修改的字段")
    clean = {}
    for key, val in changes.items():
        if key not in FACTION_EDITABLE:
            raise ValueError("字段不允许修改: %s" % key)
        if isinstance(val, bool) or not isinstance(val, int):
            raise ValueError("字段必须是整数: %s" % key)
        clean[key] = val

    master_path = os.path.join(world_dir(name), "master.gsav")
    original = read_raw(master_path)
    patched, applied, _ = patch_numeric_fields(
        original, "factions", lambda o: o.get("id") == fid, clean
    )
    if patched == original:
        raise ValueError("内容无变化（新值与原值相同）")

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = "%s.bak.%s" % (master_path, stamp)
    shutil.copy2(master_path, backup)

    tmp = master_path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(patched)
    os.replace(tmp, master_path)

    # 校验写回后仍可解析
    read_save_json(master_path)
    _CACHE.pop(name, None)
    return {"ok": True, "applied": applied, "backup": os.path.basename(backup),
            "file": master_path, "world": name, "faction": fid}


def restore_backup(name: str, backup_filename: str) -> dict:
    """从备份恢复 master.gsav（同样先给当前文件做一次备份）。"""
    if os.path.basename(backup_filename) != backup_filename or not backup_filename.startswith("master.gsav.bak."):
        raise ValueError("非法备份文件名")
    path = world_dir(name)
    src = os.path.join(path, backup_filename)
    if not os.path.isfile(src):
        raise ValueError("备份不存在")
    master_path = os.path.join(path, "master.gsav")
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    safety = "%s.bak.%s" % (master_path, stamp)
    shutil.copy2(master_path, safety)
    read_save_json(src)  # 先确认备份本身可解析
    shutil.copy2(src, master_path)
    _CACHE.pop(name, None)
    return {"ok": True, "restored": backup_filename, "safety_copy": os.path.basename(safety)}


# --------------------------------------------------------------------------- 静态游戏数据
# camp_data.json 由 gen_camp_data.py 从仓库 data/ 生成，PyInstaller 会一起打进 exe。

CAMP_DIRECTIONS = [
    "[B] 主基地", "[N] 北", "[NE] 东北", "[E] 东", "[SE] 东南",
    "[S] 南", "[SW] 西南", "[W] 西", "[NW] 西北",
]  # src/basecamp.cpp:47-58 all_directions 的 tab_order 顺序

MISSION_STATUS = {
    "yet_to_start": ("未开始", "neutral"),
    "in_progress": ("进行中", "friendly"),
    "success": ("成功", "friendly"),
    "failure": ("失败", "hostile"),
}

_GAME_DATA = None


def _data_dir() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.dirname(os.path.abspath(__file__))


def load_game_data(refresh: bool = False) -> dict:
    global _GAME_DATA
    if _GAME_DATA is not None and not refresh:
        return _GAME_DATA
    empty = {"blueprints": {}, "missions": {}, "expansion_groups": {},
             "item_names": {}, "generated": None, "loaded": False}
    path = os.path.join(_data_dir(), "camp_data.json")
    if not os.path.isfile(path):
        _GAME_DATA = empty
        return _GAME_DATA
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for key in ("blueprints", "missions", "expansion_groups", "item_names"):
            data.setdefault(key, {})
        data["loaded"] = True
        _GAME_DATA = data
    except Exception:
        _GAME_DATA = empty
    return _GAME_DATA


# --------------------------------------------------------------------------- 本地化
# translations.json 由 gen_translations.py 从 lang/po/zh_CN.po + lang/mo + 游戏数据生成。
# L() 只做「显示串」转换，绝不改动存档里的逻辑字段（任务 id、派系 id 等仍保留原文）。

LANG_MODE = "zh"                 # zh / en / both
_ZH: dict[str, str] = {}
_EN: dict[str, str] = {}
_I18N = None


def load_translations(refresh: bool = False) -> dict:
    global _ZH, _EN, _I18N
    if _I18N is not None and not refresh:
        return _I18N
    path = os.path.join(_data_dir(), "translations.json")
    if not os.path.isfile(path):
        _I18N = {"loaded": False, "total": 0, "source": "", "error": "缺少 translations.json"}
        return _I18N
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        _ZH = data.get("zh") or {}
        _EN = data.get("en") or {}
        _I18N = {
            "loaded": True, "total": len(_ZH),
            "source": data.get("source", ""), "generated": data.get("generated", ""),
            "meta": data.get("meta") or {},
        }
    except Exception as exc:
        _ZH, _EN = {}, {}
        _I18N = {"loaded": False, "total": 0, "source": "", "error": str(exc)}
    return _I18N


def set_language(mode: str) -> None:
    global LANG_MODE
    LANG_MODE = mode if mode in ("zh", "en", "both") else "zh"


def get_language() -> str:
    return LANG_MODE


_MAP_SYMBOLS = None


def load_map_symbols(refresh: bool = False) -> dict:
    """map_symbols.json：地形/家具/大地图地形的 symbol+color+name（gen_map_symbols.py 生成）。"""
    global _MAP_SYMBOLS
    if _MAP_SYMBOLS is not None and not refresh:
        return _MAP_SYMBOLS
    empty = {"terrain": {}, "furniture": {}, "overmap_terrain": {},
             "palette": {}, "loaded": False}
    path = os.path.join(_data_dir(), "map_symbols.json")
    if not os.path.isfile(path):
        _MAP_SYMBOLS = empty
        return _MAP_SYMBOLS
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for key in ("terrain", "furniture", "overmap_terrain", "palette"):
            data.setdefault(key, {})
        data["loaded"] = True
        _MAP_SYMBOLS = data
    except Exception:
        _MAP_SYMBOLS = empty
    return _MAP_SYMBOLS


def symbol_of(kind: str, ident: str, fallback: str = "?") -> tuple:
    """返回 (symbol, hex_color, 显示名)。kind ∈ terrain / furniture / overmap_terrain。"""
    data = load_map_symbols()
    entry = (data.get(kind) or {}).get(ident)
    if entry:
        name = entry[2] or ident
        return entry[0] or fallback, entry[1] or "#9e9e9e", L(name)
    return fallback, "#6b7482", ident


def terrain_flags(tid: str) -> set:
    """返回地形 id 的 flag 集合；未收录或空 id 返回空集。"""
    if not tid:
        return set()
    table = (load_map_symbols().get("terrain_flags") or {}).get(tid)
    return set(table or [])


def collapse_analysis(get_tid, tx: int, ty: int, tz: int,
                      removed_below: bool = False, overmap_depth: int = 10) -> dict:
    """复刻 map::collapse_check() 的评分，返回逐格明细。

    get_tid(x, y, z) -> 地形 id 或 None。
    removed_below=True 时把正下方那格当作"已经被挖掉"，用于预判挖开某格后
    它楼上那一层会不会塌。
    """
    tid = get_tid(tx, ty, tz)
    fl = terrain_flags(tid)
    collapses = "COLLAPSES" in fl
    supports_roof = "SUPPORTS_ROOF" in fl
    single = "SINGLE_SUPPORT" in fl
    score = 0 if tz == overmap_depth else -5

    below, same = [], []
    if tz > -overmap_depth:
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                bt = get_tid(tx + dx, ty + dy, tz - 1)
                bf = terrain_flags(bt)
                pts, why = 0, []
                center = dx == 0 and dy == 0
                if "SUPPORTS_ROOF" in bf and not (center and removed_below):
                    pts += 1
                    why.append("支撑")
                    if "WALL" in bf:
                        pts += 2
                        why.append("墙")
                    if center:
                        pts += 2
                        why.append("正下方")
                score += pts
                if single:
                    score = 0
                    why.append("单点支撑归零")
                below.append({"x": tx + dx, "y": ty + dy, "tid": bt,
                              "flags": bf, "pts": pts, "why": why,
                              "center": center})

    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            st = get_tid(tx + dx, ty + dy, tz)
            sf = terrain_flags(st)
            pts, why = 0, []
            if collapses:
                if "COLLAPSES" in sf:
                    pts = 1
                    why = ["可塌"]
                elif "SUPPORTS_ROOF" in sf:
                    pts = 2
                    why = ["支撑"]
            elif supports_roof:
                if "SUPPORTS_ROOF" in sf:
                    if "WALL" in sf:
                        pts = 4
                        why = ["墙"]
                    elif "COLLAPSES" not in sf:
                        pts = 3
                        why = ["实心支撑"]
            score += pts
            if single:
                score = 0
                why.append("单点支撑归零")
            same.append({"x": tx + dx, "y": ty + dy, "tid": st,
                         "flags": sf, "pts": pts, "why": why})

    chance = int(1.7 * score)          # C++ one_in(int) 会截断浮点数
    forced = chance <= 1
    return {
        "tid": tid, "flags": fl, "base": 0 if tz == overmap_depth else -5,
        "below": below, "same": same,
        "below_pts": sum(b["pts"] for b in below),
        "same_pts": sum(s["pts"] for s in same),
        "score": score, "chance": chance, "forced": forced,
        "prob": 1.0 if forced else 1.0 / chance,
        "supports_roof": supports_roof, "indoors": "INDOORS" in fl,
        "will_collapse": supports_roof and "INDOORS" not in fl,
    }


def omt_suffix_base(ident: str) -> str:
    """大地图上有些 id 是代码拼出来的（house_04_roof_west），退化成基名再查一次。"""
    for suf in ("_north", "_south", "_east", "_west", "_ns", "_ew", "_ne", "_nw",
                "_se", "_sw", "_roof", "_open", "_underground", "_ground"):
        if ident.endswith(suf):
            return ident[: -len(suf)]
    return ident


def oter_style(ident: str):
    """大地图地形 (symbol, hex, name, known)。精确 id → 去后缀 → 逐段前缀回退。"""
    sym_table = load_map_symbols().get("overmap_terrain") or {}
    if ident and ident in sym_table:
        return symbol_of("overmap_terrain", ident) + (True,)
    base = omt_suffix_base(ident or "")
    for cand in [base] + ["_".join(base.split("_")[:n])
                          for n in range(len(base.split("_")), 1, -1)]:
        if cand in sym_table:
            sym, hexc, name = symbol_of("overmap_terrain", cand)
            return sym, hexc, name, True
    return "?", "#2a2f38", ident or "", False


def _display(key: str, zh: str, en: str) -> str:
    if not zh or zh == key:
        return key
    if LANG_MODE == "en":
        return en
    # 双语模式只对短名称附英文，长段描述直接给中文，避免刷屏
    if (LANG_MODE == "both" and len(zh) <= 48 and re.search(r"[A-Za-z]", en or "")
            and en not in zh):
        return "%s（%s）" % (zh, en)
    return zh


_CAMP_ID_RE = re.compile(r"^(.*?)(\[[A-Z]+\])$")


def mission_label(s: str) -> str:
    """营地任务组合 id：Camp_Trapping[B] / Camp_Upgrade fbmh_x[B]。"""
    m = _CAMP_ID_RE.match(s)
    body, suffix = (m.group(1), m.group(2)) if m else (s, "")
    parts = body.strip().split(" ", 1)
    head = L(parts[0])
    if len(parts) > 1 and parts[1].strip():
        body = "%s：%s" % (head, L(parts[1].strip()))
    else:
        body = head
    # 方位后缀很短，双语模式下不再附英文，避免「[主基地]（[B]）」这种冗余
    suffix_show = suffix if LANG_MODE == "en" else (_ZH.get(suffix) or suffix)
    return body + suffix_show


def L(text, ctxt=None) -> str:
    """把游戏英文文本 / 内部 id 转成当前语言；中文、数字、已译文原样返回。"""
    load_translations()
    if text is None:
        return ""
    s = str(text)
    if not s:
        return s
    if ctxt:
        zh = _ZH.get(str(ctxt) + "\x04" + s)
        if zh:
            return _display(s, zh, _EN.get(s, s))
    # 组合型营地任务 id 需拆开翻译，词典里没有整串
    if s.startswith("Camp_") and ("[" in s or " " in s):
        return mission_label(s)
    zh = _ZH.get(s)
    if not zh and s.strip() != s:
        zh = _ZH.get(s.strip())
    if not zh:
        return s
    return _display(s, zh, _EN.get(s, s))


def item_label(iid: str, item_names: dict) -> str:
    """地面物资里的 typeid -> 显示名（优先物品表，回退 id 本身）。"""
    name = (item_names or {}).get(iid)
    if name:
        return L(name)
    return L(iid)


def format_components(components) -> str:
    """配方 components 是「或」组的列表：[[[id,n],[id,n]], [[id,n]]]。"""
    if not components:
        return "—"
    groups = []
    for group in components if isinstance(components, list) else []:
        alts = []
        for pair in group if isinstance(group, list) else [group]:
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                alts.append("%s ×%s" % (L(pair[0]), pair[1]))
            elif isinstance(pair, dict) and pair.get("id"):
                alts.append("%s ×%s" % (L(pair["id"]), pair.get("amount", 1)))
            elif pair:
                alts.append(str(pair))
        if alts:
            groups.append(" / ".join(alts))
    return "；".join(groups) or "—"


def expansion_label(etype: str, blueprints: dict, groups: dict) -> str:
    for key in ("faction_base_%s_0" % etype, etype):
        g = groups.get(key)
        if g and g.get("description"):
            return L(g["description"])
        b = blueprints.get(key)
        if b and (b.get("description") or b.get("name")):
            return L(b.get("description") or b.get("name"))
    return L(etype)


# --------------------------------------------------------------------------- 玩家任务

def build_player_missions(master: dict, char_data: dict, npc_names: dict,
                          now: int, game_start: int, defs: dict) -> dict:
    """master.gsav.active_missions（按 uid）+ .sav player.active_missions（uid 列表）。"""
    raws = master.get("active_missions") or []
    by_uid = {}
    for m in raws:
        if isinstance(m, dict):
            try:
                by_uid[int(m.get("uid", -1))] = m
            except (TypeError, ValueError):
                continue
    player = (char_data or {}).get("player") or {}

    def uids(key):
        return [int(x) for x in (player.get(key) or []) if isinstance(x, int)]

    active_ids = uids("active_missions")
    done_ids = uids("completed_missions")
    failed_ids = uids("failed_missions")
    tracked = player.get("active_mission")
    bucket = {}
    for u in active_ids:
        bucket[u] = "进行中"
    for u in done_ids:
        bucket[u] = "已完成"
    for u in failed_ids:
        bucket[u] = "已失败"

    def enrich(uid):
        r = by_uid.get(uid) or {}
        mid = str(r.get("type_id") or "")
        d = defs.get(mid) or {}
        status = str(r.get("status") or "")
        st_label, st_group = MISSION_STATUS.get(status, (status or "未知", "neutral"))
        deadline = int(r.get("deadline") or 0)
        left = (deadline - now) / SECONDS_PER_DAY if deadline else None
        target = r.get("target") or []
        has_target = (isinstance(target, list) and len(target) >= 2
                      and all(isinstance(v, int) and v > -214748364 for v in target[:2]))
        npc_id = int(r.get("npc_id") or -1)
        reward = r.get("reward") or {}
        goal_bits = []
        if r.get("item_id"):
            goal_bits.append("%s ×%s" % (L(r["item_id"]), r.get("item_count", 1)))
        if (r.get("monster_kill_goal") or -1) > 0:
            goal_bits.append("击杀 %s ×%s" % (L(r.get("monster_type")), r["monster_kill_goal"]))
        if has_target:
            goal_bits.append("目标点 %s" % (target[:3],))
        return {
            "uid": uid, "type_id": mid,
            "name": L(d.get("name") or mid or "(已归档任务 %s)" % uid),
            "name_en": d.get("name") or mid,
            "describe": L(d.get("describe") or ""),
            "offer": L(d.get("offer") or ""),
            "advice": L(d.get("advice") or ""),
            "inquire": L(d.get("inquire") or ""),
            "goal_def": L(d.get("goal") or ""),
            "difficulty": d.get("difficulty"),
            "urgent": bool(d.get("urgent")),
            "def_found": bool(d),
            "status": status, "status_label": st_label, "status_group": st_group,
            "step": r.get("step"), "value": r.get("value"),
            "deadline": deadline,
            "deadline_days_left": round(left, 2) if left is not None else None,
            "deadline_day": (round((deadline - game_start) / SECONDS_PER_DAY + 1, 1)
                             if deadline and game_start else None),
            "npc_id": npc_id, "npc_name": npc_names.get(npc_id) or "",
            "target_npc_id": r.get("target_npc_id"),
            "player_id": r.get("player_id"),
            "item_id": r.get("item_id") or "", "item_count": r.get("item_count"),
            "kill_count_to_reach": r.get("kill_count_to_reach"),
            "monster_type": r.get("monster_type") or "",
            "monster_kill_goal": r.get("monster_kill_goal"),
            "target": target, "has_target": has_target,
            "goal_text": "；".join(goal_bits) or "—",
            "reward": reward, "follow_up": r.get("follow_up") or "",
            "bucket": bucket.get(uid, "未指派 / NPC"),
            "tracked": uid == tracked,
        }

    all_list = [enrich(u) for u in sorted(by_uid)]
    index = {m["uid"]: m for m in all_list}
    # 已完成/失败任务可能已从 active_missions 里移除，补占位。
    for u in done_ids + failed_ids:
        if u not in index:
            index[u] = enrich(u)
    return {
        "tracked": tracked,
        "active": [index[u] for u in active_ids],
        "completed": [index[u] for u in done_ids],
        "failed": [index[u] for u in failed_ids],
        "all": all_list,
        "counts": {"active": len(active_ids), "completed": len(done_ids),
                   "failed": len(failed_ids), "all": len(all_list)},
    }


# --------------------------------------------------------------------------- 营地任务

def build_camp_missions(npcs: list[dict], now: int, hidden_groups) -> dict:
    rows = []
    for n in npcs:
        if not (n.get("comp_mission_id") or n.get("in_camp")):
            continue
        ms, mr = n.get("mission_start"), n.get("mission_ret")
        elapsed = now - ms if isinstance(ms, int) and ms > 0 else None
        reserve = mr - ms if (isinstance(ms, int) and isinstance(mr, int)
                              and ms > 0 and mr >= ms) else None
        pct = round(elapsed / reserve * 100, 1) if elapsed is not None and reserve else None
        p = n.get("return_preview") or {}
        rows.append({
            "name": n.get("name") or "", "id": n.get("id"),
            "fac": n.get("fac") or "", "camp_name": n.get("camp_name") or "",
            "mission": n.get("comp_mission_id") or "—",
            "role": n.get("comp_mission_role") or "",
            "start": ms, "ret": mr,
            "reserve_hours": round(reserve / 3600, 2) if reserve is not None else None,
            "elapsed_days": round(elapsed / SECONDS_PER_DAY, 2) if elapsed is not None else None,
            "overdue_days": n.get("overdue_days"),
            "progress_pct": pct,
            "fixed_time": n.get("fixed_time"),
            "need_food": p.get("need_food"),
            "food_after": p.get("food_after"),
            "likes_after": p.get("likes_after"),
            "mutiny": bool(p.get("mutiny")),
            "safe_food": p.get("safe_food"),
        })
    rows.sort(key=lambda r: (not r["mutiny"], -(r["overdue_days"] or 0)))

    hidden = []
    for i, group in enumerate(hidden_groups or []):
        slot = CAMP_DIRECTIONS[i] if i < len(CAMP_DIRECTIONS) else "方位 %d" % i
        for h in ((group or {}).get("dir") or []):
            if isinstance(h, dict):
                hidden.append({"slot": slot, "mission_id": h.get("mission_id") or ""})
    return {
        "running": rows,
        "hidden": hidden,
        "hidden_slots": len(hidden_groups or []),
        "active_count": sum(1 for r in rows if r["mission"] != "—"),
        "overdue_count": sum(1 for r in rows if (r["overdue_days"] or 0) > 0),
        "mutiny_count": sum(1 for r in rows if r["mutiny"]),
    }


# --------------------------------------------------------------------------- 投放点物资

def read_map_json(path: str):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return json.loads(fh.read())


def scan_camp_supplies(world_path: str, camp_raw: dict, radius: int = 20) -> dict:
    """扫描 basecamp::inv_range（src/basecamp.h:430，20 格）内的地面物品。

    .map 文件名是 omt 坐标 (x.y.z.map)，文件内是 4 个 submap，
    每个 submap 的 coordinates 是 abs_sm；地面物品 items 是扁平三元组
    [x, y, [[item, count], ...], x, y, ...]。
    """
    result = {"ok": False, "center": [], "radius": radius, "files": [],
              "cells": 0, "items": [], "partial_constructions": [], "error": ""}
    pos = camp_raw.get("pos") or []
    dump = camp_raw.get("dumping_spot") or []
    if len(pos) < 2:
        result["error"] = "营地缺少 pos"
        return result
    try:
        x, y = int(pos[0]), int(pos[1])
        z = int(pos[2]) if len(pos) > 2 else 0
        cx = int(dump[0]) if len(dump) > 0 else None
        cy = int(dump[1]) if len(dump) > 1 else None
    except (TypeError, ValueError):
        result["error"] = "坐标格式错误"
        return result
    result["center"] = dump

    maps_root = os.path.join(world_path, "maps")
    if not os.path.isdir(maps_root):
        result["error"] = "找不到 maps 目录"
        return result
    files = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            name = "%d.%d.%d.map" % (x + dx, y + dy, z)
            files.extend(sorted(glob.glob(os.path.join(maps_root, "*", name))))

    items: dict[str, dict] = {}
    partials = []
    cells = 0
    for path in files:
        try:
            submaps = read_map_json(path)
        except Exception:
            continue
        for sm in submaps if isinstance(submaps, list) else []:
            if not isinstance(sm, dict):
                continue
            coord = sm.get("coordinates") or []
            if len(coord) < 2:
                continue
            try:
                smx, smy = int(coord[0]), int(coord[1])
            except (TypeError, ValueError):
                continue
            flat = sm.get("items") or []
            i = 0
            while i + 2 < len(flat):
                lx, ly, stack = flat[i], flat[i + 1], flat[i + 2]
                i += 3
                if not (isinstance(lx, int) and isinstance(ly, int)):
                    continue
                gx, gy = smx * 12 + lx, smy * 12 + ly
                if cx is not None and cy is not None and radius:
                    if max(abs(gx - cx), abs(gy - cy)) > radius:
                        continue
                cells += 1
                for entry in stack if isinstance(stack, list) else []:
                    if not (isinstance(entry, (list, tuple)) and entry
                            and isinstance(entry[0], dict)):
                        continue
                    obj = entry[0]
                    iid = str(obj.get("typeid") or "?")
                    count = entry[1] if len(entry) > 1 and isinstance(entry[1], int) else 1
                    rec = items.setdefault(iid, {"id": iid, "qty": 0,
                                                 "charges": 0, "cells": 0})
                    rec["qty"] += count
                    rec["cells"] += 1
                    try:
                        rec["charges"] += int(obj.get("charges") or 0) * count
                    except (TypeError, ValueError):
                        pass
            pc = sm.get("partial_constructions") or []
            for entry in pc:
                if isinstance(entry, dict) and (entry.get("id") or entry.get("name")):
                    partials.append(str(entry.get("id") or entry.get("name")))

    result["ok"] = True
    result["files"] = [os.path.basename(p) for p in files]
    result["cells"] = cells
    result["items"] = sorted(items.values(), key=lambda r: (-r["qty"], r["id"]))
    result["partial_constructions"] = sorted(set(partials))
    return result


# --------------------------------------------------------------------------- 建筑 / 升级

# src/recipe.cpp:370-381：每个 blueprint 在 finalize 时自动把自身 result 加进
# bp_provides / bp_excludes，JSON 里不用写。camp_data.json 只收了显式字段，
# 所以在这里补上，否则「哪些建筑能提供某 token」会算漏。
def bp_effective(rec: dict) -> tuple[dict, dict, dict]:
    bid = str(rec.get("id") or "")
    req = dict(rec.get("requires") or {})
    prov = dict(rec.get("provides") or {})
    exc = dict(rec.get("excludes") or {})
    if bid:
        prov[bid] = prov.get(bid, 0) + 1
        exc[bid] = exc.get(bid, 0) + 1
    return req, prov, exc


def bp_token_label(token: str, blueprints: dict, item_names: dict,
                   token_providers: dict | None = None) -> str:
    """把内部 token 翻成中文友好名。

    - 蓝图 id      → 蓝图中文名（电锻炉 / 工坊原木墙 …）
    - 物品 id      → 物品中文名
    - 功能标记     → 从「哪些建筑提供它」反查概括（工坊墙（8 种任选））
    - *_scheduled  → 「盐水管 第 3 段（任务排期）」
    - not_an_upgrade → 「勘察扩建标记（任务授予）」

    原始 id 仍保留在数据项的 token 字段里，可对照源码、可被搜索命中。
    """
    token = str(token)
    rec = blueprints.get(token)
    if rec:
        return L(rec.get("name") or token)
    nm = item_names.get(token)
    if nm and "_" not in token:
        return L(nm)
    if token == "not_an_upgrade":
        return "勘察扩建标记（任务授予）"
    if token.endswith("_scheduled"):
        base = token[:-len("_scheduled")]
        head, _, tail = base.rpartition("_")
        if tail.isdigit():
            known = {"salt_water_pipe": "盐水管", "water_pipe": "水管"}
            return "%s 第 %s 段（任务排期）" % (
                known.get(head, L(head)), tail)
        return "%s（任务排期）" % L(base)

    # 功能标记不是蓝图 id，反查能提供它的建筑，用中文名概括。
    pids = (token_providers or {}).get(token, [])
    names = []
    for pid in pids[:12]:
        pr = blueprints.get(pid)
        if pr:
            names.append(L(pr.get("name") or pid))
    if not names:
        return token
    if len(names) == 1:
        return names[0]
    # 「工坊原木墙 / 工坊混凝土墙 / …」→「工坊墙」；取公共前后缀。
    pre = os.path.commonprefix(names)
    suf = os.path.commonprefix([s[::-1] for s in names])[::-1]
    shortest = min(len(s) for s in names)
    if len(pre) >= 2 and len(suf) >= 1 and len(pre) + len(suf) <= shortest:
        base = pre + suf
    elif len(pre) >= 2:
        base = pre
    elif len(suf) >= 2:
        base = suf
    else:
        base = names[0]
    return "%s（%d 种任选）" % (base, len(names))


def build_token_labels(blueprints: dict, item_names: dict,
                       token_providers: dict) -> dict[str, str]:
    """一次性算好所有 token 的中文名，避免重复遍历 1600+ 条蓝图。"""
    tokens = set(blueprints) | set(token_providers) | set(item_names)
    return {t: bp_token_label(t, blueprints, item_names, token_providers)
            for t in tokens}


def bp_token_source(token: str, blueprints: dict) -> str:
    """没有建筑能提供的 token，多半来自营地任务/排期而不是建设。"""
    if token == "not_an_upgrade":
        return "「勘察扩建」专用标记，只能由勘察任务授予，不能靠建建筑获得"
    if token.endswith("_scheduled"):
        return "由营地建造任务排期产生（如盐水管分段），不是建筑直接提供"
    if token in blueprints:
        return "该标记本身是一个蓝图配方"
    return "存档功能标记，通常由营地任务、旧版升级或 mapgen 授予"


def bp_scope(etype: str, provides: dict, blueprints: dict) -> set[str]:
    """挑出「属于这个扩建区」的蓝图，避免把全库 1600+ 条都列出来。

    v2 区都是 <族根>_* 命名（fbmw_2_ / fbmh_2_ / fbmk_2_），族根来自
    provides 里的短 token；老版区没有族根时退化为 requires 连通闭包。
    """
    survey = "faction_base_%s_0" % etype
    candidates = list(provides)
    sr = blueprints.get(survey)
    if sr:
        candidates += list(sr.get("provides") or {})
    root, best = "", 0
    for token in candidates:
        n = sum(1 for b in blueprints if b.startswith(str(token) + "_"))
        if n > best:
            root, best = str(token), n
    if not root:
        return bp_scope_fallback(survey, provides, blueprints)
    ids = {b for b in blueprints if b == root or b.startswith(root + "_")}
    if survey in blueprints:
        ids.add(survey)
    # 补入「族内 token 作为前置」但 id 不跟族前缀的蓝图
    for bid, r in blueprints.items():
        if bid in ids:
            continue
        for k in (r.get("requires") or {}):
            if k == root or k.startswith(root + "_"):
                ids.add(bid)
                break
    return ids


def bp_scope_fallback(survey: str, provides: dict, blueprints: dict) -> set[str]:
    seed = set(provides)
    ids = {survey} if survey in blueprints else set()
    for _ in range(12):
        changed = False
        for bid, r in blueprints.items():
            if bid in ids:
                continue
            req, prov, _ = bp_effective(r)
            if req and all(k in seed for k in req):
                ids.add(bid)
                seed.update(prov)
                changed = True
        if not changed:
            break
    return ids


def bp_visibility(bid: str, rec: dict, provides: dict) -> tuple[str, list, list]:
    """复刻 src/basecamp.cpp:301-349 的过滤顺序。

    返回 (不显示原因, 缺失前置[(token, 需要, 当前)], 命中排除[(token, 阈值, 当前)])；
    原因为空 = 会出现在游戏「下一步可建」列表里（材料不足只是标灰，仍会显示）。
    """
    req, _prov, exc = bp_effective(rec)
    if bid in provides:
        return "已完成", [], []
    missing = [(k, v, provides.get(k, 0)) for k, v in req.items()
               if provides.get(k, 0) < v]
    if missing:
        return "前置未满足", missing, []
    blocked = [(k, v, provides.get(k, 0)) for k, v in exc.items()
               if provides.get(k, 0) >= v]
    if blocked:
        return "被已有建筑排除", [], blocked
    return "", [], []


def bp_levels(scope: set[str], blueprints: dict, provides: dict) -> dict[str, int]:
    """假设按最优顺序把每层能建的都建了，每个蓝图最早第几步可建。

    level=1 表示现在就能建；目标蓝图若实际不显示但 level=2，
    即「再补一步前置就能出现在列表里」。同层多为互斥材质，仅供参考。
    """
    cur = dict(provides)
    levels: dict[str, int] = {}
    for depth in range(1, 9):
        newly = []
        for bid in scope:
            if bid in levels or bid in cur:
                continue
            rec = blueprints.get(bid)
            if not rec:
                continue
            req, _prov, exc = bp_effective(rec)
            if any(cur.get(k, 0) < v for k, v in req.items()):
                continue
            if any(cur.get(k, 0) >= v for k, v in exc.items()):
                continue
            newly.append(bid)
        if not newly:
            break
        for bid in newly:
            levels[bid] = depth
            _r, prov, _e = bp_effective(blueprints[bid])
            for k, v in prov.items():
                cur[k] = cur.get(k, 0) + v
    return levels


def bp_unlock_steps(target: str, missing: list, scope: set[str],
                    blueprints: dict, levels: dict[str, int],
                    token_providers: dict[str, list[str]],
                    token_labels: dict[str, str]) -> list[dict]:
    """反向闭包求「为了凑齐这些前置，需要按步先建哪些建筑」。"""
    need = {k for k, _v, _have in missing}
    seen: set[str] = set()
    for _ in range(5):
        add: set[str] = set()
        for token in list(need):
            for pid in token_providers.get(token, []):
                if pid in seen:
                    continue
                seen.add(pid)
                rec = blueprints.get(pid)
                if rec:
                    req, _p, _e = bp_effective(rec)
                    add.update(req)
        fresh = add - need
        if not fresh:
            break
        need |= fresh
    by_level: dict[int, list[dict]] = {}
    for bid, lvl in levels.items():
        if bid == target or bid not in scope:
            continue
        rec = blueprints.get(bid)
        if not rec:
            continue
        _r, prov, _e = bp_effective(rec)
        gains = sorted(set(prov) & need)
        if gains:
            by_level.setdefault(lvl, []).append({
                "id": bid,
                "name": L(rec.get("name") or bid),
                "gains": gains,
                "gains_label": [token_labels.get(g, g) for g in gains],
            })
    steps = []
    for lvl in sorted(by_level)[:6]:
        items = sorted(by_level[lvl], key=lambda x: x["name"])[:8]
        steps.append({"level": lvl, "items": items, "total": len(by_level[lvl])})
    return steps


def analyze_locked_upgrades(expansion: dict, blueprints: dict,
                            item_names: dict, token_providers: dict[str, list[str]],
                            token_labels: dict[str, str]) -> list[dict]:
    """列出游戏里「连显示都不显示」的建设项，并给出缺什么、怎么解锁。

    对应 src/basecamp.cpp:301-359 available_upgrades() 的三种整条跳过分支：
    已完成(:311)、前置未满足(:326)、被排除(:347)。材料/工具不足(:354)只标灰，
    不属于这里。
    """
    provides = {str(x["id"]): int(x.get("amount", 0) or 0)
                for x in (expansion.get("provides") or [])
                if isinstance(x, dict) and x.get("id")}
    prog = {str(x["id"]): int(x.get("amount", 0) or 0)
            for x in (expansion.get("in_progress") or [])
            if isinstance(x, dict) and x.get("id")}
    etype = str(expansion.get("type") or "")
    scope = bp_scope(etype, provides, blueprints)
    levels = bp_levels(scope, blueprints, provides)
    labels = token_labels or {}
    out = []
    for bid in sorted(scope):
        rec = blueprints.get(bid)
        if not rec:
            continue
        reason, missing, blocked = bp_visibility(bid, rec, provides)
        if not reason:
            continue                       # 会显示的不用列
        _req, _prov, exc = bp_effective(rec)
        miss_rows = []
        for token, need, have in missing:
            pids = token_providers.get(token, [])
            pvs = []
            for pid in pids[:8]:
                pr = blueprints.get(pid)
                if not pr:
                    continue
                lvl = levels.get(pid)
                preq, _pp, _pe = bp_effective(pr)
                now_missing = [k for k, v in preq.items()
                               if provides.get(k, 0) < v]
                pvs.append({
                    "id": pid,
                    "name": L(pr.get("name") or pid),
                    "level": lvl,
                    "buildable_now": lvl == 1,
                    "missing_now": now_missing,
                    "missing_now_label": [labels.get(k, k) for k in now_missing],
                })
            pvs.sort(key=lambda x: (x["level"] is None, x["level"] or 99, x["name"]))
            miss_rows.append({
                "token": token,
                "label": labels.get(token) or bp_token_label(
                    token, blueprints, item_names, token_providers),
                "need": need, "have": have,
                "source": "" if pvs else bp_token_source(token, blueprints),
                "providers": pvs,
                "provider_total": len(pids),
            })
        blocked_rows = [{
            "token": k,
            "label": labels.get(k) or bp_token_label(
                k, blueprints, item_names, token_providers),
            "have": have,
            "threshold": v,
        } for k, v, have in blocked]
        out.append({
            "id": bid,
            "name": L(rec.get("name") or bid),
            "name_raw": str(rec.get("name") or bid),
            "description": L(rec.get("description") or ""),
            "time": rec.get("time") or "—",
            "reason": reason,
            "missing": miss_rows,
            "blocked": blocked_rows,
            "blocked_excludes": {k: v for k, v in exc.items()},
            "provides": rec.get("provides") or {},
            "provides_label": {
                k: labels.get(k) or bp_token_label(
                    k, blueprints, item_names, token_providers)
                for k in (rec.get("provides") or {})
            },
            "materials": format_components(rec.get("components")),
            "steps": bp_unlock_steps(bid, missing, scope, blueprints, levels,
                                     token_providers, labels
                                     ) if reason == "前置未满足" else [],
            "min_steps": levels.get(bid),
            "in_progress": any(prog.get(k, 0) >= v for k, v in exc.items()),
        })
    order = {"前置未满足": 0, "被已有建筑排除": 1, "已完成": 2}
    out.sort(key=lambda r: (order.get(r["reason"], 9),
                            r["min_steps"] or 99, r["name"]))
    return out


def build_camp_details(camp_raw: dict, blueprints: dict, groups: dict,
                       item_names: dict) -> dict:
    """复刻 src/basecamp.cpp:301 available_upgrades()，算出下一步可建。"""
    token_providers: dict[str, list[str]] = {}
    for _bid, _rec in blueprints.items():
        _r, _prov, _e = bp_effective(_rec)
        for _k in _prov:
            token_providers.setdefault(_k, []).append(_bid)
    token_labels = build_token_labels(blueprints, item_names, token_providers)
    expansions = []
    for idx, e in enumerate(camp_raw.get("expansions") or []):
        if not isinstance(e, dict):
            continue
        provides = {}
        for x in e.get("provides") or []:
            if isinstance(x, dict) and x.get("id"):
                provides[str(x["id"])] = int(x.get("amount", 0) or 0)
        prog = {}
        for x in e.get("in_progress") or []:
            if isinstance(x, dict) and x.get("id"):
                prog[str(x["id"])] = int(x.get("amount", 0) or 0)

        nxt = []
        for bldg, r in blueprints.items():
            if bldg in provides:                       # 已完成
                continue
            req = r.get("requires") or {}
            exc = r.get("excludes") or {}
            if any(provides.get(k, 0) < v for k, v in req.items()):
                continue                               # 前置未满足
            if any(provides.get(k, 0) >= v for k, v in exc.items()):
                continue                               # 被已有建筑排除
            inprog = any(prog.get(k, 0) >= v for k, v in exc.items())
            nxt.append({
                "id": bldg,
                "name": L(r.get("name") or bldg),
                "description": L(r.get("description") or ""),
                "time": r.get("time") or "—",
                "requires": req,
                "provides": r.get("provides") or {},
                "materials": format_components(r.get("components")),
                "in_progress": inprog,
            })
        nxt.sort(key=lambda r: (not r["in_progress"], r["name"]))

        resources = []
        for key in sorted(set(provides) | set(prog)):
            is_building = key in blueprints
            label = ""
            if is_building:
                label = (blueprints[key].get("name") or "")
            else:
                label = item_names.get(key) or ""
            done, building = provides.get(key, 0), prog.get(key, 0)
            resources.append({
                "id": key, "name": L(label or key),
                "done": done, "building": building,
                "is_building": is_building,
                "status": ("施工中" if building else "已完成" if done else "未开始"),
            })
        done_n = sum(1 for r in resources if r["done"] > 0 and r["building"] == 0)
        total_n = len(resources)
        etype = str(e.get("type") or "")
        locked = analyze_locked_upgrades(e, blueprints, item_names,
                                         token_providers, token_labels)
        expansions.append({
            "index": idx,
            "type": etype,
            "label": expansion_label(etype, blueprints, groups),
            "dir": e.get("dir") or [],
            "pos": e.get("pos") or [],
            "provides": provides, "in_progress": prog,
            "resources": resources,
            "next_upgrades": nxt,
            "locked_upgrades": locked,
            "locked_count": len(locked),
            "locked_missing_count": sum(1 for x in locked if x["reason"] == "前置未满足"),
            "done_count": done_n, "total": total_n,
            "pct": round(done_n / total_n * 100, 1) if total_n else 0,
            "next_count": len(nxt),
        })

    hidden = []
    for i, group in enumerate(camp_raw.get("hidden_missions") or []):
        slot = CAMP_DIRECTIONS[i] if i < len(CAMP_DIRECTIONS) else "方位 %d" % i
        ids = [h.get("mission_id") for h in ((group or {}).get("dir") or [])
               if isinstance(h, dict) and h.get("mission_id")]
        hidden.append({"slot": slot, "count": len(ids), "ids": ids})

    return {
        "expansions": expansions,
        "hidden": hidden,
        "fortifications": len(camp_raw.get("fortifications") or []),
        "salt_water_pipes": len(camp_raw.get("salt_water_pipes") or []),
        "mod_data": camp_raw.get("mod_data") or {},
    }


# ===========================================================================
# 营地物品评分引擎
# ---------------------------------------------------------------------------
# 对营地投放点 inv_range 内的物品按品类打分，供「营地建设 → 物品评分」页使用。
# 设计要点（与 tmp/camp_guns_score.py 同源，已验证）：
#   - 抽象基类在 data/json/items/classes/*.json，用 abstract 字段（非 id）作 key；
#     copy-from 可指向它，继承链 gun_base -> pistol_base -> 具体枪。
#   - ranged_damage 多数继承；range/dispersion/recoil 主要在弹药上，需两者相加。
#   - mod 里的 ascii_art 等无关定义会覆盖枪械本体，加载时需过滤。
#   - 每把枪的 variant/faults/item_vars.dirt 在存档物品实例里，用于状态扣分。
# ===========================================================================

_ITEM_DEFS: dict | None = None          # id/abstract -> 展开后的属性（继承已解析）
_AMMO_DEFAULT: dict | None = None       # 弹药类型 -> 默认弹药 item id
_SCORE_CACHE: dict[str, dict] = {}      # 世界名 -> 评分结果（按存档 mtime 失效）

# 物品大类（type -> 中文名）
_ITEM_CATEGORIES = {
    "GUN": "枪械", "AMMO": "弹药", "MAGAZINE": "弹匣", "GUNMOD": "枪配件",
    "ARMOR": "防具", "TOOL_ARMOR": "工具装", "PET_ARMOR": "宠物装",
    "TOOL": "工具", "COMESTIBLE": "食物/药品", "BOOK": "书籍",
    "GENERIC": "杂项", "BIONIC_ITEM": "义体", "CONTAINER": "容器",
    "MIGRATION": "杂项", "BATTERY": "电池",
}

# 常见弹药通用度（越常见分越高）
_COMMON_AMMO = {
    "9mm": 1.0, "45": 0.92, "40": 0.88, "380": 0.82, "38": 0.82,
    "223": 0.92, "556": 0.92, "308": 0.88, "762": 0.82, "545x39": 0.78,
    "3006": 0.78, "22": 0.9, "410shot": 0.85, "shot": 0.85,
    "57": 0.68, "9x18": 0.68, "32": 0.68, "44": 0.68, "10mm": 0.68,
    "50": 0.45, "700nx": 0.35, "40x46mm": 0.5,
}

# 故障扣分
_FAULT_PENALTY = {
    "fault_gun_dirt": 3, "fault_gun_unaccurized": 5,
    "fault_gun_blackpowder": 4, "fault_gun_chamber_spent": 2,
    "fault_gun_overheated": 3, "damaged": 3,
}


def _score_data_dir() -> str:
    """游戏 data 目录（含 json/ 与 mods/）。

    camp_data.json 的 game_dir 是仓库根（含 data/ 子目录），需再拼一层；
    兼容旧值直接指向 data/ 的情况。
    """
    gd = _data_dir()
    path = os.path.join(gd, "camp_data.json")
    candidate = None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            candidate = (json.load(fh) or {}).get("game_dir")
    except Exception:
        pass
    if candidate and os.path.isdir(os.path.join(candidate, "json")):
        return candidate
    if candidate and os.path.isdir(os.path.join(candidate, "data", "json")):
        return os.path.join(candidate, "data")
    # 回退：从工具目录推测 <repo>/data
    return os.path.abspath(os.path.join(gd, "..", "..", "..", "data"))


def _build_item_defs() -> tuple[dict, dict]:
    """加载全部物品定义并解析继承；返回 (展开字典, 弹药类型默认表)。"""
    global _ITEM_DEFS, _AMMO_DEFAULT
    if _ITEM_DEFS is not None and _AMMO_DEFAULT is not None:
        return _ITEM_DEFS, _AMMO_DEFAULT

    data_dir = _score_data_dir()
    raw: dict[str, dict] = {}
    ammo_default: dict[str, str] = {}
    item_types = {
        "GUN", "AMMO", "MAGAZINE", "TOOL", "TOOL_ARMOR", "GENERIC",
        "ARMOR", "COMESTIBLE", "BOOK", "BIONIC_ITEM", "GUNMOD", "PET_ARMOR",
    }
    # mod 先加载、原版后加载覆盖；避免 mod 的稀疏/自引用定义盖掉原版完整属性
    paths = glob.glob(os.path.join(data_dir, "mods", "*", "**", "*.json"), recursive=True)
    paths += glob.glob(os.path.join(data_dir, "json", "**", "*.json"), recursive=True)
    for fp in paths:
        try:
            with open(fp, "r", encoding="utf-8") as fh:
                arr = json.load(fh)
        except Exception:
            continue
        if not isinstance(arr, list):
            continue
        for o in arr:
            if not isinstance(o, dict):
                continue
            if o.get("type") == "ammunition_type":
                if isinstance(o.get("id"), str):
                    ammo_default[o["id"]] = o.get("default") or o["id"]
            key = o.get("id") or o.get("abstract")
            if not isinstance(key, str):
                continue
            typ = o.get("type")
            if typ and typ not in item_types and not o.get("abstract"):
                continue   # 跳过 ascii_art / recipe 等无关定义
            prev = raw.get(key)
            # 已有的枪械本体不被无关定义（如改名/贴图）覆盖
            if prev and (prev.get("ranged_damage") or prev.get("weapon_category")) \
               and not (o.get("ranged_damage") or o.get("weapon_category") or o.get("copy-from")):
                continue
            raw[key] = o

    def resolve(oid, seen=None):
        if seen is None:
            seen = set()
        if oid in seen or oid not in raw:
            return {}
        seen.add(oid)
        d = raw[oid]
        parent = d.get("copy-from")
        if isinstance(parent, list):
            parent = parent[0] if parent else None
        if parent == oid:      # mod 里偶见自引用稀疏定义，忽略
            parent = None
        props = resolve(parent, seen) if parent else {}
        for k in d.get("delete") or []:
            props.pop(k, None)
        props.update(d)
        for k, v in (d.get("relative") or {}).items():
            base = props.get(k)
            if isinstance(v, dict) and isinstance(base, dict):
                merged = dict(base)
                for kk, vv in v.items():
                    merged[kk] = (base.get(kk, 0) or 0) + vv if isinstance(vv, (int, float)) else vv
                props[k] = merged
            elif isinstance(v, (int, float)) and isinstance(base, (int, float)):
                props[k] = base + v
            elif isinstance(v, (int, float)):
                props[k] = v
        for k, v in (d.get("proportional") or {}).items():
            base = props.get(k)
            if isinstance(v, dict) and isinstance(base, dict):
                merged = dict(base)
                for kk, vv in v.items():
                    if isinstance(vv, (int, float)) and isinstance(base.get(kk), (int, float)):
                        merged[kk] = base[kk] * vv
                props[k] = merged
            elif isinstance(v, (int, float)) and isinstance(base, (int, float)):
                props[k] = base * v
        return props

    expanded = {k: resolve(k) for k in raw}
    _ITEM_DEFS, _AMMO_DEFAULT = expanded, ammo_default
    return expanded, ammo_default


def _num(v, default=0.0):
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return float(v)
    m = re.match(r"\s*(-?[\d.]+)", str(v))
    return float(m.group(1)) if m else default


def _item_def_name(iid: str, defs: dict) -> str:
    """定义的英文显示名（用于翻译表查询）。"""
    d = defs.get(iid) or {}
    n = d.get("name")
    if isinstance(n, dict):
        return n.get("str_sp") or n.get("str") or ""
    return str(n or "")


def _gun_category(d: dict, iid: str, name: str) -> str:
    cats = d.get("weapon_category") or []
    skill = d.get("skill") or ""
    text = (iid + " " + name).lower()
    if any("SHOTGUN" in c for c in cats) or "shotgun" in text:
        return "霰弹枪"
    if any("SMG" in c or "SUBMACHINE" in c for c in cats) or "smg" in text:
        return "冲锋枪"
    if any("LAUNCHER" in c for c in cats) or skill == "launcher":
        return "发射器"
    if any("RIFLE" in c for c in cats) or skill == "rifle" or "rifle" in text or "carbine" in text:
        return "步枪"
    if skill in ("pistol", "handguns") or "pistol" in text:
        return "手枪"
    return "其他枪械"


def _ammo_props(ammo_type: str, defs: dict, ammo_default: dict) -> dict:
    aid = ammo_default.get(ammo_type) or ammo_type
    ad = defs.get(aid) or {}
    dd = ad.get("damage") or {}
    return {
        "dmg": _num(dd.get("amount")) if isinstance(dd, dict) else 0.0,
        "range": _num(ad.get("range")),
        "dispersion": _num(ad.get("dispersion")),
        "recoil": _num(ad.get("recoil")),
    }


def _clip01(x: float) -> float:
    return max(0.0, min(100.0, x))


def _score_one(iid: str, inst: dict, defs: dict, ammo_default: dict,
               stock_rounds: dict) -> dict:
    """给单个物品实例算分。inst: {qty, charges, faults, variant, dirt_avg}。"""
    d = defs.get(iid) or {}
    typ = d.get("type") or "GENERIC"
    cat = _ITEM_CATEGORIES.get(typ, "杂项")
    name_en = _item_def_name(iid, defs)
    detail: list[str] = []
    scores: dict[str, int] = {}
    final = 50.0
    ammo_types: list[str] = []

    if typ == "GUN":
        cat = _gun_category(d, iid, name_en)
        ammo = d.get("ammo") or []
        if isinstance(ammo, str):
            ammo = [ammo]
        ammo_types = [a for a in ammo if isinstance(a, str)] or ["9mm"]
        ap = _ammo_props(ammo_types[0], defs, ammo_default)
        rd = d.get("ranged_damage") or {}
        gun_dmg = _num(rd.get("amount")) if isinstance(rd, dict) else _num(rd)
        eff_dmg = gun_dmg + ap["dmg"]
        dispersion = (_num(d.get("dispersion")) + ap["dispersion"]) or 500
        rng = _num(d.get("range")) + ap["range"]
        recoil = (_num(d.get("min_cycle_recoil")) + ap["recoil"]) or 600
        dur = _num(d.get("durability"), 5)
        weight = _num(d.get("weight"), 1000)
        modes = d.get("modes") or []
        auto = any(isinstance(m, list) and "AUTO" in m for m in modes)
        burst = any(isinstance(m, list) and "BURST" in m for m in modes)
        stock = stock_rounds.get(ammo_types[0], 0)
        scores = {
            "伤害": round(_clip01(eff_dmg / 45 * 100)),
            "精度": round(_clip01((900 - dispersion) / 860 * 100)),
            "射程": round(_clip01(rng / 45 * 100)),
            "可控": round(_clip01((1400 - recoil) / 1350 * 100) + (15 if auto else 7 if burst else 0)),
            "弹药": round(_clip01(_COMMON_AMMO.get(ammo_types[0], 0.55) * 70 +
                                   (min(30, math.log10(stock + 1) * 10) if stock > 0 else 0))),
            "可靠": round(_clip01(dur / 16 * 100)),
            "便携": round(_clip01((5000 - weight) / 4800 * 100)),
        }
        w = {"伤害": .26, "精度": .18, "射程": .10, "可控": .16,
             "弹药": .13, "可靠": .09, "便携": .08}
        final = sum(scores[k] * w[k] for k in w)
        detail = ["单发 %.0f" % eff_dmg, "射程 %.0f" % rng, "散布 %.0f" % dispersion,
                  "口径 " + ",".join(ammo_types) + " (营内 %d 发)" % stock]

    elif typ == "AMMO":
        dd = d.get("damage") or {}
        dmg = _num(dd.get("amount")) if isinstance(dd, dict) else 0
        apen = _num(dd.get("armor_penetration")) if isinstance(dd, dict) else 0
        rng = _num(d.get("range"))
        disp = _num(d.get("dispersion"))
        counts = _num(d.get("count"), 1)
        scores = {
            "伤害": round(_clip01(dmg / 45 * 100)),
            "穿甲": round(_clip01(apen / 15 * 100)),
            "射程": round(_clip01(rng / 45 * 100)),
            "精度": round(_clip01((900 - disp) / 860 * 100)),
            "通用": round(_clip01(_COMMON_AMMO.get(
                (d.get("ammo_type") or [""])[0] if isinstance(d.get("ammo_type"), list) else "", 0.5) * 100)),
        }
        w = {"伤害": .32, "穿甲": .18, "射程": .16, "精度": .16, "通用": .18}
        final = sum(scores[k] * w[k] for k in w)
        detail = ["单发 %.0f" % dmg, "穿甲 %.0f" % apen, "射程 %.0f" % rng,
                  "每盒 %d 发" % counts]

    elif typ in ("MAGAZINE", "GUNMOD"):
        cap = _num(d.get("capacity"))
        reload = _num(d.get("reload_time"), 100)
        vol = _num(d.get("volume"), 250)
        ammo = d.get("ammo_type") or []
        ammo_types = [a for a in ammo if isinstance(a, str)]
        common = max([_COMMON_AMMO.get(a, 0.55) for a in ammo_types] or [0.5])
        # 电池类弹药的 MAGAZINE 单列为「电池」，评分看容量/体积
        is_battery = bool(ammo_types) and all(a == "battery" for a in ammo_types)
        if is_battery:
            cat = "电池"
            wt = _num(d.get("weight"), 500)
            scores = {
                "容量": round(_clip01(math.log10(cap + 1) / 5 * 100)),
                "轻便": round(_clip01((2000 - wt) / 1950 * 100)),
                "小巧": round(_clip01((2000 - vol) / 1950 * 100)),
            }
            final = scores["容量"] * .55 + scores["轻便"] * .25 + scores["小巧"] * .2
            detail = ["容量 %.0f" % cap, "重 %.0fg" % wt]
            ammo_types = []
        else:
            scores = {
                "容量": round(_clip01(cap / 50 * 100)),
                "装填": round(_clip01((400 - reload) / 380 * 100)),
                "通用": round(common * 100),
                "轻便": round(_clip01((1500 - vol) / 1450 * 100)),
            }
            w = {"容量": .35, "装填": .25, "通用": .25, "轻便": .15}
            final = sum(scores[k] * w[k] for k in w)
            detail = ["容量 %d" % cap, "装填 %.0f" % reload,
                      "口径 " + (",".join(ammo_types) or "—")]

    elif typ in ("ARMOR", "TOOL_ARMOR", "PET_ARMOR"):
        armor = d.get("armor") or []
        # armor 形如 [["bash", 4], ["cut", 3], ...] 或 dict
        avgs = []
        if isinstance(armor, list):
            for a in armor:
                if isinstance(a, (list, tuple)) and len(a) >= 2:
                    avgs.append(_num(a[1]))
        prot = sum(avgs) / len(avgs) if avgs else 0
        thick = _num(d.get("material_thickness"))
        weight = _num(d.get("weight"), 1000)
        vol = _num(d.get("volume"), 1000)
        scores = {
            "防护": round(_clip01(prot / 10 * 100)),
            "厚度": round(_clip01(thick / 8 * 100)),
            "轻便": round(_clip01((3000 - weight) / 2900 * 100)),
            "不占空间": round(_clip01((4000 - vol) / 3900 * 100)),
        }
        w = {"防护": .45, "厚度": .20, "轻便": .20, "不占空间": .15}
        final = sum(scores[k] * w[k] for k in w)
        detail = ["平均护甲 %.1f" % prot, "厚度 %.1f" % thick,
                  "重 %.0fg" % weight]

    elif typ == "COMESTIBLE":
        ctype = d.get("comestible_type") or "FOOD"
        cal = _num(d.get("calories"))
        quench = _num(d.get("quench"))
        healthy = _num(d.get("healthy"))
        fun = _num(d.get("fun"))
        spoils = _num(d.get("spoils_in"))
        vitamins = d.get("vitamins") or {}
        vit_score = min(100, sum(abs(_num(v)) for v in vitamins.values()) * 4)
        if ctype == "MED":
            # 药品：疗效(healthy)优先，其次维生素/功能
            scores = {
                "疗效": round(_clip01(abs(healthy) / 20 * 100)),
                "营养/成分": round(vit_score),
                "便携": round(_clip01((1000 - _num(d.get("volume"), 500)) / 950 * 100)),
            }
            w = {"疗效": .6, "营养/成分": .25, "便携": .15}
            detail = ["药品", "healthy %.0f" % healthy, "维生素 %d 种" % len(vitamins)]
        else:
            # 食物：热量/补水/保鲜/心情
            keep = 100 if spoils <= 0 else round(_clip01(spoils / 43200 * 100))  # 30 天满分
            scores = {
                "热量": round(_clip01(cal / 900 * 100)),
                "补水": round(_clip01(quench / 50 * 100)),
                "保鲜": keep,
                "口感": round(_clip01((fun + 5) / 15 * 100)),
            }
            w = {"热量": .38, "补水": .22, "保鲜": .25, "口感": .15}
            detail = ["热量 %.0f" % cal, "补水 %.0f" % quench,
                      "保质 %s" % ("永久" if spoils <= 0 else "%d时" % round(spoils / 600))]
        final = sum(scores[k] * w[k] for k in w)

    elif typ == "TOOL":
        vol = _num(d.get("volume"), 500)
        weight = _num(d.get("weight"), 500)
        charges = _num(d.get("charges"))
        quality = d.get("qualities") or []
        nq = len(quality) if isinstance(quality, list) else 0
        scores = {
            "功能": round(_clip01(nq * 25)),
            "续航": round(_clip01(math.log10(charges + 1) * 30)),
            "轻便": round(_clip01((3000 - weight) / 2900 * 100)),
            "小巧": round(_clip01((2000 - vol) / 1950 * 100)),
        }
        w = {"功能": .4, "续航": .2, "轻便": .2, "小巧": .2}
        final = sum(scores[k] * w[k] for k in w)
        detail = ["质量 %d 项" % nq, "容量 %.0f" % charges]

    elif typ == "BOOK":
        intel = _num(d.get("intelligence"))
        time = _num(d.get("time"))
        vol = _num(d.get("volume"), 1000)
        scores = {
            "学习价值": round(_clip01(intel / 20 * 100)),
            "易读": round(_clip01((6000 - time) / 5800 * 100)),
            "轻便": round(_clip01((3000 - vol) / 2900 * 100)),
        }
        w = {"学习价值": .55, "易读": .25, "轻便": .2}
        final = sum(scores[k] * w[k] for k in w)
        detail = ["学习强度 %.0f" % intel, "耗时 %.0f" % time]

    else:
        # 杂项：以末世价值 + 轻便 + 可堆叠为通用分
        price = _num(d.get("price_postapoc") or d.get("price"))
        vol = _num(d.get("volume"), 1000)
        weight = _num(d.get("weight"), 1000)
        stack = _num(d.get("stack_size"), 1)
        scores = {
            "价值": round(_clip01(math.log10(price + 1) / 5 * 100)),
            "轻便": round(_clip01((3000 - weight) / 2900 * 100)),
            "小巧": round(_clip01((3000 - vol) / 2900 * 100)),
            "可堆叠": round(_clip01(math.log10(stack + 1) / 2 * 100)),
        }
        w = {"价值": .4, "轻便": .2, "小巧": .2, "可堆叠": .2}
        final = sum(scores[k] * w[k] for k in w)
        detail = ["末世价 %.0f" % price, "重 %.0fg" % weight]

    # 状态扣分（主要针对枪械/工具等有故障的物品）
    faults = sorted(set(inst.get("faults") or []))
    fault_pen = sum(_FAULT_PENALTY.get(f, 2) for f in faults)
    dirt_pen = min(6, _num(inst.get("dirt_avg")) / 1000 * 2)
    penalty = round(fault_pen + dirt_pen, 1)
    final = round(_clip01(final - penalty), 1)

    if faults:
        detail.append("故障:" + "/".join(f.replace("fault_gun_", "") for f in faults))
    variant = inst.get("variant")
    if variant and variant != iid:
        detail.append("变体 " + variant)

    return {
        "id": iid, "name_en": name_en, "category": cat, "type": typ,
        "qty": inst.get("qty", 1), "charges": inst.get("charges", 0),
        "cells": inst.get("cells", 0), "where": inst.get("where", ""),
        "final": final, "grade": ("S" if final >= 70 else "A" if final >= 60 else
                                  "B" if final >= 52 else "C" if final >= 45 else "D"),
        "scores": scores, "penalty": penalty,
        "faults": [f.replace("fault_gun_", "") for f in faults],
        "detail": " · ".join(detail),
        "ammo_types": ammo_types, "stock": stock_rounds.get(ammo_types[0], 0) if ammo_types else 0,
    }


def score_camp_items(world_name: str, refresh: bool = False) -> dict:
    """扫描营地投放点 inv_range 内物品并评分，返回排序结果。

    返回 {ok, camp, center, radius, items:[...], categories:[...], errors}
    """
    cache_key = world_name
    path = world_dir(world_name)
    master_path = os.path.join(path, "master.gsav")
    mtime = os.path.getmtime(master_path) if os.path.isfile(master_path) else 0
    cached = _SCORE_CACHE.get(cache_key)
    if cached and not refresh and cached.get("_mtime") == mtime:
        return cached["data"]

    defs, ammo_default = _build_item_defs()
    result: dict = {"ok": False, "camp": None, "center": [], "radius": 20,
                    "items": [], "categories": [], "errors": []}

    # 定位营地
    camps = []
    for om_file in sorted(glob.glob(os.path.join(path, "o.*"))):
        if not os.path.isfile(om_file):
            continue
        try:
            om = read_save_json(om_file)
        except Exception as exc:
            result["errors"].append("%s: %s" % (os.path.basename(om_file), exc))
            continue
        for c in om.get("camps") or []:
            camps.append(c)
    if not camps:
        result["errors"].append("该世界没有营地")
        _SCORE_CACHE[cache_key] = {"_mtime": mtime, "data": result}
        return result
    camp = camps[0]
    result["camp"] = {"name": camp.get("name") or "", "pos": camp.get("pos") or []}
    pos, dump = camp.get("pos") or [], camp.get("dumping_spot") or []
    if len(pos) < 2 or len(dump) < 2:
        result["errors"].append("营地缺少坐标")
        _SCORE_CACHE[cache_key] = {"_mtime": mtime, "data": result}
        return result
    try:
        ox, oy, oz = int(pos[0]), int(pos[1]), int(dump[2]) if len(dump) > 2 else 0
        cx, cy = int(dump[0]), int(dump[1])
    except (TypeError, ValueError):
        result["errors"].append("营地坐标格式错误")
        _SCORE_CACHE[cache_key] = {"_mtime": mtime, "data": result}
        return result
    radius = 20
    result["center"], result["radius"] = [cx, cy, oz], radius

    # 递归收集：inst 聚合每种物品的数量/充能/故障/脏污
    insts: dict[str, dict] = {}
    stock_rounds: dict[str, int] = {}

    def collect(obj, where=""):
        if isinstance(obj, dict):
            iid = obj.get("typeid")
            if isinstance(iid, str) and iid:
                rec = insts.setdefault(iid, {"qty": 0, "charges": 0, "cells": 0,
                                             "faults": set(), "dirt_vals": [],
                                             "variants": set(), "where": where})
                rec["qty"] += 1
                rec["cells"] += 1
                rec["charges"] += int(obj.get("charges") or 0)
                for f in (obj.get("faults") or []):
                    rec["faults"].add(str(f))
                if obj.get("variant"):
                    rec["variants"].add(str(obj["variant"]))
                iv = obj.get("item_vars") or {}
                if iv.get("dirt"):
                    try:
                        rec["dirt_vals"].append(float(iv["dirt"]))
                    except (TypeError, ValueError):
                        pass
                d = defs.get(iid) or {}
                # 弹药发数统计（该物品属于 AMMO 且非弹壳）
                if d.get("type") == "AMMO" and "casing" not in iid:
                    for at in (d.get("ammo_type") or []):
                        if isinstance(at, str):
                            stock_rounds[at] = stock_rounds.get(at, 0) + int(obj.get("charges") or 0)
            for c in obj.get("contents") or []:
                item = c[0] if isinstance(c, list) and c and isinstance(c[0], dict) else c
                collect(item, where)
        elif isinstance(obj, list):
            for x in obj:
                collect(x, where)

    files = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            files += glob.glob(os.path.join(path, "maps", "*",
                                            "%d.%d.%d.map" % (ox + dx, oy + dy, oz)))
    for fp in files:
        try:
            submaps = read_map_json(fp)
        except Exception:
            continue
        for smap in submaps if isinstance(submaps, list) else []:
            if not isinstance(smap, dict):
                continue
            coord = smap.get("coordinates") or []
            if len(coord) < 2:
                continue
            smx, smy = int(coord[0]), int(coord[1])
            flat = smap.get("items") or []
            i = 0
            while i + 2 < len(flat):
                lx, ly, stack = flat[i], flat[i + 1], flat[i + 2]
                i += 3
                gx, gy = smx * 12 + int(lx), smy * 12 + int(ly)
                if max(abs(gx - cx), abs(gy - cy)) <= radius:
                    collect(stack, "地面")
            for v in smap.get("vehicles") or []:
                vgx = smx * 12 + int(v.get("posx") or 0)
                vgy = smy * 12 + int(v.get("posy") or 0)
                if max(abs(vgx - cx), abs(vgy - cy)) <= radius + 3:
                    for p in v.get("parts") or []:
                        for it in p.get("items") or []:
                            collect(it, "载具")

    scored = []
    for iid, rec in insts.items():
        dirt_avg = sum(rec["dirt_vals"]) / len(rec["dirt_vals"]) if rec["dirt_vals"] else 0
        inst = {
            "qty": rec["qty"], "charges": rec["charges"], "cells": rec["cells"],
            "faults": list(rec["faults"]), "dirt_avg": dirt_avg,
            "variant": next(iter(rec["variants"])) if rec["variants"] else None,
            "where": rec["where"],
        }
        try:
            scored.append(_score_one(iid, inst, defs, ammo_default, stock_rounds))
        except Exception:
            continue
    scored.sort(key=lambda r: (-r["final"], -r["qty"], r["id"]))
    result["items"] = scored
    result["ok"] = True
    cats = {}
    for r in scored:
        c = cats.setdefault(r["category"], {"qty": 0, "kinds": 0, "top": None, "top_score": -1})
        c["qty"] += r["qty"]
        c["kinds"] += 1
        if r["final"] > c["top_score"]:
            c["top_score"], c["top"] = r["final"], r["id"]
    result["categories"] = [{"name": k, **v} for k, v in
                            sorted(cats.items(), key=lambda kv: -kv[1]["qty"])]

    _SCORE_CACHE[cache_key] = {"_mtime": mtime, "data": result}
    return result
