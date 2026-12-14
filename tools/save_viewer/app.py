#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CDDA-Breeze 存档查看器 / 修改器 —— PyQt5 桌面应用。

启动:  python app.py [--save-root <dir>]
打包:  见 build_app.bat（PyInstaller --onefile --windowed）

数据层在 save_model.py；本文件只负责界面。写入存档一律走
save_model.save_faction()，会先自动备份且只替换目标字段的数字字符。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from functools import lru_cache
import subprocess
import sys
import time
import traceback
from html import escape as html_escape

from PyQt5.QtCore import QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QTabWidget,
    QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget,
)

import map_index as X
import map_reset as R
import save_model as M

L = M.L                    # 统一的显示串本地化入口

APP_NAME = "CDDA-Breeze 存档查看器"
VERSION = "1.4.0"

C = {
    "bg": "#1b1e25", "panel": "#22262e", "panel2": "#282e38", "border": "#353d4a",
    "text": "#dfe3ea", "dim": "#8993a3", "accent": "#4ec9b0",
    "green": "#63c98a", "red": "#f26b6b", "orange": "#e8a54b",
    "blue": "#6aa9e8", "purple": "#b48ce0",
}

DARK_QSS = """
QWidget { background: #1b1e25; color: #dfe3ea;
          font-family: 'Microsoft YaHei UI','Segoe UI',sans-serif; font-size: 10pt; }
QMainWindow, QDialog, QScrollArea { background: #1b1e25; }
QScrollBar:vertical { background: #1b1e25; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #3c4553; border-radius: 5px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #4c5766; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QTabWidget::pane { border: 1px solid #353d4a; border-radius: 6px; background: #22262e; top: -1px; }
QTabBar::tab { background: #262c36; color: #a4adbb; padding: 8px 18px;
               border: 1px solid #353d4a; border-bottom: none;
               border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 3px; }
QTabBar::tab:selected { background: #2f3743; color: #ffffff; border-bottom: 2px solid #4ec9b0; }
QTabBar::tab:hover:!selected { background: #2c333e; }
QTableWidget { background: #20252d; alternate-background-color: #252b34;
               gridline-color: #333b47; border: 1px solid #353d4a; border-radius: 5px;
               selection-background-color: #35505a; selection-color: #ffffff; }
QHeaderView::section { background: #2c333e; color: #c6cfdb; padding: 6px 8px;
                       border: none; border-right: 1px solid #353d4a;
                       border-bottom: 1px solid #353d4a; font-weight: bold; }
QHeaderView::section:hover { background: #35404d; }
QTableCornerButton::section { background: #2c333e; border: 1px solid #353d4a; }
QLineEdit, QComboBox, QSpinBox, QListWidget, QTextBrowser {
    background: #20252d; color: #dfe3ea; border: 1px solid #3a434f;
    border-radius: 5px; padding: 5px 8px; selection-background-color: #35505a; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1px solid #4ec9b0; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #20252d; color: #dfe3ea;
                              selection-background-color: #35505a; border: 1px solid #3a434f; }
QPushButton { background: #2f3743; color: #dfe3ea; border: 1px solid #3e4857;
              border-radius: 5px; padding: 6px 14px; }
QPushButton:hover { background: #3a4553; border-color: #4ec9b0; }
QPushButton:pressed { background: #263038; }
QPushButton:disabled { color: #6b7482; background: #252b33; }
QPushButton#danger { background: #5a3033; border-color: #a54b4f; color: #ffe3e3; }
QPushButton#danger:hover { background: #70393d; }
QPushButton#primary { background: #2b554e; border-color: #4ec9b0; color: #eafffb; }
QPushButton#primary:hover { background: #357067; }
QGroupBox { border: 1px solid #353d4a; border-radius: 6px; margin-top: 14px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; color: #4ec9b0; font-weight: bold; }
QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #4a5462;
                       border-radius: 3px; background: #20252d; }
QCheckBox::indicator:checked { background: #4ec9b0; border-color: #4ec9b0; }
QProgressBar { background: #20252d; border: 1px solid #3a434f; border-radius: 4px;
               text-align: center; height: 16px; color: #dfe3ea; }
QProgressBar::chunk { border-radius: 3px; }
QSplitter::handle { background: #353d4a; }
QSplitter::handle:horizontal { width: 4px; }
QSplitter::handle:vertical { height: 4px; }
QStatusBar { background: #22262e; color: #8993a3; }
QMenuBar { background: #22262e; color: #dfe3ea; }
QMenuBar::item:selected { background: #35404d; }
QMenu { background: #262c36; color: #dfe3ea; border: 1px solid #3a434f; }
QMenu::item:selected { background: #35505a; }
QToolTip { background: #2c333e; color: #dfe3ea; border: 1px solid #4a5462; }
"""


# --------------------------------------------------------------------------- 小工具

def color(name: str) -> QColor:
    return QColor(C[name])


