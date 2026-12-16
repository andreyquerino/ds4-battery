"""Popup elegante de bateria para controles DualShock 4 (PS4) no Windows 11.

Uso:
  python app.py          -> Abre o pop-up gráfico
  python app.py --cli    -> Mostra as porcentagens no terminal
"""

from __future__ import annotations

import argparse
import base64
import ctypes
from ctypes import wintypes
from datetime import datetime
import math
from pathlib import Path
import sys
import threading
import tkinter as tk
from tkinter import colorchooser
from typing import Optional

from ds4_hid import (
    LIGHTBAR_PRESETS,
    ControllerStatus,
    disconnect_bluetooth_controller,
    get_controller_slots,
    rename_controller_slot,
    set_controller_lightbar,
    set_slot_color,
    watch_touchpad_clicks,
)

APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets"
WINDOW_TITLE = "Controles PS4 — Bateria"

# --- Paleta Windows 11 Dark / PlayStation ---
BG_WINDOW = "#18191E"
BG_HEADER = "#18191E"
BG_CARD_ON = "#22242C"
BG_CARD_OFF = "#1D1F26"
BORDER_WINDOW = "#333642"
BORDER_CARD_ON = "#333747"
BORDER_CARD_OFF = "#272A34"
TRACK_BG = "#14161B"

TEXT_PRIMARY = "#F3F4F6"
TEXT_SECONDARY = "#9CA3AF"
TEXT_MUTED = "#646B7A"

COLOR_GREEN = "#34D399"
COLOR_AMBER = "#FBBF24"
COLOR_RED = "#F87171"
COLOR_CYAN = "#38BDF8"
COLOR_BLUE = "#3B82F6"
COLOR_PURPLE = "#A855F7"
COLOR_OFFLINE = "#4B5563"


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _get_work_area() -> tuple[int, int, int, int]:
    """Retorna a área útil do monitor principal (sem a barra de tarefas)."""
    rect = wintypes.RECT()
    SPI_GETWORKAREA = 0x0030
    if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return rect.left, rect.top, rect.right, rect.bottom
    return 0, 0, 1920, 1040


def _apply_win11_dwm(hwnd: int) -> None:
    """Aplica cantos arredondados nativos, sombra suave e borda escura do Windows 11."""
    try:
        dwmapi = ctypes.windll.dwmapi
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWA_BORDER_COLOR = 34

        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark), ctypes.sizeof(dark)
        )

        # 2 = DWMWCP_ROUND (cantos arredondados padrão do Win11)
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner)
        )

        # Borda sutil estilo Win11 flyout (formato COLORREF = 0x00BBGGRR)
        border_bgr = ctypes.c_uint32(0x00453E3B)
        dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_BORDER_COLOR, ctypes.byref(border_bgr), ctypes.sizeof(border_bgr)
        )
    except Exception:
        pass


def _enable_taskbar_minimize(hwnd: int) -> None:
    """Permite minimizar janela overrideredirect para a Barra de Tarefas do Windows."""
    try:
        user32 = ctypes.windll.user32
        GWL_STYLE = -16
        GWL_EXSTYLE = -20
        WS_MINIMIZEBOX = 0x00020000
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_TOOLWINDOW = 0x00000080
        SWP_FLAGS = 0x0027  # SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED

        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_long.restype = ctypes.c_ssize_t
        set_long.restype = ctypes.c_ssize_t

        style = get_long(hwnd, GWL_STYLE)
        set_long(hwnd, GWL_STYLE, style | WS_MINIMIZEBOX)

        ex_style = get_long(hwnd, GWL_EXSTYLE)
        ex_style = (ex_style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
        set_long(hwnd, GWL_EXSTYLE, ex_style)

        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FLAGS)
    except Exception:
        pass


def _focus_existing_window() -> bool:
    """Se o pop-up já estiver aberto, traz ele para frente em vez de abrir duplicado."""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            SW_RESTORE = 9
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def _battery_color(ctrl: ControllerStatus) -> str:
    if not ctrl.connected or ctrl.battery_percent is None:
        return COLOR_OFFLINE
    if ctrl.charge_error:
        return COLOR_RED
    if ctrl.fully_charged:
        return COLOR_GREEN
    if ctrl.charging:
        return COLOR_CYAN
    pct = ctrl.battery_percent
    if pct >= 50:
        return COLOR_GREEN
    if pct >= 25:
        return COLOR_AMBER
    return COLOR_RED


