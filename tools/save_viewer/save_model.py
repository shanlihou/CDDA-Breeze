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

def build_camp_details(camp_raw: dict, blueprints: dict, groups: dict,
                       item_names: dict) -> dict:
    """复刻 src/basecamp.cpp:301 available_upgrades()，算出下一步可建。"""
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
        expansions.append({
            "index": idx,
            "type": etype,
            "label": expansion_label(etype, blueprints, groups),
            "dir": e.get("dir") or [],
            "pos": e.get("pos") or [],
            "provides": provides, "in_progress": prog,
            "resources": resources,
            "next_upgrades": nxt,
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