def fmt(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return "{:,}".format(value)
    return str(value)


def label(text: str, style: str = "", bold: bool = False) -> QLabel:
    w = QLabel(L(text))
    if bold:
        f = w.font()
        f.setBold(True)
        w.setFont(f)
    if style:
        w.setStyleSheet(style)
    return w


def make_table(headers: list[str], widths: list[int] | None = None) -> QTableWidget:
    t = QTableWidget()
    t.setColumnCount(len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSortingEnabled(False)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(25)
    hh = t.horizontalHeader()
    hh.setHighlightSections(False)
    if widths:
        for i, w in enumerate(widths):
            hh.setSectionResizeMode(i, QHeaderView.Interactive)
            t.setColumnWidth(i, w)
    hh.setStretchLastSection(True)
    return t


def put(t: QTableWidget, r: int, c: int, value, fg: str | None = None,
        bg: str | None = None, bold: bool = False, tip: str | None = None,
        user=None, align=Qt.AlignLeft | Qt.AlignVCenter, raw: bool = False):
    """raw=True 用于「id」这类技术列：保留原始标识符，不翻译。"""
    it = QTableWidgetItem()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        it.setData(Qt.DisplayRole, value)
    else:
        txt = "" if value is None else str(value)
        it.setText(txt if raw else L(txt))
    it.setTextAlignment(align)
    if fg:
        it.setForeground(color(fg))
    if bg:
        it.setBackground(color(bg))
    if bold:
        f = it.font()
        f.setBold(True)
        it.setFont(f)
    if tip:
        it.setToolTip(L(str(tip)))
    if user is not None:
        it.setData(Qt.UserRole, user)
    t.setItem(r, c, it)
    return it


def fill_finish(t: QTableWidget, sortable: bool = True):
    t.setSortingEnabled(sortable)
    if sortable:
        t.sortItems(0, Qt.AscendingOrder)


def scrollable(inner: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setWidget(inner)
    return sa


def card(title: str, value: str, note: str = "", value_color: str = "text") -> QFrame:
    f = QFrame()
    f.setStyleSheet(
        "QFrame { background: #282e38; border: 1px solid #353d4a; border-radius: 7px; }")
    v = QVBoxLayout(f)
    v.setContentsMargins(14, 10, 14, 10)
    v.setSpacing(3)
    v.addWidget(label(title, "color:#8993a3; font-size:9pt;"))
    lb = label(value, "color:%s; font-size:17pt;" % C[value_color], bold=True)
    v.addWidget(lb)
    if note:
        v.addWidget(label(note, "color:#8993a3; font-size:9pt;"))
    f._value_label = lb
    return f


def hline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.HLine)
    f.setStyleSheet("color:#353d4a;")
    return f


def html_line(pairs) -> str:
    """QTextBrowser 用的流式信息行：(字段名, 值, 颜色名或 None)。
    不用 <table>：列宽会被长内容挤到极窄，中文会竖排。"""
    parts = []
    for key, val, tint in pairs:
        tint_val = C.get(tint) if tint else None
        style = " style='color:%s'" % tint_val if tint_val else ""
        shown = L(val) if isinstance(val, str) else val
        parts.append("<span style='color:#8993a3'>%s：</span><b%s>%s</b>" %
                     (key, style, shown))
    return "<div style='margin:2px 0'>%s</div>" % "　　".join(parts)


# --------------------------------------------------------------------------- 地图画布

# 大地图地形查表放在数据层，地图页 / 地块重置共用同一套回退规则
oter_style = M.oter_style
_omt_like = M.omt_suffix_base


class MapCanvas(QWidget):
    """自绘 ASCII 地图：局部 tile 视图 / 大地图 OMT 视图共用。"""

    tileClicked = pyqtSignal(int, int, int)     # tx, ty, z
    omtPicked = pyqtSignal(int, int, int)       # ox, oy, z（单击：看信息）
    omtActivated = pyqtSignal(int, int, int)    # 双击：进入该 OMT 的局部地图

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mode = "local"
        self.cell = 10
        self.cols = X.OMT_TILES * 3
        self.rows = X.OMT_TILES * 3
        self.origin = (0, 0)                    # 左上角 tile（local）/ OMT（overmap）
        self.z = 0
        self.cells = {}                         # (tx,ty) -> dict
        self.om_ids = []                        # overmap: (gx,gy,oter_id)
        self.player = None
        self.camps = []                         # [(tx,ty,name)]
        self.vehicles = []                      # [(tx,ty,name)]
        self.highlight = None                   # (kind, id)
        self.show_furniture = True
        self.show_items = True
        self.show_vehicles = True
        self.show_player = True
        self.show_grid = False
        self._color_cache: dict[str, QColor] = {}
        self.setMouseTracking(True)

    # ---- 数据装配
    def set_local(self, cells: dict, origin, cols, rows, z, cell):
        self.mode = "local"
        self.cells = cells
        self.origin = origin
        self.cols, self.rows = cols, rows
        self.z = z
        self.cell = cell
        self.vehicles = [(tx, ty, (c.get("v") or {}).get("name") or "")
                         for (tx, ty), c in cells.items() if c.get("v")]
        self._resize()

    def set_overmap(self, om_ids, origin, size, z, cell):
        self.mode = "overmap"
        self.om_ids = om_ids
        self.origin = origin
        self.cols = self.rows = size
        self.z = z
        self.cell = cell
        self._resize()

    def _resize(self):
        self.setMinimumSize(self.cols * self.cell, self.rows * self.cell)
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        return QSize(self.cols * self.cell, self.rows * self.cell)

    def _qcolor(self, hexstr: str) -> QColor:
        col = self._color_cache.get(hexstr)
        if col is None:
            col = QColor(hexstr)
            self._color_cache[hexstr] = col
        return col

    # ---- 绘制
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#11141a"))
        cell = self.cell
        if self.mode == "overmap":
            self._paint_overmap(p, cell)
        else:
            self._paint_local(p, cell)
        p.end()

    def _paint_local(self, p: QPainter, cell: int):
        zoomed = cell >= 8
        if zoomed:
            f = QFont("Consolas", max(6, int(cell * 0.9)))
            p.setFont(f)
        ox, oy = self.origin
        hl_kind, hl_id = (self.highlight or (None, None))
        for (tx, ty), c in self.cells.items():
            gx, gy = tx - ox, ty - oy
            if gx < 0 or gy < 0 or gx >= self.cols or gy >= self.rows:
                continue
            px, py = gx * cell, gy * cell
            tid = c.get("t") or ""
            sym, hexc, _name = M.symbol_of("terrain", tid) if tid else (" ", "#6b7482", "")
            fid = c.get("f") if self.show_furniture else None
            if fid:
                fsym, fhex, _ = M.symbol_of("furniture", fid, fallback=sym)
                sym, hexc = fsym, fhex
            if zoomed:
                base = self._qcolor(hexc)
                p.fillRect(px, py, cell, cell,
                           QColor(base.red() * 2 // 5 + 10, base.green() * 2 // 5 + 10,
                                  base.blue() * 2 // 5 + 10))
                p.setPen(base)
                p.drawText(px, py + cell - max(1, cell // 8), sym)
            else:
                p.fillRect(px, py, cell, cell, self._qcolor(hexc))

            if self.show_items and c.get("i"):
                p.setPen(QPen(QColor("#6aa9e8"), 1))
                p.drawRect(px + cell - 3, py + 1, 2, 2)
            if self.show_vehicles and c.get("v"):
                p.fillRect(px + 1, py + 1, max(3, cell - 2), max(3, cell - 2),
                           QColor("#e8a54b"))
            if self.show_grid:
                p.setPen(QPen(QColor(52, 61, 74, 110), 1))
                p.drawRect(px, py, cell, cell)
            if hl_kind == "terrain" and tid == hl_id:
                p.setPen(QPen(QColor(C["accent"]), max(1, cell // 6)))
                p.drawRect(px, py, cell - 1, cell - 1)
            elif hl_kind == "furniture" and fid == hl_id:
                p.setPen(QPen(QColor(C["purple"]), max(1, cell // 6)))
                p.drawRect(px, py, cell - 1, cell - 1)
            elif hl_kind == "item" and (c.get("i") or {}).get(hl_id):
                p.setPen(QPen(QColor(C["orange"]), max(1, cell // 6)))
                p.drawEllipse(px + cell // 4, py + cell // 4, cell // 2, cell // 2)

        if self.show_player:
            if self.player:
                ptx, pty, pz = self.player
                gx, gy = ptx - ox, pty - oy
                if 0 <= gx < self.cols and 0 <= gy < self.rows and pz == self.z:
                    px, py = gx * cell, gy * cell
                    p.fillRect(px, py, cell, cell, QColor("#ffffff"))
                    p.setPen(QColor("#11141a"))
                    p.setFont(QFont("Consolas", max(6, int(cell * 0.8)), QFont.Bold))
                    p.drawText(px, py + cell - max(1, cell // 8), "@")
            for tx, ty, _nm in self.camps:
                gx, gy = tx - ox, ty - oy
                if 0 <= gx < self.cols and 0 <= gy < self.rows:
                    px, py = gx * cell, gy * cell
                    p.setPen(QPen(QColor(C["accent"]), 2))
                    p.drawRect(px + 1, py + 1, cell - 2, cell - 2)

    def _paint_overmap(self, p: QPainter, cell: int):
        labels = cell >= 6
        if labels:
            p.setFont(QFont("Consolas", max(5, int(cell * 0.8))))
        ox, oy = self.origin
        dark = QColor("#151922")
        unknown = QColor("#20242c")
        for gx, gy, oter in self.om_ids:
            if gx < 0 or gy < 0 or gx >= self.cols or gy >= self.rows:
                continue
            px, py = gx * cell, gy * cell
            if not oter:
                p.fillRect(px, py, cell, cell, dark)
                continue
            sym, hexc, _name, known = oter_style(oter)
            if not known:
                p.fillRect(px, py, cell, cell, unknown)
                continue
            col = self._qcolor(hexc)
            if labels:
                p.fillRect(px, py, cell, cell,
                           QColor(col.red() // 4, col.green() // 4, col.blue() // 4))
                if sym and sym != "?":
                    p.setPen(col)
                    p.drawText(px, py + cell - max(1, cell // 8), sym)
                else:
                    # 数据里本来就用 "?" 当地形符号（公路等），画成实心色块更直观
                    p.fillRect(px + 1, py + 1, cell - 2, cell - 2, col)
            else:
                p.fillRect(px, py, cell, cell, col)
        if self.show_player and self.player:
            ptx, pty, pz = self.player
            gx, gy = ptx // X.OMT_TILES - ox, pty // X.OMT_TILES - oy
            if 0 <= gx < self.cols and 0 <= gy < self.rows and pz == self.z:
                cx, cy = gx * cell + cell // 2, gy * cell + cell // 2
                r = max(4, cell)
                p.setPen(QPen(QColor("#ffffff"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(cx - r, cy - r, r * 2, r * 2)
                p.fillRect(cx - 1, cy - 1, 3, 3, QColor("#ffffff"))
        for tx, ty, _nm in self.camps:
            gx, gy = tx // X.OMT_TILES - ox, ty // X.OMT_TILES - oy
            if 0 <= gx < self.cols and 0 <= gy < self.rows:
                cx, cy = gx * cell + cell // 2, gy * cell + cell // 2
                r = max(3, cell)
                p.setPen(QPen(QColor(C["accent"]), 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(cx - r, cy - r, r * 2, r * 2)

    # ---- 交互
    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        gx = int(ev.pos().x() // self.cell)
        gy = int(ev.pos().y() // self.cell)
        if self.mode == "local":
            self.tileClicked.emit(self.origin[0] + gx, self.origin[1] + gy, self.z)
        else:
            self.omtPicked.emit(self.origin[0] + gx, self.origin[1] + gy, self.z)

    def mouseDoubleClickEvent(self, ev):
        if self.mode != "overmap" or ev.button() != Qt.LeftButton:
            return
        gx = int(ev.pos().x() // self.cell)
        gy = int(ev.pos().y() // self.cell)
        self.omtActivated.emit(self.origin[0] + gx, self.origin[1] + gy, self.z)


class ResetDialog(QDialog):
    """「重置地块」确认框：先体检，再让用户勾选要清的东西。"""

    def __init__(self, parent, world_path: str, data: dict, ox: int, oy: int, z: int):
        super().__init__(parent)
        self.world_path = world_path
        self.data = data or {}
        self.omt = (ox, oy, z)
        self.applied = None                 # 成功后由 _do_reset 填入
        self.setWindowTitle("重置地块")
        self.setMinimumWidth(760)

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        try:
            self.survey = R.survey(world_path, ox, oy, z, self.data)
        except Exception as exc:            # 体检失败也要让用户看到原因
            self.survey = None
            self.err = str(exc)
        if self.survey is None:
            v.addWidget(label("体检失败：%s" % getattr(self, "err", ""), "color:%s;" % C["red"]))
            row = QHBoxLayout()
            row.addStretch(1)
            btn = QPushButton("关闭")
            btn.clicked.connect(self.reject)
            row.addWidget(btn)
            v.addLayout(row)
            return

        s = self.survey
        title = "%s　(%d, %d, 层 %+d)" % (s["oter_name"] or s["oter"] or "未知地块",
                                          ox, oy, z)
        v.addWidget(label(title, "color:%s; font-size:13pt;" % C["accent"], bold=True))
        v.addWidget(label("%s　●　%s" % (s["oter"], "有存档地图" if s["has_map"] else "没有存档地图"),
                          "color:#8993a3; font-size:9pt;"))

        # 检查结果
        box = QFrame()
        box.setStyleSheet("QFrame { background:#22262e; border:1px solid #353d4a;"
                          " border-radius:7px; }")
        bv = QVBoxLayout(box)
        bv.setContentsMargins(12, 10, 12, 10)
        bv.setSpacing(4)
        for chk in s["checks"]:
            color = {"block": C["red"], "warn": C["orange"], "ok": C["green"]}[chk["level"]]
            mark = {"block": "✖", "warn": "⚠", "ok": "✔"}[chk["level"]]
            lb = label("%s　%s" % (mark, chk["text"]), "color:%s;" % color)
            lb.setWordWrap(True)
            bv.addWidget(lb)
        v.addWidget(box)

        # 内容统计
        stats = QHBoxLayout()
        stats.setSpacing(8)
        t = s["totals"]
        for name, val, note in (("层数", str(len(s["layers"])),
                                 "、".join("层%+d" % l["z"] for l in s["layers"]) or "无"),
                                ("物品", fmt(t["items"]), "%d 种" % max(
                                    [l["item_kinds"] for l in s["layers"]] or [0])),
                                ("家具", fmt(t["furniture"]), "格"),
                                ("载具", str(t["vehicles"]), "辆"),
                                ("怪物", str(s["monsters"]), "只留在原地"),
                                ("NPC", str(len(s["npcs"])), "人")):
            stats.addWidget(card(name, val, note))
        v.addLayout(stats)

        v.addWidget(hline())
        self.chkContent = QCheckBox("清除地块内容（删除 .map，游戏下次进入时重新生成地形与物资）")
        self.chkContent.setChecked(s["has_map"] and not self._content_blocked())
        self.chkContent.setEnabled(s["has_map"] and not self._content_blocked())
        self.chkContent.stateChanged.connect(lambda _s: self._refresh_go())
        v.addWidget(self.chkContent)
        self.chkSeen = QCheckBox("标记为未探索（清掉大地图的已看见记录与地图标记）")
        self.chkSeen.setChecked(bool(s["seen"]))
        self.chkSeen.setEnabled(bool(s["seen"]))
        self.chkSeen.stateChanged.connect(lambda _s: self._refresh_go())
        v.addWidget(self.chkSeen)
        self.chkMemory = QCheckBox("清除玩家记忆（本地图屏幕上的旧地形）")
        self.chkMemory.setChecked(bool(s["mmr"]))
        self.chkMemory.setEnabled(bool(s["mmr"]))
        self.chkMemory.stateChanged.connect(lambda _s: self._refresh_go())
        v.addWidget(self.chkMemory)

        tip = label("⚠ 执行前会把这些文件备份到存档目录下的 %s/<时间戳>/，随时可以还原。"
                    "请务必先完全退出游戏，否则退出存档会覆盖这次改动。" % R.BACKUP_DIR)
        tip.setWordWrap(True)
        tip.setStyleSheet("padding:9px 12px;border-radius:6px;background:#3d3226;"
                          "border:1px solid #a57636;color:#ffdfae;")
        v.addWidget(tip)

        self.status = label("", "color:%s;" % C["dim"])
        self.status.setWordWrap(True)
        v.addWidget(self.status)

        row = QHBoxLayout()
        self.btnBackups = QPushButton("历史备份…")
        self.btnBackups.clicked.connect(self._show_backups)
        row.addWidget(self.btnBackups)
        row.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(btn_cancel)
        self.btnGo = QPushButton("执行重置")
        self.btnGo.setStyleSheet("QPushButton{background:#8c3b3b;border:1px solid #b04b4b;"
                                 "padding:6px 18px;border-radius:5px;font-weight:600;}"
                                 "QPushButton:hover{background:#a34848;}"
                                 "QPushButton:disabled{background:#3a3f48;color:#7b8494;"
                                 "border-color:#4a515c;}")
        self.btnGo.clicked.connect(self._do_reset)
        row.addWidget(self.btnGo)
        v.addLayout(row)

        self._refresh_go()

    # --- 动作

    def _content_blocked(self) -> bool:
        f = (self.survey or {}).get("flags") or {}
        return bool(f.get("game_running") or f.get("camp") or f.get("player_here"))

    def _refresh_go(self):
        """内容被挡住时仍允许只做「标记未探索」，所以按钮按勾选项动态判断。"""
        s = self.survey
        if not s:
            return
        f = s.get("flags") or {}
        nothing = not (self.chkContent.isChecked() or self.chkSeen.isChecked()
                       or self.chkMemory.isChecked())
        running = f.get("game_running")
        self.btnGo.setEnabled(not nothing and not running)
        if running:
            self.status.setText("游戏正在运行，退出游戏后再执行。")
            self.status.setStyleSheet("color:%s;" % C["red"])
        elif nothing:
            self.status.setText("至少要勾选一项。")
            self.status.setStyleSheet("color:%s;" % C["dim"])
        elif self._content_blocked():
            self.status.setText("地块内容被营地/玩家位置占用，这次只处理已探索标记。"
                                if not self.chkContent.isChecked()
                                else "清除内容会留下残废营地或把玩家卡进墙里，请先处理红色项。")
            self.status.setStyleSheet("color:%s;" % C["orange"])
        else:
            self.status.setText("")
            self.status.setStyleSheet("color:%s;" % C["dim"])

    def _do_reset(self):
        s = self.survey
        opts = dict(clear_content=self.chkContent.isChecked(),
                    clear_seen=self.chkSeen.isChecked(),
                    clear_memory=self.chkMemory.isChecked())
        if not any(opts.values()):
            QMessageBox.information(self, "没有选择", "至少要勾选一项。")
            return
        if s["warned"]:
            warns = [c["text"] for c in s["checks"] if c["level"] == "warn"]
            ok = QMessageBox.question(
                self, "确认重置",
                "以下内容会一起消失：\n\n· " + "\n· ".join(warns) +
                "\n\n确定执行？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ok != QMessageBox.Yes:
                return
        self.btnGo.setEnabled(False)
        self.status.setText("正在处理…")
        self.status.setStyleSheet("color:%s;" % C["dim"])
        QApplication.processEvents()
        try:
            res = R.reset(self.world_path, *self.omt, data=self.data, **opts)
        except Exception as exc:
            self.btnGo.setEnabled(True)
            self.status.setText("失败：%s" % exc)
            self.status.setStyleSheet("color:%s;" % C["red"])
            QMessageBox.critical(self, "重置失败", str(exc))
            return
        self.applied = res
        removed = res["removed"]
        msg = ("已重置 (%d, %d, 层 %+d)。\n\n"
               "· 删除地图文件 %d 个\n· 清理已探索标记 %d 个角色\n· 清理玩家记忆 %d 个\n\n"
               "备份目录：%s\n\n进游戏走到这个地块，游戏会自动重新生成它。"
               % (self.omt[0], self.omt[1], self.omt[2],
                  len(removed["quads"]), len(removed["seen"]), len(removed["mmr"]),
                  res["backup_dir"]))
        if res["warnings"]:
            msg += "\n\n注意：\n· " + "\n· ".join(res["warnings"])
        QMessageBox.information(self, "重置完成", msg)
        self.accept()

    def _show_backups(self):
        dlg = ResetBackupsDialog(self, self.world_path)
        dlg.exec_()


class ResetBackupsDialog(QDialog):
    """地块重置的备份列表：还原 / 删除。"""

    def __init__(self, parent, world_path: str):
        super().__init__(parent)
        self.world_path = world_path
        self.restored = None
        self.setWindowTitle("地块重置备份")
        self.setMinimumSize(680, 420)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        v.addWidget(label("每次重置都会把原始文件整份复制到这里，可按时间点还原。",
                          "color:#8993a3;"))
        self.lst = QListWidget()
        v.addWidget(self.lst, 1)
        row = QHBoxLayout()
        self.btnOpen = QPushButton("打开备份目录")
        self.btnOpen.clicked.connect(self._open_dir)
        row.addWidget(self.btnOpen)
        self.btnDel = QPushButton("删除所选备份")
        self.btnDel.clicked.connect(self._delete)
        row.addWidget(self.btnDel)
        row.addStretch(1)
        self.btnRestore = QPushButton("还原所选")
        self.btnRestore.clicked.connect(self._restore)
        row.addWidget(self.btnRestore)
        btn = QPushButton("关闭")
        btn.clicked.connect(self.accept)
        row.addWidget(btn)
        v.addLayout(row)
        self._reload()

    def _reload(self):
        self.lst.clear()
        self.backups = R.list_backups(self.world_path)
        if not self.backups:
            self.lst.addItem("（还没有备份）")
            self.btnRestore.setEnabled(False)
            self.btnDel.setEnabled(False)
            return
        self.btnRestore.setEnabled(True)
        self.btnDel.setEnabled(True)
        for b in self.backups:
            omt = b.get("omt") or [0, 0, 0]
            self.lst.addItem("%s　(%d, %d, 层 %+d)　%s　· 文件 %d 个" % (
                b["stamp"], omt[0], omt[1], omt[2], b.get("oter_name") or b.get("oter") or "",
                len(b.get("quads") or []) + len(b.get("seen") or []) + len(b.get("mmr") or [])))

    def _current(self):
        i = self.lst.currentRow()
        return self.backups[i] if 0 <= i < len(self.backups) else None

    def _restore(self):
        b = self._current()
        if not b:
            return
        ok = QMessageBox.question(
            self, "确认还原",
            "把 %s 备份的文件放回去？\n\n如果游戏已经重新生成过这个地块，新生成的地图会被覆盖。"
            % b["stamp"], QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ok != QMessageBox.Yes:
            return
        try:
            res = R.restore(self.world_path, b["stamp"])
        except Exception as exc:
            QMessageBox.critical(self, "还原失败", str(exc))
            return
        self.restored = res
        QMessageBox.information(self, "已还原", "恢复了 %d 个文件。" % len(res["restored"]))
        self.accept()

    def _delete(self):
        b = self._current()
        if not b:
            return
        ok = QMessageBox.question(self, "删除备份", "删除 %s 的备份？删除后不能再用它还原。"
                                  % b["stamp"], QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ok != QMessageBox.Yes:
            return
        R.delete_backup(self.world_path, b["stamp"])
        self._reload()

    def _open_dir(self):
        path = R.backup_root(self.world_path)
        os.makedirs(path, exist_ok=True)
        try:
            os.startfile(path)          # noqa: S606  Windows
        except (AttributeError, OSError):
            QMessageBox.information(self, "备份目录", path)


class IndexWorker(QThread):
    """后台建地图索引，避免 15 秒扫描冻住界面。"""

    progress = pyqtSignal(int, int, str)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, world_path: str, world_name: str, refresh: bool = False):
        super().__init__()
        self.world_path = world_path
        self.world_name = world_name
        self.refresh = refresh
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            data = X.load_index(self.world_path, self.world_name,
                                progress=lambda d, t, m: self.progress.emit(d, t, m),
                                should_cancel=lambda: self._cancel,
                                refresh=self.refresh)
            self.done.emit(data)
        except InterruptedError:
            self.failed.emit("已取消")
        except Exception as exc:                      # noqa: BLE001
            self.failed.emit("%s: %s" % (type(exc).__name__, exc))


# --------------------------------------------------------------------------- 主窗口

class MainWindow(QMainWindow):
    def __init__(self, save_root: str, selftest_dir: str | None = None):
        super().__init__()
        self.setWindowTitle("%s  v%s" % (APP_NAME, VERSION))
        self.resize(1420, 900)
        self.setMinimumSize(1050, 680)
        self.selftest_dir = selftest_dir
        self.data: dict | None = None
        self.world = ""
        self.faction_boxes: dict[str, QSpinBox] = {}
        self._busy = False

        # --- 地图检索 / 查看器状态 ---
        self.map_index_data: dict | None = None
        self.index_worker: IndexWorker | None = None
        self.index_progress_text = "索引未构建"
        self._omt_cache: dict[tuple, dict] = {}
        self._overmap_cache: dict[tuple, dict] = {}
        self._overmap_file_cache: dict[tuple, dict] = {}
        self._search_groups: list[dict] = []
        self._map_spots: list[dict] = []
        self._names_cache: dict | None = None
        self.map_center = (0, 0)
        self.map_z = 0
        self.map_view = "local"
        self.map_highlight = None
        self.map_cell = 10
        self._reset_target: tuple | None = None

        M.set_save_root(save_root)
        self.setWindowIcon(make_app_icon())

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 10, 12, 8)
        outer.setSpacing(8)

        outer.addLayout(self._build_topbar())

        self.tabs = QTabWidget()
        specs = [
            ("overview", "概览", self._tab_overview),
            ("npcs", "NPC 列表", self._tab_npcs),
            ("camp", "营地 NPC", self._tab_camp),
            ("camp_missions", "营地任务", self._tab_camp_missions),
            ("player_missions", "玩家任务", self._tab_player_missions),
            ("camp_build", "营地建设", self._tab_camp_build),
            ("relations", "关系", self._tab_relations),
            ("facrel", "派系关系", self._tab_facrel),
            ("search", "搜索", self._tab_search),
            ("map", "地图", self._tab_map),
            ("editor", "修改器", self._tab_editor),
        ]
        self.tab_ids = {}
        for key, title, builder in specs:
            self.tab_ids[key] = self.tabs.count()
            self.tabs.addTab(builder(), title)
        outer.addWidget(self.tabs, 1)

        self.status = self.statusBar()
        self.status.showMessage("就绪")
        self._build_menu()

        QTimer.singleShot(0, self._initial_load)
        if selftest_dir:
            QTimer.singleShot(600, self._run_selftest)

    # ---------------------------------------------------------------- 顶部 / 菜单

    def _build_topbar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(label(APP_NAME, "color:%s; font-size:13pt;" % C["accent"], bold=True))
        bar.addSpacing(12)
        bar.addWidget(label("存档目录:"))
        self.rootLabel = label("", "color:%s;" % C["dim"])
        self.rootLabel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.rootLabel.setMinimumWidth(160)
        bar.addWidget(self.rootLabel, 1)
        self.btnRoot = QPushButton("更改…")
        self.btnRoot.clicked.connect(self._choose_root)
        bar.addWidget(self.btnRoot)
        bar.addWidget(label("世界:"))
        self.worldCombo = QComboBox()
        self.worldCombo.setMinimumWidth(150)
        self.worldCombo.currentTextChanged.connect(self._on_world_changed)
        bar.addWidget(self.worldCombo)
        self.btnRefresh = QPushButton("重新加载")
        self.btnRefresh.setObjectName("primary")
        self.btnRefresh.clicked.connect(lambda: self.load_world(self.world, refresh=True))
        bar.addWidget(self.btnRefresh)
        self.btnOpenDir = QPushButton("打开存档目录")
        self.btnOpenDir.clicked.connect(self._open_world_dir)
        bar.addWidget(self.btnOpenDir)
        bar.addWidget(label("显示:"))
        self.langCombo = QComboBox()
        self.langCombo.addItem("中文", "zh")
        self.langCombo.addItem("中英双语", "both")
        self.langCombo.addItem("英文原文", "en")
        self.langCombo.setMinimumWidth(110)
        self.langCombo.setToolTip("翻译来自游戏自带 lang/po/zh_CN.po 与 lang/mo")
        self.langCombo.currentIndexChanged.connect(self._on_language_changed)
        bar.addWidget(self.langCombo)
        return bar

    def _build_menu(self):
        m = self.menuBar().addMenu("文件(&F)")
        m.addAction("重新加载存档", lambda: self.load_world(self.world, refresh=True))
        m.addAction("选择存档目录…", self._choose_root)
        m.addAction("打开当前世界目录", self._open_world_dir)
        m.addSeparator()
        m.addAction("退出", self.close)
        h = self.menuBar().addMenu("帮助(&H)")
        h.addAction("关于 / 原理说明", self._about)

    def _about(self):
        QMessageBox.about(self, "关于", (
            "<h3>%s v%s</h3>"
            "<p>PyQt5 桌面版，数据层 <code>save_model.py</code> 仅用 Python 标准库。</p>"
            "<p><b>哗变预测依据</b>（CDDA-Breeze 源码）：</p>"
            "<ul>"
            "<li><code>npc.cpp:2723</code> <code>guaranteed_hostile()</code>：派系 "
            "<code>likes_u &lt; -10</code> 时同伴强制转 <code>NPCATT_KILL</code>。</li>"
            "<li><code>faction_camp.cpp:3431</code>：非固定时长采集任务返回时 "
            "<code>need_food = time_to_food(实际时长 − 预定时长)</code>。</li>"
            "<li><code>faction_camp.cpp:5135</code>：<code>2500 × 小时 / 24</code> kcal。</li>"
            "<li><code>faction_camp.cpp:5118</code>：粮仓为负时 "
            "<code>likes_u += food_supply / 1250</code>（无下限）。</li>"
            "</ul>"
            "<p><b>写入安全性</b>：只替换目标派系对象内的数字字符，其余字节（含 "
            "<code># version</code> 首行）原样保留；写前自动备份 "
            "<code>master.gsav.bak.&lt;时间戳&gt;</code>，写后重新解析校验。</p>"
            "<p style='color:#f26b6b'><b>写入前请完全退出游戏</b>，否则退出保存会用内存数据覆盖。</p>"
        ) % (APP_NAME, VERSION))

    def _choose_root(self):
        p = QFileDialog.getExistingDirectory(self, "选择存档根目录（包含各世界子目录）", M.SAVE_ROOT)
        if p:
            M.set_save_root(p)
            self._refresh_world_list()

    def _open_world_dir(self):
        if not self.data:
            return
        p = self.data["root"]
        try:
            if sys.platform == "win32":
                os.startfile(p)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", p])
            else:
                subprocess.Popen(["xdg-open", p])
        except Exception as exc:
            QMessageBox.warning(self, "打开失败", str(exc))

    # ---------------------------------------------------------------- 数据加载

    def _initial_load(self):
        self.rootLabel.setText(M.SAVE_ROOT)
        self._refresh_world_list()

    def _refresh_world_list(self):
        self.rootLabel.setText(M.SAVE_ROOT)
        self.worldCombo.blockSignals(True)
        self.worldCombo.clear()
        worlds = M.discover_worlds()
        for w in worlds:
            self.worldCombo.addItem(w["name"], w)
        self.worldCombo.blockSignals(False)
        if not worlds:
            self.status.showMessage("存档目录中没有找到世界（%s）" % M.SAVE_ROOT)
            QMessageBox.warning(self, "未找到存档",
                                "在 %s 下没有找到含 master.gsav 的世界目录。\n"
                                "请点「更改…」选择存档根目录。" % M.SAVE_ROOT)
            return
        prefer = next((i for i in range(self.worldCombo.count())
                       if self.worldCombo.itemText(i) == "小城市"), 0)
        self.worldCombo.setCurrentIndex(prefer)
        self.load_world(self.worldCombo.currentText())

    def _on_world_changed(self, name: str):
        if name:
            self.load_world(name)

    def _on_language_changed(self, idx: int):
        mode = self.langCombo.itemData(idx)
        if not mode or mode == M.get_language() or not self.world:
            return
        M.set_language(mode)
        # 数据层里的拼接显示串（材料、任务目标、建筑名）按当前语言重新生成
        self.load_world(self.world, refresh=True)

    def load_world(self, name: str, refresh: bool = False):
        if not name or self._busy:
            return
        self._busy = True
        try:
            data = M.get_world(name, refresh=refresh)
        except Exception as exc:
            self._busy = False
            QMessageBox.critical(self, "加载失败", "%s: %s\n\n%s" %
                                 (type(exc).__name__, exc, traceback.format_exc(limit=3)))
            return
        self._busy = False
        self.world = name
        self.data = data
        gd = data["game_data"]
        gd_text = ("蓝图 %s / 任务 %s" % (fmt(gd["blueprints"]), fmt(gd["missions"]))
                   if gd["loaded"] else "⚠ 缺少 camp_data.json，请运行 gen_camp_data.py")
        i18n = M.load_translations()
        i18n_text = ("译典 %s 条" % fmt(i18n["total"]) if i18n["loaded"]
                     else "⚠ 缺少 translations.json")
        self.status.showMessage(
            "世界 %s  ·  %d 个 NPC  ·  %d 个派系  ·  %d 个营地  ·  游戏数据 %s  ·  %s  ·  读取于 %s" %
            (name, len(data["npcs"]), len(data["factions"]), len(data["camps"]),
             gd_text, i18n_text, data["generated"]))
        self._render_all()
        self._on_world_loaded_maps()

    def _on_world_loaded_maps(self):
        """换世界后地图索引/缓存全部失效，玩家坐标变了地图中心也要跟着走。"""
        self.map_index_data = None
        self._omt_cache.clear()
        self._overmap_cache.clear()
        self._overmap_file_cache.clear()
        self._names_cache = None
        self._search_groups = []
        self.map_highlight = None
        loc = self._player_tile()
        if loc:
            self.map_center = (loc[0], loc[1])
            self.map_z = loc[2]
        if hasattr(self, "searchStatus"):
            self.searchStatus.setText("索引未构建 · 首次扫描 maps 目录约 15 秒，之后读缓存秒开")
            self.tblSearchGroups.setRowCount(0)
            self.tblSearchSpots.setRowCount(0)

    def _render_all(self):
        if not self.data:
            return
        self._render_overview()
        self._render_npc_table()
        self._render_camp()
        self._render_camp_missions()
        self._render_player_missions()
        self._render_camp_build()
        self._render_relations()
        self._render_facrel()
        self._render_editor()
        self._sync_reset_hint()

    # ---------------------------------------------------------------- 页签 1：概览

    def _tab_overview(self) -> QWidget:
        inner = QWidget()
        v = QVBoxLayout(inner)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(10)

        self.riskBanner = label("")
        self.riskBanner.setWordWrap(True)
        self.riskBanner.setStyleSheet(
            "padding:10px 14px; border-radius:6px; background:#3d2b2e;"
            " border:1px solid #a54b4f; color:#ffd9d9;")
        v.addWidget(self.riskBanner)

        self.cardGrid = QGridLayout()
        self.cardGrid.setSpacing(8)
        v.addLayout(self.cardGrid)

        v.addWidget(label("超期未返回的任务", "color:%s;" % C["accent"], bold=True))
        self.tblOverdue = make_table(
            ["NPC", "ID", "任务", "超期(天)", "固定时长?", "预计补扣粮(kcal)", "结算后好感", "哗变?"],
            [220, 60, 210, 90, 100, 170, 140, 90])
        self.tblOverdue.setMaximumHeight(170)
        v.addWidget(self.tblOverdue)

        v.addWidget(label("营地", "color:%s;" % C["accent"], bold=True))
        self.tblCampsOverview = make_table(
            ["名称", "坐标", "大地图块", "投放点", "扩建数", "隐藏任务数"],
            [220, 170, 120, 170, 100, 120])
        self.tblCampsOverview.setMaximumHeight(140)
        v.addWidget(self.tblCampsOverview)

        info = QTextBrowser()
        info.setMaximumHeight(105)
        info.setHtml(
            "<div style='color:#8993a3;font-size:9pt'>"
            "<b>读法</b>：<span style='color:#4ec9b0'>your_followers.likes_u</span> 是所有同伴共享的"
            "派系好感，跌破 <b>-10</b> 就会在 NPC 下一回合 AI 触发哗变（转成敌对并除名）。"
            "非固定时长的营地采集任务（陷阱/伐木/觅食…）超期返回会按实际时长补扣粮仓，"
            "粮仓变负时按 <code>food_supply / 1250</code> 继续扣好感，这是最常见的翻脸原因。"
            "<br><b>本工具默认只读</b>；只有「修改器」页点击「备份并写入」才会改动存档。"
            "</div>")
        v.addWidget(info)
        v.addStretch(1)
        return scrollable(inner)

    def _render_overview(self):
        d = self.data
        f = d["followers"]
        likes = int(f.get("likes_u") or 0)
        margin = likes - M.MUTINY_THRESHOLD
        risks = d["risks"]

        if risks:
            lines = ["<b>⚠ 检测到 %d 名 NPC 一返回就会哗变：</b>" % len(risks)]
            for r in risks:
                p = r["preview"]
                lines.append("　• <b>%s</b>（%s，超期 %.2f 天）→ 补扣 %s kcal，"
                             "粮仓 %s，likes_u %s → <b>%s</b>" %
                             (r["name"], L(r["mission"]), r["overdue_days"] or 0,
                              fmt(p["need_food"]), fmt(p["food_after"]),
                              fmt(likes), fmt(p["likes_after"])))
            self.riskBanner.setText("<br>".join(lines))
            self.riskBanner.setStyleSheet(
                "padding:10px 14px; border-radius:6px; background:#3d2b2e;"
                " border:1px solid #a54b4f; color:#ffd9d9;")
        else:
            self.riskBanner.setText("✓ 未检测到「返回即哗变」风险 NPC。")
            self.riskBanner.setStyleSheet(
                "padding:10px 14px; border-radius:6px; background:#243a31;"
                " border:1px solid #3f8c6a; color:#cff5e3;")

        while self.cardGrid.count():
            item = self.cardGrid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        cards = [
            ("当前角色", (d["char"] or {}).get("name") or "—",
             "游戏第 %s 天" % fmt((d["char"] or {}).get("day")), "text"),
            ("NPC 总数", fmt(len(d["npcs"])), "%d 个派系 / %d 个营地" %
             (len(d["factions"]), len(d["camps"])), "text"),
            ("同伴派系好感 likes_u", fmt(likes),
             "距哗变线 −10 还有 %s 点" % fmt(margin),
             "green" if margin > 20 else ("orange" if margin > 5 else "red")),
            ("营地粮仓 food_supply", fmt(f.get("food_supply")),
             "kcal · 建议维持 ≥ 50,000", "green" if (f.get("food_supply") or 0) >= 50000 else "orange"),
            ("超期任务", fmt(len(d["overdue"])), "active_missions %s" % fmt(d["missions"]),
             "red" if d["overdue"] else "green"),
            ("哗变风险 NPC", fmt(len(risks)), "基于返回结算公式预测",
             "red" if risks else "green"),
            ("在外营地任务", fmt(d["camp_missions"]["active_count"]),
             "超期 %s / 哗变风险 %s" % (fmt(d["camp_missions"]["overdue_count"]),
                                   fmt(d["camp_missions"]["mutiny_count"])),
             "red" if d["camp_missions"]["mutiny_count"] else "text"),
            ("玩家进行中任务", fmt(d["player_missions"]["counts"]["active"]),
             "已完成 %s / 失败 %s" % (fmt(d["player_missions"]["counts"]["completed"]),
                                 fmt(d["player_missions"]["counts"]["failed"])), "blue"),
            ("已建建筑", fmt(sum(len(c["details"]["expansions"]) for c in d["camps"])),
             "下一步可建 %s 项" %
             fmt(sum(e["next_count"] for c in d["camps"]
                     for e in c["details"]["expansions"])), "accent"),
        ]
        for i, (t, val, note, c) in enumerate(cards):
            self.cardGrid.addWidget(card(t, val, note, c), i // 3, i % 3)

        preview_by_id = {r["id"]: r["preview"] for r in risks}
        rows = []
        for o in d["overdue"]:
            n = next((x for x in d["npcs"] if x["id"] == o["id"]), {})
            p = n.get("return_preview") or preview_by_id.get(o["id"])
            rows.append((o, p))
        t = self.tblOverdue
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for i, (o, p) in enumerate(rows):
            mutiny = bool(p and p["mutiny"])
            put(t, i, 0, o["name"])
            put(t, i, 1, o["id"])
            put(t, i, 2, o["mission"])
            put(t, i, 3, round(o["overdue_days"] or 0, 2),
                fg="red" if (o["overdue_days"] or 0) > 1 else None)
            put(t, i, 4, "是" if o["fixed_time"] else "否")
            put(t, i, 5, p["need_food"] if p else "—", fg="orange" if p else None)
            put(t, i, 6, p["likes_after"] if p else "—",
                fg="red" if mutiny else None, bold=mutiny)
            put(t, i, 7, "会哗变" if mutiny else "安全",
                fg="red" if mutiny else "green", bold=mutiny)
        fill_finish(t, sortable=False)

        tc = self.tblCampsOverview
        tc.setRowCount(len(d["camps"]))
        for i, c in enumerate(d["camps"]):
            put(tc, i, 0, c["name"] or "(未命名)")
            put(tc, i, 1, str(c.get("pos") or []))
            put(tc, i, 2, c["om"])
            put(tc, i, 3, str(c.get("dumping_spot") or []))
            put(tc, i, 4, c["expansions"])
            put(tc, i, 5, c["hidden_missions"])
        fill_finish(tc, sortable=False)

    # ---------------------------------------------------------------- 页签 2：NPC 列表

    def _tab_npcs(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.npcSearch = QLineEdit()
        self.npcSearch.setPlaceholderText("搜索名字 / ID / 派系 / 任务 / 职业 / overmap")
        self.npcSearch.setMinimumWidth(300)
        self.npcSearch.textChanged.connect(self._apply_npc_filter)
        bar.addWidget(self.npcSearch, 1)
        bar.addWidget(label("派系"))
        self.npcFac = QComboBox()
        self.npcFac.setMinimumWidth(150)
        self.npcFac.currentIndexChanged.connect(self._apply_npc_filter)
        bar.addWidget(self.npcFac)
        bar.addWidget(label("态度"))
        self.npcGroup = QComboBox()
        self.npcGroup.addItem("全部", "")
        for key, name in [("friendly", "友好"), ("neutral", "中立"),
                          ("hostile", "敌对"), ("fearful", "畏惧")]:
            self.npcGroup.addItem(name, key)
        self.npcGroup.currentIndexChanged.connect(self._apply_npc_filter)
        bar.addWidget(self.npcGroup)
        self.npcOverdueOnly = QCheckBox("只看超期")
        self.npcOverdueOnly.stateChanged.connect(self._apply_npc_filter)
        bar.addWidget(self.npcOverdueOnly)
        self.npcCount = label("")
        bar.addWidget(self.npcCount)
        v.addLayout(bar)

        split = QSplitter(Qt.Vertical)
        self.tblNpcs = make_table(
            ["名字", "ID", "派系", "态度", "信任", "愤怒", "当前任务", "超期(天)", "大地图块", "营地"],
            [230, 55, 160, 130, 65, 65, 200, 90, 95, 120])
        self.tblNpcs.itemSelectionChanged.connect(self._show_npc_detail)
        self.tblNpcs.horizontalHeader().sectionClicked.connect(
            lambda _: QTimer.singleShot(0, self._apply_npc_filter))
        split.addWidget(self.tblNpcs)
        self.npcDetail = QTextBrowser()
        self.npcDetail.setMinimumHeight(210)
        split.addWidget(self.npcDetail)
        split.setSizes([370, 290])
        v.addWidget(split, 1)
        return w

    def _npc_at(self, row: int):
        it = self.tblNpcs.item(row, 0)
        return it.data(Qt.UserRole) if it else None

    def _render_npc_table(self):
        d = self.data
        old = self.npcFac.currentData()
        facs = sorted({x["fac"] for x in d["npcs"] if x["fac"]})
        self.npcFac.blockSignals(True)
        self.npcFac.clear()
        self.npcFac.addItem("全部派系", "")
        for f in facs:
            self.npcFac.addItem(f, f)
        if old in facs:
            self.npcFac.setCurrentIndex(facs.index(old) + 1)
        self.npcFac.blockSignals(False)

        t = self.tblNpcs
        t.setSortingEnabled(False)
        t.setRowCount(len(d["npcs"]))
        group_color = {"friendly": "green", "neutral": "dim",
                       "hostile": "red", "fearful": "orange"}
        for i, x in enumerate(d["npcs"]):
            op = x["op_of_u"] or {}
            preview = x.get("return_preview") or {}
            name = x["name"] or "(无名)"
            if preview.get("mutiny"):
                name += "  ⚠ 返回即哗变"
            it = put(t, i, 0, name, fg="red" if preview.get("mutiny") else None,
                     bold=bool(preview.get("mutiny")), user=x)
            put(t, i, 1, x["id"] if isinstance(x["id"], int) else str(x["id"] or ""))
            put(t, i, 2, x["fac"] or "—")
            put(t, i, 3, x["attitude_label"], fg=group_color.get(x["attitude_group"]))
            put(t, i, 4, int(op.get("trust") or 0),
                fg="green" if (op.get("trust") or 0) > 0 else None)
            put(t, i, 5, int(op.get("anger") or 0),
                fg="red" if (op.get("anger") or 0) > 0 else None)
            put(t, i, 6, x["comp_mission_id"] or "—")
            put(t, i, 7, x["overdue_days"] if x["overdue_days"] is not None else "—",
                fg="red" if (x["overdue_days"] or 0) > 0 else None)
            put(t, i, 8, x["om"])
            put(t, i, 9, x["camp_name"] or "—")
        t.setSortingEnabled(True)
        t.sortItems(0, Qt.AscendingOrder)
        self._apply_npc_filter()
        # 默认定位到第一个「返回即哗变」的 NPC，直接把预测详情摊开给用户看。
        risks = self.data.get("risks") or []
        if risks:
            rid = risks[0]["id"]
            for r in range(t.rowCount()):
                x = self._npc_at(r)
                if x and x["id"] == rid:
                    t.setCurrentCell(r, 0)
                    t.scrollToItem(t.item(r, 0))
                    break

    def _apply_npc_filter(self):
        if not self.data:
            return
        q = (self.npcSearch.text() or "").strip().lower()
        fac = self.npcFac.currentData() or ""
        grp = self.npcGroup.currentData() or ""
        only = self.npcOverdueOnly.isChecked()
        t = self.tblNpcs
        shown = 0
        for r in range(t.rowCount()):
            x = self._npc_at(r)
            if not x:
                continue
            ok = True
            if q:
                hay = " ".join(str(x.get(k) or "") for k in
                               ("name", "id", "fac", "comp_mission_id", "myclass",
                                "om", "unique_id", "attitude_label")).lower()
                ok = q in hay
            if ok and fac:
                ok = x["fac"] == fac
            if ok and grp:
                ok = x["attitude_group"] == grp
            if ok and only:
                ok = (x.get("overdue_days") or 0) > 0
            t.setRowHidden(r, not ok)
            shown += int(ok)
        self.npcCount.setText("显示 %d / %d" % (shown, t.rowCount()))
        if t.currentRow() < 0:
            self._show_npc_detail()

    def _show_npc_detail(self):
        row = self.tblNpcs.currentRow()
        x = self._npc_at(row) if row >= 0 else None
        if not x:
            self.npcDetail.setHtml("<span style='color:#8993a3'>点击上方表格中的 NPC 查看详情。</span>")
            return
        # 用流式 div 而不是 <table>：QTextBrowser 的表格列宽会被长内容挤到极窄，
        # 导致中文竖排成单字一行。
        def line(pairs):
            parts = []
            for key, val, tint in pairs:
                style = " style='color:%s'" % C[tint] if tint else ""
                shown = L(val) if isinstance(val, str) else val
                parts.append("<span style='color:#8993a3'>%s：</span><b%s>%s</b>" %
                             (key, style, shown))
            return "<div style='margin:2px 0'>%s</div>" % "　　".join(parts)

        op = x["op_of_u"] or {}
        keys = [("trust", "信任"), ("anger", "愤怒"), ("fear", "畏惧"),
                ("value", "重视"), ("owed", "欠情"), ("familiarity", "熟悉度")]
        items = [(n, fmt(op.get(k)), None) for k, n in keys if k in op]
        items += [(L(k), fmt(v), None) for k, v in op.items()
                  if k not in {a for a, _ in keys}]
        op_lines = "".join(line(items[i:i + 2]) for i in range(0, len(items), 2)) or \
            "<div style='color:#8993a3'>（无 op_of_u 数据）</div>"

        p = x.get("return_preview")
        if p:
            verdict = ("<span style='color:#f26b6b'>会哗变</span>" if p["mutiny"]
                       else "<span style='color:#63c98a'>不会哗变</span>")
            preview = (
                "<h4 style='color:#4ec9b0;margin:10px 0 4px'>返回结算预测</h4>"
                + line([("需补扣粮食", fmt(p["need_food"]) + " kcal", "orange")])
                + line([("结算后粮仓", fmt(p["food_after"]),
                         "red" if p["food_after"] < 0 else "green"),
                        ("好感变化", "%s（%s → %s）" %
                         (fmt(p["likes_delta"]),
                          fmt((self.data["followers"] or {}).get("likes_u")),
                          fmt(p["likes_after"])),
                         "red" if p["mutiny"] else None)])
                + line([("尊重变化", fmt(p["respects_delta"]), None),
                        ("判定", verdict + "（哗变线 −10）", None)])
                + line([("安全粮仓下限", fmt(p["safe_food"]) + " kcal", "green")])
                + "<div style='color:#8993a3;font-size:9pt;margin-top:6px'>%s</div>" % p["note"]
            )
        else:
            preview = "<div style='color:#8993a3;margin-top:8px'>该 NPC 无超期的非固定时长采集任务，无返回扣粮结算。</div>"

        head = ("<h3 style='color:#4ec9b0;margin:0 0 6px'>%s "
                "<span style='color:#8993a3;font-size:9pt'>ID %s</span></h3>") % (
                    x["name"] or "(无名)", fmt(x["id"]))
        html = (
            head
            + preview          # 哗变预测最重要，放在首屏可见处
            + line([("派系", x["fac"] or "—", None),
                    ("态度", x["attitude_label"], None)])
            + line([("职业", x["myclass"] or "—", None), ("大地图块", x["om"], None)])
            + line([("所属营地", x["camp_name"] or "—", None),
                    ("任务角色", x["comp_mission_role"] or "—", None)])
            + line([("当前任务", x["comp_mission_id"] or "—", None)])
            + line([("出发 / 预定返回",
                     "%s / %s（预定 %s 小时）" %
                     (fmt(x["mission_start"]), fmt(x["mission_ret"]), fmt(x["reserve_hours"])), None)])
            + line([("已在外", fmt(x["mission_days"]) + " 天", None),
                    ("超期", fmt(x["overdue_days"]) + " 天",
                     "red" if (x["overdue_days"] or 0) > 0 else None)])
            + "<h4 style='color:#4ec9b0;margin:10px 0 4px'>个人关系 op_of_u</h4>"
            + op_lines
        )
        self.npcDetail.setHtml(html)

    # ---------------------------------------------------------------- 页签 3：营地 NPC

    def _tab_camp(self) -> QWidget:
        inner = QWidget()
        v = QVBoxLayout(inner)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(9)
        self.campCards = QGridLayout()
        self.campCards.setSpacing(8)
        v.addLayout(self.campCards)
        v.addWidget(label("营地关联 NPC（assigned_camp 或 FACTION_CAMP 角色）",
                          "color:%s;" % C["accent"], bold=True))
        self.tblCampNpcs = make_table(
            ["营地", "名字", "ID", "派系", "态度", "任务角色", "当前任务", "已在外(天)",
             "超期(天)", "补扣粮(kcal)", "返回后好感", "判定"],
            [130, 200, 55, 150, 120, 150, 190, 100, 90, 130, 130, 100])
        self.tblCampNpcs.setMinimumHeight(260)
        v.addWidget(self.tblCampNpcs, 1)
        self.campSummary = QTextBrowser()
        self.campSummary.setMaximumHeight(120)
        v.addWidget(self.campSummary)
        return scrollable(inner)

    def _render_camp(self):
        d = self.data
        while self.campCards.count():
            item = self.campCards.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        if not d["camps"]:
            self.campCards.addWidget(label("该世界没有营地数据（o.* 里没有 camps）。"), 0, 0)
        for i, c in enumerate(d["camps"]):
            members = [n for n in d["npcs"] if n["camp_name"] == c["name"] and n["in_camp"]]
            f = card(c["name"] or "(未命名营地)", "%d 人" % len(members),
                     "坐标 %s · %s" % (c.get("pos"), c["om"]), "accent")
            self.campCards.addWidget(f, i // 4, i % 4)

        camp_npcs = [n for n in d["npcs"] if n["in_camp"]]
        t = self.tblCampNpcs
        t.setSortingEnabled(False)
        t.setRowCount(len(camp_npcs))
        for i, x in enumerate(camp_npcs):
            p = x.get("return_preview") or {}
            mutiny = bool(p.get("mutiny"))
            put(t, i, 0, x["camp_name"] or "—")
            put(t, i, 1, x["name"] or "(无名)", fg="red" if mutiny else None, bold=mutiny)
            put(t, i, 2, x["id"] if isinstance(x["id"], int) else str(x["id"] or ""))
            put(t, i, 3, x["fac"] or "—")
            put(t, i, 4, x["attitude_label"])
            put(t, i, 5, x["comp_mission_role"] or "—")
            put(t, i, 6, x["comp_mission_id"] or "—")
            put(t, i, 7, x["mission_days"] if x["mission_days"] is not None else "—")
            put(t, i, 8, x["overdue_days"] if x["overdue_days"] is not None else "—",
                fg="red" if (x["overdue_days"] or 0) > 0 else None)
            put(t, i, 9, p.get("need_food", "—"), fg="orange" if p else None)
            put(t, i, 10, p.get("likes_after", "—"), fg="red" if mutiny else None)
            put(t, i, 11, "会哗变" if mutiny else "安全",
                fg="red" if mutiny else "green", bold=mutiny)
        fill_finish(t, sortable=True)

        risks = [n for n in camp_npcs if (n.get("return_preview") or {}).get("mutiny")]
        lines = ["<b>共 %d 名营地关联 NPC</b>，其中 <b style='color:%s'>%d 名</b>超期，"
                 "<b style='color:%s'>%d 名</b>返回即触发哗变。" %
                 (len(camp_npcs), C["orange"], len(d["overdue"]), C["red"], len(risks))]
        for n in risks:
            p = n["return_preview"]
            lines.append("　• <b>%s</b> 的 %s 已超期 %s 天：需补扣 %s kcal；"
                         "把 <code>food_supply</code> 补到 <b>≥ %s kcal</b>、"
                         "或把 <code>likes_u</code> 提到 ≥ %s，即可安全召回。" %
                         (n["name"], L(n["comp_mission_id"]), fmt(n["overdue_days"]),
                          fmt(p["need_food"]), fmt(p["safe_food"]),
                          fmt(M.MUTINY_THRESHOLD - p["likes_delta"])))
        if not risks:
            lines.append("<span style='color:#63c98a'>当前没有必然哗变的返回结算。</span>")
        self.campSummary.setHtml("<br>".join(lines))

    # ---------------------------------------------------------------- 页签 4：关系

    def _tab_relations(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        v.addWidget(label("派系对玩家的态度（master.gsav → factions）",
                          "color:%s;" % C["accent"], bold=True))
        self.tblFactions = make_table(
            ["派系 ID", "名称", "好感", "好感条", "尊重", "信任", "食仓", "规模", "战力", "已知"],
            [190, 190, 90, 220, 100, 100, 110, 70, 80, 70])
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tblFactions)
        lower = QWidget()
        lv = QVBoxLayout(lower)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(label("NPC 个人关系 op_of_u（按愤怒降序）",
                           "color:%s;" % C["accent"], bold=True))
        self.tblOpinion = make_table(
            ["名字", "ID", "派系", "态度", "信任", "愤怒", "畏惧", "重视", "欠情", "熟悉度"],
            [230, 55, 160, 120, 70, 70, 70, 70, 70, 80])
        lv.addWidget(self.tblOpinion, 1)
        split.addWidget(lower)
        split.setSizes([380, 380])
        v.addWidget(split, 1)
        return w

    def _render_relations(self):
        d = self.data
        t = self.tblFactions
        t.setSortingEnabled(False)
        t.setRowCount(len(d["factions"]))
        for i, f in enumerate(d["factions"]):
            likes = int(f.get("likes_u") or 0)
            danger = f.get("id") == "your_followers" and likes < M.MUTINY_THRESHOLD
            put(t, i, 0, f.get("id", ""), fg="red" if danger else None, bold=danger,
                tip="双击可在修改器中编辑" if not danger else "已跌破哗变线", raw=True)
            put(t, i, 1, f.get("name", ""))
            put(t, i, 2, likes, fg=("red" if likes < 0 else "green") if likes else None,
                bold=f.get("id") == "your_followers")
            # 用字符条而不是 setCellWidget：QTableWidget 排序时 cellWidget 不会跟着行移动。
            filled = min(20, int(abs(likes) / 200 * 20))
            bar = "█" * filled + "·" * (20 - filled)
            tint = "red" if likes < 0 else ("green" if likes > 0 else "dim")
            put(t, i, 3, "%s  %d" % (bar, likes), fg=tint)
            put(t, i, 4, int(f.get("respects_u") or 0),
                fg="red" if (f.get("respects_u") or 0) < 0 else None)
            put(t, i, 5, int(f.get("trusts_u") or 0),
                fg="red" if (f.get("trusts_u") or 0) < 0 else None)
            put(t, i, 6, int(f.get("food_supply") or 0))
            put(t, i, 7, int(f.get("size") or 0))
            put(t, i, 8, int(f.get("power") or 0))
            put(t, i, 9, "是" if f.get("known_by_u") else "否")
        fill_finish(t, sortable=True)

        op_rows = [x for x in d["npcs"] if x["op_of_u"]]
        op_rows.sort(key=lambda x: int((x["op_of_u"] or {}).get("anger") or 0), reverse=True)
        o = self.tblOpinion
        o.setSortingEnabled(False)
        o.setRowCount(len(op_rows))
        for i, x in enumerate(op_rows):
            op = x["op_of_u"] or {}
            put(o, i, 0, x["name"] or "(无名)")
            put(o, i, 1, x["id"] if isinstance(x["id"], int) else str(x["id"] or ""))
            put(o, i, 2, x["fac"] or "—")
            put(o, i, 3, x["attitude_label"])
            put(o, i, 4, int(op.get("trust") or 0),
                fg="green" if (op.get("trust") or 0) > 0 else None)
            put(o, i, 5, int(op.get("anger") or 0),
                fg="red" if (op.get("anger") or 0) > 0 else None)
            put(o, i, 6, int(op.get("fear") or 0))
            put(o, i, 7, int(op.get("value") or 0))
            put(o, i, 8, int(op.get("owed") or 0))
            put(o, i, 9, int(op.get("familiarity") or 0))
        fill_finish(o, sortable=True)

    # ---------------------------------------------------------------- 页签 5：派系关系

    def _tab_facrel(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(label("派系关系矩阵（行 = 源派系，列 = 目标派系；稀疏存储，空白表示无记录）",
                            "color:%s;" % C["accent"], bold=True))
        top.addStretch(1)
        legend = ("<span style='color:%s'>■ 见即击杀</span>　"
                  "<span style='color:%s'>■ 友好(≥4 项)</span>　"
                  "<span style='color:%s'>■ 部分友好</span>　"
                  "<span style='color:%s'>■ 敌意/中性</span>　"
                  "<span style='color:%s'>■ 无记录</span>") % (
                      C["red"], C["green"], C["blue"], C["purple"], C["dim"])
        lg = QLabel(legend)
        lg.setTextFormat(Qt.RichText)
        top.addWidget(lg)
        v.addLayout(top)

        self.tblMatrix = QTableWidget()
        self.tblMatrix.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tblMatrix.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tblMatrix.cellClicked.connect(self._show_relation_detail)
        v.addWidget(self.tblMatrix, 1)
        self.facDetail = QTextBrowser()
        self.facDetail.setMaximumHeight(170)
        v.addWidget(self.facDetail)
        return w

    def _render_facrel(self):
        d = self.data
        ids = [f["id"] for f in d["factions"]]
        matrix = d["matrix"]
        t = self.tblMatrix
        t.setSortingEnabled(False)
        t.setRowCount(len(ids))
        t.setColumnCount(len(ids))
        labels = [L(fid) for fid in ids]
        t.setHorizontalHeaderLabels(labels)
        t.setVerticalHeaderLabels(labels)
        hh = t.horizontalHeader()
        for i in range(len(ids)):
            hh.setSectionResizeMode(i, QHeaderView.Fixed)
            t.setColumnWidth(i, 116)
        t.verticalHeader().setDefaultSectionSize(22)
        for i in range(len(ids)):
            t.verticalHeader().setSectionResizeMode(i, QHeaderView.Fixed)
            t.setRowHeight(i, 22)
        t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        for r, src in enumerate(ids):
            for c, dst in enumerate(ids):
                flags = (matrix.get(src) or {}).get(dst)
                if flags is None:
                    put(t, r, c, "", bg="panel", tip="%s → %s：无关系记录" % (L(src), L(dst)))
                    continue
                kos = bool(flags.get("kill on sight"))
                friendly = sum(1 for k in M.RELATION_FLAGS[:-1] if flags.get(k))
                if kos:
                    fg, bg, mark = "text", "#6a2b30", "✕"
                elif friendly >= 4:
                    fg, bg, mark = "text", "#28573f", "●"
                elif friendly >= 1:
                    fg, bg, mark = "text", "#2b4a68", "●"
                else:
                    fg, bg, mark = "dim", "#3b3550", "·"
                put(t, r, c, mark,
                    bg=None, tip="%s → %s：%d 项友好 flag%s" %
                    (L(src), L(dst), friendly, "，见即击杀" if kos else ""),
                    align=Qt.AlignCenter)
                it = t.item(r, c)
                it.setBackground(QColor(bg))
                it.setForeground(color(fg))
                it.setData(Qt.UserRole, (src, dst, flags))
        self.facDetail.setHtml(
            "<span style='color:#8993a3'>点击矩阵中的单元格查看该对派系的 7 项关系 flag。"
            "行是「持有态度的一方」，列是「被看待的一方」。</span>")

    def _show_relation_detail(self, r: int, c: int):
        it = self.tblMatrix.item(r, c)
        payload = it.data(Qt.UserRole) if it else None
        if not payload:
            src = self.data["factions"][r]["id"]
            dst = self.data["factions"][c]["id"]
            self.facDetail.setHtml(
                "<b style='color:#4ec9b0'>%s → %s</b><br><span style='color:#8993a3'>"
                "无关系记录（relations 是稀疏表，未记录即按默认规则处理）。</span>" % (L(src), L(dst)))
            return
        src, dst, flags = payload
        rows = "".join(
            "<div style='margin:2px 0'><span style='color:#8993a3'>%s：</span>"
            "<b style='color:%s'>%s</b></div>" %
            (L(k), C["red"] if (k == "kill on sight" and v) else
             (C["green"] if v else C["dim"]), "是" if v else "否")
            for k, v in flags.items())
        self.facDetail.setHtml(
            "<b style='color:#4ec9b0'>%s → %s</b>　<span style='color:#8993a3'>"
            "共 %d 项 flag</span>%s" % (L(src), L(dst), len(flags), rows))

    def _goto_faction_in_matrix(self):
        """从修改器跳到派系关系矩阵，并选中当前派系那一行。"""
        fid = self.edFac.currentData()
        self.tabs.setCurrentIndex(self.tab_ids.get("facrel", 7))
        if not fid or not self.data:
            return
        ids = [f["id"] for f in self.data["factions"]]
        if fid not in ids:
            return
        r = ids.index(fid)
        t = self.tblMatrix
        if r >= t.rowCount():
            return
        t.selectRow(r)
        t.setCurrentCell(r, 0)
        first = t.item(r, 0)
        if first:
            t.scrollToItem(first)
        if t.columnCount():
            self._show_relation_detail(r, 0)

    # ---------------------------------------------------------------- 页签：搜索

    def _tab_search(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(label("类型:"))
        self.searchKind = QComboBox()
        for key, name in (("all", "全部"), ("terrain", "地形"), ("furniture", "家具"),
                          ("item", "物品"), ("vehicle", "载具")):
            self.searchKind.addItem(name, key)
        self.searchKind.setMinimumWidth(90)
        self.searchKind.currentIndexChanged.connect(lambda _i: self._schedule_search())
        bar.addWidget(self.searchKind)

        self.searchInput = QLineEdit()
        self.searchInput.setPlaceholderText(
            "输入中文名或 id，支持 * 通配（例：真菌 / t_fungus / *antibiotic* / 载具）")
        self.searchInput.setClearButtonEnabled(True)
        self.searchInput.textChanged.connect(lambda _t: self._schedule_search())
        self.searchInput.returnPressed.connect(self._do_search)
        bar.addWidget(self.searchInput, 1)

        self.btnSearch = QPushButton("搜索")
        self.btnSearch.setObjectName("primary")
        self.btnSearch.clicked.connect(self._do_search)
        bar.addWidget(self.btnSearch)

        self.btnRebuildIndex = QPushButton("重建索引")
        self.btnRebuildIndex.setToolTip("存档变化后会自动重建；此按钮强制重扫 maps 目录")
        self.btnRebuildIndex.clicked.connect(lambda: self._ensure_index(refresh=True))
        bar.addWidget(self.btnRebuildIndex)
        v.addLayout(bar)

        status_row = QHBoxLayout()
        self.searchStatus = label("索引未构建", "color:%s;" % C["dim"])
        status_row.addWidget(self.searchStatus, 1)
        self.indexBar = QProgressBar()
        self.indexBar.setMaximumWidth(260)
        self.indexBar.setVisible(False)
        status_row.addWidget(self.indexBar)
        v.addLayout(status_row)

        split = QSplitter(Qt.Vertical)
        self.tblSearchGroups = make_table(["名称", "类型", "id", "总量"], [330, 80, 300, 90])
        self.tblSearchGroups.itemSelectionChanged.connect(self._on_search_group_changed)
        self.tblSearchGroups.cellDoubleClicked.connect(
            lambda r, _c: self._on_search_group_activated(r))
        split.addWidget(self.tblSearchGroups)

        self.tblSearchSpots = make_table(
            ["位置（OMT 坐标）", "层", "数量", "距离", "方向", "备注"],
            [260, 50, 90, 110, 80, 260])
        self.tblSearchSpots.cellDoubleClicked.connect(
            lambda r, _c: self._on_search_spot_activated(r))
        split.addWidget(self.tblSearchSpots)
        split.setSizes([240, 380])
        v.addWidget(split, 1)

        self.searchDetail = QTextBrowser()
        self.searchDetail.setMaximumHeight(110)
        v.addWidget(self.searchDetail)
        return w

    # --- 索引生命周期

    def _ensure_index(self, refresh: bool = False):
        if not self.world:
            return
        if self.index_worker and self.index_worker.isRunning():
            return
        if self.map_index_data is not None and not refresh:
            return
        try:
            path = M.world_dir(self.world)
        except Exception as exc:                       # noqa: BLE001
            self.searchStatus.setText("无法定位世界目录：%s" % exc)
            return
        self.searchStatus.setText("正在扫描 maps 目录（首次约 15 秒，之后走缓存）…")
        self.indexBar.setVisible(True)
        self.indexBar.setRange(0, 100)
        self.indexBar.setValue(0)
        self.btnSearch.setEnabled(False)
        self.btnRebuildIndex.setEnabled(False)
        worker = IndexWorker(path, self.world, refresh=refresh)
        worker.progress.connect(self._on_index_progress)
        worker.done.connect(self._on_index_done)
        worker.failed.connect(self._on_index_failed)
        self.index_worker = worker
        worker.start()

    def _on_index_progress(self, done: int, total: int, msg: str):
        if total:
            self.indexBar.setValue(int(done * 100 / total))
        self.indexBar.setFormat("%d / %d" % (done, total))

    def _on_index_done(self, data: dict):
        self.map_index_data = data
        self.indexBar.setVisible(False)
        self.btnSearch.setEnabled(True)
        self.btnRebuildIndex.setEnabled(True)
        self._omt_cache.clear()
        cnt = len(data.get("counts") or {})
        self.searchStatus.setText(
            "%s · %s 个 OMT · %s 格 · %s 个载具 · 地形 %s / 家具 %s / 物品 %s 种" % (
                "已载入缓存" if data.get("cached") else "索引已重建（缓存下次直读）",
                fmt(cnt), fmt(data.get("tiles") or 0), fmt(len(data.get("vehicles") or [])),
                fmt(len(data["totals"]["t"])), fmt(len(data["totals"]["f"])),
                fmt(len(data["totals"]["i"]))))
        if self.searchInput.text().strip():
            self._do_search()
        self._map_refresh()

    def _on_index_failed(self, msg: str):
        self.indexBar.setVisible(False)
        self.btnSearch.setEnabled(True)
        self.btnRebuildIndex.setEnabled(True)
        self.searchStatus.setText("索引构建失败：%s" % msg)

    # --- 检索

    def _name_tables(self) -> dict:
        """id → 显示名。地形/家具来自 map_symbols.json，物品来自 camp_data.json。"""
        if self._names_cache is not None:
            return self._names_cache
        sym = M.load_map_symbols()
        terrain = {k: M.L(v[2] or k) for k, v in (sym.get("terrain") or {}).items()}
        furniture = {k: M.L(v[2] or k) for k, v in (sym.get("furniture") or {}).items()}
        items = {k: M.L(v) for k, v in
                 ((M.load_game_data() or {}).get("item_names") or {}).items()}
        merged = {}
        merged.update(terrain)
        merged.update(furniture)
        merged.update(items)
        self._names_cache = merged
        return merged

    def _player_tile(self):
        loc = ((self.data or {}).get("char") or {}).get("location")
        if isinstance(loc, list) and len(loc) >= 3:
            try:
                return int(loc[0]), int(loc[1]), int(loc[2])
            except (TypeError, ValueError):
                return None
        return None

    def _schedule_search(self):
        if getattr(self, "_search_timer", None) is None:
            self._search_timer = QTimer(self)
            self._search_timer.setSingleShot(True)
            self._search_timer.setInterval(260)
            self._search_timer.timeout.connect(self._do_search)
        self._search_timer.start()

    def _do_search(self):
        if not self.world:
            return
        if self.map_index_data is None:
            self._ensure_index()
            return
        kind = self.searchKind.currentData() or "all"
        query = self.searchInput.text().strip()
        names = self._name_tables()
        groups = X.search_groups(self.map_index_data, kind, query, names)
        self._search_groups = groups
        t = self.tblSearchGroups
        t.setSortingEnabled(False)
        t.setRowCount(0)
        t.setRowCount(len(groups))
        for i, g in enumerate(groups):
            put(t, i, 0, g["name"], bold=True, user=i)
            put(t, i, 1, X.KIND_LABELS.get(g["kind"], g["kind"]))
            put(t, i, 2, g["id"], "dim", raw=True)
            put(t, i, 3, g["total"], align=Qt.AlignRight | Qt.AlignVCenter)
        if groups:
            t.selectRow(0)
            self._on_search_group_changed()
            self.searchDetail.setHtml(
                "<span style='color:#8993a3'>共 <b>%d</b> 个 id 命中「%s」。"
                "选中一行看具体位置，双击位置行跳到地图。</span>" %
                (len(groups), html_escape(query) if query else "全部"))
        else:
            self.tblSearchSpots.setRowCount(0)
            self.searchDetail.setHtml(
                "<span style='color:%s'>没有匹配「%s」的地形 / 家具 / 物品 / 载具。"
                "试试只输关键字，或用 * 通配。未探索的区域不在存档里，自然搜不到。</span>" %
                (C["orange"], html_escape(query)))

    def _on_search_group_changed(self):
        rows = self.tblSearchGroups.selectionModel().selectedRows()
        if not rows or not self.map_index_data:
            return
        it = self.tblSearchGroups.item(rows[0].row(), 0)
        idx = it.data(Qt.UserRole) if it else None
        if idx is None or not (0 <= idx < len(self._search_groups)):
            return
        g = self._search_groups[idx]
        player = self._player_tile()
        spots = X.spots_for(self.map_index_data, g["kind"], g["id"], player)
        self._map_spots = spots
        t = self.tblSearchSpots
        t.setSortingEnabled(False)
        t.setRowCount(0)
        t.setRowCount(len(spots))
        for i, s in enumerate(spots):
            if g["kind"] == "vehicle" and s.get("tx") is not None:
                pos = "(%d, %d) 格 (%d, %d)" % (s["ox"], s["oy"], s["tx"], s["ty"])
            else:
                pos = "(%d, %d)" % (s["ox"], s["oy"])
            put(t, i, 0, pos, raw=True, user=i)
            put(t, i, 1, s.get("z"), align=Qt.AlignRight | Qt.AlignVCenter)
            put(t, i, 2, s.get("count"), align=Qt.AlignRight | Qt.AlignVCenter)
            dist = s.get("dist")
            put(t, i, 3, X.human_distance(dist) if dist is not None else "—")
            put(t, i, 4, s.get("dir") or "—")
            note = ""
            if s.get("dz"):
                note = "不同层：%+d" % s["dz"]
            elif g["kind"] == "vehicle":
                note = "部件 %s 个" % fmt(s.get("parts"))
            put(t, i, 5, note, "dim")
        self.searchDetail.setHtml(
            "<b style='color:%s'>%s</b>　<span style='color:#8993a3'>%s · id %s · "
            "总量 %s · 分布 %d 个 OMT%s</span>" % (
                C["accent"], g["name"], X.KIND_LABELS.get(g["kind"], g["kind"]),
                g["id"], fmt(g["total"]), len(spots),
                "" if len(spots) < 400 else "（只显示前 400 处）"))

    def _on_search_group_activated(self, row: int):
        g = self._search_groups[row] if 0 <= row < len(self._search_groups) else None
        if g and self._map_spots:
            s = self._map_spots[0]
            self._open_map_at(s["ox"], s["oy"], s.get("z", 0), (g["kind"], g["id"]))

    def _on_search_spot_activated(self, row: int):
        if not (0 <= row < len(self._map_spots)):
            return
        s = self._map_spots[row]
        rows = self.tblSearchGroups.selectionModel().selectedRows()
        g = None
        if rows:
            gi = self.tblSearchGroups.item(rows[0].row(), 0)
            idx = gi.data(Qt.UserRole) if gi else None
            if idx is not None and 0 <= idx < len(self._search_groups):
                g = self._search_groups[idx]
        hl = (g["kind"], g["id"]) if g else None
        self._open_map_at(s["ox"], s["oy"], s.get("z", 0), hl)

    # ---------------------------------------------------------------- 页签：地图

    def _tab_map(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(label("视图:"))
        self.mapViewCombo = QComboBox()
        self.mapViewCombo.addItem("局部地图（tile）", "local")
        self.mapViewCombo.addItem("大地图（overmap）", "overmap")
        self.mapViewCombo.currentIndexChanged.connect(lambda _i: self._map_mode_changed())
        bar.addWidget(self.mapViewCombo)

        bar.addWidget(label("层:"))
        self.mapZ = QSpinBox()
        self.mapZ.setRange(-10, 10)
        self.mapZ.setFixedWidth(64)
        self.mapZ.valueChanged.connect(lambda _z: self._map_jump_spin())
        bar.addWidget(self.mapZ)

        bar.addWidget(label("X:"))
        self.mapX = QSpinBox()
        self.mapX.setRange(-100000, 100000)
        self.mapX.setFixedWidth(96)
        bar.addWidget(self.mapX)
        bar.addWidget(label("Y:"))
        self.mapY = QSpinBox()
        self.mapY.setRange(-100000, 100000)
        self.mapY.setFixedWidth(96)
        bar.addWidget(self.mapY)

        self.btnMapGo = QPushButton("跳转")
        self.btnMapGo.clicked.connect(self._map_jump_spin)
        bar.addWidget(self.btnMapGo)
        self.btnMapPlayer = QPushButton("玩家位置")
        self.btnMapPlayer.clicked.connect(self._map_goto_player)
        bar.addWidget(self.btnMapPlayer)
        self.btnMapCamp = QPushButton("营地")
        self.btnMapCamp.clicked.connect(self._map_goto_camp)
        bar.addWidget(self.btnMapCamp)

        bar.addWidget(label("缩放:"))
        self.mapZoom = QComboBox()
        self.mapZoom.addItem("小", 8)
        self.mapZoom.addItem("中", 12)
        self.mapZoom.addItem("大", 16)
        self.mapZoom.addItem("特大", 22)
        self.mapZoom.setCurrentIndex(1)
        self.mapZoom.currentIndexChanged.connect(lambda _i: self._map_mode_changed())
        bar.addWidget(self.mapZoom)
        bar.addStretch(1)
        v.addLayout(bar)

        over = QHBoxLayout()
        over.setSpacing(10)
        self.chkFurn = QCheckBox("家具")
        self.chkFurn.setChecked(True)
        self.chkFurn.stateChanged.connect(lambda _s: self._map_apply_overlay())
        over.addWidget(self.chkFurn)
        self.chkItems = QCheckBox("物品点")
        self.chkItems.setChecked(True)
        self.chkItems.stateChanged.connect(lambda _s: self._map_apply_overlay())
        over.addWidget(self.chkItems)
        self.chkVehicles = QCheckBox("载具")
        self.chkVehicles.setChecked(True)
        self.chkVehicles.stateChanged.connect(lambda _s: self._map_apply_overlay())
        over.addWidget(self.chkVehicles)
        self.chkPlayer = QCheckBox("玩家/营地")
        self.chkPlayer.setChecked(True)
        self.chkPlayer.stateChanged.connect(lambda _s: self._map_apply_overlay())
        over.addWidget(self.chkPlayer)
        self.chkGrid = QCheckBox("网格")
        self.chkGrid.stateChanged.connect(lambda _s: self._map_apply_overlay())
        over.addWidget(self.chkGrid)
        over.addStretch(1)
        self.mapInfo = label("", "color:%s;" % C["dim"])
        over.addWidget(self.mapInfo)
        v.addLayout(over)

        self.mapLegend = QLabel("")
        self.mapLegend.setTextFormat(Qt.RichText)
        self.mapLegend.setWordWrap(True)
        self.mapLegend.setStyleSheet("font-size:9pt; color:#8993a3;")
        self.mapLegend.setMinimumHeight(22)
        v.addWidget(self.mapLegend)

        split = QSplitter(Qt.Horizontal)
        self.mapCanvas = MapCanvas()
        self.mapCanvas.tileClicked.connect(self._on_tile_clicked)
        self.mapCanvas.omtPicked.connect(self._on_omt_picked)
        self.mapCanvas.omtActivated.connect(self._on_omt_activated)
        scroller = QScrollArea()
        scroller.setWidget(self.mapCanvas)
        scroller.setWidgetResizable(False)
        scroller.setFrameShape(QFrame.NoFrame)
        split.addWidget(scroller)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)
        rv.addWidget(label("格详情", "color:%s;" % C["accent"], bold=True))
        self.mapDetail = QTextBrowser()
        rv.addWidget(self.mapDetail, 1)
        rv.addWidget(hline())
        self.resetTarget = label("未选中地块", "color:#8993a3; font-size:9pt;")
        self.resetTarget.setWordWrap(True)
        rv.addWidget(self.resetTarget)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.btnResetOmt = QPushButton("重置此地块…")
        self.btnResetOmt.setToolTip("把选中的地块清空，让游戏重新生成地形与物资")
        self.btnResetOmt.setStyleSheet(
            "QPushButton{background:#2c2326;border:1px solid #6d4545;color:#f0b9b9;"
            "padding:5px 10px;border-radius:5px;}"
            "QPushButton:hover{background:#3a2b2f;border-color:#a05555;}"
            "QPushButton:disabled{background:#242832;border-color:#3a414d;color:#6b7482;}")
        self.btnResetOmt.setEnabled(False)
        self.btnResetOmt.clicked.connect(self._reset_current)
        row.addWidget(self.btnResetOmt, 1)
        self.btnResetBackups = QPushButton("备份")
        self.btnResetBackups.setFixedWidth(62)
        self.btnResetBackups.setToolTip("查看 / 还原地块重置的备份")
        self.btnResetBackups.clicked.connect(self._show_reset_backups)
        row.addWidget(self.btnResetBackups)
        rv.addLayout(row)
        right.setMinimumWidth(270)
        split.addWidget(right)
        split.setSizes([820, 300])
        v.addWidget(split, 1)
        return w

    # --- 地图渲染

    def _map_mode_changed(self):
        self.map_view = self.mapViewCombo.currentData() or "local"
        self.map_cell = self.mapZoom.currentData() or 12
        self._map_refresh()

    def _viewport_width(self) -> int:
        area = self.mapCanvas.parentWidget()
        if isinstance(area, QScrollArea) and area.viewport():
            return area.viewport().width() - 6
        return 0

    def _map_apply_overlay(self):
        c = self.mapCanvas
        c.show_furniture = self.chkFurn.isChecked()
        c.show_items = self.chkItems.isChecked()
        c.show_vehicles = self.chkVehicles.isChecked()
        c.show_player = self.chkPlayer.isChecked()
        c.show_grid = self.chkGrid.isChecked()
        c.update()

    def _map_jump_spin(self):
        self.map_z = self.mapZ.value()
        self.map_center = (self.mapX.value(), self.mapY.value())
        self._map_refresh()

    def _map_goto_player(self):
        loc = self._player_tile()
        if not loc:
            self.mapInfo.setText("存档里没有玩家坐标")
            return
        self.map_center = (loc[0], loc[1])
        self.map_z = loc[2]
        self._map_refresh()

    def _map_goto_camp(self):
        camps = (self.data or {}).get("camps") or []
        if not camps:
            self.mapInfo.setText("这个存档没有营地")
            return
        pos = camps[0].get("pos") or []
        if len(pos) >= 3:
            self.map_center = (int(pos[0]) * X.OMT_TILES + X.OMT_TILES // 2,
                               int(pos[1]) * X.OMT_TILES + X.OMT_TILES // 2)
            self.map_z = int(pos[2])
            self._map_refresh()

    def _map_refresh(self):
        if not hasattr(self, "mapCanvas"):
            return
        if not self.world:
            return
        self.mapZ.blockSignals(True)
        self.mapZ.setValue(self.map_z)
        self.mapZ.blockSignals(False)
        self.mapX.blockSignals(True)
        self.mapY.blockSignals(True)
        self.mapX.setValue(self.map_center[0])
        self.mapY.setValue(self.map_center[1])
        self.mapX.blockSignals(False)
        self.mapY.blockSignals(False)

        self._reset_target = None            # 视图变了，回到「中心 OMT」
        self._sync_reset_hint()

        if self.map_index_data is None:
            self.mapInfo.setText("正在准备地图索引…")
            self._ensure_index()
            return

        ox = self.map_center[0] // X.OMT_TILES
        oy = self.map_center[1] // X.OMT_TILES
        z = self.map_z
        canvas = self.mapCanvas
        canvas.z = z
        canvas.highlight = self.map_highlight
        canvas.player = self._player_tile()
        canvas.camps = [(int(c["pos"][0]) * X.OMT_TILES + X.OMT_TILES // 2,
                         int(c["pos"][1]) * X.OMT_TILES + X.OMT_TILES // 2,
                         c.get("name") or "")
                        for c in ((self.data or {}).get("camps") or [])
                        if len(c.get("pos") or []) >= 3]
        self._map_apply_overlay()

        if self.map_view == "overmap":
            om = self._overmap_for(ox, oy)
            if not om:
                self.mapInfo.setText("找不到包含该位置的大地图文件（o.*）")
                canvas.set_overmap([], (0, 0), X.OVERMAP_SIZE, z, 3)
                return
            layer_idx = z + X.OVERMAP_DEPTH
            cells = om["layers"][layer_idx] if 0 <= layer_idx < len(om["layers"]) else []
            origin = om["origin"]
            view = (origin[0], origin[1])
            size = X.OVERMAP_SIZE
            om_ids = [(gx, gy, cells[gy * size + gx])
                      for gy in range(size) for gx in range(size)]
            cell = max(3, min(6, self.map_cell // 3))
            vp = self._viewport_width()
            if vp > 300:
                cell = max(2, min(cell, vp // size))
            canvas.set_overmap(om_ids, view, size, z, cell)
            here = ""
            if 0 <= ox - origin[0] < size and 0 <= oy - origin[1] < size:
                oter = cells[(oy - origin[1]) * size + (ox - origin[0])]
                here = oter_style(oter)[2]
            self.mapInfo.setText("大地图 %s · 层 %+d · 当前 OMT (%d,%d)%s" %
                                 (om["om"], z, ox, oy, (" · %s" % here) if here else ""))
            self._update_om_legend(cells)
            self.mapDetail.setHtml(
                "<span style='color:#8993a3'>点击一个 OMT 看名称，双击进入该 OMT 的局部地图。"
                "白色方框是你所在位置，绿色圆圈是营地。</span>")
            return

        # 局部：中心 OMT ± 1（3x3 个 OMT = 72x72 格）
        span = 1
        bx, by = ox - span, oy - span
        cols = rows = X.OMT_TILES * (span * 2 + 1)
        tiles: dict = {}
        missing = []
        for dx in range(span * 2 + 1):
            for dy in range(span * 2 + 1):
                cx, cy = bx + dx, by + dy
                got = self._omt_tiles(cx, cy, z)
                if got is None:
                    missing.append((cx, cy))
                else:
                    tiles.update(got)
        origin = (bx * X.OMT_TILES, by * X.OMT_TILES)
        cell = self.map_cell
        vp = self._viewport_width()
        if vp > 240:
            cell = max(6, min(cell, vp // cols))
        canvas.set_local(tiles, origin, cols, rows, z, cell)
        npieces = (span * 2 + 1) ** 2 - len(missing)
        self.mapInfo.setText("局部地图 · 层 %+d · 中心 OMT (%d,%d) · 已有地图 %d/%d 块" %
                             (z, ox, oy, npieces, (span * 2 + 1) ** 2))
        self.mapDetail.setHtml(
            "<span style='color:#8993a3'>点击任意格看地形 / 家具 / 物品明细。"
            "深色格表示该 OMT 还没有存档地图（游戏里没走到过）。</span>")
        self._update_legend(tiles)

    def _update_om_legend(self, cells):
        from collections import Counter
        cnt = Counter(x for x in cells if x)
        parts = []
        for oter, n in cnt.most_common(6):
            sym, hexc, name = oter_style(oter)[:3]
            parts.append("<span style='color:%s'>%s</span> %s"
                         "<span style='color:#8993a3'>×%d</span>" %
                         (hexc, html_escape(sym), html_escape(name), n))
        self.mapLegend.setText("　".join(parts))

    def _update_legend(self, tiles: dict):
        from collections import Counter
        cnt = Counter(c.get("t") for c in tiles.values() if c.get("t"))
        parts = []
        for tid, n in cnt.most_common(6):
            sym, hexc, name = M.symbol_of("terrain", tid)
            parts.append("<span style='color:%s'>%s %s</span>"
                         "<span style='color:#8993a3'>×%d</span>" %
                         (hexc, html_escape(sym), html_escape(name), n))
        self.mapLegend.setText("　".join(parts))

    def _overmap_for(self, ox: int, oy: int) -> dict:
        omx, omy = X.overmap_coords(ox, oy)
        key = (omx, omy)
        if key in self._overmap_cache:
            return self._overmap_cache[key]
        om = X.read_overmap(self.data["root"], ox, oy)
        self._overmap_cache[key] = om
        return om

    def _omt_tiles(self, ox: int, oy: int, z: int):
        """返回该 OMT 的 tile 字典；存档里没有这块地图时返回 None。"""
        key = (ox, oy, z)
        if key in self._omt_cache:
            return self._omt_cache[key]
        got = X.read_omt(self.data["root"], self.map_index_data, ox, oy, z)
        result = got or None
        self._omt_cache[key] = result
        return result

    def _on_tile_clicked(self, tx: int, ty: int, z: int):
        cell = self.mapCanvas.cells.get((tx, ty)) or {}
        ox, oy = X.tile_to_omt(tx, ty)
        self._set_reset_target(ox, oy, z)
        rows = [html_line([("坐标", "%d, %d, %d" % (tx, ty, z), "accent")]),
                html_line([("OMT", "(%d, %d)" % (ox, oy), None)])]
        if not cell:
            rows.append("<div style='color:%s'>这一格没有存档地图数据（未探索）。</div>"
                        % C["dim"])
            self.mapDetail.setHtml("".join(rows))
            return
        tid = cell.get("t")
        if tid:
            sym, hexc, name = M.symbol_of("terrain", tid)
            rows.append("<div><span style='color:#8993a3'>地形：</span>"
                        "<b style='color:%s'>%s %s</b> <span style='color:%s'>%s</span></div>"
                        % (hexc, html_escape(sym), html_escape(name), C["dim"],
                           html_escape(tid)))
        fid = cell.get("f")
        if fid:
            sym, hexc, name = M.symbol_of("furniture", fid)
            rows.append("<div><span style='color:#8993a3'>家具：</span>"
                        "<b style='color:%s'>%s %s</b> <span style='color:%s'>%s</span></div>"
                        % (hexc, html_escape(sym), html_escape(name), C["dim"],
                           html_escape(fid)))
        tr = cell.get("tr")
        if tr:
            rows.append("<div><span style='color:#8993a3'>陷阱：</span><b>%s</b></div>"
                        % html_escape(M.L(tr)))
        bag = cell.get("i") or {}
        if bag:
            item_names = (M.load_game_data() or {}).get("item_names") or {}
            rows.append("<div style='color:%s;margin-top:4px'>物品（%d 种 / %d 件）：</div>"
                        % (C["accent"], len(bag), sum(bag.values())))
            for iid, n in sorted(bag.items(), key=lambda kv: -kv[1])[:14]:
                label_text = M.item_label(iid, item_names)
                rows.append("<div style='margin-left:8px'>· %s <span style='color:%s'>×%d</span>"
                            " <span style='color:%s'>%s</span></div>" %
                            (html_escape(label_text), C["dim"], n, C["dim"],
                             html_escape(iid)))
            if len(bag) > 14:
                rows.append("<div style='color:%s;margin-left:8px'>… 还有 %d 种</div>"
                            % (C["dim"], len(bag) - 14))
        veh = cell.get("v")
        if veh:
            rows.append("<div style='color:%s;margin-top:4px'>载具：%s <span style='color:%s'>"
                        "%s · %d 个部件</span></div>" %
                        (C["orange"], html_escape(veh.get("name") or veh.get("type") or ""),
                         C["dim"], html_escape(veh.get("type") or ""),
                         veh.get("parts") or 0))
        self._append_support_rows(rows, tx, ty, z)
        self.mapDetail.setHtml("".join(rows))

    def _support_tid_getter(self):
        """返回 (x,y,z) -> 地形 id 的读取函数，带 OMT 缓存。"""
        if not self.world or self.map_index_data is None:
            return None
        world, index = self.world, self.map_index_data

        @lru_cache(maxsize=64)
        def read(ox, oy, z):
            return X.read_omt(world, index, ox, oy, z)

        def get_tid(x, y, z):
            ox, oy = X.tile_to_omt(x, y)
            return (read(ox, oy, z).get((x, y)) or {}).get("t")

        return get_tid

    def _support_grid(self, cells, tx: int, ty: int, mark_center: bool = False) -> str:
        """把 3×3 的贡献明细排成小表格；格子悬停显示地形 id。"""
        lookup = {(c["x"] - tx, c["y"] - ty): c for c in cells}
        out = ["<table style='border-collapse:collapse;font-size:9pt;margin:3px 0;'>"]
        for dy in (-1, 0, 1):
            out.append("<tr>")
            for dx in (-1, 0, 1):
                c = lookup.get((dx, dy))
                if c is None:
                    out.append("<td style='border:1px solid %s;padding:2px 6px;"
                               "text-align:center;color:%s'>&middot;</td>"
                               % (C["border"], C["dim"]))
                    continue
                pts = c["pts"]
                col = C["green"] if pts > 0 else (C["red"] if c["tid"] else C["dim"])
                bg = "#24372f" if pts > 0 else "#22262e"
                mark = "&#9679;" if mark_center and c.get("center") else ""
                sign = "" if pts < 0 else "+"
                out.append("<td title='%s' style='border:1px solid %s;padding:2px 6px;"
                           "text-align:center;background:%s;color:%s'>%s%d%s</td>"
                           % (html_escape(c["tid"] or "?"), C["border"], bg, col,
                              sign, pts, mark))
            out.append("</tr>")
        out.append("</table>")
        return "".join(out)

    def _append_support_rows(self, rows, tx: int, ty: int, z: int):
        """在格详情末尾追加支撑分析，解释塌陷原因。"""
        get_tid = self._support_tid_getter()
        if get_tid is None:
            return
        try:
            a = M.collapse_analysis(get_tid, tx, ty, z)
            up = M.collapse_analysis(get_tid, tx, ty, z + 1, removed_below=True)
        except Exception as exc:
            rows.append("<div style='color:%s'>支撑分析失败：%s</div>"
                        % (C["dim"], html_escape(str(exc))))
            return

        rows.append("<div style='color:%s;margin-top:8px;border-top:1px solid %s;"
                    "padding-top:6px'>支撑分析 &middot; collapse_check</div>"
                    % (C["accent"], C["border"]))
        rows.append("<div style='color:%s;font-size:9pt'>本格 %s &middot; 起步 %+d &middot; %s</div>"
                    % (C["dim"], html_escape(a["tid"] or "?"), a["base"],
                       "有 SUPPORTS_ROOF，能承重" if a["will_collapse"]
                       else ("SUPPORTS_ROOF + INDOORS，能承重但挖它不触发坍塌"
                             if a["supports_roof"] else
                             "无 SUPPORTS_ROOF，不承重（铺它不能防止楼上塌）")))
        rows.append("<div style='color:%s;font-size:9pt;margin-top:4px'>"
                    "楼下 3&times;3（绿=有支撑，&#9679;=正下方）</div>" % C["dim"])
        rows.append(self._support_grid(a["below"], tx, ty, True))
        rows.append("<div style='color:%s;font-size:9pt'>楼下合计 %+d &middot; 同层邻居 %+d</div>"
                    % (C["dim"], a["below_pts"], a["same_pts"]))
        risk = ("<b style='color:%s'>one_in(1) 必塌</b>" % C["red"] if a["forced"]
                else "one_in(%d) 约 %.0f%%" % (a["chance"], a["prob"] * 100))
        rows.append("<div style='margin-top:3px'>总分 <b style='color:%s'>%d</b> &rarr; %s</div>"
                    % (C["green"] if a["score"] > 1 else C["red"], a["score"], risk))
        up_risk = "必塌" if up["forced"] else "约 %.0f%%" % (up["prob"] * 100)
        rows.append("<div style='color:%s;font-size:9pt;margin-top:4px'>"
                    "挖掉本格后，楼上 (%d,%d,%d) 分数 %d &rarr; <b>%s</b></div>"
                    % (C["orange"], tx, ty, z + 1, up["score"], up_risk))

    def _on_omt_picked(self, ox: int, oy: int, z: int):
        om = self._overmap_for(ox, oy)
        self._set_reset_target(ox, oy, z)
        name = ""
        if om:
            origin = om["origin"]
            layer_idx = z + X.OVERMAP_DEPTH
            if 0 <= layer_idx < len(om["layers"]):
                cells = om["layers"][layer_idx]
                gx, gy = ox - origin[0], oy - origin[1]
                if 0 <= gx < X.OVERMAP_SIZE and 0 <= gy < X.OVERMAP_SIZE:
                    oter = cells[gy * X.OVERMAP_SIZE + gx]
                    name = oter_style(oter)[2]
        has_map = X.omt_key(ox, oy, z) in (self.map_index_data or {}).get("paths", {})
        player = self._player_tile()
        dist_txt = ""
        if player:
            dist, dirn = X.distance_dir(player[0] // X.OMT_TILES, player[1] // X.OMT_TILES, ox, oy)
            dist_txt = " · %s %s" % (dirn, X.human_distance(dist * X.OMT_TILES))
        self.mapDetail.setHtml(
            html_line([("OMT", "(%d, %d, %d)" % (ox, oy, z), "accent"),
                       ("地块", name or "未知", None)]) +
            "<div style='color:%s'>%s%s</div>" %
            (C["dim"], "有存档地图" if has_map else "没有存档地图（未探索）", dist_txt) +
            "<div style='color:#8993a3;margin-top:6px'>双击该 OMT 进入局部地图。</div>")

    def _on_omt_activated(self, ox: int, oy: int, z: int):
        self.mapViewCombo.setCurrentIndex(0)          # 切到局部视图（会触发 _map_refresh）
        self.map_center = (ox * X.OMT_TILES + X.OMT_TILES // 2,
                           oy * X.OMT_TILES + X.OMT_TILES // 2)
        self.map_z = z
        self._map_refresh()

    # --- 地块重置

    def _set_reset_target(self, ox: int, oy: int, z: int):
        self._reset_target = (int(ox), int(oy), int(z))
        self._sync_reset_hint()

    def _reset_omt(self):
        """当前要重置的地块：点了格子就用它，否则用视图中心的 OMT。"""
        if self._reset_target:
            return self._reset_target
        return (self.map_center[0] // X.OMT_TILES,
                self.map_center[1] // X.OMT_TILES, self.map_z)

    def _sync_reset_hint(self):
        if not hasattr(self, "resetTarget"):
            return
        if not self.world:
            self.resetTarget.setText("未选中地块")
            self.btnResetOmt.setEnabled(False)
            return
        ox, oy, z = self._reset_omt()
        prefix = "待重置" if self._reset_target else "当前中心"
        self.resetTarget.setText("%s (%d, %d, 层 %+d)" % (prefix, ox, oy, z))
        self.btnResetOmt.setEnabled(self.data is not None)

    def _reset_current(self):
        if not self.world or not self.data:
            return
        dlg = ResetDialog(self, self.data["root"], self.data, *self._reset_omt())
        dlg.exec_()
        if dlg.applied:
            self._after_reset()

    def _show_reset_backups(self):
        if not self.world:
            return
        dlg = ResetBackupsDialog(self, self.data["root"])
        dlg.exec_()
        if dlg.restored:
            self._after_reset()

    def _after_reset(self):
        """地块文件变了：清掉本地缓存，重建索引，刷新地图。"""
        self._omt_cache.clear()
        self._overmap_cache.clear()
        X.clear_cache(self.data["root"], self.world)
        self.map_index_data = None
        self.map_highlight = None
        self._map_refresh()
        self._ensure_index()
        self.status.showMessage("地块已重置，索引正在重建…")

    def _open_map_at(self, ox: int, oy: int, z: int, highlight=None):
        self.map_highlight = highlight
        self.map_center = (ox * X.OMT_TILES + X.OMT_TILES // 2,
                           oy * X.OMT_TILES + X.OMT_TILES // 2)
        self.map_z = z
        if self.mapViewCombo.currentData() != "local":
            self.mapViewCombo.setCurrentIndex(0)
        self.tabs.setCurrentIndex(self.tab_ids["map"])
        self._map_refresh()

    # ---------------------------------------------------------------- 页签 6：修改器

    def _tab_editor(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)
        warn = label("⚠ 写入前请完全退出游戏！否则退出保存会用内存数据覆盖你的修改。"
                     "写入会自动备份 master.gsav，并只替换目标派系内的数字字符。")
        warn.setWordWrap(True)
        warn.setStyleSheet("padding:9px 12px;border-radius:6px;background:#3d3226;"
                           "border:1px solid #a57636;color:#ffdfae;")
        v.addWidget(warn)

        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(8)
        sel = QHBoxLayout()
        sel.addWidget(label("目标派系:"))
        self.edFac = QComboBox()
        self.edFac.setMinimumWidth(220)
        self.edFac.currentIndexChanged.connect(self._load_faction_into_editor)
        sel.addWidget(self.edFac, 1)
        self.btnGotoFac = QPushButton("在派系关系页定位")
        self.btnGotoFac.clicked.connect(self._goto_faction_in_matrix)
        sel.addWidget(self.btnGotoFac)
        lv.addLayout(sel)

        gb = QGroupBox("可编辑的整数字段（仅改动填写后与原值不同的项）")
        form = QFormLayout(gb)
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(6)
        hints = {
            "likes_u": "派系好感；< -10 会哗变",
            "respects_u": "尊重",
            "trusts_u": "信任",
            "food_supply": "粮仓 kcal",
            "conquer_degree": "征服度",
            "days_required_to_submit_resources": "上贡间隔天数",
            "today_contribution": "今日贡献",
            "total_contribution": "累计贡献",
            "size": "规模",
            "power": "实力",
            "wealth": "财富",
        }
        for key in M.FACTION_EDITABLE:
            box = QSpinBox()
            box.setRange(-2147483648, 2147483647)
            box.setSingleStep(100)
            box.setGroupSeparatorShown(True)
            box.setToolTip("%s — %s" % (key, hints.get(key, "")))
            self.faction_boxes[key] = box
            lb = QLabel(L(key))
            lb.setToolTip("%s — %s" % (key, hints.get(key, "")))
            form.addRow(lb, box)
        lv.addWidget(gb)

        quick = QHBoxLayout()
        self.btnQuickFood = QPushButton("一键填入安全补粮")
        self.btnQuickFood.setObjectName("primary")
        self.btnQuickFood.clicked.connect(self._quick_food)
        quick.addWidget(self.btnQuickFood)
        self.btnQuickLikes = QPushButton("好感恢复到 60")
        self.btnQuickLikes.clicked.connect(self._quick_likes)
        quick.addWidget(self.btnQuickLikes)
        self.btnEditorRevert = QPushButton("还原为存档原值")
        self.btnEditorRevert.clicked.connect(self._load_faction_into_editor)
        quick.addWidget(self.btnEditorRevert)
        quick.addStretch(1)
        lv.addLayout(quick)

        actions = QHBoxLayout()
        self.btnPreview = QPushButton("预览差异")
        self.btnPreview.clicked.connect(self._preview_changes)
        actions.addWidget(self.btnPreview)
        self.btnWrite = QPushButton("备份并写入 master.gsav")
        self.btnWrite.setObjectName("danger")
        self.btnWrite.clicked.connect(self._write_changes)
        actions.addWidget(self.btnWrite)
        actions.addStretch(1)
        lv.addLayout(actions)
        self.edResult = QTextBrowser()
        self.edResult.setMinimumHeight(120)
        lv.addWidget(self.edResult, 1)
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(label("历史备份（master.gsav.bak.*）", "color:%s;" % C["accent"], bold=True))
        self.lstBackups = QListWidget()
        self.lstBackups.setMinimumWidth(300)
        rv.addWidget(self.lstBackups, 1)
        bh = QHBoxLayout()
        self.btnReloadBackups = QPushButton("刷新列表")
        self.btnReloadBackups.clicked.connect(self._load_backups)
        bh.addWidget(self.btnReloadBackups)
        self.btnRestore = QPushButton("恢复选中备份")
        self.btnRestore.clicked.connect(self._restore_backup)
        bh.addWidget(self.btnRestore)
        bh.addStretch(1)
        rv.addLayout(bh)
        rv.addWidget(label("说明", "color:%s;" % C["accent"], bold=True))
        note = QTextBrowser()
        note.setHtml(
            "<div style='color:#8993a3;font-size:9pt'>"
            "写入流程：<br>1. 读原文 → 用 <code>JSONDecoder.raw_decode</code> 定位目标派系对象；"
            "<br>2. 只在该对象范围内替换字段的数字字符（其余字节、<code># version</code> 首行完全不动）；"
            "<br>3. <code>copy2</code> 备份 → 写 .tmp → <code>os.replace</code> 原子替换；"
            "<br>4. 重新解析校验，失败会抛错且不会留下半写入状态。<br><br>"
            "恢复备份时也会先给当前文件再打一份安全副本。"
            "</div>")
        note.setMaximumHeight(220)
        rv.addWidget(note)
        split.addWidget(right)
        split.setSizes([760, 420])
        v.addWidget(split, 1)
        return w

    def _current_faction(self):
        fid = self.edFac.currentData()
        if not fid or not self.data:
            return None
        return next((f for f in self.data["factions"] if f["id"] == fid), None)

    def _render_editor(self):
        cur = self.edFac.currentData()
        self.edFac.blockSignals(True)
        self.edFac.clear()
        for f in self.data["factions"]:
            mark = " ★" if f["id"] == "your_followers" else ""
            self.edFac.addItem(L(f["id"]) + mark, f["id"])
        self.edFac.blockSignals(False)
        idx = self.edFac.findData(cur)
        self.edFac.setCurrentIndex(idx if idx >= 0 else
                                   max(0, self.edFac.findData("your_followers")))
        self._load_faction_into_editor()
        self._load_backups()
        risks = self.data["risks"]
        if risks:
            need = max((r["preview"]["safe_food"] for r in risks), default=0)
            self.edResult.setHtml(
                "<b style='color:#f26b6b'>当前有 %d 项哗变风险</b><br>"
                "建议把 <code>food_supply</code> 补到 <b>≥ %s kcal</b>，"
                "并把 <code>likes_u</code> 恢复到 <b>60</b> 后再进游戏召回。<br>"
                "<span style='color:#8993a3'>「一键填入安全补粮」会自动填入这两个值（粮仓取 60,000 与风险下限的较大者）。</span>"
                % (len(risks), fmt(need)))
        else:
            self.edResult.setHtml("<span style='color:#63c98a'>当前没有检测到返回即哗变的风险。</span>")

    def _load_faction_into_editor(self):
        f = self._current_faction()
        if not f:
            return
        for key, box in self.faction_boxes.items():
            box.blockSignals(True)
            box.setValue(int(f.get(key) or 0))
            box.blockSignals(False)

    def _collect_changes(self) -> dict:
        f = self._current_faction()
        if not f:
            return {}
        out = {}
        for key, box in self.faction_boxes.items():
            val = int(box.value())
            if val != int(f.get(key) or 0):
                out[key] = val
        return out

    def _quick_food(self):
        risks = self.data["risks"] if self.data else []
        need = max([r["preview"]["safe_food"] for r in risks] + [60000])
        self.faction_boxes["food_supply"].setValue(need)
        self.faction_boxes["likes_u"].setValue(60)
        self.edResult.setHtml(
            "已填入：<code>food_supply = %s</code>、<code>likes_u = 60</code>。<br>"
            "<span style='color:#8993a3'>理由：风险任务最大需补扣 %s kcal，"
            "留足余量后结算粮仓仍为正，不触发 likes_u 扣分；"
            "likes_u=60 是 your_followers 的初始值。</span>"
            "<br><b>记得点「备份并写入」才会生效。</b>"
            % (fmt(need), fmt(max((r["preview"]["need_food"] for r in risks), default=0))))

    def _quick_likes(self):
        self.faction_boxes["likes_u"].setValue(60)
        self.edResult.setHtml("已填入 <code>likes_u = 60</code>（同伴派系初始好感，"
                              "距哗变线 −10 有 70 点余量）。<br>"
                              "<b>记得点「备份并写入」才会生效。</b>")

    def _preview_changes(self):
        changes = self._collect_changes()
        f = self._current_faction()
        if not changes:
            self.edResult.setHtml("<span style='color:#8993a3'>没有任何字段与原值不同，无需写入。</span>")
            return
        rows = "".join(
            "<div style='margin:2px 0'><span style='color:#8993a3'>%s</span>：%s → "
            "<b style='color:#4ec9b0'>%s</b></div>" %
            (L(k), fmt(f.get(k)), fmt(v)) for k, v in changes.items())
        self.edResult.setHtml(
            "<b>将写入 %d 个字段到 <code>%s</code>：</b>%s"
            "<div style='color:#8993a3;margin-top:6px'>只是预览，尚未改动任何文件。</div>"
            % (len(changes), L(f["id"]), rows))

    def _write_changes(self):
        changes = self._collect_changes()
        f = self._current_faction()
        if not f:
            return
        if not changes:
            QMessageBox.information(self, "无需写入", "所有字段都与存档原值相同。")
            return
        detail = "\n".join("  %s : %s → %s" % (L(k), fmt(f.get(k)), fmt(v))
                           for k, v in changes.items())
        ret = QMessageBox.warning(
            self, "确认写入存档",
            "即将修改世界「%s」的派系 %s：\n\n%s\n\n"
            "写入前会自动备份 master.gsav。\n\n"
            "⚠ 请确认游戏已经完全退出，否则退出保存会覆盖本次修改！\n\n继续吗？"
            % (self.world, L(f["id"]), detail),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        try:
            res = M.save_faction(self.world, f["id"], changes)
        except Exception as exc:
            QMessageBox.critical(self, "写入失败", "%s: %s" % (type(exc).__name__, exc))
            self.edResult.setHtml("<b style='color:#f26b6b'>写入失败：</b>%s" % exc)
            return
        self.edResult.setHtml(
            "<b style='color:#63c98a'>写入成功 ✓</b><br>"
            "已应用：%s<br>备份文件：<code>%s</code><br>"
            "<span style='color:#8993a3'>已重新加载世界数据，其他页签已同步刷新。</span>"
            % (", ".join("<b>%s=%s</b>" % (L(k), fmt(v)) for k, v in res["applied"].items()),
               res["backup"]))
        self.load_world(self.world, refresh=True)
        self._load_backups()

    def _load_backups(self):
        self.lstBackups.clear()
        if not self.world:
            return
        for p in M.list_backups(self.world):
            name = os.path.basename(p)
            try:
                sz = os.path.getsize(p)
                when = dt.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M:%S")
                self.lstBackups.addItem("%s  (%s, %s bytes)" % (name, when, fmt(sz)))
            except OSError:
                self.lstBackups.addItem(name)
        if not self.lstBackups.count():
            self.lstBackups.addItem("（暂无备份）")

    def _restore_backup(self):
        text = self.lstBackups.currentItem().text() if self.lstBackups.currentItem() else ""
        name = text.split("  (")[0]
        if not name.startswith("master.gsav.bak."):
            QMessageBox.information(self, "恢复备份", "请先在列表里选中一个备份文件。")
            return
        ret = QMessageBox.warning(
            self, "确认恢复",
            "将用备份 %s 覆盖当前 master.gsav。\n当前文件会先另存一份安全副本。\n\n"
            "⚠ 请确认游戏已完全退出。继续吗？" % name,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        try:
            res = M.restore_backup(self.world, name)
        except Exception as exc:
            QMessageBox.critical(self, "恢复失败", str(exc))
            return
        QMessageBox.information(self, "已恢复",
                                "已从 %s 恢复。\n当前文件的安全副本：%s" %
                                (res["restored"], res["safety_copy"]))
        self.load_world(self.world, refresh=True)
        self._load_backups()

    # ---------------------------------------------------------------- 页签：营地任务

    def _tab_camp_missions(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        self.cmBanner = label("")
        self.cmBanner.setWordWrap(True)
        v.addWidget(self.cmBanner)

        split = QSplitter(Qt.Vertical)
        # 关键列（超期 / 判定 / 扣粮）往前放，避免窄窗口首屏看不到结论。
        self.tblCampMissions = make_table(
            ["NPC", "ID", "当前任务", "超期(天)", "判定", "补扣粮(kcal)", "结算后粮仓",
             "返回后 likes_u", "进度", "时长类型", "营地", "预定时长(h)", "已在外(天)"],
            [190, 50, 230, 90, 95, 120, 115, 125, 125, 100, 105, 100, 100])
        self.tblCampMissions.itemSelectionChanged.connect(self._show_camp_mission_detail)
        split.addWidget(self.tblCampMissions)

        lower = QWidget()
        lv = QVBoxLayout(lower)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(6)
        lv.addWidget(label("隐藏任务（9 个方位槽，src/basecamp.cpp:47 all_directions）",
                           "color:%s;" % C["accent"], bold=True))
        self.tblHiddenMissions = make_table(["方位槽", "隐藏任务数", "任务"],
                                            [180, 130, 600])
        self.tblHiddenMissions.setMaximumHeight(95)
        lv.addWidget(self.tblHiddenMissions)
        self.cmDetail = QTextBrowser()
        self.cmDetail.setMinimumHeight(210)
        lv.addWidget(self.cmDetail, 1)
        split.addWidget(lower)
        split.setSizes([320, 410])
        v.addWidget(split, 1)
        return w

    def _render_camp_missions(self):
        d = self.data
        cm = d["camp_missions"]
        likes = int((d["followers"] or {}).get("likes_u") or 0)
        self.cmBanner.setText(
            "<b>在外营地任务 %d</b>　超期 %d　返回即哗变风险 %d" %
            (cm["active_count"], cm["overdue_count"], cm["mutiny_count"]) +
            "<br><span style='color:#8993a3;font-size:9pt'>"
            "非固定时长采集任务（陷阱/伐木/觅食…）超期返回会按实际时长补扣粮仓；"
            "固定时长 / 建筑任务不扣粮。进度 = 已在外时长 ÷ 预定时长，超过 100% 即超期。</span>")
        danger = cm["mutiny_count"] > 0
        self.cmBanner.setStyleSheet(
            "padding:9px 12px;border-radius:6px;background:%s;border:1px solid %s;color:%s;" %
            ("#3d2b2e" if danger else "#243a31",
             "#a54b4f" if danger else "#3f8c6a",
             "#ffd9d9" if danger else "#cff5e3"))

        rows = cm["running"]
        t = self.tblCampMissions
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            pct = r["progress_pct"]
            filled = min(20, int(min(pct or 0, 100) / 5))
            bar = "█" * filled + "·" * (20 - filled)
            over = (r["overdue_days"] or 0) > 0
            put(t, i, 0, r["name"] + ("  ⚠ 返回即哗变" if r["mutiny"] else ""),
                fg="red" if r["mutiny"] else None, bold=r["mutiny"], user=r)
            put(t, i, 1, r["id"] if isinstance(r["id"], int) else str(r["id"] or ""))
            put(t, i, 2, r["mission"])
            put(t, i, 3, r["overdue_days"] if r["overdue_days"] is not None else "—",
                fg="red" if over else None)
            put(t, i, 4, "会哗变" if r["mutiny"] else "安全",
                fg="red" if r["mutiny"] else "green", bold=r["mutiny"])
            put(t, i, 5, r["need_food"] if r["need_food"] is not None else "—",
                fg="orange" if r["need_food"] else None)
            put(t, i, 6, r["food_after"] if r["food_after"] is not None else "—",
                fg="red" if (r["food_after"] or 0) < 0 else None)
            put(t, i, 7, r["likes_after"] if r["likes_after"] is not None else "—",
                fg="red" if r["mutiny"] else None)
            put(t, i, 8, "%s %s%%" % (bar, fmt(pct) if pct is not None else "—"),
                fg="red" if over else None)
            put(t, i, 9, "固定" if r["fixed_time"] else "非固定(扣粮)")
            put(t, i, 10, r["camp_name"] or "—")
            put(t, i, 11, r["reserve_hours"] if r["reserve_hours"] is not None else "—")
            put(t, i, 12, r["elapsed_days"] if r["elapsed_days"] is not None else "—")
        fill_finish(t, sortable=False)

        hidden = (d["camps"][0]["details"]["hidden"] if d["camps"] else [])
        th = self.tblHiddenMissions
        th.setRowCount(len(hidden))
        for i, h in enumerate(hidden):
            put(th, i, 0, h["slot"])
            put(th, i, 1, h["count"])
            put(th, i, 2, ", ".join(L(x) for x in h["ids"]) or "—")
        fill_finish(th, sortable=False)

        # 默认选中风险最高的那一行
        for i, r in enumerate(rows):
            if r["mutiny"]:
                t.setCurrentCell(i, 0)
                break
        else:
            if rows:
                t.setCurrentCell(0, 0)
        self._show_camp_mission_detail()

    def _show_camp_mission_detail(self):
        t = self.tblCampMissions
        it = t.item(t.currentRow(), 0) if t.currentRow() >= 0 else None
        r = it.data(Qt.UserRole) if it else None
        if not r:
            self.cmDetail.setHtml("<span style='color:#8993a3'>点击上方任务查看详情。</span>")
            return
        pct = r["progress_pct"]
        filled = min(20, int(min(pct or 0, 100) / 5))
        bar = "█" * filled + "·" * (20 - filled)
        head = ("<h3 style='color:#4ec9b0;margin:0 0 6px'>%s <span style='color:#8993a3;font-size:9pt'>"
                "ID %s</span></h3>") % (html_escape(r["name"]), fmt(r["id"]))
        lines = (
            html_line([("任务", html_escape(r["mission"]), None),
                       ("营地", html_escape(r["camp_name"] or "—"), None)])
            + html_line([("时长类型", "固定时长" if r["fixed_time"] else "非固定时长（返回补扣粮）", None),
                         ("任务角色", html_escape(r["role"] or "—"), None)])
            + html_line([("出发", fmt(r["start"]), None),
                         ("预定返回", fmt(r["ret"]), None),
                         ("预定时长", fmt(r["reserve_hours"]) + " h", None)])
            + html_line([("已在外", fmt(r["elapsed_days"]) + " 天", None),
                         ("超期", fmt(r["overdue_days"]) + " 天",
                          "red" if (r["overdue_days"] or 0) > 0 else None)])
            + html_line([("进度", "<span style='color:%s'>%s</span> %s%%" %
                          (C["red"] if (pct or 0) > 100 else C["green"], bar, fmt(pct)), None)])
        )
        if r["need_food"] is not None:
            verdict = ("<span style='color:#f26b6b'><b>会哗变</b></span>" if r["mutiny"]
                       else "<span style='color:#63c98a'><b>不会哗变</b></span>")
            lines += ("<h4 style='color:#4ec9b0;margin:10px 0 4px'>返回结算预测</h4>"
                      + html_line([("需补扣粮食", fmt(r["need_food"]) + " kcal", "orange"),
                                   ("结算后粮仓", fmt(r["food_after"]),
                                    "red" if r["food_after"] < 0 else "green")])
                      + html_line([("返回后 likes_u", fmt(r["likes_after"]),
                                    "red" if r["mutiny"] else None),
                                   ("判定", verdict + "（哗变线 −10）", None)])
                      + html_line([("安全粮仓下限", fmt(r["safe_food"]) + " kcal", "green")])
                      + "<div style='color:#8993a3;font-size:9pt;margin-top:6px'>"
                        "按 faction_camp.cpp:3431 / 5118 的 finish_return 公式估算。"
                        "紧急召回不豁免扣粮，拖越久扣越多。</div>")
        else:
            lines += ("<div style='color:#8993a3;margin-top:8px'>"
                      "该任务不触发返回扣粮结算（固定时长或建筑/升级任务）。</div>")
        self.cmDetail.setHtml(head + lines)

    # ---------------------------------------------------------------- 页签：玩家任务

    def _tab_player_missions(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(label("范围:"))
        self.pmFilter = QComboBox()
        for text, key in [("我的进行中", "active"), ("我的全部", "mine"),
                          ("我的已完成", "done"), ("我的失败", "failed"),
                          ("全部任务（含 NPC / 未指派）", "all")]:
            self.pmFilter.addItem(text, key)
        self.pmFilter.currentIndexChanged.connect(self._apply_pm_filter)
        bar.addWidget(self.pmFilter)
        self.pmSearch = QLineEdit()
        self.pmSearch.setPlaceholderText("搜索任务名 / id / 状态 / NPC / 目标")
        self.pmSearch.setMinimumWidth(280)
        self.pmSearch.textChanged.connect(self._apply_pm_filter)
        bar.addWidget(self.pmSearch, 1)
        self.pmCount = label("")
        bar.addWidget(self.pmCount)
        v.addLayout(bar)

        split = QSplitter(Qt.Vertical)
        self.tblPlayerMissions = make_table(
            ["UID", "任务名", "状态", "归属", "追踪", "目标", "关联 NPC",
             "截止剩余(天)", "步骤", "后续任务", "价值"],
            [65, 270, 90, 130, 70, 250, 180, 120, 65, 200, 100])
        self.tblPlayerMissions.itemSelectionChanged.connect(self._show_player_mission_detail)
        split.addWidget(self.tblPlayerMissions)
        self.pmDetail = QTextBrowser()
        self.pmDetail.setMinimumHeight(210)
        split.addWidget(self.pmDetail)
        split.setSizes([390, 290])
        v.addWidget(split, 1)
        return w

    def _render_player_missions(self):
        d = self.data
        pm = d["player_missions"]
        self.pmTracked = pm["tracked"]
        rows = pm["all"]
        t = self.tblPlayerMissions
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        group_color = {"friendly": "green", "neutral": "dim", "hostile": "red"}
        for i, m in enumerate(rows):
            put(t, i, 0, m["uid"], user=m)
            put(t, i, 1, m["name"] + ("  ★" if m["tracked"] else ""),
                bold=m["tracked"], fg="accent" if m["tracked"] else None)
            put(t, i, 2, m["status_label"], fg=group_color.get(m["status_group"]))
            put(t, i, 3, m["bucket"])
            put(t, i, 4, "当前追踪" if m["tracked"] else "—",
                fg="accent" if m["tracked"] else "dim")
            put(t, i, 5, m["goal_text"])
            put(t, i, 6, m["npc_name"] or (str(m["npc_id"]) if m["npc_id"] >= 0 else "—"))
            put(t, i, 7, m["deadline_days_left"] if m["deadline_days_left"] is not None else "—",
                fg="red" if (m["deadline_days_left"] is not None and m["deadline_days_left"] < 3) else None)
            put(t, i, 8, m["step"] if m["step"] is not None else "—")
            put(t, i, 9, m["follow_up"] if m["follow_up"] != "MISSION_NULL" else "—")
            put(t, i, 10, m["value"] if isinstance(m["value"], int) else "—")
        fill_finish(t, sortable=False)
        self._apply_pm_filter()
        # 默认选中当前追踪任务；没有就选第一个「进行中」。
        target = next((i for i, m in enumerate(rows) if m["tracked"]), None)
        if target is None:
            target = next((i for i, m in enumerate(rows) if m["bucket"] == "进行中"),
                          0 if rows else None)
        if target is not None:
            t.setCurrentCell(target, 0)
            self._show_player_mission_detail()

    def _apply_pm_filter(self):
        if not self.data:
            return
        key = self.pmFilter.currentData() or "active"
        q = (self.pmSearch.text() or "").strip().lower()
        t = self.tblPlayerMissions
        shown = 0
        for r in range(t.rowCount()):
            it = t.item(r, 0)
            m = it.data(Qt.UserRole) if it else None
            if not m:
                continue
            b = m["bucket"]
            if key == "active":
                ok = b == "进行中"
            elif key == "mine":
                ok = b in ("进行中", "已完成", "已失败")
            elif key == "done":
                ok = b == "已完成"
            elif key == "failed":
                ok = b == "已失败"
            else:
                ok = True
            if ok and q:
                hay = " ".join(str(m.get(k) or "") for k in
                               ("name", "name_en", "type_id", "status_label", "bucket",
                                "goal_text", "npc_name", "uid", "follow_up")).lower()
                ok = q in hay
            t.setRowHidden(r, not ok)
            shown += int(ok)
        self.pmCount.setText("显示 %d / %d" % (shown, t.rowCount()))
        if t.currentRow() < 0:
            self._show_player_mission_detail()

    def _show_player_mission_detail(self):
        t = self.tblPlayerMissions
        it = t.item(t.currentRow(), 0) if t.currentRow() >= 0 else None
        m = it.data(Qt.UserRole) if it else None
        if not m:
            self.pmDetail.setHtml("<span style='color:#8993a3'>点击上方任务查看详情。</span>")
            return
        head = ("<h3 style='color:#4ec9b0;margin:0 0 6px'>%s "
                "<span style='color:#8993a3;font-size:9pt'>UID %s · %s</span></h3>") % (
                    html_escape(m["name"]), fmt(m["uid"]), html_escape(L(m["type_id"])))
        status_tint = {"friendly": "green", "hostile": "red", "neutral": "dim"}.get(
            m["status_group"])
        body = (
            html_line([("状态", m["status_label"], status_tint),
                       ("归属", m["bucket"], None),
                       ("当前追踪", "是" if m["tracked"] else "否", "accent" if m["tracked"] else None)])
            + html_line([("目标规则", html_escape(m["goal_def"] or "—"), None),
                         ("目标", html_escape(m["goal_text"]), None),
                         ("步骤", fmt(m["step"]), None)])
            + html_line([("关联 NPC", html_escape(m["npc_name"]) or str(m["npc_id"]), None),
                         ("难度", fmt(m["difficulty"]), None),
                         ("价值", fmt(m["value"]), None)])
            + html_line([("截止剩余", (fmt(m["deadline_days_left"]) + " 天")
                          if m["deadline_days_left"] is not None else "无期限",
                          "red" if (m["deadline_days_left"] is not None
                                    and m["deadline_days_left"] < 3) else None),
                         ("截止日", ("第 %s 天" % fmt(m["deadline_day"]))
                          if m["deadline_day"] else "—", None),
                         ("紧急", "是" if m["urgent"] else "否", "red" if m["urgent"] else None)])
            + html_line([("后续任务", html_escape(L(m["follow_up"] or "—")), None),
                         ("定义来源", "游戏数据" if m["def_found"] else "仅存档（无定义）", None)])
        )
        extra = ""
        for key, text in (("任务描述", m["describe"]), ("NPC 开场", m["offer"]),
                          ("提示", m["advice"]), ("追问", m["inquire"])):
            if text:
                extra += "<div style='margin:5px 0;color:#c6cfdb'><b style='color:#8993a3'>%s：</b>%s</div>" % (
                    key, html_escape(text))
        self.pmDetail.setHtml(head + body + extra)

    # ---------------------------------------------------------------- 页签：营地建设

    def _tab_camp_build(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        self.buildCards = QGridLayout()
        self.buildCards.setSpacing(8)
        v.addLayout(self.buildCards)
        self.buildInfo = label("")
        self.buildInfo.setWordWrap(True)
        v.addWidget(self.buildInfo)

        split = QSplitter(Qt.Vertical)
        self.tblBuildings = make_table(
            ["营地", "建筑 / 扩建", "类型 id", "方向", "坐标", "已完成项",
             "施工中项", "完成率", "下一步可建", "未显示"],
            [120, 300, 200, 80, 120, 90, 90, 95, 105, 90])
        self.tblBuildings.setMaximumHeight(190)
        self.tblBuildings.itemSelectionChanged.connect(self._on_building_selected)
        split.addWidget(self.tblBuildings)

        self.buildSubTabs = QTabWidget()
        # 物资 / 功能进度
        p1 = QWidget()
        v1 = QVBoxLayout(p1)
        v1.setContentsMargins(6, 8, 6, 6)
        self.tblResources = make_table(
            ["功能 ID", "名称", "类别", "已完成数量", "施工中数量", "状态"],
            [300, 240, 100, 120, 120, 100])
        v1.addWidget(self.tblResources)
        self.buildSubTabs.addTab(p1, "物资 / 功能进度")
        # 下一步可建
        p2 = QWidget()
        v2 = QVBoxLayout(p2)
        v2.setContentsMargins(6, 8, 6, 6)
        sp2 = QSplitter(Qt.Vertical)
        self.tblNextBuilds = make_table(
            ["下一步建筑", "配方 ID", "工期", "前置条件", "施工中?", "正在施工的 NPC", "所需材料"],
            [290, 260, 80, 220, 100, 200, 340])
        self.tblNextBuilds.itemSelectionChanged.connect(self._show_next_build_detail)
        sp2.addWidget(self.tblNextBuilds)
        self.nextDetail = QTextBrowser()
        self.nextDetail.setMinimumHeight(120)
        sp2.addWidget(self.nextDetail)
        sp2.setSizes([290, 150])
        v2.addWidget(sp2)
        self.buildSubTabs.addTab(p2, "下一步可建")
        # 投放点物资
        p3 = QWidget()
        v3 = QVBoxLayout(p3)
        v3.setContentsMargins(6, 8, 6, 6)
        bar3 = QHBoxLayout()
        bar3.addWidget(label("物品搜索:"))
        self.supplySearch = QLineEdit()
        self.supplySearch.setPlaceholderText("搜索物品 id / 名称")
        self.supplySearch.textChanged.connect(self._apply_supply_filter)
        bar3.addWidget(self.supplySearch, 1)
        self.supplyCount = label("")
        bar3.addWidget(self.supplyCount)
        v3.addLayout(bar3)
        self.tblSupplies = make_table(
            ["物品名称", "物品 ID", "数量", "充能", "占用格子数"],
            [280, 280, 110, 150, 120])
        v3.addWidget(self.tblSupplies)
        self.buildSubTabs.addTab(p3, "投放点物资")
        # 未显示的建设项：为什么没进游戏列表 + 缺什么前置 + 怎么解锁
        p4 = QWidget()
        v4 = QVBoxLayout(p4)
        v4.setContentsMargins(6, 8, 6, 6)
        bar4 = QHBoxLayout()
        bar4.addWidget(label("搜索:"))
        self.lockedSearch = QLineEdit()
        self.lockedSearch.setPlaceholderText("建筑名 / 配方 ID / 前置 token")
        self.lockedSearch.textChanged.connect(self._apply_locked_filter)
        bar4.addWidget(self.lockedSearch, 1)
        self.lockedOnlyMissing = QCheckBox("只看前置未满足")
        self.lockedOnlyMissing.setChecked(True)
        self.lockedOnlyMissing.stateChanged.connect(self._apply_locked_filter)
        bar4.addWidget(self.lockedOnlyMissing)
        self.lockedCount = label("")
        bar4.addWidget(self.lockedCount)
        v4.addLayout(bar4)
        sp4 = QSplitter(Qt.Vertical)
        self.tblLockedBuilds = make_table(
            ["未显示的建筑", "配方 ID", "不显示原因", "当前缺失的前置条件",
             "需要先建（第一步）", "最短步数", "建成后提供"],
            [230, 230, 125, 290, 250, 90, 230])
        self.tblLockedBuilds.itemSelectionChanged.connect(self._show_locked_detail)
        sp4.addWidget(self.tblLockedBuilds)
        self.lockedDetail = QTextBrowser()
        self.lockedDetail.setMinimumHeight(150)
        sp4.addWidget(self.lockedDetail)
        sp4.setSizes([300, 210])
        v4.addWidget(sp4)
        self.buildSubTabs.addTab(p4, "未显示的建设项")
        # 物品评分：全品类按营地库存打分排序
        p5 = QWidget()
        v5 = QVBoxLayout(p5)
        v5.setContentsMargins(6, 8, 6, 6)
        bar5 = QHBoxLayout()
        bar5.addWidget(label("品类:"))
        self.scoreCat = QComboBox()
        self.scoreCat.addItem("全部")
        self.scoreCat.currentIndexChanged.connect(self._apply_score_filter)
        bar5.addWidget(self.scoreCat)
        bar5.addWidget(label("评级:"))
        self.scoreGrade = QComboBox()
        for g in ("全部", "S", "A", "B", "C", "D"):
            self.scoreGrade.addItem(g)
        self.scoreGrade.currentIndexChanged.connect(self._apply_score_filter)
        bar5.addWidget(self.scoreGrade)
        bar5.addWidget(label("搜索:"))
        self.scoreSearch = QLineEdit()
        self.scoreSearch.setPlaceholderText("物品名 / id / 属性关键字")
        self.scoreSearch.textChanged.connect(self._apply_score_filter)
        bar5.addWidget(self.scoreSearch, 1)
        self.scoreCount = label("")
        bar5.addWidget(self.scoreCount)
        btnRescore = QPushButton("重新扫描")
        btnRescore.clicked.connect(self._rescore_items)
        bar5.addWidget(btnRescore)
        v5.addLayout(bar5)
        sp5 = QSplitter(Qt.Vertical)
        self.tblScore = make_table(
            ["#", "品类", "物品名称", "评分", "评级", "数量", "来源", "关键属性", "状态扣分", "物品 ID"],
            [40, 82, 220, 60, 48, 55, 55, 380, 78, 180])
        self.tblScore.itemSelectionChanged.connect(self._show_score_detail)
        sp5.addWidget(self.tblScore)
        self.scoreDetail = QTextBrowser()
        self.scoreDetail.setMinimumHeight(110)
        sp5.addWidget(self.scoreDetail)
        sp5.setSizes([330, 150])
        v5.addWidget(sp5)
        self.buildSubTabs.addTab(p5, "物品评分")
        split.addWidget(self.buildSubTabs)
        split.setSizes([190, 500])
        v.addWidget(split, 1)
        return w

    def _render_camp_build(self):
        d = self.data
        while self.buildCards.count():
            item = self.buildCards.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        camp = d["camps"][0] if d["camps"] else None
        supplies = camp["supplies"] if camp else {"items": [], "cells": 0, "files": []}
        details = camp["details"] if camp else {"expansions": []}
        exps = details["expansions"]
        next_total = sum(e["next_count"] for e in exps)
        locked_total = sum(e.get("locked_count", 0) for e in exps)
        locked_missing = sum(e.get("locked_missing_count", 0) for e in exps)
        cards = [
            ("营地粮仓", fmt((d["followers"] or {}).get("food_supply")) + " kcal",
             "faction food_supply，分发食物会折算易腐系数", "orange"),
            ("投放点物资", fmt(len(supplies["items"])) + " 种",
             "半径 20 格 / %d 个物品格 / %d 个 map 文件" %
             (supplies["cells"], len(supplies["files"])), "blue"),
            ("已建建筑", fmt(len(exps)), "下一步可建 %s 项" % fmt(next_total), "accent"),
            ("未显示的建设项", fmt(locked_total),
             "其中 %s 项因前置未满足" % fmt(locked_missing), "purple"),
        ]
        for i, (t, val, note, c) in enumerate(cards):
            self.buildCards.addWidget(card(t, val, note, c), 0, i)
        gd = d["game_data"]
        self.buildInfo.setText(
            "<span style='color:#8993a3;font-size:9pt'>"
            "「下一步可建」按 <code>src/basecamp.cpp:301 available_upgrades()</code> 复刻："
            "跳过已完成(:311)、前置未满足(:326)、被已有建筑排除(:347)的蓝图配方；"
            "材料/工具不足(:354)只是标灰，<b>不是不显示</b>。"
            "「未显示的建设项」页把被整条跳过的配方全列出来，并标出缺哪些前置、"
            "要先建什么才能让它出现。游戏数据：%s 条蓝图 / %s 条任务定义（%s）。"
            "工期/材料为空的分阶段配方由营地任务结算，属正常。</span>" %
            (fmt(gd["blueprints"]), fmt(gd["missions"]),
             html_escape(gd["generated"] or "未加载")))

        rows = []
        for c in d["camps"]:
            for e in c["details"]["expansions"]:
                r = dict(e)
                r["camp_name"] = c["name"]
                rows.append(r)
        t = self.tblBuildings
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for i, e in enumerate(rows):
            put(t, i, 0, e["camp_name"], user=e)
            put(t, i, 1, e["label"] or e["type"])
            put(t, i, 2, e["type"], raw=True)
            put(t, i, 3, str(e["dir"] or []))
            put(t, i, 4, str(e["pos"] or []))
            put(t, i, 5, e["done_count"])
            put(t, i, 6, len(e["in_progress"]),
                fg="orange" if e["in_progress"] else None)
            put(t, i, 7, "%s%%" % fmt(e["pct"]),
                fg="green" if e["pct"] >= 100 else "orange")
            put(t, i, 8, e["next_count"])
            put(t, i, 9, e.get("locked_count", 0),
                fg="purple" if e.get("locked_count") else None)
        fill_finish(t, sortable=False)

        # 投放点物资（营地级，与选中建筑无关）
        item_names = M.load_game_data().get("item_names") or {}
        ts = self.tblSupplies
        ts.setSortingEnabled(False)
        ts.setRowCount(len(supplies["items"]))
        for i, s in enumerate(supplies["items"]):
            put(ts, i, 0, M.item_label(s["id"], item_names))
            put(ts, i, 1, s["id"], raw=True)
            put(ts, i, 2, s["qty"])
            put(ts, i, 3, s["charges"] if s["charges"] else "—")
            put(ts, i, 4, s["cells"])
        fill_finish(ts, sortable=True)
        self._apply_supply_filter()

        # 默认选中信息量最大的建筑（provides + in_progress 项最多）
        target = max(range(len(rows)), key=lambda i: rows[i]["total"], default=0)
        t.setCurrentCell(target, 0)
        self._on_building_selected()

        # 物品评分（营地级）
        self._render_score()

    def _render_score(self):
        """营地物品评分表：数据来自 save_model.score_camp_items。"""
        if not self.data or not getattr(self, "scoreCat", None):
            return
        try:
            score = M.score_camp_items(self.world)
        except Exception as exc:
            self.scoreDetail.setHtml("<span style='color:%s'>评分失败: %s</span>" %
                                     (C["red"], html_escape(str(exc))))
            return
        self._score_data = score
        if not score.get("ok"):
            self.scoreDetail.setHtml("<span style='color:%s'>%s</span>" %
                                     (C["orange"],
                                      html_escape("；".join(score.get("errors") or ["无评分数据"]))))
            return

        # 更新品类下拉（保留当前选择）
        cur = self.scoreCat.currentText()
        self.scoreCat.blockSignals(True)
        self.scoreCat.clear()
        self.scoreCat.addItem("全部")
        for c in score.get("categories") or []:
            self.scoreCat.addItem(c["name"])
        idx = self.scoreCat.findText(cur)
        self.scoreCat.setCurrentIndex(idx if idx >= 0 else 0)
        self.scoreCat.blockSignals(False)

        t = self.tblScore
        t.setSortingEnabled(False)
        items = score.get("items") or []
        t.setRowCount(len(items))
        for i, r in enumerate(items):
            gcolor = {"S": "green", "A": "accent", "B": "blue",
                      "C": "orange", "D": "dim"}.get(r["grade"])
            put(t, i, 0, i + 1, fg="dim")
            put(t, i, 1, r["category"], fg="blue")
            put(t, i, 2, L(r["name_en"]), user=r)
            it = put(t, i, 3, r["final"], fg=gcolor, bold=True)
            it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            put(t, i, 4, r["grade"], fg=gcolor, bold=True, raw=True,
                align=Qt.AlignHCenter | Qt.AlignVCenter)
            put(t, i, 5, r["qty"], align=Qt.AlignRight | Qt.AlignVCenter)
            put(t, i, 6, r["where"], fg="dim")
            put(t, i, 7, r["detail"], tip=r["detail"])
            put(t, i, 8, ("-%s" % r["penalty"]) if r["penalty"] else "—",
                fg="red" if r["penalty"] else None)
            put(t, i, 9, r["id"], raw=True, fg="dim")
        fill_finish(t, sortable=False)
        if t.rowCount():
            t.setCurrentCell(0, 0)
        self._apply_score_filter()

    def _apply_score_filter(self):
        """按品类 / 评级 / 关键字过滤评分表。"""
        if not getattr(self, "tblScore", None):
            return
        cat = self.scoreCat.currentText() if hasattr(self, "scoreCat") else "全部"
        grade = self.scoreGrade.currentText() if hasattr(self, "scoreGrade") else "全部"
        q = (self.scoreSearch.text() or "").strip().lower() if hasattr(self, "scoreSearch") else ""
        t = self.tblScore
        shown = 0
        for r in range(t.rowCount()):
            a = t.item(r, 1)   # 品类
            g = t.item(r, 4)   # 评级
            name = t.item(r, 2)
            iid = t.item(r, 9)
            detail = t.item(r, 7)
            ok = True
            if cat != "全部" and a and a.text() != cat:
                ok = False
            if ok and grade != "全部" and g and g.text() != grade:
                ok = False
            if ok and q:
                text = " ".join((x.text() if x else "") for x in
                                (name, iid, detail)).lower()
                ok = q in text
            t.setRowHidden(r, not ok)
            shown += int(ok)
        if hasattr(self, "scoreCount"):
            self.scoreCount.setText("显示 %d / %d" % (shown, t.rowCount()))

    def _show_score_detail(self):
        t = getattr(self, "tblScore", None)
        if not t or t.currentRow() < 0:
            return
        it = t.item(t.currentRow(), 2)
        r = it.data(Qt.UserRole) if it else None
        if not r:
            return
        scores = r.get("scores") or {}
        dims = "".join(
            "<span style='color:%s'>%s</span> %d　" %
            (("green" if v >= 70 else "orange" if v >= 45 else "red"), k, v)
            for k, v in scores.items())
        rows = [
            ("物品", "%s（%s）" % (html_escape(L(r["name_en"])), r["id"])),
            ("品类 / 类型", "%s / %s" % (html_escape(r["category"]), r["type"])),
            ("总分 / 评级", "<b style='color:%s'>%s / %s</b>" %
             (("green" if r["final"] >= 70 else "orange" if r["final"] >= 45 else "red"),
              r["final"], r["grade"])),
            ("评分维度", dims),
            ("关键属性", html_escape(r["detail"])),
            ("库存", "%d 件 / %d 格 / 充能 %d / 来源 %s" %
             (r["qty"], r["cells"], r["charges"],
              html_escape(r.get("where") or "—"))),
            ("状态扣分", ("-%s（故障: %s）" %
                       (r["penalty"], ", ".join(r["faults"]))) if r["penalty"] else "无"),
        ]
        body = "".join("<div style='margin-bottom:5px'><span style='color:%s'>%s：</span>%s</div>" %
                       (C["dim"], k, v) for k, v in rows)
        note = ("<div style='color:%s;font-size:9pt;margin-top:8px'>"
                "评分为自定义加权模型，用于营地库存横向对比；"
                "各品类维度不同，跨品类分数仅作参考。枪械伤害含弹药属性、"
                "射程/散布/后坐力为枪械与弹药之和；状态扣分来自存档实例里的故障与脏污。</div>" %
                C["dim"])
        self.scoreDetail.setHtml(body + note)

    def _rescore_items(self):
        """强制重新扫描地图并刷新评分。"""
        try:
            M.score_camp_items(self.world, refresh=True)
            self._render_score()
            self.status.showMessage("物品评分已重新扫描")
        except Exception as exc:
            QMessageBox.warning(self, "评分失败", str(exc))

    def _on_building_selected(self):
        t = self.tblBuildings
        it = t.item(t.currentRow(), 0) if t.currentRow() >= 0 else None
        e = it.data(Qt.UserRole) if it else None
        if not e:
            return
        tr = self.tblResources
        tr.setSortingEnabled(False)
        tr.setRowCount(len(e["resources"]))
        for i, r in enumerate(e["resources"]):
            put(tr, i, 0, r["id"], user=r, raw=True)
            put(tr, i, 1, r["name"])
            put(tr, i, 2, "建筑" if r["is_building"] else "功能 / 物资",
                fg="blue" if r["is_building"] else None)
            put(tr, i, 3, r["done"], fg="green" if r["done"] else None)
            put(tr, i, 4, r["building"], fg="orange" if r["building"] else None)
            put(tr, i, 5, r["status"],
                fg={"已完成": "green", "施工中": "orange", "未开始": "dim"}.get(r["status"]))
        fill_finish(tr, sortable=True)

        # 把「正在施工的 NPC 任务」关联到下一步蓝图
        workers = {}
        for m in (self.data["camp_missions"]["running"] if self.data else []):
            mid = m["mission"] or ""
            for u in e["next_upgrades"]:
                if u["id"] and u["id"] in mid:
                    workers[u["id"]] = m
        tn = self.tblNextBuilds
        tn.setSortingEnabled(False)
        tn.setRowCount(len(e["next_upgrades"]))
        for i, u in enumerate(e["next_upgrades"]):
            w = workers.get(u["id"])
            req_text = ", ".join("%s×%s" % (L(k), v) for k, v in u["requires"].items()) or "无"
            put(tn, i, 0, u["name"] or u["id"],
                fg="accent" if (u["in_progress"] or w) else None, user=u)
            put(tn, i, 1, u["id"], raw=True)
            put(tn, i, 2, u["time"] or "—")
            put(tn, i, 3, req_text)
            put(tn, i, 4, "是" if u["in_progress"] else "否",
                fg="orange" if u["in_progress"] else "dim")
            put(tn, i, 5, ("%s（%s%%）" % (w["name"], fmt(w["progress_pct"]))) if w else "—",
                fg="accent" if w else None)
            put(tn, i, 6, u["materials"])
        fill_finish(tn, sortable=True)
        if e["next_upgrades"]:
            tn.setCurrentCell(0, 0)
        self._show_next_build_detail()
        self._render_locked_for(e)

    def _show_next_build_detail(self):
        t = self.tblNextBuilds
        it = t.item(t.currentRow(), 0) if t.currentRow() >= 0 else None
        u = it.data(Qt.UserRole) if it else None
        if not u:
            self.nextDetail.setHtml("<span style='color:#8993a3'>点击「下一步可建」中的条目查看配方说明。</span>")
            return
        req = ", ".join("%s ×%s" % (L(k), v) for k, v in u["requires"].items()) or "无"
        prov = ", ".join("%s ×%s" % (L(k), v) for k, v in u["provides"].items()) or "无"
        head = ("<h4 style='color:#4ec9b0;margin:0 0 5px'>%s "
                "<span style='color:#8993a3;font-size:9pt'>%s</span></h4>") % (
                    html_escape(u["name"]), html_escape(u["id"]))
        desc = "<div style='color:#c6cfdb;margin-top:6px'>%s</div>" % html_escape(
            u["description"] or "（无描述）")
        self.nextDetail.setHtml(
            head
            + html_line([("工期", html_escape(u["time"] or "—"), None),
                         ("前置条件", html_escape(req), None),
                         ("施工中", "是" if u["in_progress"] else "否",
                          "orange" if u["in_progress"] else None)])
            + html_line([("建成后提供", html_escape(prov), None)])
            + html_line([("所需材料", html_escape(u["materials"]), None)])
            + desc
            + "<div style='color:#8993a3;font-size:9pt;margin-top:6px'>"
              "材料栏为配方原始 components；游戏内「可建」标记还取决于营地 crafting inventory，"
              "请以游戏内营地菜单为准。</div>")

    # ------------------------------------------------------- 未显示的建设项

    def _render_locked_for(self, e):
        """按当前选中的扩建区，列出所有被 available_upgrades() 整条跳过的配方。"""
        self.lockedExp = e
        rows = e.get("locked_upgrades") or []
        t = self.tblLockedBuilds
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for i, u in enumerate(rows):
            miss = "；".join("%s %d/%d" % (m["label"], m["have"], m["need"])
                            for m in u["missing"]) or "—"
            first = []
            if u["steps"]:
                s = u["steps"][0]
                first = [x["name"] for x in s["items"][:3]]
                if s["total"] > 3:
                    first.append("等 %d 项" % s["total"])
            step_txt = "、".join(first) if first else "—"
            plab = u.get("provides_label") or {}
            prov = "、".join("%s×%s" % (plab.get(k) or L(k), v)
                            for k, v in (u["provides"] or {}).items()) or "—"
            tint = {"前置未满足": "orange", "被已有建筑排除": "purple",
                    "已完成": "dim"}.get(u["reason"])
            put(t, i, 0, u["name"],
                fg="accent" if u["reason"] == "前置未满足" else None, user=u)
            put(t, i, 1, u["id"], raw=True)
            put(t, i, 2, u["reason"], fg=tint)
            put(t, i, 3, miss,
                tip="；".join("%s（%s）" % (m["label"], m["token"])
                             for m in u["missing"]) or None)
            put(t, i, 4, step_txt)
            put(t, i, 5, u["min_steps"] if u["min_steps"] else "—")
            put(t, i, 6, prov)
        fill_finish(t, sortable=True)
        if t.rowCount():
            t.setCurrentCell(0, 0)
        self._apply_locked_filter()

    def _apply_locked_filter(self):
        q = (self.lockedSearch.text() or "").strip().lower()
        only_missing = self.lockedOnlyMissing.isChecked()
        t = self.tblLockedBuilds
        shown, first_visible = 0, -1
        for r in range(t.rowCount()):
            a, b, c = t.item(r, 0), t.item(r, 1), t.item(r, 2)
            u = a.data(Qt.UserRole) if a else None
            text = " ".join(x.text() for x in (a, b, c) if x).lower()
            if u:
                text += " " + " ".join(
                    m["token"] + " " + m["label"]
                    for m in u["missing"]).lower()
                text += " " + str(u.get("name_raw") or "").lower()
            ok = (not q or q in text) and (
                not only_missing or (u and u["reason"] == "前置未满足"))
            t.setRowHidden(r, not ok)
            if ok:
                shown += 1
                if first_visible < 0:
                    first_visible = r
        self.lockedCount.setText("显示 %d / %d" % (shown, t.rowCount()))
        cur = t.currentRow()
        if cur < 0 or cur >= t.rowCount() or t.isRowHidden(cur):
            if first_visible >= 0:
                t.setCurrentCell(first_visible, 0)   # 触发详情刷新
            else:
                self.lockedDetail.setHtml(
                    "<span style='color:#8993a3'>没有符合条件的条目。"
                    "可清空搜索词，或取消「只看前置未满足」。</span>")
        else:
            self._show_locked_detail()

    def _show_locked_detail(self):
        t = self.tblLockedBuilds
        row = t.currentRow()
        it = t.item(row, 0) if row >= 0 else None
        u = it.data(Qt.UserRole) if it else None
        if not u or (row >= 0 and t.isRowHidden(row)):
            self.lockedDetail.setHtml(
                "<span style='color:#8993a3'>点击左侧条目查看：为什么没显示、"
                "缺哪些前置、以及要先建什么。</span>")
            return
        esc = html_escape
        tint = {"前置未满足": "orange", "被已有建筑排除": "purple",
                "已完成": "dim"}.get(u["reason"])
        head = ("<h4 style='color:#4ec9b0;margin:0 0 5px'>%s "
                "<span style='color:#8993a3;font-size:9pt'>%s / %s</span></h4>") % (
                    esc(u["name"]), esc(u.get("name_raw") or ""), esc(u["id"]))
        why = {
            "前置未满足": (
                "src/basecamp.cpp:315-328",
                "<b>blueprint_requires</b> 里有 token 数量不够，"
                "<code>available_upgrades()</code> 直接 <code>continue</code>，"
                "这条配方<b>根本不会生成列表项</b>。注意：材料/工具不足走的是 :354 的 "
                "<code>can_make_with_inventory()</code>，只会把条目染灰 —— "
                "「不显示」和「灰色」是两套机制，不是一回事。"),
            "被已有建筑排除": (
                "src/basecamp.cpp:331-349",
                "<b>blueprint_excludes</b> 命中了已有的 provides，"
                "<code>should_display=false</code>，整条不显示。通常是同格互斥材质"
                "或已选定的分支：建了其中一个变体后，其余变体会永久消失。"),
            "已完成": (
                "src/basecamp.cpp:311-313",
                "该配方的 result 已经在 expansions[].provides 里，游戏判定已建成，"
                "不会重复列出。「工坊选址」这类勘察配方也走这条分支。"),
        }.get(u["reason"], ("", ""))
        parts = [head,
                 html_line([("不显示原因", esc(u["reason"]), tint),
                            ("最短解锁步数",
                             str(u["min_steps"]) if u["min_steps"] else "—", None),
                            ("工期", esc(u["time"] or "—"), None),
                            ("施工中", "是" if u["in_progress"] else "否",
                             "orange" if u["in_progress"] else None)]),
                 "<div style='color:#c6cfdb;margin:6px 0 2px'>%s</div>" % why[1],
                 "<div style='color:#8993a3;font-size:9pt'>源码：%s</div>" % esc(why[0])]

        if u["missing"]:
            parts.append("<h5 style='color:#e8a54b;margin:10px 0 4px'>"
                         "当前缺失的前置条件（%d）</h5>" % len(u["missing"]))
            for m in u["missing"]:
                alias = ("　<span style='color:#8993a3'>标记 id：%s</span>" %
                         esc(m["token"]) if m["label"] != m["token"] else "")
                parts.append(
                    "<div style='margin:5px 0'><b style='color:#e8a54b'>%s</b>%s"
                    "　<span style='color:#8993a3'>需要 %d / 当前 %d</span></div>" %
                    (esc(m["label"]), alias, m["need"], m["have"]))
                if m["providers"]:
                    for p in m["providers"][:6]:
                        if p["buildable_now"]:
                            tag, col = "现在就能建 ✔", C["green"]
                        elif p["level"]:
                            tag, col = "第 %d 步可建" % p["level"], C["blue"]
                        else:
                            tag, col = "需先补其它前置", C["dim"]
                        mnow = p.get("missing_now_label") or p.get("missing_now") or []
                        more = ("（还缺 %s）" % "、".join(mnow[:3])
                                ) if mnow else ""
                        parts.append(
                            "<div style='margin-left:16px;color:#c6cfdb'>→ %s "
                            "<span style='color:#8993a3;font-size:9pt'>%s</span> "
                            "<span style='color:%s'>%s</span>%s</div>" %
                            (esc(p["name"]), esc(p["id"]), col, tag, esc(more)))
                    if m["provider_total"] > 6:
                        parts.append("<div style='margin-left:16px;color:#8993a3'>"
                                     "…还有 %d 个可提供该标记的建筑</div>" %
                                     (m["provider_total"] - 6))
                else:
                    parts.append(
                        "<div style='margin-left:16px;color:#f26b6b'>"
                        "没有建筑能提供该标记：%s</div>" % esc(m["source"]))

        if u["blocked"]:
            parts.append("<h5 style='color:#b48ce0;margin:10px 0 4px'>"
                         "被哪些已有功能排除</h5>")
            for b in u["blocked"]:
                parts.append("<div style='margin-left:8px'>%s "
                             "<span style='color:#8993a3'>%s · 当前 %d ≥ 阈值 %d</span></div>" %
                             (esc(b["label"]), esc(b["token"]),
                              b["have"], b["threshold"]))

        if u["steps"]:
            parts.append("<h5 style='color:#63c98a;margin:10px 0 4px'>"
                         "推荐解锁路线（按步）</h5>")
            for s in u["steps"]:
                names = "、".join(esc(x["name"]) for x in s["items"][:6])
                if s["total"] > 6:
                    names += " 等 %d 项" % s["total"]
                gains = "、".join(sorted({g for x in s["items"]
                                         for g in (x.get("gains_label")
                                                   or x["gains"])})[:5])
                parts.append("<div style='margin:3px 0'>第 %d 步：%s "
                             "<span style='color:#8993a3'>→ 获得 %s</span></div>" %
                             (s["level"], names, esc(gains)))
            parts.append("<div style='color:#63c98a;margin-top:6px'>"
                         "补完后「%s」就会出现在游戏的「下一步可建」列表里。</div>" %
                         esc(u["name"]))
            parts.append("<div style='color:#8993a3;font-size:9pt'>"
                         "同一层多为互斥材质变体（原木 / 夯土 / 木板…），任选其一；"
                         "步数按「每层全建」估算，只是最短路参考。</div>")
        elif u["reason"] == "前置未满足":
            parts.append("<div style='color:#f26b6b;margin-top:8px'>"
                         "当前没有建筑能凑齐这些前置，需先完成对应营地任务 / 排期"
                         "（见上方标记说明），或该标记来自旧版存档。</div>")

        plab = u.get("provides_label") or {}
        prov = "、".join("%s×%s" % (plab.get(k) or L(k), v)
                        for k, v in (u["provides"] or {}).items()) or "无"
        parts.append(html_line([("建成后提供", esc(prov), None),
                                ("所需材料", esc(u["materials"] or "—"), None)]))
        parts.append("<div style='color:#c6cfdb;margin-top:6px'>%s</div>" %
                     esc(u["description"] or "（无描述）"))
        parts.append("<div style='color:#8993a3;font-size:9pt;margin-top:8px'>"
                     "提示：前置补齐后仍需 CAMP_STORAGE 区内有材料 / 工具品质，"
                     "且有空闲随从（fabrication 达标）才能真的开工；否则条目会出现，"
                     "但在游戏里呈灰色。</div>")
        self.lockedDetail.setHtml("".join(parts))

    def _apply_supply_filter(self):
        q = (self.supplySearch.text() or "").strip().lower()
        t = self.tblSupplies
        shown = 0
        for r in range(t.rowCount()):
            a = t.item(r, 0)
            b = t.item(r, 1)
            text = ((a.text() if a else "") + " " + (b.text() if b else "")).lower()
            ok = (not q) or (q in text)
            t.setRowHidden(r, not ok)
            shown += int(ok)
        self.supplyCount.setText("显示 %d / %d" % (shown, t.rowCount()))

    # ---------------------------------------------------------------- 自检

    SELFTEST_TAB_KEYS = ["overview", "npcs", "camp", "camp_missions",
                         "player_missions", "camp_build", "relations", "facrel",
                         "search", "map", "editor"]

    def _selftest_wait_index(self, timeout: float = 240.0) -> bool:
        """自检时同步等索引建完（真实使用走后台线程 + 进度条）。"""
        self._ensure_index()
        deadline = time.time() + timeout
        while self.map_index_data is None and time.time() < deadline:
            QApplication.processEvents()
            time.sleep(0.05)
        return self.map_index_data is not None

    def _selftest_safe_omt(self):
        """挑一块「有东西、但不是玩家所在、也没有营地」的地块，用来演示可执行的重置。"""
        idx = self.map_index_data or {}
        player = self._player_tile()
        p_omt = (player[0] // X.OMT_TILES, player[1] // X.OMT_TILES, player[2]) if player else None
        camps = {(int(c["pos"][0]), int(c["pos"][1]), int(c["pos"][2]))
                 for c in ((self.data or {}).get("camps") or [])
                 if len(c.get("pos") or []) >= 3}
        best = None
        for key, bucket in (idx.get("counts") or {}).items():
            ox, oy, z = X.parse_omt_key(key)
            n = sum(bucket["i"].values())
            if n < 100 or (p_omt and (ox, oy, z) == p_omt) or (ox, oy, z) in camps:
                continue
            if best is None or n > best[0]:
                best = (n, ox, oy, z)
        return (best[1], best[2], best[3]) if best else None

    def _run_selftest(self):
        out = self.selftest_dir
        os.makedirs(out, exist_ok=True)
        report = {"version": VERSION, "root": M.SAVE_ROOT, "world": self.world, "tabs": []}
        for i in range(self.tabs.count()):
            self.tabs.setCurrentIndex(i)
            QApplication.processEvents()
            QApplication.processEvents()
            key = self.SELFTEST_TAB_KEYS[i] if i < len(self.SELFTEST_TAB_KEYS) else str(i)
            shot = os.path.join(out, "tab%d_%s.png" % (i, key))
            self.grab().save(shot)
            entry = {"index": i, "title": self.tabs.tabText(i), "shot": shot}
            if key == "overview":
                entry.update({
                    "cards": self.cardGrid.count(),
                    "overdue_rows": self.tblOverdue.rowCount(),
                    "camp_rows": self.tblCampsOverview.rowCount(),
                    "risk_banner": self.riskBanner.text()[:120],
                })
            elif key == "npcs":
                entry.update({"npcs": self.tblNpcs.rowCount(), "count_label": self.npcCount.text()})
                self.npcSearch.setText("梁知遥")
                QApplication.processEvents()
                entry["search_liang"] = self.npcCount.text()
                self.npcSearch.setText("")
                QApplication.processEvents()
                entry["search_reset"] = self.npcCount.text()
                self.grab().save(os.path.join(out, "tab1_search.png"))
            elif key == "camp":
                entry["camp_npcs"] = self.tblCampNpcs.rowCount()
            elif key == "camp_missions":
                entry["camp_mission_rows"] = self.tblCampMissions.rowCount()
                entry["hidden_slots"] = self.tblHiddenMissions.rowCount()
                entry["detail"] = self.cmDetail.toPlainText()[:120]
            elif key == "player_missions":
                entry["pm_rows"] = self.tblPlayerMissions.rowCount()
                entry["pm_count"] = self.pmCount.text()
                idx = self.pmFilter.findData("all")
                if idx >= 0:
                    self.pmFilter.setCurrentIndex(idx)
                    QApplication.processEvents()
                    entry["pm_all_filter"] = self.pmCount.text()
                self.pmFilter.setCurrentIndex(0)
                QApplication.processEvents()
                entry["pm_active_filter"] = self.pmCount.text()
                self.pmSearch.setText("梁知遥")
                QApplication.processEvents()
                entry["pm_search"] = self.pmCount.text()
                self.pmSearch.setText("")
                QApplication.processEvents()
                entry["pm_detail"] = self.pmDetail.toPlainText()[:100]
            elif key == "camp_build":
                entry["buildings"] = self.tblBuildings.rowCount()
                entry["resources"] = self.tblResources.rowCount()
                entry["next_builds"] = self.tblNextBuilds.rowCount()
                entry["supplies"] = self.tblSupplies.rowCount()
                entry["subtabs"] = self.buildSubTabs.count()
                entry["next_detail"] = self.nextDetail.toPlainText()[:100]
                entry["locked_builds"] = self.tblLockedBuilds.rowCount()
                entry["locked_filter"] = self.lockedCount.text()
                entry["locked_detail"] = self.lockedDetail.toPlainText()[:160]
                entry["score_rows"] = self.tblScore.rowCount()
                entry["score_categories"] = self.scoreCat.count()
                entry["score_count"] = self.scoreCount.text()
                for k, sub in enumerate(("resources", "next", "supplies", "locked", "score")):
                    if k >= self.buildSubTabs.count():
                        break
                    self.buildSubTabs.setCurrentIndex(k)
                    QApplication.processEvents()
                    if sub == "score":
                        self.tblScore.setCurrentCell(0, 0)
                        QApplication.processEvents()
                        entry["score_detail"] = self.scoreDetail.toPlainText()[:160]
                        self.scoreCat.setCurrentIndex(1)
                        QApplication.processEvents()
                        entry["score_cat_filter"] = self.scoreCount.text()
                        self.scoreCat.setCurrentIndex(0)
                        self.scoreGrade.setCurrentIndex(1)
                        QApplication.processEvents()
                        entry["score_grade_filter"] = self.scoreCount.text()
                        self.scoreGrade.setCurrentIndex(0)
                        QApplication.processEvents()
                    self.grab().save(os.path.join(out, "tab5_%s.png" % sub))
                self.buildSubTabs.setCurrentIndex(0)
            elif key == "relations":
                entry["faction_rows"] = self.tblFactions.rowCount()
                entry["opinion_rows"] = self.tblOpinion.rowCount()
            elif key == "facrel":
                entry["matrix"] = "%dx%d" % (self.tblMatrix.rowCount(), self.tblMatrix.columnCount())
                self._show_relation_detail(0, 0)
                entry["detail"] = self.facDetail.toPlainText()[:100]
            elif key == "search":
                entry["index_ready"] = self._selftest_wait_index()
                if self.map_index_data:
                    entry["index_cached"] = bool(self.map_index_data.get("cached"))
                    entry["omts"] = len(self.map_index_data.get("counts") or {})
                    entry["vehicles"] = len(self.map_index_data.get("vehicles") or [])
                    entry["kinds"] = {k: len(v) for k, v in
                                      self.map_index_data["totals"].items()}
                    entry["status"] = self.searchStatus.text()[:120]
                    samples = {}
                    for kind, q in (("terrain", "真菌"), ("furniture", "床"),
                                    ("item", "水"), ("vehicle", "车")):
                        self.searchKind.setCurrentIndex(self.searchKind.findData(kind))
                        self.searchInput.setText(q)
                        QApplication.processEvents()
                        self._do_search()
                        QApplication.processEvents()
                        groups = self._search_groups
                        first = groups[0] if groups else {}
                        samples[kind] = {
                            "query": q, "groups": len(groups),
                            "top": first.get("name"), "top_id": first.get("id"),
                            "top_total": first.get("total"),
                            "spots": self.tblSearchSpots.rowCount(),
                        }
                        if kind == "terrain" and groups:
                            self.grab().save(os.path.join(out, "tab_search_terrain.png"))
                    entry["samples"] = samples
                    entry["detail"] = self.searchDetail.toPlainText()[:120]
                    self.searchKind.setCurrentIndex(self.searchKind.findData("all"))
                    self.searchInput.setText("真菌")
                    QApplication.processEvents()
                    self._do_search()
                    QApplication.processEvents()
                    self.grab().save(shot)
            elif key == "map":
                ready = self.map_index_data is not None
                if not ready:
                    ready = self._selftest_wait_index()
                entry.update({"index_ready": ready, "view": self.map_view})
                self._map_goto_player()
                QApplication.processEvents()
                entry["info"] = self.mapInfo.text()
                entry["tiles"] = len(self.mapCanvas.cells)
                entry["player"] = self._player_tile()
                self.grab().save(os.path.join(out, "tab_map_local.png"))
                loc = self._player_tile()
                if loc:
                    self._on_tile_clicked(loc[0], loc[1], loc[2])
                    QApplication.processEvents()
                    entry["tile_detail"] = self.mapDetail.toPlainText()[:200]
                    self.grab().save(os.path.join(out, "tab_map_tile.png"))
                    entry["reset_target"] = self._reset_target
                # 重置对话框：玩家脚下那块（通常会被营地/玩家挡住）+ 一块安全的
                for tag, omt in (("blocked", self._reset_target),
                                 ("safe", self._selftest_safe_omt())):
                    if not omt or not self.data:
                        continue
                    dlg = ResetDialog(self, self.data["root"], self.data or {}, *omt)
                    dlg.show()
                    QApplication.processEvents()
                    dlg.grab().save(os.path.join(out, "tab_map_reset_%s.png" % tag))
                    if dlg.survey:
                        entry["reset_" + tag] = {
                            "omt": dlg.survey["omt"], "oter": dlg.survey["oter"],
                            "blocked": dlg.survey["blocked"], "warned": dlg.survey["warned"],
                            "items": dlg.survey["totals"]["items"],
                            "checks": [(c["level"], c["text"][:40]) for c in dlg.survey["checks"]],
                            "go_enabled": dlg.btnGo.isEnabled(),
                        }
                    dlg.close()
                self.mapViewCombo.setCurrentIndex(1)
                QApplication.processEvents()
                self._map_refresh()
                QApplication.processEvents()
                entry["overmap_info"] = self.mapInfo.text()
                entry["om_cells"] = len(self.mapCanvas.om_ids)
                self.grab().save(os.path.join(out, "tab_map_overmap.png"))
                self.mapViewCombo.setCurrentIndex(0)
                QApplication.processEvents()
                self.grab().save(shot)
            elif key == "editor":
                entry["faction_selected"] = self.edFac.currentData()
                entry["spinboxes"] = len(self.faction_boxes)
                entry["changes_before_write"] = len(self._collect_changes())
                entry["backups"] = self.lstBackups.count()
            report["tabs"].append(entry)
        report["followers"] = self.data["followers"] if self.data else None
        report["game_data"] = self.data["game_data"] if self.data else None
        report["i18n"] = M.load_translations()
        # 三种显示语言都跑一遍，确认切换后表格里的游戏文本确实变了
        report["language_samples"] = {}
        for mode in ("zh", "both", "en"):
            idx = self.langCombo.findData(mode)
            if idx >= 0:
                self.langCombo.setCurrentIndex(idx)
                QApplication.processEvents()
                QApplication.processEvents()
            self.tabs.setCurrentIndex(3)
            QApplication.processEvents()
            self.grab().save(os.path.join(out, "lang_%s.png" % mode))
            cells = [self.tblCampMissions.item(0, c) for c in (2,)]
            report["language_samples"][mode] = cells[0].text() if cells[0] else ""
        self.langCombo.setCurrentIndex(self.langCombo.findData("zh"))
        QApplication.processEvents()
        with open(os.path.join(out, "report.json"), "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        payload = "[selftest] " + json.dumps(report, ensure_ascii=False)
        try:
            with open(os.path.join(out, "stdout.txt"), "w", encoding="utf-8") as fh:
                fh.write(payload + "\n")
        except OSError:
            pass
        if sys.stdout is not None:   # windowed(exe) 下没有 stdout，直接 print 会抛异常
            print(payload)
        QTimer.singleShot(200, QApplication.instance().quit)


# --------------------------------------------------------------------------- 图标

def make_app_icon() -> QIcon:
    """运行时生成一个简单的应用图标（不依赖外部图片文件）。"""
    from PyQt5.QtGui import QImage, QPainter, QBrush, QPen
    img = QImage(128, 128, QImage.Format_ARGB32)
    img.fill(QColor("#1b1e25"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QBrush(QColor("#2b554e")))
    p.setPen(QPen(QColor("#4ec9b0"), 5))
    p.drawRoundedRect(10, 10, 108, 108, 20, 20)
    p.setPen(QPen(QColor("#eafffb"), 9))
    p.drawLine(30, 44, 98, 44)
    p.drawLine(30, 64, 98, 64)
    p.drawLine(30, 84, 74, 84)
    p.setBrush(QBrush(QColor("#f26b6b")))
    p.setPen(QPen(QColor("#1b1e25"), 2))
    p.drawEllipse(88, 74, 22, 22)
    p.end()
    return QIcon(QPixmap.fromImage(img))


def make_ico_file(path: str) -> None:
    """给 PyInstaller 用的 .ico（PNG 容器内嵌，Windows Vista+ 支持）。"""
    import struct
    from PyQt5.QtCore import QBuffer, QByteArray, QIODevice
    from PyQt5.QtGui import QImage, QPainter, QBrush, QPen
    img = QImage(256, 256, QImage.Format_ARGB32)
    img.fill(QColor("#1b1e25"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QBrush(QColor("#2b554e")))
    p.setPen(QPen(QColor("#4ec9b0"), 10))
    p.drawRoundedRect(20, 20, 216, 216, 40, 40)
    p.setPen(QPen(QColor("#eafffb"), 18))
    p.drawLine(60, 88, 196, 88)
    p.drawLine(60, 128, 196, 128)
    p.drawLine(60, 168, 148, 168)
    p.setBrush(QBrush(QColor("#f26b6b")))
    p.setPen(QPen(QColor("#1b1e25"), 4))
    p.drawEllipse(176, 148, 44, 44)
    p.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    png = bytes(ba.data())
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)
    with open(path, "wb") as fh:
        fh.write(header + entry + png)


# --------------------------------------------------------------------------- 入口

def install_excepthook():
    """PyQt5 里未捕获的槽异常会直接被 abort（连 traceback 都看不到），
    所以统一记到 viewer_error.log，并在 GUI 里弹一次提示。"""
    log_path = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "viewer_error.log")

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write("%s\n%s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), text))
        except OSError:
            pass
        if sys.stderr:
            sys.stderr.write(text)
        try:
            QMessageBox.critical(None, "内部错误", "%s: %s\n\n详情见 %s" %
                                 (exc_type.__name__, exc, log_path))
        except Exception:                            # noqa: BLE001
            pass

    sys.excepthook = hook


def main():
    install_excepthook()
    ap = argparse.ArgumentParser(description="%s（PyQt5 桌面版）" % APP_NAME)
    ap.add_argument("--save-root", default=M.DEFAULT_SAVE_ROOT, help="存档根目录")
    ap.add_argument("--selftest", default=None, help="内部用：离屏自检并输出截图目录")
    ap.add_argument("--make-ico", default=None, help="内部用：生成 .ico 图标到指定路径")
    args = ap.parse_args()

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_QSS)
    app.setFont(QFont("Microsoft YaHei UI", 10))

    if args.make_ico:
        make_ico_file(args.make_ico)
        print("icon written:", args.make_ico)
        return 0

    win = MainWindow(args.save_root, selftest_dir=args.selftest)
    win.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
