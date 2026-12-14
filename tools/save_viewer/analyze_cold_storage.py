#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分析指定存档地下冷库：渲染地形/家具/载具/field 的 ASCII 平面图。"""
import json, glob, os, sys

WORLD = sys.argv[1] if len(sys.argv) > 1 else r"C:/Users/Administrator/AppData/Local/cataclysm-dda/save/小城市"
SMAP_DIR = os.path.join(WORLD, "maps")
PLAYER = (3567, 1086, -1)
SUB = (PLAYER[0] // 12, PLAYER[1] // 12)  # (297, 90)

# 读取 z=-1 全部 submap，按 coordinates 建索引
subs = {}
for f in glob.glob(os.path.join(SMAP_DIR, "**", "*.-1.map"), recursive=True):
    try:
        d = json.load(open(f, encoding="utf-8"))
    except Exception:
        continue
    if not isinstance(d, list):
        continue
    for sm in d:
        c = sm.get("coordinates")
        if c:
            subs[(c[0], c[1])] = sm

def expand_rle(seq, total):
    out = []
    for e in seq:
        if isinstance(e, list):
            out.extend([e[0]] * e[1])
        else:
            out.append(e)
    return (out + ["?"] * total)[:total]

# 以玩家为中心，取 ±N 个 submap
N = 2
sx0, sy0 = SUB[0] - N, SUB[1] - N
sx1, sy1 = SUB[0] + N, SUB[1] + N
W, H = (sx1 - sx0 + 1) * 12, (sy1 - sy0 + 1) * 12

terrain = [["."] * W for _ in range(H)]
furn = [[""] * W for _ in range(H)]
fields = [[[] for _ in range(W)] for _ in range(H)]
vehicles = []  # (gx,gy,vtype,parts简表)
item_count = [[0] * W for _ in range(H)]

# field id -> 符号
FIELD_SYM = {
    "fd_cold_air": "c", "fd_cold_air1": "c", "fd_cold_air2": "C",
    "fd_hot_air": "h", "fd_hot_air1": "h", "fd_hot_air2": "H",
    "fd_aircon": "a",
}

for smy in range(sy0, sy1 + 1):
    for smx in range(sx0, sx1 + 1):
        sm = subs.get((smx, smy))
        if not sm:
            continue
        ox, oy = (smx - sx0) * 12, (smy - sy0) * 12
        terr = expand_rle(sm.get("terrain", []), 144)
        furn_rle = sm.get("furniture", [])
        fur = expand_rle(furn_rle, 144) if furn_rle else [""] * 144
        # fields: 扁平 [x, y, [id, intensity, age], ...]
        fl = sm.get("fields", [])
        for j in range(0, len(fl) - 2, 3):
            fx, fy, fp = fl[j], fl[j + 1], fl[j + 2]
            if not isinstance(fx, int) or not isinstance(fp, list):
                continue
            fid = fp[0] if fp else ""
            if fid in FIELD_SYM:
                fields[oy + fy][ox + fx].append(FIELD_SYM[fid])
        # items: 扁平 [x, y, [items], ...]
        it = sm.get("items", [])
        for j in range(0, len(it) - 2, 3):
            ix, iy, items = it[j], it[j + 1], it[j + 2]
            if isinstance(ix, int) and isinstance(items, list):
                item_count[oy + iy][ox + ix] += len(items)
        # vehicles
        for v in sm.get("vehicles", []):
            vx, vy = v.get("posx", 0), v.get("posy", 0)
            parts = v.get("parts", [])
            pnames = [p.get("id", "?") for p in parts]
            vehicles.append((ox + vx, oy + vy, v.get("type", "?"), pnames, v.get("enabled", None)))
        for i in range(144):
            gx, gy = ox + (i % 12), oy + (i // 12)
            t = terr[i]
            terrain[gy][gx] = t
            furn[gy][gx] = fur[i] if fur[i] else ""

# 地形符号
def tsym(t):
    m = {
        "t_soil": ".", "t_dirtfloor": "_", "t_floor": "_", "t_metal_floor": "_", "t_concrete_floor": "_",
        "t_wall_metal": "#", "t_wall_wood": "#", "t_wall_concrete": "#", "t_wall_brick": "#",
        "t_door_c": "D", "t_door_metal_c": "D", "t_door_locked": "D", "t_door_metal_locked": "D",
        "t_stairs_down": ">", "t_stairs_up": "<", "t_ramp_down": ">", "t_ladder_up": "<",
        "t_open_air": " ", "t_rock": "@", "t_boulder": "@", "t_wall": "#",
    }
    return m.get(t, "?" if t else " ")

# 家具符号
def fsym(f):
    if not f: return ""
    m = {
        "f_fridge": "F", "f_freezer": "Z", "f_workbench": "W", "f_table": "T",
        "f_chair": "c", "f_bed": "B", "f_locker": "L", "f_cabinet": "L",
        "f_crate": "X", "f_crate_o": "X", "f_rack": "R",
    }
    return m.get(f, "f")

# 玩家 submap 内局部坐标
px = PLAYER[0] - sx0 * 12
py = PLAYER[1] - sy0 * 12

print("世界:", WORLD)
print("玩家 tile:", PLAYER, "  submap:", SUB, "  地图范围 submap x[%d,%d] y[%d,%d]" % (sx0, sx1, sy0, sy1))
print("图例: #墙 D门 _地板 .土 >下楼 <上楼 @岩/实心  c/C冷气 h/H热气 F冰箱 Z冰柜 W台 B床 X箱 R架 f其他载具家电=字母")
print("P=玩家  数字=该格物品件数(有物品的格标*)")
print()

# 只打印玩家 ±1 submap 窗口避免太大（36x36），这里打印全 W×H 但裁剪
vx0, vy0 = max(0, px - 18), max(0, py - 18)
vx1, vy1 = min(W, px + 18), min(H, py + 18)
print("    " + "".join(str((x % 10)) for x in range(vx0, vx1)))
for y in range(vy0, vy1):
    row = ""
    for x in range(vx0, vx1):
        ch = tsym(terrain[y][x])
        f = fsym(furn[y][x])
        fl = fields[y][x]
        # 优先级: 玩家 > 门/墙 > 冷热气 > 家具 > 地形
        if x == px and y == py:
            ch = "P"
        elif f and ch in "._":
            ch = f
        if fl and ch in "._":
            ch = "".join(fl[-1:])
        row += ch
    print("%3d %s" % (y, row))

print()
print("=== 载具/家电 (type/parts) ===")
for gx, gy, vt, pnames, en in vehicles:
    if vx0 <= gx < vx1 and vy0 <= gy < vy1:
        print("  (%d,%d) type=%s enabled=%s parts=%s" % (gx, gy, vt, en, ",".join(pnames[:15])))

print()
print("=== 冷暖 field 分布统计（全窗口）===")
from collections import Counter
fc = Counter()
for y in range(vy0, vy1):
    for x in range(vx0, vx1):
        for s in fields[y][x]:
            fc[s] += 1
print(" ", dict(fc))

print()
print("=== 有物品的格子 (全窗口, 前40) ===")
cnt = 0
for y in range(vy0, vy1):
    for x in range(vx0, vx1):
        if item_count[y][x] > 0:
            print("  (%d,%d) 地形=%s 家具=%s 件数=%d" % (x, y, terrain[y][x], furn[y][x] or "-", item_count[y][x]))
            cnt += 1
            if cnt >= 40: break
    if cnt >= 40: break
