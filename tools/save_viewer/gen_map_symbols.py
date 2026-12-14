#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 data/json 抽取地形 / 家具 / 大地图地形的 symbol+color+name，生成 map_symbols.json。

地图查看器靠这个文件把 t_fungus 之类的 id 画成带颜色的 ASCII 符号（游戏本身也是这么画的）。
游戏 JSON 更新后重新生成即可：

    python gen_map_symbols.py [--game-dir F:/shgithub/cpp/CDDA-Breeze]
                              [--out map_symbols.json]
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_GAME_DIR = os.path.abspath(os.path.join(HERE, "..", ".."))

# CDDA 的 16 色 curses 调色板（src/color.cpp 里的 color_pair 索引）
PALETTE = {
    "black": "#000000",
    "dark_gray": "#5c5c5c",
    "light_gray": "#9e9e9e",
    "white": "#ffffff",
    "red": "#b03030",
    "green": "#3a8a3a",
    "brown": "#8a6a30",
    "blue": "#3050b0",
    "cyan": "#30908a",
    "magenta": "#8a308a",
    "pink": "#d050d0",
    "light_red": "#e05050",
    "light_green": "#50c050",
    "light_blue": "#5080e0",
    "light_cyan": "#50d0d0",
    "yellow": "#d0c040",
}


def color_hex(name: str) -> str:
    """把 CDDA 颜色名转成 hex。支持 c_/i_ 前缀（反色按基色处理）。"""
    if not isinstance(name, str) or not name:
        return PALETTE["light_gray"]
    raw = name.strip().lower()
    for prefix in ("c_", "i_"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
    if raw in PALETTE:
        return PALETTE[raw]
    # 形如 "white_red"（前景_背景）只取前景
    head = raw.split("_")[0]
    if head in PALETTE:
        return PALETTE[head]
    for key in sorted(PALETTE, key=len, reverse=True):
        if raw.startswith(key):
            return PALETTE[key]
    return PALETTE["light_gray"]


def tr(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for k in ("str", "str_sp", "str_pl"):
            if isinstance(value.get(k), str):
                return value[k]
    if isinstance(value, list):
        return " / ".join(tr(v) for v in value if tr(v))
    return ""


def parse_json(path: str):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    try:
        return json.loads(text)
    except Exception:
        pass
    cleaned = re.sub(r"^\s*//.*$", "", text, flags=re.M)
    cleaned = re.sub(r"(?<!:)//(?!\"/)[^\n]*$", "", cleaned, flags=re.M)
    try:
        return json.loads(cleaned)
    except Exception:
        return None


def as_list(obj):
    return obj if isinstance(obj, list) else ([obj] if obj is not None else [])


def pick(val, i):
    """symbol / color 既可能是单值，也可能是与 id 列表等长的数组。"""
    if isinstance(val, list):
        return val[i] if i < len(val) else (val[0] if val else "")
    return val


def first_symbol(val) -> str:
    s = tr(val)
    if not s:
        return "?"
    # 家具/地形里有 "LINE_XOXO" 这类线条宏，退化成单字符更好画
    if len(s) > 2:
        return s[0]
    return s


def collect(game_dir: str):
    root = os.path.join(game_dir, "data", "json")
    terrain, furniture, omt = {}, {}, {}
    terrain_flags = {}     # 地形 id -> flags 列表（支撑计算用）
    inherits = []          # (target_dict, id, copy_from) 延迟解析 copy-from
    flag_inherits = []     # (ids, copy_from) 地形 flags 继承
    for path in sorted(glob.glob(os.path.join(root, "**", "*.json"), recursive=True)):
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        has_symbol = '"symbol"' in text or '"sym"' in text
        has_flags = '"flags"' in text
        if not has_symbol and not has_flags:
            continue
        data = parse_json(path)
        for obj in as_list(data):
            if not isinstance(obj, dict):
                continue
            typ = obj.get("type")
            if typ not in ("terrain", "furniture", "overmap_terrain"):
                continue
            if obj.get("abstract"):
                continue
            ids = [str(x) for x in as_list(obj.get("id")) if x]
            if not ids:
                continue
            if typ == "terrain" and "flags" in obj:
                fl = [str(f) for f in as_list(obj.get("flags")) if f]
                for tid in ids:
                    terrain_flags[tid] = fl
                if obj.get("copy-from"):
                    flag_inherits.append((ids, str(obj["copy-from"])))
            if not has_symbol:
                continue
            target = terrain if typ == "terrain" else (furniture if typ == "furniture" else omt)
            # 大地图地形用 "sym"，tile 地形/家具用 "symbol"
            sym_src = obj.get("symbol", obj.get("sym"))
            col_src = obj.get("color")
            name_src = obj.get("name")
            for i, tid in enumerate(ids):
                sym = first_symbol(pick(sym_src, i))
                col = color_hex(tr(pick(col_src, i)))
                name = tr(name_src[i] if isinstance(name_src, list) and i < len(name_src) else name_src)
                # 后来的定义覆盖前面的（与游戏 JSON 后加载覆盖一致）
                target[tid] = [sym, col, name]
            if obj.get("copy-from"):
                inherits.append((target, ids, str(obj["copy-from"])))

    # copy-from 只补缺失项，一级即可覆盖绝大多数（如 road_nesw 继承 road）
    for target, ids, parent in inherits:
        src = target.get(parent)
        if not src:
            continue
        for tid in ids:
            entry = target.get(tid)
            if not entry:
                continue
            if entry[0] == "?":
                entry[0] = src[0]
            if entry[2] == "":
                entry[2] = src[2]
            if entry[1] == PALETTE["light_gray"] and src[1]:
                entry[1] = src[1]
    # flags 继承：子地形没显式写 flags 时沿用父地形
    for ids, parent in flag_inherits:
        pf = terrain_flags.get(parent)
        if not pf:
            continue
        for tid in ids:
            if tid not in terrain_flags:
                terrain_flags[tid] = pf
    return terrain, furniture, omt, terrain_flags


def main():
    ap = argparse.ArgumentParser(description="生成地图符号表")
    ap.add_argument("--game-dir", default=DEFAULT_GAME_DIR)
    ap.add_argument("--out", default=os.path.join(HERE, "map_symbols.json"))
    args = ap.parse_args()
    game_dir = os.path.abspath(args.game_dir)
    if not os.path.isdir(os.path.join(game_dir, "data", "json")):
        print("错误：找不到 %s/data/json，请用 --game-dir 指定仓库根目录" % game_dir)
        return 1

    terrain, furniture, omt, terrain_flags = collect(game_dir)
    payload = {
        "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "game_dir": game_dir,
        "palette": PALETTE,
        "terrain": terrain,
        "furniture": furniture,
        "overmap_terrain": omt,
        "terrain_flags": terrain_flags,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    print("地形 %d / 家具 %d / 大地图地形 %d" % (len(terrain), len(furniture), len(omt)))
    print("已写入 %s（%.1f KB）" % (args.out, os.path.getsize(args.out) / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())