def _rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    r: float,
    **kwargs,
) -> int:
    r = min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0)
    if r <= 0:
        return canvas.create_rectangle(x1, y1, x2, y2, **kwargs)
    steps = 10
    pts: list[float] = []
    # Top-right, bottom-right, bottom-left, top-left circular arcs
    corners = [
        (x2 - r, y1 + r, -math.pi / 2, 0.0),
        (x2 - r, y2 - r, 0.0, math.pi / 2),
        (x1 + r, y2 - r, math.pi / 2, math.pi),
        (x1 + r, y1 + r, math.pi, 3 * math.pi / 2),
    ]
    for cx, cy, a0, a1 in corners:
        for i in range(steps + 1):
            ang = a0 + (a1 - a0) * (i / steps)
            pts.extend((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return canvas.create_polygon(pts, smooth=False, **kwargs)


def _rounded_left_strip(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    r: float,
    strip_w: float,
    **kwargs,
) -> int:
    """Desenha a faixa lateral esquerda rente à borda e recortada nos cantos arredondados."""
    r = min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0)
    right_x = min(x1 + strip_w, x2)
    if r <= 0:
        return canvas.create_rectangle(x1, y1, right_x, y2, **kwargs)
    steps = 10
    pts: list[float] = []
    # Borda direita reta da faixa
    dx = max(0.0, right_x - x1)
    if dx < r:
        # Canto superior termina antes do fim do arco
        dy = math.sqrt(max(0.0, r * r - (r - dx) ** 2))
        top_y = y1 + (r - dy)
        bot_y = y2 - (r - dy)
        a_top_end = math.atan2(-(r - dy), -(r - dx))
        # Arco superior esquerdo (do encontro com right_x até 180 deg)
        for i in range(steps + 1):
            ang = -math.pi / 2 - (math.pi / 2) * (i / steps)
            px = (x1 + r) + r * math.cos(ang)
            if px <= right_x + 0.05:
                pts.extend((px, (y1 + r) + r * math.sin(ang)))
        # Arco inferior esquerdo
        for i in range(steps + 1):
            ang = math.pi - (math.pi / 2) * (i / steps)
            px = (x1 + r) + r * math.cos(ang)
            if px <= right_x + 0.05:
                pts.extend((px, (y2 - r) + r * math.sin(ang)))
        pts.extend((right_x, bot_y, right_x, top_y))
    else:
        pts.extend((right_x, y1, x1 + r, y1))
        for i in range(steps + 1):
            ang = 3 * math.pi / 2 - (math.pi / 2) * (i / steps)
            pts.extend(((x1 + r) + r * math.cos(ang), (y1 + r) + r * math.sin(ang)))
        for i in range(steps + 1):
            ang = math.pi - (math.pi / 2) * (i / steps)
            pts.extend(((x1 + r) + r * math.cos(ang), (y2 - r) + r * math.sin(ang)))
        pts.extend((x1 + r, y2, right_x, y2))
    return canvas.create_polygon(pts, smooth=False, **kwargs)


def _icon_key_for_controller(ctrl: ControllerStatus) -> str:
    if not ctrl.connected:
        return "offline"
    if ctrl.charging or ctrl.fully_charged:
        return "charging"
    accent = ctrl.accent.upper()
    accent_map = {
        "#3B82F6": "blue",
        "#0000FF": "blue",
        "#0044FF": "blue",
        "#A855F7": "purple",
        "#9D00FF": "purple",
        "#06B6D4": "cyan",
        "#00FFFF": "cyan",
        "#10B981": "green",
        "#00FF00": "green",
        "#EC4899": "pink",
        "#FF007F": "pink",
        "#EF4444": "red",
        "#FF0000": "red",
        "#F97316": "orange",
        "#FF4000": "orange",
        "#EAB308": "yellow",
        "#FFD500": "yellow",
        "#F8FAFC": "white",
        "#FFFFFF": "white",
    }
    if accent in accent_map:
        return accent_map[accent]
    if accent.startswith("#") and len(accent) == 7:
        return accent
    return "blue" if ctrl.slot % 2 == 1 else "purple"


class ControllerCard(tk.Frame):
    """Card elegante de um controle DualShock 4 com barra de bateria e edição de nome."""

    def __init__(
        self,
        parent: tk.Widget,
        icons: dict[str, tk.PhotoImage],
        on_rename,
        on_color_change=None,
        on_toggle_palette=None,
        scale: float = 1.0,
    ) -> None:
        super().__init__(parent, bg=BG_WINDOW, bd=0, highlightthickness=0)
        self._icons = icons
        self._on_rename = on_rename
        self._on_color_change = on_color_change
        self._on_toggle_palette = on_toggle_palette
        self._scale = scale
        self._ctrl: Optional[ControllerStatus] = None
        self._editing = False
        self._palette_open = False
        self._card_bg = BG_CARD_OFF
        self._border_col = BORDER_CARD_OFF
        self._accent_col = BORDER_CARD_OFF

        self._pad_y = int(10 * scale)
        self._left_pad = int(14 * scale)
        self._right_pad = int(12 * scale)

        self.card_canvas = tk.Canvas(
            self,
            bg=BG_WINDOW,
            bd=0,
            highlightthickness=0,
            height=int(86 * scale),
        )
        self.card_canvas.pack(fill="x", expand=True)

        # Conteúdo interno dentro do Canvas arredondado
        self.content = tk.Frame(self.card_canvas, bg=BG_CARD_OFF)
        self._card_win = self.card_canvas.create_window(
            self._left_pad,
            self._pad_y,
            anchor="nw",
            window=self.content,
        )
        self.card_canvas.bind("<Configure>", lambda _e: self._draw_card_bg())
        self.content.bind("<Configure>", lambda _e: self._sync_card_height())

        # Ícone do controle à esquerda (clique para trocar cor do LED)
        self.icon_label = tk.Label(
            self.content,
            image=self._icons["offline"],
            bg=BG_CARD_OFF,
            bd=0,
            cursor="hand2",
        )
        self.icon_label.pack(side="left", padx=(0, int(12 * scale)))
        self.icon_label.bind("<Button-1>", self._toggle_palette)

        # Coluna direita (info + barra + rodapé)
        self.info_col = tk.Frame(self.content, bg=BG_CARD_OFF)
        self.info_col.pack(side="left", fill="both", expand=True)

        # Linha superior: Nome + ícone editar + bolinha de cor | Porcentagem grande
        self.top_row = tk.Frame(self.info_col, bg=BG_CARD_OFF)
        self.top_row.pack(fill="x")

        self.name_frame = tk.Frame(self.top_row, bg=BG_CARD_OFF)
        self.name_frame.pack(side="left", fill="x", expand=True)

        self.name_label = tk.Label(
            self.name_frame,
            text="Controle",
            font=("Segoe UI Semibold", 11),
            fg=TEXT_PRIMARY,
            bg=BG_CARD_OFF,
            anchor="w",
            cursor="hand2",
        )
        self.name_label.pack(side="left")
        self.name_label.bind("<Button-1>", self._start_rename)

        self.edit_hint = tk.Label(
            self.name_frame,
            text=" ✎",
            font=("Segoe UI", 9),
            fg=TEXT_MUTED,
            bg=BG_CARD_OFF,
            cursor="hand2",
        )
        self.edit_hint.pack(side="left", padx=(2, 0))
        self.edit_hint.bind("<Button-1>", self._start_rename)

        dot_sz = int(14 * scale)
        self.color_dot = tk.Canvas(
            self.name_frame,
            width=dot_sz,
            height=dot_sz,
            bg=BG_CARD_OFF,
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self.color_dot.pack(side="left", padx=(6, 0))
        self.color_dot.bind("<Button-1>", self._toggle_palette)

        self.name_entry: Optional[tk.Entry] = None

        self.pct_label = tk.Label(
            self.top_row,
            text="--%",
            font=("Segoe UI Variable Display Bold", 15)
            if sys.platform == "win32"
            else ("Segoe UI", 15, "bold"),
            fg=TEXT_MUTED,
            bg=BG_CARD_OFF,
            anchor="e",
        )
        self.pct_label.pack(side="right")

        # Linha do meio: Barra de bateria arredondada em Canvas
        bar_h = int(12 * scale)
        self.bar_canvas = tk.Canvas(
            self.info_col,
            height=bar_h,
            bg=BG_CARD_OFF,
            bd=0,
            highlightthickness=0,
        )
        self.bar_canvas.pack(fill="x", pady=(int(7 * scale), int(6 * scale)))
        self.bar_canvas.bind("<Configure>", lambda _e: self._draw_bar())

        # Linha inferior: status + conexão | serial curto
        self.bot_row = tk.Frame(self.info_col, bg=BG_CARD_OFF)
        self.bot_row.pack(fill="x")

        self.status_label = tk.Label(
            self.bot_row,
            text="Desconectado",
            font=("Segoe UI", 9),
            fg=TEXT_MUTED,
            bg=BG_CARD_OFF,
            anchor="w",
        )
        self.status_label.pack(side="left")

        self.meta_label = tk.Label(
            self.bot_row,
            text="",
            font=("Consolas", 8),
            fg=TEXT_MUTED,
            bg=BG_CARD_OFF,
            anchor="e",
        )
        self.meta_label.pack(side="right")

        # Paleta inline de cores da lightbar (oculta por padrão)
        self.palette_frame = tk.Frame(self.info_col, bg=BG_CARD_OFF)
        self._build_palette()

    def _build_palette(self) -> None:
        lbl = tk.Label(
            self.palette_frame,
            text="LED:",
            font=("Segoe UI Semibold", 8),
            fg=TEXT_SECONDARY,
            bg=BG_CARD_OFF,
        )
        lbl.pack(side="left", padx=(0, 6))

        sz = int(15 * self._scale)
        for name, hex_col in LIGHTBAR_PRESETS:
            swatch = tk.Canvas(
                self.palette_frame,
                width=sz,
                height=sz,
                bg=BG_CARD_OFF,
                bd=0,
                highlightthickness=0,
                cursor="hand2",
            )
            swatch.create_oval(2, 2, sz - 2, sz - 2, fill=hex_col, outline="#4B5563", width=1)
            swatch.pack(side="left", padx=2)
            swatch.bind("<Button-1>", lambda _e, c=hex_col: self._pick_color(c))

        custom_btn = tk.Label(
            self.palette_frame,
            text="+",
            font=("Segoe UI Semibold", 9),
            fg=TEXT_SECONDARY,
            bg="#2B2E3A",
            width=2,
            cursor="hand2",
        )
        custom_btn.pack(side="left", padx=(4, 0))
        custom_btn.bind("<Button-1>", self._pick_custom_color)

    def _toggle_palette(self, _event=None) -> None:
        self._palette_open = not self._palette_open
        if self._palette_open:
            self.palette_frame.pack(fill="x", pady=(int(7 * self._scale), 0))
        else:
            self.palette_frame.pack_forget()
        self.content.update_idletasks()
        self._sync_card_height()
        if self._on_toggle_palette:
            self._on_toggle_palette()

    def _resolve_icon(self, ctrl: ControllerStatus) -> tk.PhotoImage:
        key = _icon_key_for_controller(ctrl)
        if key in self._icons:
            return self._icons[key]
        if key.startswith("#"):
            try:
                from generate_assets import render_ds4_png

                png_bytes = render_ds4_png(92, 66, key, dimmed=False, badge_bg_hex=None)
                img = tk.PhotoImage(data=base64.b64encode(png_bytes).decode("ascii"))
                self._icons[key] = img
                return img
            except Exception:
                pass
        return self._icons["blue"]

    def _pick_color(self, hex_color: str) -> None:
        if not self._ctrl:
            return
        self._ctrl.accent = hex_color
        self._draw_color_dot()
        self._accent_col = hex_color if self._ctrl.connected else BORDER_CARD_OFF
        self._draw_card_bg()
        self.icon_label.configure(image=self._resolve_icon(self._ctrl))
        if self._on_color_change:
            self._on_color_change(self._ctrl, hex_color)

    def _pick_custom_color(self, _event=None) -> None:
        initial = self._ctrl.accent if self._ctrl else "#0000FF"
        res = colorchooser.askcolor(color=initial, title="Escolher cor do LED do controle")
        if res and res[1]:
            self._pick_color(res[1].upper())

    def _sync_card_height(self) -> None:
        req_h = max(int(86 * self._scale), self.content.winfo_reqheight() + 2 * self._pad_y)
        cur_h = int(float(self.card_canvas.cget("height")))
        if abs(req_h - cur_h) > 1:
            self.card_canvas.configure(height=req_h)
        self._draw_card_bg()

    def _draw_card_bg(self) -> None:
        c = self.card_canvas
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 20 or h < 20:
            return
        c.itemconfigure(self._card_win, width=max(100, w - self._left_pad - self._right_pad))
        c.delete("bg")
        r = 6.0 * self._scale
        _rounded_rect(
            c,
            1,
            1,
            w - 1,
            h - 1,
            r,
            fill=self._card_bg,
            outline="",
            tags="bg",
        )
        # Barra lateral rente à borda, recortada nos cantos arredondados (igual ao SVG)
        bar_w = 4.0 * self._scale
        _rounded_left_strip(
            c,
            1,
            1,
            w - 1,
            h - 1,
            r,
            bar_w,
            fill=self._accent_col,
            outline="",
            tags="bg",
        )
        # Borda arredondada sutil por cima
        _rounded_rect(
            c,
            1,
            1,
            w - 1,
            h - 1,
            r,
            fill="",
            outline=self._border_col,
            width=1,
            tags="bg",
        )
        c.tag_lower("bg")

    def _draw_color_dot(self) -> None:
        c = self.color_dot
        c.delete("all")
        w = int(c["width"])
        h = int(c["height"])
        col = self._ctrl.accent if self._ctrl else COLOR_BLUE
        c.create_oval(2, 2, w - 2, h - 2, fill=col, outline="#6B7280", width=1)

    def _set_bg_recursive(self, bg: str) -> None:
        widgets = [
            self.content,
            self.icon_label,
            self.info_col,
            self.top_row,
            self.name_frame,
            self.name_label,
            self.edit_hint,
            self.color_dot,
            self.pct_label,
            self.bar_canvas,
            self.bot_row,
            self.status_label,
            self.meta_label,
            self.palette_frame,
        ]
        for w in widgets:
            w.configure(bg=bg)
        for child in self.palette_frame.winfo_children():
            if isinstance(child, tk.Canvas):
                child.configure(bg=bg)
            elif isinstance(child, tk.Label) and child.cget("text") != "+":
                child.configure(bg=bg)

    def _start_rename(self, _event=None) -> None:
        if self._editing or not self._ctrl:
            return
        self._editing = True
        self.name_label.pack_forget()
        self.edit_hint.pack_forget()

        entry_bg = "#14161C"
        self.name_entry = tk.Entry(
            self.name_frame,
            font=("Segoe UI Semibold", 10),
            fg=TEXT_PRIMARY,
            bg=entry_bg,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=COLOR_BLUE,
            highlightcolor=COLOR_BLUE,
            width=16,
        )
        self.name_entry.insert(0, self._ctrl.name)
        self.name_entry.select_range(0, "end")
        self.name_entry.pack(side="left", ipady=1)
        self.name_entry.focus_set()

        self.name_entry.bind("<Return>", self._commit_rename)
        self.name_entry.bind("<Escape>", self._cancel_rename)
        self.name_entry.bind("<FocusOut>", self._commit_rename)

    def _commit_rename(self, _event=None) -> None:
        if not self._editing or not self.name_entry or not self._ctrl:
            return
        new_name = self.name_entry.get().strip()
        slot = self._ctrl.slot
        self._teardown_entry()
        if new_name and new_name != self._ctrl.name:
            rename_controller_slot(slot, new_name)
            self._ctrl.name = new_name
            self.name_label.configure(text=new_name)
            if self._on_rename:
                self._on_rename()

    def _cancel_rename(self, _event=None) -> None:
        if not self._editing:
            return
        self._teardown_entry()

    def _teardown_entry(self) -> None:
        self._editing = False
        if self.name_entry is not None:
            self.name_entry.destroy()
            self.name_entry = None
        self.name_label.pack(side="left")
        self.edit_hint.pack(side="left", padx=(2, 0))

    def update_status(self, ctrl: ControllerStatus) -> None:
        self._ctrl = ctrl
        bg = BG_CARD_ON if ctrl.connected else BG_CARD_OFF
        border_col = BORDER_CARD_ON if ctrl.connected else BORDER_CARD_OFF
        self._card_bg = bg
        self._border_col = border_col
        self._set_bg_recursive(bg)

        bar_col = _battery_color(ctrl)
        accent_col = ctrl.accent if ctrl.connected else BORDER_CARD_OFF
        if ctrl.connected and (ctrl.charging or ctrl.fully_charged):
            accent_col = COLOR_GREEN
        self._accent_col = accent_col
        self._draw_card_bg()

        self.icon_label.configure(image=self._resolve_icon(ctrl))
        self._draw_color_dot()

        if not self._editing:
            self.name_label.configure(
                text=ctrl.name,
                fg=TEXT_PRIMARY if ctrl.connected else TEXT_SECONDARY,
            )

        if ctrl.connected:
            if ctrl.battery_percent is not None:
                prefix = "⚡ " if ctrl.charging else ""
                self.pct_label.configure(text=f"{prefix}{ctrl.battery_percent}%", fg=bar_col)
            else:
                self.pct_label.configure(text="...%", fg=TEXT_SECONDARY)

            # Texto de status + conexão
            conn_icon = "Bluetooth" if ctrl.connection == "Bluetooth" else "Cabo USB"
            if ctrl.fully_charged:
                st = f"{conn_icon}  •  ✓ Carga completa"
                st_fg = COLOR_GREEN
            elif ctrl.charging:
                st = f"{conn_icon}  •  Carregando"
                st_fg = COLOR_CYAN
            elif ctrl.charge_error:
                st = f"{conn_icon}  •  Erro de carga"
                st_fg = COLOR_RED
            elif ctrl.battery_percent is not None and ctrl.battery_percent <= 20:
                st = f"{conn_icon}  •  Bateria baixa"
                st_fg = COLOR_RED
            else:
                st = f"{conn_icon}  •  {ctrl.status_text}"
                st_fg = TEXT_SECONDARY

            self.status_label.configure(text=st, fg=st_fg)

            short_id = f"•••{ctrl.serial[-4:]}" if len(ctrl.serial) >= 4 else ""
            self.meta_label.configure(text=short_id, fg=TEXT_MUTED)
        else:
            self.pct_label.configure(text="--%", fg=TEXT_MUTED)
            if ctrl.last_battery_percent is not None:
                sub = f"Desconectado  •  Última leitura: {ctrl.last_battery_percent}%"
            else:
                sub = "Desconectado  •  Ligue pelo botão PS"
            self.status_label.configure(text=sub, fg=TEXT_MUTED)
            short_id = f"•••{ctrl.serial[-4:]}" if len(ctrl.serial) >= 4 else "Aguardando"
            self.meta_label.configure(text=short_id, fg="#494F5E")

        self._draw_bar()

    def _draw_bar(self) -> None:
        c = self.bar_canvas
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 10 or h < 4:
            return

        r = h / 2.0
        # Trilha de fundo
        _rounded_rect(c, 0, 1, w, h - 1, r, fill=TRACK_BG, outline="")

        ctrl = self._ctrl
        if ctrl and ctrl.connected and ctrl.battery_percent is not None:
            pct = max(0, min(100, ctrl.battery_percent))
            fill_col = _battery_color(ctrl)
            fill_w = max(h, (w * pct) / 100.0) if pct > 0 else 0
            if fill_w > 0:
                _rounded_rect(c, 0, 1, fill_w, h - 1, r, fill=fill_col, outline="")
                # Brilho sutil superior dentro da barra
                shine_h = max(2, int((h - 2) * 0.35))
                if fill_w > h:
                    c.create_line(
                        r,
                        2.5,
                        fill_w - r,
                        2.5,
                        fill="#FFFFFF",
                        stipple="gray25",
                        width=1,
                    )

        # Marcadores sutis de 25%, 50%, 75%
        for frac in (0.25, 0.50, 0.75):
            tx = w * frac
            c.create_line(tx, 2, tx, h - 2, fill=BG_CARD_ON, width=1)


class DS4BatteryApp:
    """Janela pop-up principal estilo Windows 11 Flyout."""

    def __init__(self) -> None:
        _enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.title(WINDOW_TITLE)
        self.root.configure(bg=BG_WINDOW)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.0)

        dpi = self.root.winfo_fpixels("1i")
        self.scale = max(1.0, min(dpi / 96.0, 2.0))

        self._dragging = False
        self._drag_x = 0
        self._drag_y = 0
        self._pinned = True
        self._polling = False
        self._closed = False
        self._cards: list[ControllerCard] = []
        self._applied_paths: set[str] = set()
        self._touchpad_watchers: dict[str, threading.Event] = {}

        self._load_icons()
        self._build_ui()
        self._position_bottom_right()

        # Aplica DWM nativo do Win11 e habilita minimizar na Barra de Tarefas
        self.root.update_idletasks()
        self._hwnd = 0
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            self._hwnd = hwnd
            ctypes.windll.user32.SetWindowTextW(hwnd, WINDOW_TITLE)
            _apply_win11_dwm(hwnd)
            _enable_taskbar_minimize(hwnd)
        except Exception:
            pass

        # Atalhos de teclado
        self.root.bind("<Escape>", lambda _e: self.close())
        self.root.bind("<F5>", lambda _e: self.refresh_async())

        # Primeira leitura + animação de entrada
        self._fade_in(0.0)
        self.refresh_async()
        self._schedule_auto_refresh()

    def _load_icons(self) -> None:
        if not (ASSETS_DIR / "ds4_yellow.png").exists():
            import generate_assets
            generate_assets.generate_all()

        self.icons: dict[str, tk.PhotoImage] = {}
        for key, fname in [
            ("blue", "ds4_blue.png"),
            ("purple", "ds4_purple.png"),
            ("cyan", "ds4_cyan.png"),
            ("green", "ds4_green.png"),
            ("pink", "ds4_pink.png"),
            ("red", "ds4_red.png"),
            ("orange", "ds4_orange.png"),
            ("yellow", "ds4_yellow.png"),
            ("white", "ds4_white.png"),
            ("charging", "ds4_charging.png"),
            ("offline", "ds4_offline.png"),
        ]:
            path = ASSETS_DIR / fname
            self.icons[key] = tk.PhotoImage(file=str(path))

        ico_png = ASSETS_DIR / "app_icon.png"
        if ico_png.exists():
            self._app_icon = tk.PhotoImage(file=str(ico_png))
            self.root.iconphoto(True, self._app_icon)

    def _build_ui(self) -> None:
        # Janela principal sem borda quadrada (Win11 DWM aplica cantos arredondados e borda)
        self.main = tk.Frame(self.root, bg=BG_WINDOW, bd=0, highlightthickness=0)
        self.main.pack(fill="both", expand=True)

        pad = int(14 * self.scale)

        # --- Cabeçalho arrastável ---
        self.header = tk.Frame(self.main, bg=BG_HEADER)
        self.header.pack(fill="x", padx=pad, pady=(int(12 * self.scale), int(8 * self.scale)))
        self._bind_drag(self.header)

        # Lado esquerdo do cabeçalho: título
        title_box = tk.Frame(self.header, bg=BG_HEADER)
        title_box.pack(side="left")
        self._bind_drag(title_box)

        self.title_lbl = tk.Label(
            title_box,
            text="Controles DualShock 4",
            font=("Segoe UI Semibold", 11),
            fg=TEXT_PRIMARY,
            bg=BG_HEADER,
        )
        self.title_lbl.pack(side="left")
        self._bind_drag(self.title_lbl)

        # Lado direito do cabeçalho: desligar todos + badge contagem + fechar
        actions = tk.Frame(self.header, bg=BG_HEADER)
        actions.pack(side="right")

        self.power_all_btn = tk.Canvas(
            actions,
            width=int(72 * self.scale),
            height=int(22 * self.scale),
            bg=BG_HEADER,
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self._power_all_hover = False
        self._power_all_busy = False
        self._draw_power_all_btn()
        self.power_all_btn.bind("<Button-1>", lambda _e: self._on_power_off_all())
        self.power_all_btn.bind("<Enter>", lambda _e: self._set_power_all_hover(True))
        self.power_all_btn.bind("<Leave>", lambda _e: self._set_power_all_hover(False))

        self.count_badge = tk.Canvas(
            actions,
            width=int(96 * self.scale),
            height=int(22 * self.scale),
            bg=BG_HEADER,
            bd=0,
            highlightthickness=0,
        )
        self._draw_count_badge("Verificando...", TEXT_SECONDARY, "#262933")
        self.count_badge.pack(side="left", padx=(0, 6))

        self.min_btn = self._make_icon_btn(
            actions, "—", self.minimize, "Minimizar para a barra de tarefas"
        )
        self.min_btn.pack(side="left", padx=(0, 2))

        self.close_btn = self._make_icon_btn(
            actions, "✕", self.close, "Fechar (Esc)", hover_bg="#7F1D1D", hover_fg="#FCA5A5"
        )
        self.close_btn.pack(side="left")

        # Divisor sutil
        tk.Frame(self.main, bg="#252832", height=1).pack(fill="x", padx=pad)

        # --- Container dos cards ---
        self.cards_frame = tk.Frame(self.main, bg=BG_WINDOW)
        self.cards_frame.pack(fill="both", expand=True, padx=pad, pady=(int(10 * self.scale), int(6 * self.scale)))

        # Inicializa 2 cards (Controle 1 e Controle 2)
        self._ensure_card_count(2)

        # --- Rodapé ---
        self.footer = tk.Frame(self.main, bg=BG_WINDOW)
        self.footer.pack(fill="x", padx=pad, pady=(int(4 * self.scale), int(10 * self.scale)))
        self._bind_drag(self.footer)

        self.footer_left = tk.Label(
            self.footer,
            text="Lendo controles conectados...",
            font=("Segoe UI", 8),
            fg=TEXT_MUTED,
            bg=BG_WINDOW,
        )
        self.footer_left.pack(side="left")
        self._bind_drag(self.footer_left)

        self.footer_right = tk.Label(
            self.footer,
            text="Clique no nome p/ renomear • Esc",
            font=("Segoe UI", 8),
            fg="#525866",
            bg=BG_WINDOW,
        )
        self.footer_right.pack(side="right")
        self._bind_drag(self.footer_right)

    def _make_icon_btn(
        self,
        parent: tk.Widget,
        symbol: str,
        command,
        _tooltip: str,
        hover_bg: str = "#2E313D",
        hover_fg: str = TEXT_PRIMARY,
    ) -> tk.Label:
        btn = tk.Label(
            parent,
            text=symbol,
            font=("Segoe UI", 10),
            fg=TEXT_SECONDARY,
            bg=BG_HEADER,
            width=3,
            pady=1,
            cursor="hand2",
        )
        btn.bind("<Button-1>", lambda _e: command())
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover_bg, fg=hover_fg))
        btn.bind("<Leave>", lambda _e: btn.configure(bg=BG_HEADER, fg=TEXT_SECONDARY))
        return btn

    def _bind_drag(self, widget: tk.Widget) -> None:
        widget.bind("<ButtonPress-1>", self._on_drag_start)
        widget.bind("<B1-Motion>", self._on_drag_move)
        widget.bind("<ButtonRelease-1>", self._on_drag_end)

    def _on_drag_start(self, event) -> None:
        self._dragging = True
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _on_drag_move(self, event) -> None:
        if not self._dragging:
            return
        x = event.x_root - self._drag_x
        y = event.y_root - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    def _on_drag_end(self, _event) -> None:
        self._dragging = False

    def _draw_count_badge(self, text: str, fg: str, bg: str) -> None:
        c = self.count_badge
        c.delete("all")
        w = max(int(96 * self.scale), len(text) * int(6.2 * self.scale) + int(16 * self.scale))
        h = int(22 * self.scale)
        c.configure(width=w, height=h)
        _rounded_rect(c, 0, 0, w, h, 4 * self.scale, fill=bg, outline="")
        c.create_text(
            w / 2.0,
            h / 2.0,
            text=text,
            fill=fg,
            font=("Segoe UI Semibold", 8),
        )

    def _draw_power_all_btn(self) -> None:
        c = self.power_all_btn
        c.delete("all")
        w = int(72 * self.scale)
        h = int(22 * self.scale)
        c.configure(width=w, height=h)
        if self._power_all_busy:
            bg, fg, txt = "#262933", TEXT_SECONDARY, "Desligando..."
        elif self._power_all_hover:
            bg, fg, txt = "#45222C", "#FCA5A5", "⏻ Desligar"
        else:
            bg, fg, txt = "#2D1F26", "#F87171", "⏻ Desligar"
        _rounded_rect(c, 0, 0, w, h, 4 * self.scale, fill=bg, outline="")
        c.create_text(
            w / 2.0,
            h / 2.0,
            text=txt,
            fill=fg,
            font=("Segoe UI Semibold", 8),
        )

    def _set_power_all_hover(self, hovering: bool) -> None:
        self._power_all_hover = hovering
        self._draw_power_all_btn()

    def _ensure_card_count(self, count: int) -> None:
        while len(self._cards) < count:
            card = ControllerCard(
                self.cards_frame,
                self.icons,
                on_rename=self.refresh_async,
                on_color_change=self._on_color_change,
                on_toggle_palette=self._resize_height_keep_bottom,
                scale=self.scale,
            )
            pad_top = 0 if len(self._cards) == 0 else int(9 * self.scale)
            card.pack(fill="x", pady=(pad_top, 0))
            self._cards.append(card)
        while len(self._cards) > count:
            card = self._cards.pop()
            card.destroy()

    def _on_color_change(self, ctrl: ControllerStatus, hex_color: str) -> None:
        set_slot_color(ctrl.slot, hex_color)
        if ctrl.connected and ctrl.path:
            self._apply_lightbar_async(ctrl, hex_color)

    def _apply_lightbar_async(self, ctrl: ControllerStatus, hex_color: str) -> None:
        path = ctrl.path
        conn = ctrl.connection
        vid = ctrl.vid
        pid = ctrl.pid

        def worker() -> None:
            set_controller_lightbar(path, conn, hex_color, vid=vid, pid=pid)

        threading.Thread(target=worker, daemon=True).start()

    def _on_power_off_all(self) -> None:
        if self._power_all_busy:
            return
        targets = [
            card._ctrl
            for card in self._cards
            if card._ctrl and card._ctrl.connected and card._ctrl.connection == "Bluetooth" and card._ctrl.serial
        ]
        if not targets:
            return
        self._power_all_busy = True
        self._draw_power_all_btn()
        serials = [c.serial for c in targets]

        def worker() -> None:
            ok_count = 0
            for serial in serials:
                ok, _msg = disconnect_bluetooth_controller(serial)
                if ok:
                    ok_count += 1
            if not self._closed:
                self.root.after(0, lambda: self._after_power_off_all(ok_count, len(serials)))

        threading.Thread(target=worker, daemon=True).start()

    def _after_power_off_all(self, ok_count: int, total: int) -> None:
        if self._closed:
            return
        self._power_all_busy = False
        self._draw_power_all_btn()
        if ok_count > 0:
            self.footer_left.configure(
                text=f"Desligando {ok_count} controle{'s' if ok_count != 1 else ''}..."
            )
            self.root.after(700, self.refresh_async)
        else:
            self.footer_left.configure(text=f"Não foi possível desligar ({total})")
            self.refresh_async()

    def _position_bottom_right(self) -> None:
        self.root.update_idletasks()
        win_w = int(436 * self.scale)
        req_h = self.root.winfo_reqheight()
        win_h = max(req_h, int(290 * self.scale))

        left, top, right, bottom = _get_work_area()
        margin = int(14 * self.scale)
        x = right - win_w - margin
        y = bottom - win_h - margin
        self.root.geometry(f"{win_w}x{win_h}+{x}+{y}")

    def _resize_height_keep_bottom(self) -> None:
        self.root.update_idletasks()
        cur_w = self.root.winfo_width()
        cur_h = self.root.winfo_height()
        req_h = self.root.winfo_reqheight()
        if abs(req_h - cur_h) > 4:
            x = self.root.winfo_x()
            y = self.root.winfo_y() + (cur_h - req_h)
            self.root.geometry(f"{cur_w}x{req_h}+{x}+{max(10, y)}")

    def _fade_in(self, alpha: float) -> None:
        if self._closed:
            return
        nxt = min(0.985, alpha + 0.14)
        self.root.attributes("-alpha", nxt)
        if nxt < 0.985:
            self.root.after(14, lambda: self._fade_in(nxt))

    def refresh_async(self) -> None:
        if self._polling or self._closed:
            return
        self._polling = True

        def worker() -> None:
            try:
                slots = get_controller_slots(min_slots=2)
            except Exception:
                slots = []
            if not self._closed:
                self.root.after(0, lambda: self._apply_slots(slots))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_slots(self, slots: list[ControllerStatus]) -> None:
        self._polling = False
        if self._closed:
            return

        if not slots:
            slots = [
                ControllerStatus(slot=1, name="Controle 1", connected=False, accent=COLOR_BLUE),
                ControllerStatus(slot=2, name="Controle 2", connected=False, accent=COLOR_PURPLE),
            ]

        self._ensure_card_count(len(slots))
        connected_count = 0
        bt_count = 0
        current_paths: set[str] = set()
        for card, ctrl in zip(self._cards, slots):
            card.update_status(ctrl)
            if ctrl.connected:
                connected_count += 1
                if ctrl.connection == "Bluetooth" and ctrl.serial:
                    bt_count += 1
                if ctrl.path:
                    current_paths.add(ctrl.path)
                    if ctrl.path not in self._applied_paths:
                        self._applied_paths.add(ctrl.path)
                        self._apply_lightbar_async(ctrl, ctrl.accent)
                    if ctrl.path not in self._touchpad_watchers:
                        stop_ev = threading.Event()
                        self._touchpad_watchers[ctrl.path] = stop_ev
                        p, v, pd = ctrl.path, ctrl.vid, ctrl.pid
                        threading.Thread(
                            target=watch_touchpad_clicks,
                            args=(
                                p,
                                stop_ev,
                                lambda path=p: self.root.after(0, lambda: self._cycle_color_for_path(path))
                                if not self._closed
                                else None,
                                v,
                                pd,
                            ),
                            daemon=True,
                        ).start()
        self._applied_paths.intersection_update(current_paths)
        for stale_path in list(self._touchpad_watchers):
            if stale_path not in current_paths:
                self._touchpad_watchers.pop(stale_path).set()

        if bt_count > 0:
            self.power_all_btn.pack(side="left", before=self.count_badge, padx=(0, 6))
        else:
            self.power_all_btn.pack_forget()

        if connected_count == 0:
            self._draw_count_badge("○ Nenhum conectado", TEXT_MUTED, "#252730")
        elif connected_count == 1:
            self._draw_count_badge("● 1 conectado", COLOR_GREEN, "#143228")
        else:
            self._draw_count_badge(f"● {connected_count} conectados", COLOR_GREEN, "#143228")

        now_str = datetime.now().strftime("%H:%M:%S")
        self.footer_left.configure(text=f"Atualizado às {now_str} • Auto (3s)")
        self._resize_height_keep_bottom()

    def _schedule_auto_refresh(self) -> None:
        if self._closed:
            return
        self.root.after(3000, self._auto_tick)

    def _auto_tick(self) -> None:
        if self._closed:
            return
        self.refresh_async()
        self._schedule_auto_refresh()

    def _cycle_color_for_path(self, path: str) -> None:
        if self._closed:
            return
        preset_hexes = [h.upper() for _, h in LIGHTBAR_PRESETS]
        for card in self._cards:
            ctrl = card._ctrl
            if ctrl and ctrl.connected and ctrl.path == path:
                cur = ctrl.accent.upper()
                if cur in ("#0044FF", "#3B82F6"):
                    cur = "#0000FF"
                try:
                    idx = preset_hexes.index(cur)
                    nxt = preset_hexes[(idx + 1) % len(preset_hexes)]
                except ValueError:
                    nxt = preset_hexes[0]
                card._pick_color(nxt)
                break

    def minimize(self) -> None:
        """Minimiza para a barra de tarefas mantendo Touchpad e leitura ativos."""
        try:
            hwnd = self._hwnd or (
                ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            )
            SW_MINIMIZE = 6
            ctypes.windll.user32.ShowWindow(hwnd, SW_MINIMIZE)
        except Exception:
            pass

    def close(self) -> None:
        self._closed = True
        for ev in self._touchpad_watchers.values():
            ev.set()
        self._touchpad_watchers.clear()
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        self.root.mainloop()


