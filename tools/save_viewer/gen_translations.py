#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 CDDA-Breeze 的 lang/po/zh_CN.po + lang/mo + 游戏数据生成中文本地化词典。

产出 translations.json（会被 PyInstaller 一起打进 exe）：
    {
      "zh": { 英文/内部 id : 中文 },
      "en": { 内部 id : 该 id 对应的英文显示名 },   # 只存与 key 不同的
      "meta": { ... }
    }

zh 词典包含三部分：
  1. .po 全量已翻译条目（含 msgctxt 上下文键 "ctxt\\x04msgid"、复数 msgstr[0]）
  2. .mo 里 .po 没覆盖到的条目（兜底）
  3. 内部 id 别名：派系 id、NPC 职业 id、物品 id、蓝图 id、任务定义 id、
     营地任务 id（从 src/mission_companion.cpp 抽取）、关系 flag、编辑器字段名

用法：
    python gen_translations.py [--game-dir F:/shgithub/cpp/CDDA-Breeze]
                               [--out translations.json]
"""
from __future__ import annotations

import argparse
import datetime as dt
import gettext
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_GAME_DIR = os.path.abspath(os.path.join(HERE, "..", ".."))

# ---------------------------------------------------------------- 自建别名（.po 里没有的界面/内部标识）

FACTION_FLAGS = {
    "defends your space": "保卫你的领地",
    "lets you in": "允许进入",
    "guard your stuff": "替你看守物品",
    "watch your back": "掩护你",
    "knows your voice": "认得你的声音",
    "share my stuff": "分享物资",
    "kill on sight": "见即击杀",
}

FACTION_FIELDS = {
    "likes_u": "好感 likes_u",
    "respects_u": "尊重 respects_u",
    "trusts_u": "信任 trusts_u",
    "food_supply": "粮仓 kcal",
    "conquer_degree": "征服度",
    "days_required_to_submit_resources": "上贡间隔",
    "today_contribution": "今日贡献",
    "total_contribution": "累计贡献",
    "size": "规模",
    "power": "战力",
    "wealth": "财富",
    "FACTION_CAMP": "营地成员",
    "UNKNOWN": "未知",
}

OPINION_FIELDS = {
    "trust": "信任", "anger": "愤怒", "fear": "畏惧", "value": "重视",
    "owed": "欠情", "familiarity": "熟悉度", "sold": "已交易",
    "bought": "已收购", "total": "累计", "fear_trait": "畏惧特质",
}

CAMP_MISSION_PREFIX = {
    "Camp_Upgrade": "扩建营地",
    "Camp_Crafting": "营地制作",
    "Camp_Emergency_Recall": "紧急召回",
    "Camp_Assign_Jobs": "分配工作",
    "Camp_Assign_Workers": "分配工人",
    "Camp_Abandon": "放弃营地",
    "Camp_Foraging": "采集食物",
    "Camp Foraging": "采集食物",
    "Camp_Combat Patrol": "战斗巡逻",
}

# src/mission.h:60-79 mission_goal 枚举（任务定义里的 goal 字段）
MISSION_GOALS = {
    "MGOAL_NULL": "无特定目标",
    "MGOAL_GO_TO": "到达指定大地图格",
    "MGOAL_GO_TO_TYPE": "到达指定类型地点",
    "MGOAL_FIND_ITEM": "取得指定物品",
    "MGOAL_FIND_ANY_ITEM": "取得带任务标记的物品",
    "MGOAL_FIND_ITEM_GROUP": "取得指定物品组中的物品",
    "MGOAL_FIND_MONSTER": "找回友好怪物",
    "MGOAL_FIND_NPC": "找到指定 NPC",
    "MGOAL_ASSASSINATE": "刺杀指定 NPC",
    "MGOAL_KILL_MONSTER": "击杀指定怪物",
    "MGOAL_KILL_MONSTER_TYPE": "击杀指定数量的同类怪物",
    "MGOAL_KILL_NEMESIS": "击杀宿敌",
    "MGOAL_RECRUIT_NPC": "招募指定 NPC",
    "MGOAL_RECRUIT_NPC_CLASS": "招募指定职业的 NPC",
    "MGOAL_COMPUTER_TOGGLE": "启动指定终端",
    "MGOAL_KILL_MONSTER_SPEC": "击杀指定物种的怪物",
    "MGOAL_TALK_TO_NPC": "与指定 NPC 交谈",
    "MGOAL_CONDITION": "达成动态条件后回报",
    "MISSION_NULL": "无后续任务",
    "No_Mission": "无任务",
}

# 营地 blueprint_requires / provides 里的功能 token 不是游戏文本，.po 里没有译文。
# 按构词拼一个可读中文名（原 id 仍可在「英文原文 / 中英双语」模式下看到）。
TOKEN_WORDS = {
    "E": "东", "ENE": "东北偏东", "NE": "东北", "N": "北", "NNE": "东北偏北",
    "W": "西", "WNW": "西北偏西", "NW": "西北", "NNW": "西北偏北",
    "S": "南", "SE": "东南", "SSE": "东南偏南", "ESE": "东南偏东",
    "SW": "西南", "SSW": "西南偏南", "WSW": "西南偏西",
    "mideast": "中段偏东", "midwest": "中段偏西", "center": "中央", "central": "中央",
    "room": "房间", "rooms": "房间", "bed": "床铺", "beds": "床铺",
    "strawbed": "草铺", "wall": "墙", "walls": "墙", "roof": "屋顶",
    "floor": "地板", "door": "门", "window": "窗", "trench": "壕沟",
    "trenches": "壕沟", "courtyard": "庭院", "courtyards": "庭院",
    "kitchen": "厨房", "canteen": "食堂", "workshop": "工坊", "forge": "锻炉",
    "blacksmith": "铁匠", "brewery": "酿酒", "farm": "农场", "field": "田地",
    "chicken": "鸡", "coop": "舍", "salt": "盐", "pan": "田", "well": "水井",
    "radio": "无线电", "tower": "塔", "lookout": "瞭望", "cellar": "地窖",
    "root": "地下", "storage": "储藏", "bunker": "掩体", "concrete": "混凝土",
    "wood": "木", "log": "原木", "logs": "原木", "plank": "木板",
    "fire": "火", "fireplace": "壁炉", "stove": "炉灶", "light": "照明",
    "power": "电力", "solar": "太阳能", "water": "供水", "pipe": "管道",
    "pipes": "管道", "recycling": "回收", "dismantling": "拆解", "sorting": "分拣",
    "crafting": "制作", "recipes": "配方", "recipe": "配方", "basic": "基础",
    "cooking": "烹饪", "custom": "自定义", "advanced": "进阶", "tools": "工具",
    "weapons": "武器", "armor": "护甲", "medical": "医疗", "chem": "化学",
    "electronics": "电子", "tailoring": "裁缝", "mechanics": "机械",
    "farming": "耕作", "survival": "生存", "trapping": "陷阱", "hunting": "狩猎",
    "fortification": "工事", "fortifications": "工事", "defense": "防御",
    "recruiting": "招募", "scouting": "侦察", "combat": "战斗", "patrol": "巡逻",
    "expansion": "扩建", "upgrade": "升级", "construction": "施工",
    "materials": "材料", "supplies": "物资", "food": "食物", "fuel": "燃料",
    "garage": "车库", "vehicle": "载具", "parking": "停车", "ramp": "坡道",
    "library": "图书", "lab": "实验室", "infirmary": "医务室", "barracks": "宿舍",
    "latrine": "厕所", "shower": "淋浴", "kitchenette": "小厨房",
    # 小写方位与单词型营地功能（blueprint_resources 里大量出现）
    "east": "东", "west": "西", "north": "北", "south": "南",
    "northeast": "东北", "northwest": "西北", "southeast": "东南", "southwest": "西南",
    "fermenting": "发酵", "firewood": "木柴", "gathering": "采集",
    "logging": "伐木", "pantry": "食品储藏", "patroling": "巡逻",
    "patrolling": "巡逻", "relaying": "中转", "reseeding": "补种",
    "stables": "马厩", "trapping": "陷阱", "plowing": "耕地",
    "planting": "播种", "harvesting": "收割", "foraging": "觅食",
}

TOKEN_EXACT = {
    "Salt_Pan": "盐田", "chicken_coop": "鸡舍", "dismantling": "拆解工位",
    "blacksmith": "铁匠铺", "brewery": "酿酒坊", "fbm_no_dig": "免挖掘地基",
    "fbbb": "初始营地", "fbmh_0": "模块化营地·一期", "fbmh_2": "模块化营地·二期",
    "fbmc_fire_lookout_tower_radio": "瞭望塔无线电",
    "fbmc_fire_lookout_tower_root_cellar": "瞭望塔地下储藏室",
    "fbmc_fire_lookout_tower_beds_0": "瞭望塔床铺（一期）",
    "fbmc_fire_lookout_tower_beds_1": "瞭望塔床铺（二期）",
}

TOKEN_NOISE = {
    "fbmh", "fbmc", "fbbb", "fbm", "fbc", "fbh", "fbf", "fbase", "fb",
    "faction", "base", "modular", "hub", "camp", "version", "v", "type",
    "field", "common", "generic", "new", "old", "the", "and", "of",
}


def humanize_token(token: str) -> str:
    """fbmh_2_room_ENE -> 房间·东北偏东；无法解释时返回空串（保留原 id）。"""
    if token in TOKEN_EXACT:
        return TOKEN_EXACT[token]
    bits = []
    for part in re.split(r"[_\-]", token):
        if not part or part.isdigit() or part.lower() in TOKEN_NOISE:
            continue
        if part in TOKEN_WORDS:
            bits.append(TOKEN_WORDS[part])
        elif part.lower() in TOKEN_WORDS:
            bits.append(TOKEN_WORDS[part.lower()])
        else:
            bits.append(part)
    if not bits or len(bits) == 1 and bits[0] == token:
        return ""
    return "·".join(bits)


DIRECTION_TAGS = {
    "[B]": "[主基地]", "[N]": "[北]", "[NE]": "[东北]", "[E]": "[东]",
    "[SE]": "[东南]", "[S]": "[南]", "[SW]": "[西南]", "[W]": "[西]",
    "[NW]": "[西北]",
}

def has_latin(s: str) -> bool:
    return bool(re.search(r"[A-Za-z]", s or ""))


def tr_value(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for k in ("str", "str_sp", "ctxt", "raw"):
            if isinstance(value.get(k), str):
                return value[k]
    return ""


def parse_json(path: str):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        try:
            return json.loads(text)
        except Exception:
            cleaned = re.sub(r"^\s*//.*$", "", text, flags=re.M)
            return json.loads(cleaned)
    except Exception:
        return None


def as_list(obj):
    return obj if isinstance(obj, list) else ([obj] if obj is not None else [])


def po_unquote(fragment: str) -> str:
    fragment = fragment.strip()
    if not fragment.startswith('"'):
        return ""
    # PO 字符串语法与 JSON 基本一致；少数 \x / 八进制转义回退到手工处理。
    try:
        return json.loads(fragment)
    except Exception:
        body = fragment[1:fragment.rfind('"')]
        return (body.replace(r"\n", "\n").replace(r"\t", "\t")
                .replace(r'\"', '"').replace(r"\\", "\\"))


# ---------------------------------------------------------------- .po 解析

def parse_po(path: str):
    """返回 (plain, ctx, stats)。跳过 header / fuzzy / 未翻译 / 中文=英文 的条目。"""
    plain: dict[str, str] = {}
    ctx: dict[str, str] = {}
    stats = {"entries": 0, "fuzzy": 0, "untranslated": 0, "plural": 0, "ctx": 0}
    cur = {"ctxt": None, "id": None, "plural": None, "str": None, "str0": None}
    mode = None
    fuzzy = False

    def flush():
        nonlocal cur, mode, fuzzy, stats
        mid, zh = cur["id"], cur["str0"] if cur["plural"] else cur["str"]
        if fuzzy:
            stats["fuzzy"] += 1
        elif mid and zh and zh != mid and not (mid.isascii() and zh.isascii()):
            stats["entries"] += 1
            if cur["plural"]:
                stats["plural"] += 1
            if cur["ctxt"]:
                stats["ctx"] += 1
                ctx.setdefault(cur["ctxt"] + "\x04" + mid, zh)
            else:
                plain.setdefault(mid, zh)
        cur = {"ctxt": None, "id": None, "plural": None, "str": None, "str0": None}
        mode = None
        fuzzy = False

    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\r\n")
            if not line.strip():
                if cur["id"] is not None or cur["ctxt"] is not None:
                    flush()
                continue
            if line.startswith("#"):
                if line.startswith("#,") and "fuzzy" in line:
                    fuzzy = True
                continue
            if line.startswith("msgctxt "):
                cur["ctxt"] = po_unquote(line[8:])
                mode = "ctxt"
            elif line.startswith("msgid_plural "):
                cur["plural"] = po_unquote(line[13:])
                mode = "plural"
            elif line.startswith("msgid "):
                cur["id"] = po_unquote(line[6:])
                mode = "id"
            elif line.startswith("msgstr["):
                m = re.match(r"msgstr\[(\d+)\]\s*(.*)", line)
                if m:
                    val = po_unquote(m.group(2))
                    if m.group(1) == "0":
                        cur["str0"] = val
                        mode = "str0"
                    else:
                        mode = None
                else:
                    mode = None
            elif line.startswith("msgstr "):
                cur["str"] = po_unquote(line[7:])
                mode = "str"
            elif line.startswith('"'):
                part = po_unquote(line)
                if mode == "ctxt":
                    cur["ctxt"] = (cur["ctxt"] or "") + part
                elif mode == "id":
                    cur["id"] = (cur["id"] or "") + part
                elif mode == "plural":
                    cur["plural"] = (cur["plural"] or "") + part
                elif mode == "str":
                    cur["str"] = (cur["str"] or "") + part
                elif mode == "str0":
                    cur["str0"] = (cur["str0"] or "") + part
    if cur["id"] is not None:
        flush()
    return plain, ctx, stats


def parse_mo(path: str):
    """GNUTranslations 的 catalog 作为 .po 的补充。"""
    plain: dict[str, str] = {}
    ctx: dict[str, str] = {}
    if not os.path.isfile(path):
        return plain, ctx
    try:
        with open(path, "rb") as fh:
            cat = gettext.GNUTranslations(fh)._catalog
    except Exception:
        return plain, ctx
    for key, val in cat.items():
        if not isinstance(key, str) or not key:
            continue
        if isinstance(val, tuple):
            val = val[0] if val else ""
        if not isinstance(val, str) or not val:
            continue
        # 复数条目在 MO 里是 "singular\0plural"
        msgid = key.split("\x00", 1)[0]
        en = msgid.split("\x04", 1)[1] if "\x04" in msgid else msgid
        if not en or val == en:
            continue
        if "\x04" in msgid:
            ctx.setdefault(msgid, val)
        else:
            plain.setdefault(en, val)
    return plain, ctx


# ---------------------------------------------------------------- 别名抽取

def load_camp_data(path: str) -> dict:
    if not os.path.isfile(path):
        print("警告：找不到 %s，请先运行 gen_camp_data.py" % path)
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def add_alias(zh: dict, en: dict, key: str, english: str, lookup: dict):
    """内部 id -> 英文显示名 -> 中文；无译文时至少显示英文显示名而非裸 id。

    本 fork 的部分 JSON 本来就是中文（如「扩大票据生产」），此时 english
    本身就是最终中文名，直接映射即可。
    """
    if not key or key in zh:
        return
    english = english or key
    translated = lookup.get(english) or lookup.get(english.lower())
    display = translated or english
    if display and display != key:
        zh[key] = display
        if english != key and has_latin(english):
            en[key] = english


def build_aliases(game_dir: str, camp_data: dict, lookup: dict):
    zh: dict[str, str] = {}
    en: dict[str, str] = {}

    # 1) 派系 id
    p = os.path.join(game_dir, "data", "json", "npcs", "factions.json")
    for r in as_list(parse_json(p)):
        if isinstance(r, dict) and r.get("id") and r.get("name"):
            add_alias(zh, en, str(r["id"]), tr_value(r.get("name")), lookup)
    zh.setdefault("your_followers", "你的随从")
    zh.setdefault("amf", "叛变的同伴 (AMF)")
    zh.setdefault("no_faction", "无派系")

    # 2) NPC 职业 id（type: npc_class）
    class_files = glob.glob(os.path.join(game_dir, "data", "json", "npcs", "**", "*.json"),
                            recursive=True)
    class_files += glob.glob(os.path.join(game_dir, "data", "mods", "**", "*.json"),
                             recursive=True)
    for p in class_files:
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        if '"npc_class"' not in text:
            continue
        for r in as_list(parse_json(p)):
            if isinstance(r, dict) and r.get("type") == "npc_class" and r.get("id"):
                name = tr_value(r.get("name"))
                if name:
                    add_alias(zh, en, str(r["id"]), name, lookup)

    # 3) 任务定义 id
    for mid, m in (camp_data.get("missions") or {}).items():
        add_alias(zh, en, mid, m.get("name") or "", lookup)

    # 4) 蓝图 id + provides 里的建筑/功能 token
    blueprints = camp_data.get("blueprints") or {}
    for bid, b in blueprints.items():
        add_alias(zh, en, bid, b.get("name") or "", lookup)
    # 4b) 蓝图前置/提供/材料的内部功能 token（.po 里没有，按构词生成可读中文）
    for b in blueprints.values():
        for field in ("requires", "provides", "excludes", "resources"):
            value = b.get(field)
            if isinstance(value, dict):
                keys = list(value.keys())
            elif isinstance(value, list):
                keys = [x for x in value if isinstance(x, str)]
            else:
                keys = []
            for tok in keys:
                if not isinstance(tok, str) or tok in lookup or tok in zh:
                    continue
                label = humanize_token(tok)
                if label:
                    zh[tok] = label
                    en.setdefault(tok, tok)
    # 5) 物品 id（地面物资）
    for iid, name in (camp_data.get("item_names") or {}).items():
        add_alias(zh, en, iid, name, lookup)
    # 6) 扩建组描述（有些 key 直接作 label）
    for gid, g in (camp_data.get("expansion_groups") or {}).items():
        add_alias(zh, en, gid, g.get("description") or "", lookup)

    # 7) 营地任务 id -> src/mission_companion.cpp 的 to_translation 描述
    cpp = os.path.join(game_dir, "src", "mission_companion.cpp")
    if os.path.isfile(cpp):
        with open(cpp, "r", encoding="utf-8", errors="replace") as fh:
            src = fh.read()
        pat = re.compile(r'"(Camp_[^"\s]*(?: [^"\s]+)?)"\s*,\s*(?://[^\n]*\n\s*)?'
                         r'(?:to_translation|no_translation)\(\s*"((?:[^"\\]|\\.)*)"', re.S)
        for mid, action in pat.findall(src):
            key = mid.strip()
            # 源码是 C 字符串 "....\n"，.po 的 msgid 是真实换行，需解码后再查。
            try:
                action = json.loads('"' + action + '"')
            except Exception:
                action = action.replace("\\n", "\n")
            plain_action = action.strip()
            if plain_action:
                add_alias(zh, en, key, action, lookup)
                # 同时登记去换行的形式，方便 L() 用短串查询
                if plain_action != action and plain_action not in lookup:
                    zh.setdefault(plain_action, (lookup.get(action) or plain_action).strip())
    # 营地任务 id 的纯显示名（不带源码尾随换行）
    for k, v in list(zh.items()):
        if k.startswith("Camp_"):
            if isinstance(v, str):
                zh[k] = v.strip()
            if isinstance(en.get(k), str):
                en[k] = en[k].strip()
    for key, val in CAMP_MISSION_PREFIX.items():
        zh.setdefault(key, val)
        en.setdefault(key, key)

    # 8) 自建标签
    for group in (FACTION_FLAGS, FACTION_FIELDS, OPINION_FIELDS,
                  MISSION_GOALS, DIRECTION_TAGS):
        for k, v in group.items():
            zh.setdefault(k, v)
            en.setdefault(k, k)
    return zh, en


# ---------------------------------------------------------------- 主流程

def main():
    ap = argparse.ArgumentParser(description="生成 CDDA 中文本地化词典")
    ap.add_argument("--game-dir", default=DEFAULT_GAME_DIR)
    ap.add_argument("--out", default=os.path.join(HERE, "translations.json"))
    args = ap.parse_args()
    game_dir = os.path.abspath(args.game_dir)

    po = os.path.join(game_dir, "lang", "po", "zh_CN.po")
    mo = os.path.join(game_dir, "lang", "mo", "zh_CN", "LC_MESSAGES", "cataclysm-dda.mo")
    if not os.path.isfile(po):
        print("错误：找不到翻译文件 %s" % po)
        return 1

    print("解析 .po：", po)
    plain_po, ctx_po, stats = parse_po(po)
    print("  .po 有效条目 %d（复数 %d / 上下文 %d / fuzzy %d）" %
          (stats["entries"], stats["plural"], stats["ctx"], stats["fuzzy"]))
    plain_mo, ctx_mo = parse_mo(mo)
    print("  .mo 补充 %d 条" % len(plain_mo))

    zh = dict(plain_mo)
    ctx = dict(ctx_mo)
    zh.update(plain_po)          # .po 优先（更新更全）
    ctx.update(ctx_po)
    # 上下文键也放进 zh，供 L(s, ctxt=...) 直接查；并按 msgid 补一份无上下文键
    for k, v in ctx.items():
        zh.setdefault(k, v)
        if "\x04" in k:
            zh.setdefault(k.split("\x04", 1)[1], v)
    lookup = dict(zh)

    camp = load_camp_data(os.path.join(HERE, "camp_data.json"))
    alias_zh, alias_en = build_aliases(game_dir, camp, lookup)

    # 覆盖率只统计「确实是英文」的字符串；本 fork 部分 JSON 本来就是中文。
    def cov(values):
        vals = [v for v in values if isinstance(v, str) and v and has_latin(v)
                and v not in ("—", "-")]
        hit = sum(1 for v in vals if v in lookup)
        return "%d/%d (%.1f%%)" % (hit, len(vals), 100 * hit / len(vals) if vals else 0)

    coverage = {
        "blueprint_names": cov([b.get("name") for b in (camp.get("blueprints") or {}).values()]),
        "blueprint_descriptions": cov([b.get("description") for b in (camp.get("blueprints") or {}).values()]),
        "mission_names": cov([m.get("name") for m in (camp.get("missions") or {}).values()]),
        "mission_describes": cov([m.get("describe") for m in (camp.get("missions") or {}).values()]),
        "item_names": cov(list((camp.get("item_names") or {}).values())),
    }
    print("  覆盖率：", json.dumps(coverage, ensure_ascii=False))

    # 别名最后写入，保证内部 id 不被普通词条覆盖
    # 但如果 .po 里已有同名 key 且是游戏文本，保留 .po（避免把 "log" 之类误换）
    overridden = 0
    for k, v in alias_zh.items():
        if k not in zh or re.fullmatch(r"[A-Za-z0-9_.\-\[\] ]+", k):
            zh[k] = v
            overridden += 1
    payload = {
        "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": os.path.relpath(po, game_dir).replace("\\", "/"),
        "game_dir": game_dir,
        "zh": zh,
        "en": alias_en,
        "meta": {
            "po_entries": stats["entries"], "mo_entries": len(plain_mo),
            "aliases": len(alias_zh), "total": len(zh),
            "coverage": coverage,
        },
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    print("已写入 %s（%.1f MB，%d 条）" %
          (args.out, os.path.getsize(args.out) / 1048576, len(zh)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
