#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 CDDA-Breeze 仓库的 data/ 抽取营地蓝图配方与任务定义，生成 camp_data.json。

这个静态文件会被 PyInstaller 一起打进 exe，使打包后的 APP 不依赖仓库目录。
游戏 JSON 更新后重新运行本脚本即可：

    python gen_camp_data.py [--game-dir F:/shgithub/cpp/CDDA-Breeze]
                            [--out camp_data.json]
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


def tr(value) -> str:
    """CDDA 的 translation 字段可能是字符串或 {"str":...}/{"str_sp":...}。"""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for k in ("str", "str_sp", "ctxt", "raw"):
            if isinstance(value.get(k), str):
                return value[k]
    return ""


def parse_json(path: str):
    """CDDA JSON 偶尔带 // 注释，先按标准 JSON 读，失败再清洗。"""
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


def norm_requirements(items) -> dict[str, int]:
    """blueprint_requires / provides / excludes：[{id, amount?}] 或 [str]。"""
    out: dict[str, int] = {}
    for x in as_list(items):
        if isinstance(x, str):
            out[x] = out.get(x, 0) + 1
        elif isinstance(x, dict) and x.get("id"):
            key = str(x["id"])
            try:
                amount = int(x.get("amount", 1) or 1)
            except (TypeError, ValueError):
                amount = 1
            out[key] = out.get(key, 0) + amount
    return out


def iter_json_files(root: str):
    for p in sorted(glob.glob(os.path.join(root, "**", "*.json"), recursive=True)):
        yield p


def load_blueprints(game_dir: str) -> dict:
    base = os.path.join(game_dir, "data", "json", "recipes", "basecamps")
    out = {}
    files = list(iter_json_files(base))
    for p in files:
        data = parse_json(p)
        for r in as_list(data):
            if not isinstance(r, dict) or r.get("type") != "recipe":
                continue
            if not r.get("result"):
                continue
            if not any(k in r for k in ("blueprint_provides", "blueprint_requires",
                                        "blueprint_name", "blueprint_excludes")):
                continue
            bid = str(r["result"])
            out[bid] = {
                "id": bid,
                "name": tr(r.get("blueprint_name")) or tr(r.get("name")) or bid,
                "description": tr(r.get("description")),
                "time": tr(r.get("time")),
                "requires": norm_requirements(r.get("blueprint_requires")),
                "provides": norm_requirements(r.get("blueprint_provides")),
                "excludes": norm_requirements(r.get("blueprint_excludes")),
                "resources": [str(x) for x in as_list(r.get("blueprint_resources"))],
                "components": r.get("components") or [],
                "category": tr(r.get("category")),
            }
    return out


def load_missions(game_dir: str) -> dict:
    out = {}
    roots = [
        os.path.join(game_dir, "data", "json"),
        os.path.join(game_dir, "data", "mods"),
    ]
    files = []
    for root in roots:
        if os.path.isdir(root):
            files.extend(iter_json_files(root))
    # 同一个 id 可能被 mod 复用成完全不同的任务；核心 data/json 语义稳定，
    # 因此先扫核心并优先保留，mod 只补充核心里没有的 id。
    for p in files:
        is_mod = os.path.join("data", "mods") in p
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        if '"mission_definition"' not in text:
            continue
        data = parse_json(p)
        for r in as_list(data):
            if not isinstance(r, dict) or r.get("type") != "mission_definition":
                continue
            mid = r.get("id")
            if not mid:
                continue
            key = str(mid)
            if is_mod and key in out:
                continue
            dlg = r.get("dialogue") or {}
            entry = {
                "id": key,
                "name": tr(r.get("name")) or key,
                "describe": tr(dlg.get("describe")),
                "offer": tr(dlg.get("offer")),
                "advice": tr(dlg.get("advice")),
                "inquire": tr(dlg.get("inquire")),
                "goal": tr(r.get("goal")),
                "difficulty": r.get("difficulty"),
                "urgent": bool(r.get("urgent")),
                "value": r.get("value"),
                "deadline_low": r.get("deadline_low"),
                "deadline_high": r.get("deadline_high"),
                "origins": [str(x) for x in as_list(r.get("origins"))],
                "source": "mod" if is_mod else "core",
            }
            if is_mod:
                out.setdefault(key, entry)
            else:
                out[key] = entry
    return out


def load_expansion_groups(game_dir: str) -> dict:
    p = os.path.join(game_dir, "data", "json", "recipes", "basecamps", "recipe_groups.json")
    out = {}
    data = parse_json(p)
    for g in as_list(data):
        if not isinstance(g, dict) or g.get("type") != "recipe_group":
            continue
        for r in as_list(g.get("recipes")):
            if isinstance(r, dict) and r.get("id"):
                out[str(r["id"])] = {
                    "description": tr(r.get("description")),
                    "group": str(g.get("id") or ""),
                    "om_terrains": [str(x) for x in as_list(r.get("om_terrains"))],
                }
    return out


def load_item_names(game_dir: str) -> dict:
    """物品 id -> 显示名，供投放点物资清单使用。"""
    out = {}
    patterns = [
        os.path.join(game_dir, "data", "json", "items", "**", "*.json"),
        os.path.join(game_dir, "data", "mods", "**", "items", "**", "*.json"),
    ]
    files = []
    for pat in patterns:
        files.extend(glob.glob(pat, recursive=True))
    for p in files:
        data = parse_json(p)
        for r in as_list(data):
            if not isinstance(r, dict):
                continue
            iid, name = r.get("id"), tr(r.get("name"))
            if iid and name and not r.get("abstract"):
                out.setdefault(str(iid), name)
    return out


def main():
    ap = argparse.ArgumentParser(description="生成营地/任务静态游戏数据")
    ap.add_argument("--game-dir", default=DEFAULT_GAME_DIR)
    ap.add_argument("--out", default=os.path.join(HERE, "camp_data.json"))
    args = ap.parse_args()
    game_dir = os.path.abspath(args.game_dir)
    if not os.path.isdir(os.path.join(game_dir, "data", "json")):
        print("错误：找不到 %s/data/json，请用 --game-dir 指定仓库根目录" % game_dir)
        return 1

    print("读取游戏数据：", game_dir)
    blueprints = load_blueprints(game_dir)
    missions = load_missions(game_dir)
    groups = load_expansion_groups(game_dir)
    item_names = load_item_names(game_dir)
    payload = {
        "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "game_dir": game_dir,
        "blueprints": blueprints,
        "missions": missions,
        "expansion_groups": groups,
        "item_names": item_names,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    print("蓝图 %d / 任务 %d / 扩建组 %d / 物品名 %d" %
          (len(blueprints), len(missions), len(groups), len(item_names)))
    print("已写入 %s（%.1f KB）" % (args.out, os.path.getsize(args.out) / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())