def run_cli() -> int:
    """Modo terminal com barras de bateria coloridas."""
    # Habilita ANSI no terminal do Windows
    try:
        h = ctypes.windll.kernel32.GetStdHandle(-11)
        mode = wintypes.DWORD()
        if ctypes.windll.kernel32.GetConsoleMode(h, ctypes.byref(mode)):
            ctypes.windll.kernel32.SetConsoleMode(h, mode.value | 0x0004)
    except Exception:
        pass

    slots = get_controller_slots(min_slots=2)
    connected = sum(1 for c in slots if c.connected)

    BOLD = "\033[1m"
    DIM = "\033[2m"
    RESET = "\033[0m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    CYAN = "\033[96m"
    BLUE = "\033[94m"

    print(f"\n  {BOLD}{BLUE}🎮 Controles DualShock 4{RESET}  {DIM}({connected} conectado{'s' if connected != 1 else ''}){RESET}")
    print(f"  {DIM}{'─' * 48}{RESET}")
    for c in slots:
        if c.connected:
            pct = c.battery_percent
            if pct is None:
                bar = f"{DIM}[{'?' * 12}]{RESET}"
                pct_str = f"{DIM} ??%{RESET}"
            else:
                filled = round(pct / 100 * 12)
                col = CYAN if c.charging else (GREEN if pct >= 50 else YELLOW if pct >= 25 else RED)
                bar = f"{col}[{'█' * filled}{'░' * (12 - filled)}]{RESET}"
                bolt = "⚡" if c.charging else " "
                pct_str = f"{BOLD}{col}{bolt}{pct:>3}%{RESET}"
            extra = f"{c.connection} • {c.status_text}"
            print(f"  {BOLD}{c.name:<14}{RESET} {bar} {pct_str}  {DIM}{extra}{RESET}")
        else:
            bar = f"{DIM}[{'·' * 12}]{RESET}"
            last = f" (Última: {c.last_battery_percent}%)" if c.last_battery_percent is not None else ""
            print(f"  {DIM}{c.name:<14} {bar}  --%  Desconectado{last}{RESET}")
    print()
    return 0


def _resolve_color_arg(val: str) -> Optional[str]:
    v = val.strip().lower()
    for name, hex_col in LIGHTBAR_PRESETS:
        if v == name.lower():
            return hex_col
    h = v.lstrip("#")
    if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
        return "#" + h.upper()
    return None


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="controles",
        description="Monitor de bateria para controles DualShock 4 (PS4)",
    )
    parser.add_argument(
        "--cli",
        "-c",
        action="store_true",
        help="Exibe o nível de bateria diretamente no terminal",
    )
    parser.add_argument(
        "--cor",
        "--color",
        nargs=2,
        metavar=("CONTROLE", "COR"),
        help="Define a cor do LED de um controle (ex: --cor 1 azul ou --cor 2 #EF4444)",
    )
    parser.add_argument(
        "--desligar",
        "--off",
        metavar="CONTROLE",
        help="Desconecta/desliga um controle Bluetooth (ex: --desligar 1 ou --desligar todos)",
    )
    args = parser.parse_args()

    if args.desligar:
        alvo = args.desligar.strip().lower()
        slots = get_controller_slots(min_slots=2)
        if alvo in ("todos", "all", "*"):
            targets = [c for c in slots if c.connected and c.connection == "Bluetooth"]
        else:
            try:
                slot_num = int(alvo)
            except ValueError:
                print(f"Controle inválido: {args.desligar}. Use 1, 2 ou 'todos'.")
                return 1
            targets = [c for c in slots if c.slot == slot_num]
        if not targets:
            print("Nenhum controle Bluetooth conectado encontrado.")
            return 0
        for c in targets:
            if not c.connected:
                print(f"{c.name}: já está desconectado.")
            elif c.connection != "Bluetooth":
                print(f"{c.name}: conectado via USB (desconecte o cabo para desligar).")
            else:
                ok, msg = disconnect_bluetooth_controller(c.serial)
                print(f"{c.name}: {msg}")
        return 0

    if args.cor:
        slot_str, color_str = args.cor
        try:
            slot_num = int(slot_str)
        except ValueError:
            print(f"Slot inválido: {slot_str}. Use 1, 2, etc.")
            return 1
        hex_col = _resolve_color_arg(color_str)
        if not hex_col:
            nomes = ", ".join(n.lower() for n, _ in LIGHTBAR_PRESETS)
            print(f"Cor inválida: {color_str}. Use um hex (#FF0000) ou: {nomes}")
            return 1
        set_slot_color(slot_num, hex_col)
        slots = get_controller_slots(min_slots=max(2, slot_num))
        target = next((c for c in slots if c.slot == slot_num), None)
        if target and target.connected and target.path:
            ok = set_controller_lightbar(
                target.path, target.connection, hex_col, vid=target.vid, pid=target.pid
            )
            estado = "aplicada no controle" if ok else "salva (controle não respondeu ao LED)"
        else:
            estado = "salva (será aplicada quando o controle conectar)"
        print(f"Cor {hex_col} {estado} para Controle {slot_num}.")
        return 0

    if args.cli:
        return run_cli()

    if _focus_existing_window():
        return 0

    app = DS4BatteryApp()
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
