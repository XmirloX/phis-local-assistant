# -*- coding: utf-8 -*-
"""Finestra desktop di Phis basata su CustomTkinter."""
from __future__ import annotations

import codecs
import json
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

import config
from ui_animations import MicIndicator, Scheduler, lerp, lerp_color

BG = "#0B0B1A"
SIDEBAR = "#0E0D22"
PANEL = "#191A36"
PANEL_ALT = "#12132A"
TEXT = "#F5F3FF"
MUTED = "#C0BDD8"
ACCENT = "#7545F5"
ACCENT_LIGHT = "#A98AFF"
BLUE = "#78A8FF"
GREEN = "#20DF75"
AMBER = "#F4B860"
RED = "#FF7480"
BORDER = "#302D50"


class PhisLauncher(ctk.CTk):
    """Launcher desktop e pannello di controllo dell'assistente locale."""

    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__()
        self.title(f"{config.ASSISTANT_NAME} · Assistente locale")
        icon_path = config.ROOT / "assets" / "phis_icon.ico"
        if icon_path.is_file():
            try:
                self.iconbitmap(str(icon_path))
            except Exception:
                pass
        self.configure(fg_color=BG)
        try:
            scale = float(self._get_window_scaling())
        except Exception:
            scale = max(1.0, float(self.tk.call("tk", "scaling")) * 0.75)
        screen_width = max(640, int(self.winfo_screenwidth() / scale))
        screen_height = max(420, int(self.winfo_screenheight() / scale))
        width = min(1200, max(620, int(screen_width * 0.92)))
        height = min(860, max(390, int(screen_height * 0.92)))
        self.geometry(f"{width}x{height}")
        self.minsize(min(width, max(620, int(screen_width * 0.72))),
                     min(height, max(440, int(screen_height * 0.76))))

        self.python = config.ROOT / ".venv" / "Scripts" / "python.exe"
        self.main_script = config.ROOT / "main.py"
        self.log_path = config.LOG_DIR / "phis.log"
        self.functions_path = config.ROOT / "FUNZIONI_PROGETTO.md"
        self.process: subprocess.Popen[bytes] | None = None
        self._log_position = 0
        self._pending_log_text = ""
        self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._started_at: float | None = None
        self._stop_deadline: float | None = None
        self._ready = False
        self._whisper_state = "in attesa"
        self._piper_state = "in attesa"
        self._ollama_state = "in attesa"
        self._last_asr = self._last_ollama = self._last_tts = self._last_turn = "—"
        self._status_color = MUTED
        self._reduce_motion = bool(config.USER_SETTINGS.get("reduce_motion", False))
        self._scheduler = Scheduler(self)
        self._scheduler.frame_callback = self._anim_frame
        self._pill_top: float | None = None
        self._pill_h = 0.0
        self._stop_requested = False
        self._closing = False
        self._mic_test_running = False
        self._calibration_running = False
        self._calibration_window: ctk.CTkToplevel | None = None
        self._calibration_snapshot: dict[str, object] | None = None
        self._calibration_noise = None
        self._calibration_result: dict[str, object] | None = None
        self._audio_device_keys: dict[str, str] = {}
        self._saved_audio_device_key = str(config.USER_SETTINGS["audio_device"])
        self._assistant_stream_open = False
        self._assistant_stream_content = ""
        self._assistant_stream_row: ctk.CTkFrame | None = None
        self._assistant_stream_label: ctk.CTkLabel | None = None
        self._chat_only_next_start = False
        self._chat_session = False
        self._chat_rows: list[ctk.CTkFrame] = []
        self._empty_conversation: ctk.CTkFrame | None = None
        self._ui_queue: queue.Queue = queue.Queue()
        self.ollama_model_var = tk.StringVar(
            value=str(config.USER_SETTINGS.get("ollama_model") or config.DEFAULT_OLLAMA_MODEL))
        self._ollama_combos: list[ctk.CTkComboBox] = []

        self._build_interface()
        self._purge_stale_chat_inbox()
        self._load_recent_log()
        self.protocol("WM_DELETE_WINDOW", self.close_window)
        self.bind("<Map>", lambda _event: self._scheduler.ensure())
        self.bind("<Unmap>", lambda _event: self._on_unmap())
        self.after(300, self._poll_process)
        self.bind_all("<MouseWheel>", self._on_chat_mousewheel, add=True)

    def _label(self, parent, text: str, *, size: int = 12, color: str = MUTED,
               bold: bool = False, **kwargs):
        return ctk.CTkLabel(
            parent, text=text, text_color=color,
            font=ctk.CTkFont("Segoe UI", size, "bold" if bold else "normal"), **kwargs)

    def _button(self, parent, text: str, command, *, primary: bool = False,
                variant: str | None = None, width: int | None = None, height: int | None = None):
        kind = variant or ("primary" if primary else "secondary")
        styles = {
            "primary": {
                "fg_color": ACCENT,
                "hover_color": "#8960FA",
                "text_color": "#FFFFFF",
                "text_color_disabled": "#B8AFE0",
                "border_width": 0,
                "border_color": ACCENT,
                "height": height or 40,
                "font": ctk.CTkFont("Segoe UI", 13, "bold"),
            },
            "secondary": {
                "fg_color": "#242446",
                "hover_color": "#34315C",
                "text_color": TEXT,
                "text_color_disabled": "#77739A",
                "border_width": 1,
                "border_color": "#433E70",
                "height": height or 40,
                "font": ctk.CTkFont("Segoe UI", 13, "bold"),
            },
            "quiet": {
                "fg_color": "#161730",
                "hover_color": "#242446",
                "text_color": "#DCD8F4",
                "text_color_disabled": "#6C688D",
                "border_width": 1,
                "border_color": BORDER,
                "height": height or 36,
                "font": ctk.CTkFont("Segoe UI", 12, "bold"),
            },
        }[kind]
        return ctk.CTkButton(
            parent, text=text, command=command, width=width or 0,
            corner_radius=14, border_spacing=10, **styles)

    def _logical_width(self, widget, physical_width: int) -> int:
        try:
            scale = float(widget._get_widget_scaling())
        except Exception:
            try:
                scale = float(self._get_window_scaling())
            except Exception:
                scale = 1.0
        return max(1, int(physical_width / max(scale, 0.5)))

    def _build_interface(self) -> None:
        shell = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        shell.pack(fill="both", expand=True)
        shell.grid_rowconfigure(0, weight=1)
        shell.grid_columnconfigure(0, weight=0)
        shell.grid_columnconfigure(1, weight=1)

        sidebar = ctk.CTkFrame(shell, fg_color=SIDEBAR, width=190, corner_radius=0,
                               border_width=1, border_color=BORDER)
        sidebar.grid(row=0, column=0, sticky="ns")
        sidebar.grid_propagate(False)
        logo = ctk.CTkFrame(sidebar, fg_color=ACCENT, width=52, height=52, corner_radius=26)
        logo.pack(pady=(20, 22))
        logo.pack_propagate(False)
        self._label(logo, config.ASSISTANT_NAME[:1].upper(), size=24, color="#FFFFFF", bold=True).place(
            relx=0.5, rely=0.49, anchor="center")
        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        for key, label in (("home", "⌂  Home"), ("settings", "⚙  Impostazioni"), ("info", "ⓘ  Info")):
            button = ctk.CTkButton(
                sidebar, text=label, command=lambda name=key: self._show_page(name),
                width=174, height=42, corner_radius=11, anchor="w", border_spacing=12,
                fg_color=SIDEBAR, hover_color="#241844", text_color=MUTED,
                font=ctk.CTkFont("Segoe UI", 13, "bold"), hover=False)
            button.pack(fill="x", padx=8, pady=4)
            self.nav_buttons[key] = button
            self._bind_hover_lerp(
                button,
                base_colors=lambda key=key: (
                    ("#241844", TEXT) if self._active_page == key else (SIDEBAR, MUTED)),
                hover_colors=lambda: ("#2B2358", "#FFFFFF"))
        self._label(sidebar, "PHIS LOCAL", size=11, color="#B5B0D3", bold=True).pack(
            side="bottom", pady=(0, 14))
        utils = ctk.CTkFrame(sidebar, fg_color="transparent")
        utils.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
        for label, command in (("▣  Blocca PC", self.lock_pc),
                               ("⌁  Registro", self.open_log),
                               ("?  Guida", self.open_guide)):
            utility = ctk.CTkButton(
                utils, text=label, command=command, width=174, height=34,
                corner_radius=10, anchor="w", border_spacing=10,
                fg_color=SIDEBAR, hover_color="#241844", text_color=MUTED,
                font=ctk.CTkFont("Segoe UI", 12, "bold"), hover=False)
            utility.pack(fill="x", pady=2)
            self._bind_hover_lerp(
                utility, lambda: (SIDEBAR, MUTED), lambda: ("#241844", "#F0EEFF"))
        self._nav_pill = tk.Canvas(sidebar, width=5, height=40, bg=SIDEBAR,
                                   highlightthickness=0, bd=0)
        self._nav_pill.place(x=3, rely=0, relheight=1)
        self._pill_item = self._nav_pill.create_rectangle(
            0.5, 0, 4.5, 20, fill=ACCENT_LIGHT, outline="")
        sidebar.bind("<Configure>", lambda _event: self._move_nav_pill())

        self.content_area = ctk.CTkFrame(shell, fg_color=BG, corner_radius=0)
        self.content_area.grid(row=0, column=1, sticky="nsew", padx=24, pady=16)
        self.content_area.grid_rowconfigure(0, weight=1)
        self.content_area.grid_columnconfigure(0, weight=1)
        self.home_page = ctk.CTkFrame(self.content_area, fg_color=BG, corner_radius=0)
        self.settings_tab = ctk.CTkFrame(self.content_area, fg_color=BG, corner_radius=0)
        self.info_page = ctk.CTkFrame(self.content_area, fg_color=BG, corner_radius=0)
        for page in (self.home_page, self.settings_tab, self.info_page):
            page.grid(row=0, column=0, sticky="nsew")
        self.home_page.grid_rowconfigure(1, weight=1)
        self.home_page.grid_columnconfigure(0, weight=1)

        self.status_card = ctk.CTkFrame(
            self.home_page, fg_color=PANEL, border_color=BORDER, border_width=1, corner_radius=16)
        self.status_card.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.status_card.grid_columnconfigure(1, weight=1)
        self._status_accent = ctk.CTkFrame(
            self.status_card, fg_color=MUTED, width=4, corner_radius=2)
        self._status_accent.place(x=0, rely=0.5, anchor="w", relheight=0.72)
        self.mic_indicator = ctk.CTkFrame(
            self.status_card, fg_color="#211D42", border_color="#42376F",
            border_width=2, width=50, height=50, corner_radius=25)
        self.mic_indicator.grid(row=0, column=0, rowspan=2, padx=(14, 12), pady=8)
        self.mic_indicator.grid_propagate(False)
        self.mic_viz = MicIndicator(self.mic_indicator, size=46, bg="#211D42")
        self.status_title = self._label(self.status_card, "Pronta", size=17, color=TEXT, bold=True)
        self.status_title.grid(row=0, column=1, sticky="sw", pady=(8, 0))
        self.status_detail = self._label(
            self.status_card, "Premi Avvia ascolto per accendere il microfono.",
            size=13, color=MUTED, justify="left", anchor="w", wraplength=580)
        self.status_detail.grid(row=1, column=1, sticky="new", pady=(2, 8))
        actions = ctk.CTkFrame(self.status_card, fg_color="transparent")
        actions.grid(row=0, column=2, rowspan=2, sticky="e", padx=(10, 14))
        self.start_button = self._button(
            actions, "▶  Avvia", self.start_phis, variant="primary", height=40, width=120)
        self.start_button.pack(side="left", padx=(0, 8))
        self.stop_button = self._button(
            actions, "■  Ferma", self.stop_phis, variant="secondary", height=40, width=90)
        self.stop_button.pack(side="left")
        self.stop_button.configure(state="disabled")
        self.start_button.configure(hover=False)
        self.stop_button.configure(hover=False)
        self._bind_hover_lerp(
            self.start_button, lambda: (ACCENT, "#FFFFFF"), lambda: ("#8960FA", "#FFFFFF"))
        self._bind_hover_lerp(
            self.stop_button, lambda: ("#242446", TEXT), lambda: ("#34315C", TEXT))
        audio_info = ctk.CTkFrame(self.status_card, fg_color="transparent")
        audio_info.grid(row=0, column=3, rowspan=2, sticky="e", padx=(10, 14))
        self._label(audio_info, "DISPOSITIVO AUDIO", size=10, color=MUTED, bold=True).pack(anchor="e")
        self.device_status_label = self._label(
            audio_info, "Predefinito Windows", size=12, color=TEXT, justify="right", wraplength=240)
        self.device_status_label.pack(anchor="e", pady=(3, 0))
        self.status_card.bind("<Configure>", self._resize_status_text)

        self.tabs = ctk.CTkFrame(
            self.home_page, fg_color=PANEL_ALT, border_color=BORDER, border_width=1, corner_radius=16)
        self.tabs.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        self.tabs.grid_rowconfigure(1, weight=1)
        self.tabs.grid_columnconfigure(0, weight=1)
        tab_bar = ctk.CTkFrame(self.tabs, fg_color="transparent")
        tab_bar.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 0))
        self.chat_tab = ctk.CTkFrame(self.tabs, fg_color=PANEL_ALT, corner_radius=0)
        self.log_tab = ctk.CTkFrame(self.tabs, fg_color=PANEL_ALT, corner_radius=0)
        for panel in (self.chat_tab, self.log_tab):
            panel.grid(row=1, column=0, sticky="nsew")
        self.home_tab_buttons: dict[str, ctk.CTkButton] = {}
        for key, label in (("chat", "◌  Conversazione"), ("log", "⌁  Registro tecnico")):
            button = ctk.CTkButton(
                tab_bar, text=label, command=lambda name=key: self._show_home_tab(name),
                fg_color=PANEL if key == "chat" else "transparent", hover_color="#242443",
                text_color=TEXT if key == "chat" else MUTED, corner_radius=10, height=34,
                font=ctk.CTkFont("Segoe UI", 12, "bold"))
            button.pack(side="left", padx=(0, 6))
            self.home_tab_buttons[key] = button
        self.mic_switch_var = tk.BooleanVar(value=not config.MIC_LOCK_FILE.exists())
        mic_switch = ctk.CTkSwitch(
            tab_bar, text="Microfono", variable=self.mic_switch_var,
            command=self._on_mic_switch,
            font=ctk.CTkFont("Segoe UI", 12, "bold"), text_color=MUTED,
            progress_color=GREEN, button_color="#FFFFFF",
            button_hover_color="#DCD8F4", fg_color="#302D50", width=110)
        mic_switch.pack(side="right", padx=(0, 4))
        self.chat_tab.grid_rowconfigure(0, weight=1)
        self.chat_tab.grid_columnconfigure(0, weight=1)
        self.chat_view = ctk.CTkScrollableFrame(
            self.chat_tab, fg_color="#0D0D20", corner_radius=12, height=120,
            scrollbar_fg_color="#0D0D20",
            scrollbar_button_color="#4B3E84", scrollbar_button_hover_color=ACCENT_LIGHT)
        self.chat_view.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        self.chat_view.grid_columnconfigure(0, weight=1)
        self.chat_view.bind("<Configure>", self._resize_chat_bubbles)
        self._show_empty_conversation()
        composer = ctk.CTkFrame(self.chat_tab, fg_color="transparent")
        composer.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 10))
        composer.grid_columnconfigure(0, weight=1)
        self.chat_input = ctk.CTkEntry(
            composer, placeholder_text="Scrivi un messaggio per Phis…",
            height=38, corner_radius=12, border_color=BORDER, fg_color="#0D0D20",
            text_color=TEXT, font=ctk.CTkFont("Segoe UI", 13))
        self.chat_input.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.chat_input.bind("<Return>", lambda _event: self.send_chat_message())
        self.chat_model_combo = ctk.CTkComboBox(
            composer, variable=self.ollama_model_var,
            values=[self.ollama_model_var.get()], state="readonly",
            width=150, height=38, corner_radius=19,
            fg_color="#0D0D20", border_color=BORDER,
            button_color=PANEL_ALT, button_hover_color="#34315C",
            dropdown_fg_color=PANEL, dropdown_hover_color="#2B2358",
            dropdown_text_color=TEXT, text_color=TEXT,
            font=ctk.CTkFont("Segoe UI", 12),
            dropdown_font=ctk.CTkFont("Segoe UI", 12),
            command=lambda _value=None: self._on_ollama_model_selected())
        self.chat_model_combo.grid(row=0, column=1, padx=(0, 8))
        self._ollama_combos.append(self.chat_model_combo)
        send_button = self._button(composer, "Invia", self.send_chat_message, variant="primary")
        send_button.configure(width=84, height=38)
        send_button.grid(row=0, column=2)

        self.log_tab.grid_rowconfigure(0, weight=1)
        self.log_tab.grid_columnconfigure(0, weight=1)
        self.log_view = ctk.CTkTextbox(
            self.log_tab, fg_color="#0D0D20", text_color="#E0DCF7", corner_radius=12, height=120,
            border_width=0, wrap="word", font=ctk.CTkFont("Cascadia Mono", 12),
            scrollbar_button_color="#4B3E84", scrollbar_button_hover_color=ACCENT_LIGHT)
        self.log_view.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        self.log_view.configure(state="disabled")

        footer = ctk.CTkFrame(self.home_page, fg_color=BG, corner_radius=0)
        footer.grid(row=2, column=0, sticky="ew")
        footer.grid_columnconfigure(0, weight=1, uniform="footer")
        footer.grid_columnconfigure(1, weight=1, uniform="footer")
        self.footer_left = ctk.CTkLabel(
            footer, text="", fg_color="#171732", text_color="#E5E2F8", corner_radius=9,
            font=ctk.CTkFont("Segoe UI", 11, "bold"), anchor="w", padx=12)
        self.footer_left.grid(row=0, column=0, sticky="ew", padx=(0, 5), pady=(0, 4), ipady=6)
        self.footer_right = ctk.CTkLabel(
            footer, text="", fg_color="#171732", text_color="#E5E2F8", corner_radius=9,
            font=ctk.CTkFont("Segoe UI", 11, "bold"), anchor="e", padx=12)
        self.footer_right.grid(row=0, column=1, sticky="ew", padx=(5, 0), pady=(0, 4), ipady=6)
        self.footer_metrics = ctk.CTkLabel(
            footer, text="", text_color="#C5C0E4", font=ctk.CTkFont("Segoe UI", 11), anchor="e", padx=4)
        self.footer_metrics.grid(row=1, column=0, columnspan=2, sticky="e")

        self._build_settings()
        self._build_info()
        self._show_home_tab("chat")
        self._show_page("home")
        self._refresh_footer()

    def _show_page(self, name: str) -> None:
        pages = {"home": self.home_page, "settings": self.settings_tab, "info": self.info_page}
        if name not in pages:
            return
        self._active_page = name
        pages[name].tkraise()
        for key, button in self.nav_buttons.items():
            active = key == name
            self._scheduler.cancel(f"btn:{id(button)}")
            button._phis_hover = False
            button.configure(fg_color="#241844" if active else SIDEBAR,
                             text_color=TEXT if active else MUTED)
        self._move_nav_pill()

    def _show_home_tab(self, name: str) -> None:
        panels = {"chat": self.chat_tab, "log": self.log_tab}
        if name not in panels:
            return
        panels[name].tkraise()
        for key, button in self.home_tab_buttons.items():
            active = key == name
            button.configure(fg_color=PANEL if active else "transparent",
                             text_color=TEXT if active else MUTED)

    def _resize_status_text(self, event: tk.Event) -> None:
        try:
            logical_w = self._logical_width(self.status_card, event.width)
            self.status_detail.configure(wraplength=max(200, min(620, logical_w - 280)))
        except tk.TclError:
            pass

    def _show_empty_conversation(self) -> None:
        self._empty_conversation = ctk.CTkFrame(self.chat_view, fg_color="transparent", height=0)
        self._empty_conversation.grid(row=0, column=0, sticky="nsew", padx=12, pady=10)
        self._empty_conversation.grid_columnconfigure(0, weight=1)
        self._label(self._empty_conversation, "La conversazione inizierà qui",
                    size=17, color=TEXT, bold=True).grid(row=0, column=0, pady=(0, 2))
        self._label(self._empty_conversation, "Avvia l'ascolto e prova a dire:",
                    size=12, color=MUTED).grid(row=1, column=0, pady=(0, 8))
        for row, example in enumerate(
                ("Phis, apri Google", "Phis, che ora è?", "Phis, apri il Blocco note"), start=2):
            card = ctk.CTkFrame(self._empty_conversation, fg_color=PANEL,
                                border_color=BORDER, border_width=1, corner_radius=12, height=0)
            card.grid(row=row, column=0, sticky="ew", padx=12, pady=3)
            self._label(card, f"•   {example}", size=12, color="#E6E2FA").pack(
                anchor="w", padx=14, pady=6)

    def _chat_wrap_width(self) -> int:
        physical_w = self.chat_view.winfo_width() or 640
        logical_w = self._logical_width(self.chat_view, physical_w)
        return max(180, min(620, int((logical_w - 96) * 0.78)))

    def _add_chat_bubble(self, role: str, text: str, *, timestamp: str | None = None):
        if self._empty_conversation is not None:
            self._empty_conversation.destroy()
            self._empty_conversation = None
        row = ctk.CTkFrame(self.chat_view, fg_color="transparent", height=0)
        row.grid(row=len(self._chat_rows), column=0, sticky="ew", padx=10, pady=5)
        row.grid_columnconfigure(0, weight=1)
        is_user = role == "user"
        bubble_color = "#2B2154" if is_user else (PANEL if role == "assistant" else "#15162E")
        border_color = "#5A4696" if is_user else ("#373462" if role == "assistant" else BORDER)
        bubble = ctk.CTkFrame(
            row, fg_color=bubble_color, border_color=border_color,
            border_width=1, corner_radius=18, height=0)
        bubble.grid(
            row=0, column=0, sticky="e" if is_user else "w",
            padx=(68, 0) if is_user else (0, 68))
        header = "TU" if is_user else (config.ASSISTANT_NAME.upper() if role == "assistant" else "PHIS")
        self._label(bubble, f"{header}  ·  {timestamp or datetime.now().strftime('%H:%M')}",
                    size=10, color="#C9BDFF" if is_user else "#B8B3D8", bold=True).pack(
                        anchor="w", padx=14, pady=(9, 3))
        content = ctk.CTkLabel(
            bubble, text=text.strip(), text_color="#F4F2FC",
            font=ctk.CTkFont("Segoe UI", 13), justify="left", anchor="w",
            wraplength=self._chat_wrap_width())
        content.pack(anchor="w", padx=14, pady=(0, 10))
        row._phis_bubble = bubble
        row._phis_content = content
        self._chat_rows.append(row)
        if len(self._chat_rows) > 80:
            old = self._chat_rows.pop(0)
            old.destroy()
            for row_index, item in enumerate(self._chat_rows):
                item.grid_configure(row=row_index)
        self._scroll_chat_bottom(force=(role == "user"))
        return row, content

    def _chat_canvas(self):
        return getattr(self.chat_view, "_parent_canvas", None)

    def _chat_near_bottom(self) -> bool:
        """True when the viewport is within ~28 px of the latest message."""
        canvas = self._chat_canvas()
        if canvas is None:
            return True
        try:
            bbox = canvas.bbox("all")
            if not bbox:
                return True
            return canvas.canvasy(canvas.winfo_height()) >= bbox[3] - 28
        except tk.TclError:
            return True

    def _chat_contains_widget(self, widget) -> bool:
        canvas = self._chat_canvas()
        node = widget
        while node is not None:
            if node is self.chat_view or node is canvas:
                return True
            node = getattr(node, "master", None)
        return False

    def _on_chat_mousewheel(self, event) -> None:
        """Cancel the smooth auto-scroll when the user scrolls manually."""
        if self._chat_contains_widget(event.widget):
            self._scheduler.cancel("chat_scroll")

    def _scroll_chat_bottom(self, *, smooth: bool = True, force: bool = False) -> None:
        try:
            self.update_idletasks()
            canvas = self._chat_canvas()
            if canvas is None:
                return
            canvas.configure(scrollregion=canvas.bbox("all"))
        except (AttributeError, tk.TclError):
            return
        if not (force or self._chat_near_bottom()):
            return
        if smooth and not self._reduce_motion:
            self._smooth_scroll_chat(canvas)
            return
        try:
            canvas.yview_moveto(1.0)
        except tk.TclError:
            pass

    def _smooth_scroll_chat(self, canvas) -> None:
        try:
            bbox = canvas.bbox("all")
            span = (bbox[3] - bbox[1]) - canvas.winfo_height() if bbox else 0.0
            start = max(0.0, min(1.0, canvas.canvasy(0) / span)) if span > 1 else 1.0
        except tk.TclError:
            start = 0.0
        self._scheduler.tween(
            "chat_scroll", 0.28,
            lambda t: canvas.yview_moveto(start + (1.0 - start) * t),
            done=lambda: canvas.yview_moveto(1.0))

    def _follow_chat_stream(self) -> None:
        """Keep the stream pinned to the bottom without forcing layout."""
        canvas = self._chat_canvas()
        if canvas is None or not self._chat_near_bottom():
            return
        try:
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.yview_moveto(1.0)
        except tk.TclError:
            pass

    def _resize_chat_bubbles(self, _event: tk.Event | None = None) -> None:
        if not hasattr(self, "chat_view"):
            return
        wrap_width = self._chat_wrap_width()
        for row in self._chat_rows:
            try:
                row._phis_content.configure(wraplength=wrap_width)
            except tk.TclError:
                continue

    def _clear_chat(self) -> None:
        self._assistant_stream_open = False
        self._assistant_stream_content = ""
        self._assistant_stream_row = None
        self._assistant_stream_label = None
        for row in self._chat_rows:
            try:
                row.destroy()
            except tk.TclError:
                pass
        self._chat_rows.clear()
        if self._empty_conversation is not None:
            self._empty_conversation.destroy()
            self._empty_conversation = None
        self._scroll_chat_bottom(force=True)

    def _build_info(self) -> None:
        self.info_page.grid_columnconfigure(0, weight=1)
        header = ctk.CTkFrame(self.info_page, fg_color=BG, corner_radius=0)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        self._label(header, "Informazioni", size=24, color=TEXT, bold=True).pack(anchor="w")
        self._label(header, "Phis gira localmente su questo PC.", size=12).pack(anchor="w", pady=(3, 0))
        card = ctk.CTkFrame(self.info_page, fg_color=PANEL, border_color=BORDER,
                            border_width=1, corner_radius=16)
        card.grid(row=1, column=0, sticky="new")
        card.grid_columnconfigure(1, weight=1)
        rows = (
            ("Cartella progetto", str(config.ROOT)),
            ("Account Windows", config.current_windows_user() or "non rilevato"),
            ("Riconoscimento vocale", "Whisper · CPU int8"),
            ("Modello conversazionale", f"Ollama locale · {config.OLLAMA_MODEL_NAME}"),
        )
        for index, (label, value) in enumerate(rows):
            top_pad = 16 if index == 0 else 0
            self._label(card, label.upper(), size=11, color=MUTED, bold=True).grid(
                row=index, column=0, sticky="nw", padx=(18, 18), pady=(top_pad, 12))
            value_label = self._label(card, value, size=13, color=TEXT, justify="left", wraplength=600)
            value_label.grid(row=index, column=1, sticky="ew", padx=(0, 18), pady=(top_pad, 12))
            if label == "Modello conversazionale":
                self._info_model_value = value_label
        actions = ctk.CTkFrame(self.info_page, fg_color=BG, corner_radius=0)
        actions.grid(row=2, column=0, sticky="w", pady=14)
        self._button(actions, "Apri guida", self.open_guide, variant="secondary").pack(side="left")
        self._button(actions, "Apri cartella Phis", self.open_project_folder, variant="quiet").pack(
            side="left", padx=(8, 0))

    def _set_status(self, title: str, detail: str, color: str) -> None:
        self.status_title.configure(text=title, text_color=color)
        self.status_detail.configure(text=detail)
        self._status_color = color
        self.mic_indicator.configure(border_color=color)
        try:
            self._status_accent.configure(fg_color=color)
        except tk.TclError:
            pass
        self._scheduler.ensure()
        self._refresh_footer()

    def _animation_mode(self) -> str | None:
        """Return the visual mode matching the real backend status, or None."""
        if self._reduce_motion:
            return None
        try:
            if self.state() == "iconic" or not self.winfo_viewable():
                return None
        except tk.TclError:
            return None
        title = self.status_title.cget("text")
        if title in {"In ascolto", "Microfono attivo", "Sessione attiva"}:
            return "pulse"
        if title == "Voce rilevata":
            return "wave"
        if title == "Phis sta parlando":
            return "speak"
        if title in {"Avvio in corso", "Richiesta ricevuta", "Attendo conferma",
                     "Azione confermata", "Chiusura in corso"}:
            return "spin"
        return None

    def _on_unmap(self) -> None:
        self._scheduler.stop()
        try:
            self.mic_viz.set_mode("idle")
        except (AttributeError, tk.TclError):
            pass

    def _anim_frame(self, dt: float) -> bool:
        """Frame continuo del microfono: True finché c'è una modalità attiva."""
        mode = self._animation_mode()
        if mode is None:
            try:
                self.mic_viz.set_mode("idle", ACCENT_LIGHT)
            except (AttributeError, tk.TclError):
                pass
            return False
        color = BLUE if mode == "speak" else ACCENT_LIGHT
        try:
            self.mic_viz.set_mode(mode, color)
        except (AttributeError, tk.TclError):
            return False
        return True

    def _move_nav_pill(self, animate: bool = True) -> None:
        """Sposta la pillola attiva della sidebar verso la voce selezionata."""
        button = self.nav_buttons.get(getattr(self, "_active_page", ""))
        try:
            if button is None or not button.winfo_ismapped():
                return
            top = button.winfo_rooty() - self._nav_pill.winfo_rooty()
            height = button.winfo_height()
            pill_h = min(22.0, height * 0.55)
            target_top = top + (height - pill_h) / 2.0
        except tk.TclError:
            return
        if (not animate or self._reduce_motion or self._pill_top is None
                or self.state() == "iconic"):
            self._set_pill(target_top, pill_h)
            return
        start_top, start_h = self._pill_top, self._pill_h

        def update(t: float) -> None:
            self._set_pill(lerp(start_top, target_top, t), lerp(start_h, pill_h, t))

        self._scheduler.tween("nav_pill", 0.28, update)

    def _set_pill(self, top: float, height: float) -> None:
        try:
            self._nav_pill.coords(self._pill_item, 0.5, top, 4.5, top + height)
        except tk.TclError:
            return
        self._pill_top, self._pill_h = top, height

    def _lerp_button_colors(self, button, fg_to: str, text_to: str,
                            duration: float = 0.14) -> None:
        """Transizione fluida fg_color/text_color di un singolo bottone."""
        name = f"btn:{id(button)}"
        self._scheduler.cancel(name)
        try:
            fg_from = button.cget("fg_color")
            text_from = button.cget("text_color")
        except tk.TclError:
            return
        if not isinstance(fg_from, str) or not isinstance(text_from, str):
            return

        def update(t: float) -> None:
            button.configure(
                fg_color=lerp_color(fg_from, fg_to, t),
                text_color=lerp_color(text_from, text_to, t))

        def done() -> None:
            try:
                button.configure(fg_color=fg_to, text_color=text_to)
            except tk.TclError:
                pass

        self._scheduler.tween(name, duration, update, done=done)

    def _bind_hover_lerp(self, button, base_colors, hover_colors,
                         duration: float = 0.14) -> None:
        """Hover personalizzato: disattiva l'hover istantaneo di CTk e lo
        sostituisce con una transizione di colore interpolata."""

        def enter(_event: tk.Event) -> None:
            # _mouse_inside è richiesto da CTkButton._on_release per il click
            button._mouse_inside = True
            if getattr(button, "_phis_hover", False):
                return
            if str(button.cget("state")) == "disabled":
                return
            button._phis_hover = True
            fg, text = hover_colors()
            self._lerp_button_colors(button, fg, text, duration)

        def leave(_event: tk.Event) -> None:
            button._mouse_inside = False
            if not getattr(button, "_phis_hover", False):
                return
            button._phis_hover = False
            if str(button.cget("state")) == "disabled":
                return
            fg, text = base_colors()
            self._lerp_button_colors(button, fg, text, duration)

        for target in (getattr(button, "_canvas", None),
                       getattr(button, "_text_label", None),
                       getattr(button, "_image_label", None)):
            if target is not None:
                target.bind("<Enter>", enter)
                target.bind("<Leave>", leave)

    def _refresh_footer(self) -> None:
        if not hasattr(self, "footer_left"):
            return
        minutes = max(1, int(config.USER_SETTINGS["followup_seconds"]) // 60)
        running = bool(self.process and self.process.poll() is None)
        mic_state = "ATTIVO" if self._ready else ("AVVIO" if running else "SPENTO")
        self.footer_left.configure(
            text=f"MIC {mic_state} · SESSIONE {minutes} MIN · CONFERME ATTIVE")
        self.footer_right.configure(
            text=f"WHISPER CPU {self._whisper_state.upper()} · OLLAMA {self._ollama_state.upper()}")
        metrics = []
        if self._last_asr != "—":
            metrics.append(f"ASR {self._last_asr}s")
        if self._last_ollama != "—":
            metrics.append(f"Ollama {self._last_ollama}s")
        if self._last_tts != "—":
            metrics.append(f"Piper {self._last_tts}s")
        if self._last_turn != "—":
            metrics.append(f"turno {self._last_turn}s")
        self.footer_metrics.configure(
            text="ULTIMI TEMPI  ·  " + "   |   ".join(metrics) if metrics else "")

    def _build_settings(self) -> None:
        self.settings_tab.grid_rowconfigure(0, weight=1)
        self.settings_tab.grid_columnconfigure(0, weight=1)
        self.settings_scroll = ctk.CTkScrollableFrame(
            self.settings_tab, fg_color=PANEL_ALT, corner_radius=16,
            scrollbar_fg_color=PANEL_ALT,
            scrollbar_button_color="#4B3E84", scrollbar_button_hover_color=ACCENT_LIGHT)
        self.settings_scroll.grid(row=0, column=0, sticky="nsew")
        panel = self.settings_scroll
        panel.grid_columnconfigure(0, weight=1)

        self._label(panel, "Impostazioni", size=24, color=TEXT, bold=True).grid(
            row=0, column=0, sticky="w", padx=20, pady=(16, 2))
        self._label(panel, "Microfono, ascolto e comportamento dell'assistente.",
                    size=12, color=MUTED).grid(row=1, column=0, sticky="w", padx=20, pady=(0, 14))

        current = config.USER_SETTINGS
        self.audio_device_var = tk.StringVar()
        self.input_gain_var = tk.DoubleVar(value=float(current["input_gain"]))
        self.vad_threshold_var = tk.DoubleVar(value=float(current["vad_threshold"]))

        mic_card = ctk.CTkFrame(panel, fg_color=PANEL, border_color=BORDER, border_width=1, corner_radius=16)
        mic_card.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 12))
        mic_card.grid_columnconfigure(1, weight=1)
        self._label(mic_card, "MICROFONO", size=12, color=ACCENT_LIGHT, bold=True).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=17, pady=(14, 7))
        self._label(mic_card, "Dispositivo di ingresso", size=13, color="#E4E1F4").grid(
            row=1, column=0, sticky="w", padx=(17, 12), pady=6)
        device_controls = ctk.CTkFrame(mic_card, fg_color="transparent")
        device_controls.grid(row=1, column=1, sticky="ew", padx=(0, 15), pady=6)
        device_controls.grid_columnconfigure(0, weight=1)
        self.audio_device_combo = ctk.CTkComboBox(
            device_controls, variable=self.audio_device_var, values=["Predefinito Windows"],
            state="readonly", height=36, corner_radius=10, border_color=BORDER,
            fg_color=PANEL_ALT, button_color="#39345E", button_hover_color="#50447D",
            dropdown_fg_color=PANEL, dropdown_hover_color="#302B4B",
            dropdown_text_color=TEXT, text_color=TEXT,
            font=ctk.CTkFont("Segoe UI", 12), dropdown_font=ctk.CTkFont("Segoe UI", 12),
            command=lambda _value: self._audio_device_selected())
        self.audio_device_combo.grid(row=0, column=0, sticky="ew")
        self._button(device_controls, "Aggiorna elenco", self.refresh_audio_devices, variant="quiet").grid(
            row=0, column=1, padx=(8, 0))

        self._label(mic_card, "Calibrazione guidata", size=13, color="#E4E1F4").grid(
            row=2, column=0, sticky="w", padx=(17, 12), pady=6)
        calibration_controls = ctk.CTkFrame(mic_card, fg_color="transparent")
        calibration_controls.grid(row=2, column=1, sticky="ew", padx=(0, 15), pady=6)
        self.calibrate_button = self._button(
            calibration_controls, "◉  Calibra microfono", self.calibrate_microphone, variant="primary")
        self.calibrate_button.pack(side="left")
        self.mic_test_button = self._button(
            calibration_controls, "Test livello · 2 s", self.test_microphone, variant="secondary")
        self.mic_test_button.pack(side="left", padx=(8, 0))
        self.audio_test_status = self._label(
            mic_card, "La calibrazione registra rumore e voce solo in memoria.",
            size=12, color=MUTED, justify="left", anchor="w", wraplength=760)
        self.audio_test_status.grid(row=3, column=0, columnspan=2, sticky="ew",
                                    padx=17, pady=(2, 12))

        self._label(mic_card, "Guadagno ingresso", size=13, color="#E4E1F4").grid(
            row=4, column=0, sticky="w", padx=(17, 12), pady=6)
        gain_controls = ctk.CTkFrame(mic_card, fg_color="transparent")
        gain_controls.grid(row=4, column=1, sticky="ew", padx=(0, 15), pady=5)
        gain_controls.grid_columnconfigure(0, weight=1)
        self.gain_slider = ctk.CTkSlider(
            gain_controls, from_=0.50, to=3.00, number_of_steps=50,
            progress_color=ACCENT, button_color=ACCENT_LIGHT, button_hover_color="#B296FF",
            fg_color="#34304C", command=self._on_input_gain_slider)
        self.gain_slider.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.gain_slider.set(float(current["input_gain"]))
        self.input_gain_value = self._label(gain_controls, "", size=13, color=TEXT, bold=True, width=62)
        self.input_gain_value.grid(row=0, column=1, sticky="e")
        self._label(gain_controls, "0,50×  ·  attenua", size=11).grid(row=1, column=0, sticky="w", pady=(3, 0))
        self._label(gain_controls, "3,00×  ·  amplifica", size=11).grid(row=1, column=0, sticky="e", pady=(3, 0))

        self._label(mic_card, "Sensibilità VAD", size=13, color="#E4E1F4").grid(
            row=5, column=0, sticky="w", padx=(17, 12), pady=6)
        vad_controls = ctk.CTkFrame(mic_card, fg_color="transparent")
        vad_controls.grid(row=5, column=1, sticky="ew", padx=(0, 15), pady=5)
        vad_controls.grid_columnconfigure(0, weight=1)
        self.vad_slider = ctk.CTkSlider(
            vad_controls, from_=0.20, to=0.75, number_of_steps=55,
            progress_color=ACCENT, button_color=ACCENT_LIGHT, button_hover_color="#B296FF",
            fg_color="#34304C", command=self._on_vad_slider)
        self.vad_slider.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.vad_slider.set(float(current["vad_threshold"]))
        self.vad_threshold_value = self._label(vad_controls, "", size=13, color=TEXT, bold=True, width=62)
        self.vad_threshold_value.grid(row=0, column=1, sticky="e")
        self._label(vad_controls, "0,20  ·  più sensibile", size=11).grid(row=1, column=0, sticky="w", pady=(3, 0))
        self._label(vad_controls, "0,75  ·  meno sensibile", size=11).grid(row=1, column=0, sticky="e", pady=(3, 0))

        self._label(mic_card, "Pausa prima di trascrivere", size=13, color="#E4E1F4").grid(
            row=6, column=0, sticky="w", padx=(17, 12), pady=6)
        self.vad_silence_var = tk.StringVar(value=f"{float(current['vad_silence_seconds']):.2f}")
        self.vad_silence_combo = ctk.CTkComboBox(
            mic_card, variable=self.vad_silence_var,
            values=("0.35", "0.40", "0.50", "0.55", "0.65", "0.75", "0.90", "1.00"),
            state="readonly", width=180, height=36, corner_radius=10, border_color=BORDER,
            fg_color=PANEL_ALT, button_color="#39345E", button_hover_color="#50447D",
            dropdown_fg_color=PANEL, dropdown_hover_color="#302B4B",
            dropdown_text_color=TEXT, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12),
            dropdown_font=ctk.CTkFont("Segoe UI", 12))
        self.vad_silence_combo.grid(row=6, column=1, sticky="w", padx=(0, 15), pady=6)
        self._label(
            mic_card,
            "Phis conserva circa 300 ms di audio prima dell'attivazione VAD per non tagliare la prima sillaba. "
            "Il guadagno digitale non può correggere una distorsione già presente nel microfono.",
            size=11, color=MUTED, justify="left", anchor="w", wraplength=760,
        ).grid(row=7, column=0, columnspan=2, sticky="ew", padx=17, pady=(8, 14))

        assistant_card = ctk.CTkFrame(
            panel, fg_color=PANEL, border_color=BORDER, border_width=1, corner_radius=16)
        assistant_card.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 12))
        assistant_card.grid_columnconfigure(1, weight=1)
        self._label(assistant_card, "ASSISTENTE", size=12, color=ACCENT_LIGHT, bold=True).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=17, pady=(14, 7))
        self.response_mode_var = tk.StringVar(
            value="Più precisa" if current["response_mode"] == "quality" else "Più rapida")
        self.followup_var = tk.StringVar(
            value={60: "1 minuto", 300: "5 minuti", 600: "10 minuti"}.get(
                int(current["followup_seconds"]), "5 minuti"))
        self.keep_alive_var = tk.StringVar(
            value={"0": "Scarica subito", "5m": "Mantieni 5 minuti", "15m": "Mantieni 15 minuti"}.get(
                str(current["ollama_keep_alive"]), "Mantieni 5 minuti"))
        self.whisper_model_var = tk.StringVar(
            value={"base": "Base · più veloce", "small": "Small · più precisa"}.get(
                str(current["whisper_model"]), "Base · più veloce"))
        rows = (
            ("Velocità riconoscimento e risposta", self.response_mode_var, ("Più rapida", "Più precisa")),
            ("Riconoscimento vocale", self.whisper_model_var, ("Base · più veloce", "Small · più precisa")),
            ("Continua senza wake word", self.followup_var, ("1 minuto", "5 minuti", "10 minuti")),
            ("Modello Ollama in memoria", self.keep_alive_var,
             ("Scarica subito", "Mantieni 5 minuti", "Mantieni 15 minuti")),
        )
        for index, (label, variable, values) in enumerate(rows, start=1):
            self._label(assistant_card, label, size=13, color="#E4E1F4").grid(
                row=index, column=0, sticky="w", padx=(17, 12), pady=6)
            combo = ctk.CTkComboBox(
                assistant_card, variable=variable, values=values, state="readonly",
                width=280, height=36, corner_radius=10, border_color=BORDER,
                fg_color=PANEL_ALT, button_color="#39345E", button_hover_color="#50447D",
                dropdown_fg_color=PANEL, dropdown_hover_color="#302B4B",
                dropdown_text_color=TEXT, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12),
                dropdown_font=ctk.CTkFont("Segoe UI", 12))
            combo.grid(row=index, column=1, sticky="w", padx=(0, 15), pady=6)

        self._label(assistant_card, "Modello Ollama", size=13, color="#E4E1F4").grid(
            row=5, column=0, sticky="w", padx=(17, 12), pady=6)
        self.ollama_model_combo = ctk.CTkComboBox(
            assistant_card, variable=self.ollama_model_var,
            values=[self.ollama_model_var.get()], state="readonly",
            width=280, height=36, corner_radius=10, border_color=BORDER,
            fg_color=PANEL_ALT, button_color="#39345E", button_hover_color="#50447D",
            dropdown_fg_color=PANEL, dropdown_hover_color="#302B4B",
            dropdown_text_color=TEXT, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12),
            dropdown_font=ctk.CTkFont("Segoe UI", 12),
            command=lambda _value=None: self._on_ollama_model_selected())
        self.ollama_model_combo.grid(row=5, column=1, sticky="w", padx=(0, 15), pady=6)
        self._ollama_combos.append(self.ollama_model_combo)
        self.refresh_ollama_models()

        self.reduce_motion_var = tk.BooleanVar(value=bool(current.get("reduce_motion", False)))
        motion_row = ctk.CTkFrame(assistant_card, fg_color="transparent")
        motion_row.grid(row=6, column=0, columnspan=2, sticky="ew", padx=(17, 15), pady=6)
        motion_row.grid_columnconfigure(0, weight=1)
        self._label(motion_row, "Riduci animazioni", size=13, color="#E4E1F4").grid(
            row=0, column=0, sticky="w")
        ctk.CTkSwitch(
            motion_row, text="", variable=self.reduce_motion_var,
            progress_color=ACCENT, button_color=ACCENT_LIGHT, button_hover_color="#B296FF",
        ).grid(row=0, column=1, sticky="e")

        account = config.current_windows_user() or "non rilevato"
        if config.OWNER_WINDOWS_USER:
            account_ok = account.casefold() == config.OWNER_WINDOWS_USER.casefold()
            owner_text = (f"Account Windows: {account} · autorizzato per {config.OWNER_WINDOWS_USER}"
                          if account_ok else
                          f"Account Windows: {account} · non autorizzato; richiesto {config.OWNER_WINDOWS_USER}")
        else:
            owner_color = GREEN
            owner_text = f"Account Windows: {account} · controllo owner disattivato"
        self._label(assistant_card, owner_text, size=12, color=owner_color, bold=True).grid(
            row=6, column=0, columnspan=2, sticky="w", padx=17, pady=(12, 3))
        self._label(
            assistant_card,
            "Phis non usa biometria vocale: chiunque vicino al microfono può impartire comandi nella sessione Windows corrente.",
            size=11, color=MUTED, justify="left", anchor="w", wraplength=760,
        ).grid(row=7, column=0, columnspan=2, sticky="ew", padx=17, pady=(0, 14))

        actions = ctk.CTkFrame(panel, fg_color="transparent")
        actions.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 8))
        self._button(actions, "Salva impostazioni", self.save_settings, variant="primary").pack(side="left")
        self._button(actions, "Apri cartella Phis", self.open_project_folder, variant="quiet").pack(side="left", padx=(9, 0))
        self._label(
            panel,
            "Se sposti la cartella, fai doppio clic su “Ripara dopo spostamento.vbs”: aggiorna l'ambiente e il collegamento Desktop mantenendo impostazioni e modelli.",
            size=11, color=MUTED, justify="left", anchor="w", wraplength=780,
        ).grid(row=5, column=0, sticky="ew", padx=20, pady=(0, 18))

        self._update_audio_control_labels()
        self.refresh_audio_devices(preserve_key=self._saved_audio_device_key)

    def refresh_ollama_models(self) -> None:
        saved = str(config.USER_SETTINGS.get("ollama_model") or config.DEFAULT_OLLAMA_MODEL)

        def query() -> None:
            names: list[str] = []
            try:
                import urllib.request
                request = urllib.request.Request(
                    config.OLLAMA_BASE_URL.rstrip("/") + "/api/tags", method="GET")
                with urllib.request.urlopen(request, timeout=3) as response:
                    data = json.loads(response.read().decode("utf-8"))
                names = sorted({
                    str(item.get("name", "")).strip()
                    for item in data.get("models", []) if item.get("name")})
            except Exception:
                names = []
            self._post_ui(lambda: self._apply_ollama_models(names, saved))

        threading.Thread(target=query, name="phis-ollama-models", daemon=True).start()

    def _apply_ollama_models(self, names: list[str], saved: str) -> None:
        values = list(names)
        if saved and saved not in values:
            values.insert(0, saved)
        if not values:
            values = [saved or config.DEFAULT_OLLAMA_MODEL]
        try:
            for combo in self._ollama_combos:
                combo.configure(values=values)
            if self.ollama_model_var.get() not in values:
                self.ollama_model_var.set(saved if saved in values else values[0])
            for combo in self._ollama_combos:
                self._fit_ollama_combo(combo)
        except tk.TclError:
            pass

    def _fit_ollama_combo(self, combo: ctk.CTkComboBox) -> None:
        """Size the combo to the selected model name so it is not clipped."""
        try:
            scale = float(self._get_window_scaling())
            text_width = combo._font.measure(str(self.ollama_model_var.get())) * scale
            width = int(text_width + 72 * scale)
            combo.configure(width=max(140, min(320, width)))
        except (AttributeError, tk.TclError, ValueError):
            pass

    def _on_ollama_model_selected(self, *_args) -> None:
        """Save the Ollama model immediately; the backend picks it up live."""
        model = str(self.ollama_model_var.get()).strip()
        if not model:
            return
        try:
            config.save_user_settings({"ollama_model": model})
        except Exception as exc:
            self._append_log(f"Impossibile salvare la preferenza modello: {exc}")
            return
        info_label = getattr(self, "_info_model_value", None)
        if info_label is not None:
            try:
                info_label.configure(text=f"Ollama locale · {model}")
            except tk.TclError:
                pass
        for combo in self._ollama_combos:
            self._fit_ollama_combo(combo)

    def _on_input_gain_slider(self, value: float) -> None:
        self.input_gain_var.set(round(float(value), 2))
        self._update_audio_control_labels()

    def _on_vad_slider(self, value: float) -> None:
        self.vad_threshold_var.set(round(float(value), 2))
        self._update_audio_control_labels()

    def _update_audio_control_labels(self) -> None:
        self.input_gain_value.configure(text=f"{self.input_gain_var.get():.2f}×")
        self.vad_threshold_value.configure(text=f"{self.vad_threshold_var.get():.2f}")

    def refresh_audio_devices(self, preserve_key: str | None = None) -> None:
        if preserve_key is None:
            preserve_key = self._audio_device_keys.get(
                self.audio_device_var.get(), self._saved_audio_device_key)

        def query() -> None:
            try:
                from audio_io import list_input_devices
                devices = list_input_devices()
                error = ""
            except Exception as exc:
                devices, error = [], f"Elenco microfoni non leggibile: {exc}"
            self._post_ui(lambda: self._apply_audio_devices(devices, error, preserve_key))

        threading.Thread(target=query, name="phis-audio-devices", daemon=True).start()

    def _apply_audio_devices(self, devices, error: str, preserve_key: str) -> None:
        default_label = "Predefinito Windows"
        choices = [default_label]
        self._audio_device_keys = {default_label: "default"}
        for device in devices:
            label = str(device["label"])
            self._audio_device_keys[label] = str(device["key"])
            choices.append(label)

        selected_label = default_label
        for label, key in self._audio_device_keys.items():
            if key == preserve_key:
                selected_label = label
                break
        else:
            if preserve_key and preserve_key != "default":
                selected_label = f"Non trovato · {preserve_key[:60]}"
                self._audio_device_keys[selected_label] = preserve_key
                choices.append(selected_label)
        self.audio_device_combo.configure(values=choices)
        self.audio_device_var.set(selected_label)
        if error:
            self.audio_test_status.configure(text=error, text_color=AMBER)
        elif selected_label.startswith("Non trovato"):
            self.audio_test_status.configure(
                text="Dispositivo salvato non presente: seleziona un microfono o il predefinito.",
                text_color=AMBER)
        elif not self._calibration_running:
            self.audio_test_status.configure(
                text="La calibrazione usa solo memoria; il test non salva l'audio.", text_color=MUTED)
        self._update_home_audio_label()

    def _audio_device_selected(self, _event: tk.Event | None = None) -> None:
        self._update_home_audio_label()
        selected = self.audio_device_var.get()
        if selected and not selected.startswith("Non trovato") and not self._calibration_running:
            self.audio_test_status.configure(
                text="La calibrazione usa solo memoria; il test non salva l'audio.", text_color=MUTED)

    def _update_home_audio_label(self) -> None:
        for label, key in self._audio_device_keys.items():
            if key == self._saved_audio_device_key:
                self.device_status_label.configure(text=label, text_color=TEXT)
                return
        self.device_status_label.configure(
            text="Predefinito Windows" if self._saved_audio_device_key == "default"
            else "Microfono salvato non trovato", text_color=TEXT)

    def test_microphone(self) -> None:
        if self.process and self.process.poll() is None:
            self.audio_test_status.configure(
                text="Ferma Phis prima di provare il microfono.", text_color=AMBER)
            return
        if self._mic_test_running or self._calibration_running:
            return
        device_key = self._audio_device_keys.get(self.audio_device_var.get(), "default")
        gain = float(self.input_gain_var.get())
        self._mic_test_running = True
        self.mic_test_button.configure(state="disabled", text="Ascolto · 2 s…")
        self.calibrate_button.configure(state="disabled")
        self.audio_test_status.configure(text="Parla normalmente per due secondi…", text_color=BLUE)

        def capture() -> None:
            try:
                from audio_io import measure_input_level
                result = measure_input_level(device_key, gain, seconds=2.0)
                error = None
            except Exception as exc:
                result, error = None, str(exc)
            self._post_ui(lambda: self._finish_microphone_test(result, error))

        threading.Thread(target=capture, name="phis-mic-test", daemon=True).start()

    def _finish_microphone_test(self, result, error: str | None) -> None:
        self._mic_test_running = False
        running = bool(self.process and self.process.poll() is None)
        self.mic_test_button.configure(
            state="disabled" if running or self._calibration_running else "normal",
            text="Test livello · 2 s")
        self.calibrate_button.configure(state="disabled" if running else "normal")
        if error:
            self.audio_test_status.configure(text=f"Test non riuscito: {error}", text_color=RED)
            return
        rms, peak, clipped = result
        if rms < 0.006:
            hint, color = "Segnale debole: avvicinati o aumenta il guadagno.", AMBER
        elif peak >= 0.98 or clipped >= 0.001:
            hint, color = "Picco alto: riduci il guadagno per evitare distorsione.", AMBER
        else:
            hint, color = "Livello rilevato; prova una frase normale per valutarne la chiarezza.", GREEN
        self.audio_test_status.configure(
            text=f"RMS {rms * 100:.1f}% · picco {peak * 100:.0f}% · clipping {clipped * 100:.2f}% — {hint}",
            text_color=color)

    def calibrate_microphone(self) -> None:
        if self.process and self.process.poll() is None:
            self.audio_test_status.configure(
                text="Ferma Phis prima di calibrare il microfono.", text_color=AMBER)
            return
        if self._mic_test_running or self._calibration_running:
            return

        self._calibration_running = True
        self._calibration_snapshot = None
        self._calibration_noise = None
        self._calibration_result = None
        window = ctk.CTkToplevel(self)
        self._calibration_window = window
        window.title("Calibra microfono")
        window.transient(self)
        window.configure(fg_color=BG)
        try:
            scale = float(self._get_window_scaling())
        except Exception:
            scale = 1.0
        width = min(600, max(430, int(self.winfo_screenwidth() / scale * 0.78)))
        height = min(470, max(370, int(self.winfo_screenheight() / scale * 0.82)))
        window.geometry(f"{width}x{height}")
        window.minsize(410, 340)
        window.grid_columnconfigure(0, weight=1)
        window.grid_rowconfigure(3, weight=1)

        self._label(window, "Calibrazione microfono", size=22, color=TEXT, bold=True).grid(
            row=0, column=0, sticky="w", padx=22, pady=(20, 6))
        self._label(
            window,
            "Registra prima il silenzio ambientale, poi pronuncia una frase normale per 3–5 secondi. "
            "I campioni restano in RAM e vengono eliminati al termine.",
            size=12, color=MUTED, justify="left", anchor="w", wraplength=500,
        ).grid(row=1, column=0, sticky="ew", padx=22, pady=(0, 15))

        actions = ctk.CTkFrame(window, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew", padx=22)
        actions.grid_columnconfigure(0, weight=1)
        actions.grid_columnconfigure(1, weight=1)
        self._calibration_noise_button = self._button(
            actions, "1  Registra rumore · 3 s", lambda: self._capture_calibration("noise"), variant="primary")
        self._calibration_noise_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self._calibration_phrase_button = self._button(
            actions, "2  Registra frase · 4 s", lambda: self._capture_calibration("speech"), variant="secondary")
        self._calibration_phrase_button.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        self._calibration_phrase_button.configure(state="disabled")

        self._calibration_result_label = self._label(
            window, "La calibrazione non modifica le impostazioni finché non confermi.",
            size=12, color="#D9D5EB", justify="left", anchor="nw", wraplength=500)
        self._calibration_result_label.grid(row=3, column=0, sticky="nsew", padx=22, pady=(16, 8))
        footer = ctk.CTkFrame(window, fg_color="transparent")
        footer.grid(row=4, column=0, sticky="ew", padx=22, pady=(8, 20))
        self._calibration_save_button = self._button(
            footer, "Conferma e salva", self._confirm_calibration, variant="primary")
        self._calibration_save_button.pack(side="left")
        self._calibration_save_button.configure(state="disabled")
        self._button(footer, "Annulla", self._close_calibration, variant="quiet").pack(side="left", padx=(8, 0))
        window.protocol("WM_DELETE_WINDOW", self._close_calibration)
        window.grab_set()
        self.mic_test_button.configure(state="disabled")

    def _capture_calibration(self, stage: str) -> None:
        window = self._calibration_window
        if window is None or not window.winfo_exists():
            return
        key = self._audio_device_keys.get(self.audio_device_var.get(), "default")
        button = self._calibration_noise_button if stage == "noise" else self._calibration_phrase_button
        button.configure(state="disabled")
        self._calibration_phrase_button.configure(state="disabled")
        self._calibration_save_button.configure(state="disabled")
        prompt = ("Resta in silenzio mentre registro il rumore ambientale…" if stage == "noise"
                  else "Pronuncia una frase continua a volume normale…")
        self._calibration_result_label.configure(text=prompt, text_color=BLUE)

        def capture() -> None:
            from audio_io import (
                analyze_microphone_calibration, capture_input_audio, get_input_device_snapshot)
            snapshot = self._calibration_snapshot
            sample = None
            result = None
            error = None
            try:
                if stage == "noise":
                    snapshot = get_input_device_snapshot(key)
                if snapshot is None:
                    raise RuntimeError("Seleziona un microfono e ripeti la calibrazione.")
                sample = capture_input_audio(snapshot, 3.0 if stage == "noise" else 4.0)
                if stage == "speech":
                    if self._calibration_noise is None:
                        raise RuntimeError("Il campione di rumore non è più disponibile. Riparti dalla prima fase.")
                    result = analyze_microphone_calibration(self._calibration_noise, sample)
                    del sample
                    sample = None
            except Exception as exc:
                error = str(exc)
            def deliver() -> None:
                self._finish_calibration_capture(window, stage, snapshot, sample, result, error)
            self._post_ui(deliver)

        threading.Thread(target=capture, name=f"phis-calibrate-{stage}", daemon=True).start()

    def _finish_calibration_capture(self, target_window, stage: str, snapshot, sample, result, error: str | None) -> None:
        window = self._calibration_window
        if window is None or window is not target_window or not window.winfo_exists():
            del sample
            return
        if error:
            self._calibration_noise = None
            self._calibration_snapshot = None
            self._calibration_result = None
            self._calibration_noise_button.configure(state="normal", text="1  Registra rumore · 3 s")
            self._calibration_phrase_button.configure(state="disabled", text="2  Registra frase · 4 s")
            self._calibration_save_button.configure(state="disabled")
            self._calibration_result_label.configure(
                text=f"Calibrazione interrotta: {error}\n\nAggiorna l'elenco o seleziona un microfono collegato, poi riparti.",
                text_color=RED)
            self.refresh_audio_devices()
            return
        if stage == "noise":
            self._calibration_snapshot = snapshot
            self._calibration_noise = sample
            self._calibration_noise_button.configure(state="disabled")
            self._calibration_phrase_button.configure(state="normal")
            self._calibration_result_label.configure(
                text="Rumore acquisito. Ora premi «Registra frase» e parla con voce normale.",
                text_color=GREEN)
            return

        self._calibration_snapshot = snapshot
        self._calibration_noise = None
        self._calibration_result = result
        if not result:
            self._calibration_result_label.configure(
                text="Analisi non disponibile. Ripeti la calibrazione.", text_color=RED)
            self._calibration_noise_button.configure(state="normal")
            self._calibration_phrase_button.configure(state="disabled")
            return
        warning = str(result.get("warning", ""))
        clipping = float(result.get("hardware_clipping_fraction", 0.0))
        detail = (
            f"Valori proposti\n"
            f"  Guadagno: {float(result['gain']):.2f}×\n"
            f"  Soglia VAD: {float(result['vad_threshold']):.2f}\n\n"
            f"Picco voce: {float(result['speech_peak']) * 100:.0f}%"
            f"  ·  clipping in ingresso: {clipping * 100:.2f}%\n"
            f"Separazione voce/rumore: "
            f"{float(result['speech_probability_p20']):.2f} / "
            f"{float(result['noise_probability_p95']):.2f}\n\n"
            f"{warning or 'La separazione dei livelli è sufficiente.'}\n"
            "Controlla i valori e conferma per salvarli.")
        self._calibration_result_label.configure(
            text=detail, text_color=AMBER if warning else "#D9D5EB")
        self._calibration_noise_button.configure(state="normal", text="Ripeti calibrazione")
        self._calibration_phrase_button.configure(state="disabled")
        self._calibration_save_button.configure(state="normal")

    def _confirm_calibration(self) -> None:
        window = self._calibration_window
        if window is None or not window.winfo_exists():
            return
        if not self._calibration_snapshot or not self._calibration_result:
            return
        self._calibration_save_button.configure(state="disabled")
        self._calibration_result_label.configure(
            text="Verifico che il microfono sia ancora collegato…", text_color=BLUE)
        snapshot = dict(self._calibration_snapshot)
        key = str(snapshot.get("requested_key", "default"))

        def verify_device() -> None:
            from audio_io import get_input_device_snapshot
            error = None
            try:
                current = get_input_device_snapshot(key)
                if (current.get("key"), current.get("host"), current.get("name")) != (
                        snapshot.get("key"), snapshot.get("host"), snapshot.get("name")):
                    raise RuntimeError("Il microfono è cambiato dopo la registrazione. Ripeti la calibrazione.")
            except Exception as exc:
                error = str(exc)
            self._post_ui(lambda: self._complete_calibration_save(window, error))

        threading.Thread(target=verify_device, name="phis-calibrate-verify", daemon=True).start()

    def _complete_calibration_save(self, target_window, error: str | None) -> None:
        window = self._calibration_window
        if window is None or window is not target_window or not window.winfo_exists():
            return
        if error:
            self._calibration_result = None
            self._calibration_snapshot = None
            self._calibration_noise = None
            self._calibration_noise_button.configure(state="normal", text="1  Registra rumore · 3 s")
            self._calibration_phrase_button.configure(state="disabled", text="2  Registra frase · 4 s")
            self._calibration_save_button.configure(state="disabled")
            self._calibration_result_label.configure(
                text=f"{error}\n\nI valori non sono stati salvati. Ripeti la calibrazione.",
                text_color=RED)
            self.refresh_audio_devices()
            return
        gain = float(self._calibration_result["gain"])
        threshold = float(self._calibration_result["vad_threshold"])
        device_key = str(self._calibration_snapshot.get("requested_key", "default"))
        try:
            config.save_user_settings({
                "audio_device": device_key, "input_gain": gain, "vad_threshold": threshold})
        except (OSError, ValueError) as exc:
            self._calibration_result_label.configure(
                text=f"Impossibile salvare le impostazioni: {exc}", text_color=RED)
            self._calibration_save_button.configure(state="normal")
            return
        self._saved_audio_device_key = device_key
        self.input_gain_var.set(gain)
        self.vad_threshold_var.set(threshold)
        self.gain_slider.set(gain)
        self.vad_slider.set(threshold)
        self._update_audio_control_labels()
        self._update_home_audio_label()
        self.audio_test_status.configure(
            text=f"Calibrazione salvata · guadagno {gain:.2f}× · soglia VAD {threshold:.2f}.",
            text_color=GREEN)
        self._calibration_result_label.configure(
            text="Impostazioni salvate. Saranno applicate al prossimo avvio di Phis.",
            text_color=GREEN)
        self._calibration_save_button.configure(text="Salvato", state="disabled")
        self.after(1300, self._close_calibration)

    def _close_calibration(self) -> None:
        window = self._calibration_window
        self._calibration_window = None
        self._calibration_noise = None
        self._calibration_result = None
        self._calibration_snapshot = None
        self._calibration_running = False
        if window is not None:
            try:
                window.grab_release()
                window.destroy()
            except tk.TclError:
                pass
        running = bool(self.process and self.process.poll() is None)
        self.mic_test_button.configure(
            state="disabled" if running or self._mic_test_running else "normal")
        self.calibrate_button.configure(state="disabled" if running else "normal")

    def save_settings(self) -> None:
        try:
            config.save_user_settings({
                "response_mode": "quality" if self.response_mode_var.get() == "Più precisa" else "fast",
                "followup_seconds": {
                    "1 minuto": 60, "5 minuti": 300, "10 minuti": 600}[self.followup_var.get()],
                "ollama_keep_alive": {
                    "Scarica subito": "0", "Mantieni 5 minuti": "5m",
                    "Mantieni 15 minuti": "15m"}[self.keep_alive_var.get()],
                "ollama_model": str(self.ollama_model_var.get()).strip()[:128],
                "whisper_model": "small" if self.whisper_model_var.get() == "Small · più precisa" else "base",
                "audio_device": self._audio_device_keys.get(self.audio_device_var.get(), "default"),
                "input_gain": round(float(self.input_gain_var.get()), 2),
                "vad_threshold": round(float(self.vad_threshold_var.get()), 2),
                "vad_silence_seconds": float(self.vad_silence_var.get()),
                "reduce_motion": bool(self.reduce_motion_var.get())})
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Impostazioni non salvate", str(exc), parent=self)
            return
        self._saved_audio_device_key = str(config.USER_SETTINGS["audio_device"])
        self._reduce_motion = bool(config.USER_SETTINGS["reduce_motion"])
        self._update_home_audio_label()
        messagebox.showinfo(
            "Impostazioni salvate",
            "Le nuove opzioni, incluso il microfono, saranno usate al prossimo avvio di Phis.",
            parent=self)

    def open_project_folder(self) -> None:
        try:
            os.startfile(str(config.ROOT))
        except OSError as exc:
            self._set_status("Cartella non disponibile", str(exc), RED)

    def lock_pc(self) -> None:
        if not messagebox.askyesno(
                "Bloccare il PC?", "Windows bloccherà la sessione. Per sbloccarla serve l'accesso Windows.",
                parent=self):
            return
        try:
            import tools
            detail = tools.lock_computer()
            self._set_status("Blocco richiesto", detail, AMBER)
        except Exception as exc:
            self._set_status("Blocco non riuscito", str(exc), RED)

    def _append_log(self, text: str) -> None:
        if not text:
            return
        was_at_bottom = self.log_view.yview()[1] >= 0.99
        self.log_view.configure(state="normal")
        self.log_view.insert("end", text)
        line_count = self.log_view.get("1.0", "end-1c").count("\n")
        if line_count > 700:
            self.log_view.delete("1.0", f"{line_count - 500}.0")
        if was_at_bottom:
            self.log_view.see("end")
        self.log_view.configure(state="disabled")

    def _append_chat(self, role: str, text: str) -> None:
        if text.strip():
            self._add_chat_bubble(role, text, timestamp=datetime.now().strftime("%H:%M"))

    def _on_mic_switch(self) -> None:
        """Toggle microfono: il file .runtime/mic-locked viene applicato live dal backend."""
        try:
            config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            if self.mic_switch_var.get():
                config.MIC_LOCK_FILE.unlink(missing_ok=True)
            else:
                config.MIC_LOCK_FILE.touch()
        except OSError as exc:
            self._set_status("Microfono non aggiornato", str(exc), RED)

    @staticmethod
    def _purge_stale_chat_inbox() -> None:
        """Drop chat messages left in the inbox by previous sessions.

        ``main.py`` replays every ``*.json`` found in the inbox as a typed
        request, so stale files would resurface as ghost messages.
        """
        try:
            inbox = config.CHAT_INBOX_DIR
            if inbox.is_dir():
                for path in inbox.glob("*.json"):
                    path.unlink(missing_ok=True)
                for path in inbox.glob("*.tmp"):
                    path.unlink(missing_ok=True)
        except OSError:
            pass

    def send_chat_message(self) -> None:
        text = self.chat_input.get().strip()
        if not text:
            return
        running = bool(self.process and self.process.poll() is None)
        try:
            config.CHAT_INBOX_DIR.mkdir(parents=True, exist_ok=True)
            target = config.CHAT_INBOX_DIR / f"{time.time_ns()}.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, target)
        except OSError as exc:
            self._set_status("Messaggio non inviato", str(exc), RED)
            return
        self.chat_input.delete(0, "end")
        if not running:
            self._chat_only_next_start = True
            self.start_phis()

    def _load_recent_log(self) -> None:
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        if not self.log_path.exists():
            self._append_log("Nessun avvio registrato. Premi Avvia ascolto per iniziare.\n")
            return
        try:
            size = self.log_path.stat().st_size
            offset = max(0, size - 16000)
            with self.log_path.open("rb") as handle:
                handle.seek(offset)
                if offset:
                    handle.readline()
                content = handle.read()
                self._log_position = handle.tell()
            self._append_log(content.decode("utf-8", errors="replace"))
            self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        except OSError as exc:
            self._append_log(f"Registro non leggibile: {exc}\n")

    def _archive_non_utf8_log(self) -> Path | None:
        if not self.log_path.is_file():
            return None
        try:
            with self.log_path.open("r", encoding="utf-8", errors="strict") as handle:
                for _line in handle:
                    pass
            return None
        except UnicodeDecodeError:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            archive = self.log_path.with_name(f"phis-legacy-{stamp}.log")
            suffix = 2
            while archive.exists():
                archive = self.log_path.with_name(f"phis-legacy-{stamp}-{suffix}.log")
                suffix += 1
            self.log_path.replace(archive)
            self._log_position = 0
            return archive

    def start_phis(self) -> None:
        chat_only = self._chat_only_next_start
        self._chat_only_next_start = False
        mic_off = chat_only or not bool(self.mic_switch_var.get())
        if self.process and self.process.poll() is None:
            return
        if self._mic_test_running or self._calibration_running:
            self.audio_test_status.configure(
                text="Attendi la fine della prova microfono prima di avviare Phis.", text_color=AMBER)
            return
        if not self.python.is_file() or not self.main_script.is_file():
            self._set_status("Setup incompleto", "Non trovo l'ambiente Python o main.py. Esegui setup.ps1.", RED)
            return

        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        config.STOP_FILE.unlink(missing_ok=True)
        self._ready = False
        self._whisper_state = "caricamento"
        self._piper_state = "caricamento"
        self._ollama_state = "caricamento"
        self._last_asr = self._last_ollama = self._last_tts = self._last_turn = "—"
        self._stop_requested = False
        self._stop_deadline = None
        self._pending_log_text = ""
        self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._started_at = time.monotonic()
        marker = f"\n--- Avvio {datetime.now().astimezone().strftime('%d/%m/%Y %H:%M:%S')} ---\n"
        self.log_view.configure(state="normal")
        self.log_view.delete("1.0", "end")
        self.log_view.configure(state="disabled")
        self._clear_chat()
        self._append_chat(
            "system",
            "Avvio in chat: il microfono resta spento, scrivi qui sotto."
            if mic_off else
            "Avvio in corso. Attendi lo stato verde prima di parlare.")
        self._append_log(marker)

        try:
            archived_log = self._archive_non_utf8_log()
            if archived_log is not None:
                archive_note = f"Registro precedente non UTF-8 conservato in: {archived_log.name}\n"
                marker += archive_note
                self._append_log(archive_note)
            with self.log_path.open("ab", buffering=0) as output:
                output.write(marker.encode("utf-8"))
                self._log_position = output.tell()
                child_env = os.environ.copy()
                child_env["PYTHONIOENCODING"] = "utf-8"
                child_env["PYTHONUTF8"] = "1"
                if mic_off:
                    child_env["PHIS_CHAT_ONLY"] = "1"
                    config.MIC_LOCK_FILE.touch()
                else:
                    config.MIC_LOCK_FILE.unlink(missing_ok=True)
                self.process = subprocess.Popen(
                    [str(self.python), "-u", str(self.main_script)],
                    cwd=str(config.ROOT), stdin=subprocess.DEVNULL,
                    stdout=output, stderr=subprocess.STDOUT, env=child_env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            self.process = None
            detail = f"Impossibile avviare Python: {exc}"
            self._append_log(detail + "\n")
            self._set_status("Avvio non riuscito", detail, RED)
            return

        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.mic_test_button.configure(state="disabled")
        self.calibrate_button.configure(state="disabled")
        self._set_status("Avvio in corso", "Carico il modello audio e verifico il microfono…", AMBER)

    def stop_phis(self) -> None:
        if not self.process or self.process.poll() is not None:
            if self._closing:
                self.destroy()
            return
        if self._stop_requested:
            return
        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        config.STOP_FILE.touch()
        self._stop_requested = True
        self._stop_deadline = time.monotonic() + 10
        self.stop_button.configure(state="disabled")
        self._set_status("Chiusura in corso", "Sto rilasciando il microfono…", AMBER)

    def _read_new_output(self) -> None:
        if not self.log_path.exists():
            return
        try:
            size = self.log_path.stat().st_size
            if size < self._log_position:
                self._log_position = 0
                self._pending_log_text = ""
                self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            with self.log_path.open("rb") as handle:
                handle.seek(self._log_position)
                data = handle.read(65536)
                self._log_position = handle.tell()
        except OSError:
            return
        if data:
            text = self._log_decoder.decode(data, final=False)
            if text:
                self._consume_output_text(text)

    def _consume_output_text(self, text: str) -> None:
        self._append_log(text)
        self._pending_log_text += text
        while "\n" in self._pending_log_text:
            line, self._pending_log_text = self._pending_log_text.split("\n", 1)
            clean_line = line.strip()
            self._process_status_line(clean_line)
            self._process_chat_line(clean_line)

    def _process_chat_line(self, line: str) -> None:
        delta_prefix = "PHIS_CHAT_DELTA | "
        if line.startswith(delta_prefix):
            try:
                item = json.loads(line[len(delta_prefix):])
                delta = item.get("text")
                if isinstance(delta, str):
                    self._append_chat_stream_delta(delta)
            except (json.JSONDecodeError, AttributeError, TypeError):
                self._append_chat("system", "Risposta in streaming non leggibile; consulta il registro tecnico.")
            return
        if line.startswith("PHIS_CHAT_RESET |"):
            self._reset_chat_stream()
            return
        prefix = "PHIS_CHAT | "
        if not line.startswith(prefix):
            return
        try:
            item = json.loads(line[len(prefix):])
            role, text = item.get("role"), item.get("text")
            if role in {"user", "assistant"} and isinstance(text, str) and text.strip():
                if role == "assistant" and self._assistant_stream_open:
                    self._finish_chat_stream(text)
                else:
                    self._append_chat(role, text)
        except (json.JSONDecodeError, AttributeError, TypeError):
            self._append_chat("system", "Evento conversazione non leggibile; consulta il registro tecnico.")

    def _append_chat_stream_delta(self, delta: str) -> None:
        if not delta:
            return
        if not self._assistant_stream_open:
            self._assistant_stream_row, self._assistant_stream_label = self._add_chat_bubble(
                "assistant", "", timestamp=datetime.now().strftime("%H:%M"))
            self._assistant_stream_open = True
            self._assistant_stream_content = ""
        self._assistant_stream_content += delta
        if self._assistant_stream_label is not None:
            self._assistant_stream_label.configure(text=self._assistant_stream_content)
            self._resize_chat_bubbles()
            self._follow_chat_stream()

    def _finish_chat_stream(self, final_text: str) -> None:
        final_text = final_text.strip()
        if not self._assistant_stream_open:
            if final_text:
                self._append_chat("assistant", final_text)
            return
        if self._assistant_stream_label is not None and final_text:
            self._assistant_stream_label.configure(text=final_text)
        self._assistant_stream_open = False
        self._assistant_stream_content = ""
        self._assistant_stream_row = None
        self._assistant_stream_label = None
        self._scroll_chat_bottom()

    def _reset_chat_stream(self) -> None:
        if self._assistant_stream_row is not None:
            try:
                self._chat_rows.remove(self._assistant_stream_row)
            except ValueError:
                pass
            try:
                self._assistant_stream_row.destroy()
            except tk.TclError:
                pass
        self._assistant_stream_open = False
        self._assistant_stream_content = ""
        self._assistant_stream_row = None
        self._assistant_stream_label = None
        if not self._chat_rows:
            self._show_empty_conversation()

    def _process_status_line(self, line: str) -> None:
        if "PHIS_AUDIO:DEVICE_FALLBACK" in line:
            self.device_status_label.configure(
                text="Predefinito Windows · fallback", text_color=AMBER)
            return
        if "PHIS_MODEL:WHISPER_READY" in line:
            self._whisper_state = "pronto"
            self._refresh_footer()
            return
        if "PHIS_MODEL:PIPER_READY" in line:
            self._piper_state = "pronto"
            self._refresh_footer()
            return
        if "PHIS_MODEL:WARMUP |" in line:
            self._ollama_state = "caricamento"
            self._refresh_footer()
            return
        if "PHIS_MODEL:READY" in line:
            self._ollama_state = "pronto"
            self._refresh_footer()
            return
        if "PHIS_MODEL:WARMUP_ERROR" in line:
            self._ollama_state = "non pronto"
            self._refresh_footer()
            return
        if "PHIS_MODEL:WARMUP_SKIPPED" in line:
            self._ollama_state = "al bisogno"
            self._refresh_footer()
            return
        if "PHIS_MODEL:AUDIO_WARMUP_ERROR" in line:
            if "WHISPER_READY" in line:
                self._whisper_state = "non pronto"
            if "PIPER_READY" in line:
                self._piper_state = "non pronto"
            self._refresh_footer()
            return
        for prefix, attribute in (
                ("PHIS_METRIC:ASR seconds=", "_last_asr"),
                ("PHIS_METRIC:OLLAMA seconds=", "_last_ollama"),
                ("PHIS_METRIC:TTS seconds=", "_last_tts"),
                ("PHIS_METRIC:TURN seconds=", "_last_turn")):
            if prefix in line:
                setattr(self, attribute, line.split("seconds=", 1)[-1].strip())
                self._refresh_footer()
                return
        if "PHIS_STATUS:READY" in line:
            self._ready = True
            self._chat_session = False
            self.mic_switch_var.set(True)
            self._set_status(
                "In ascolto", f"Microfono attivo e pronto. Dì «{config.ASSISTANT_NAME}» seguito dalla richiesta.", GREEN)
        elif "PHIS_STATUS:CHATMODE" in line:
            self._ready = True
            self._chat_session = True
            self.mic_switch_var.set(False)
            detail = line.split("|", 1)[-1].strip() or "Modalità chat attiva."
            self._set_status("Chat pronta", f"{detail} Per la voce premi Ferma e Avvia.", BLUE)
        elif "PHIS_STATUS:VOICE" in line:
            self._set_status("Voce rilevata", "Il sensore audio ha rilevato la tua voce; sto trascrivendo…", BLUE)
        elif "PHIS_STATUS:IGNORED" in line:
            self._set_status("Voce rilevata", "Il microfono funziona. Prova a dire «Fìs» più vicino al microfono.", AMBER)
        elif "PHIS_STATUS:FOLLOWUP" in line:
            minutes = max(1, int(config.USER_SETTINGS["followup_seconds"]) // 60)
            self._set_status("Sessione attiva", f"Puoi continuare senza ripetere il nome per {minutes} minuti.", BLUE)
        elif "PHIS_STATUS:PROCESSING" in line:
            self._set_status("Richiesta ricevuta", "Sto elaborando la richiesta…", ACCENT)
        elif "PHIS_STATUS:SPEAKING" in line:
            self._set_status("Phis sta parlando", "Microfono in pausa durante la risposta audio.", ACCENT)
        elif "PHIS_STATUS:SPEAK_DONE" in line:
            if self._chat_session:
                self._set_status("Risposta parlata", "Ho finito di parlare. Scrivi un altro messaggio.", MUTED)
            else:
                self._set_status("Microfono attivo", "Sono pronto ad ascoltare la prossima frase.", GREEN)
        elif "PHIS_STATUS:CONFIRMATION" in line:
            detail = line.split("|", 1)[-1].strip()
            self._set_status("Attendo conferma", detail or "Conferma richiesta.", AMBER)
        elif "PHIS_STATUS:EXECUTING" in line:
            self._set_status("Azione confermata", "Sto eseguendo l'operazione richiesta…", ACCENT)
        elif "PHIS_STATUS:ERROR" in line:
            self._ready = False
            self._set_status("Avvio non riuscito", line.split("|", 1)[-1].strip(), RED)

    def _error_summary(self) -> str:
        lines = self.log_view.get("1.0", "end-1c").splitlines()
        for line in reversed(lines):
            if "PHIS_STATUS:ERROR" in line:
                return line.split("|", 1)[-1].strip()[:180]
        for line in reversed(lines):
            if any(word in line.lower() for word in ("traceback", "error", "non disponibile", "fallito")):
                return line.strip()[:180]
        return "Apri il registro per vedere gli ultimi dettagli."

    def _finish_process(self, return_code: int) -> None:
        tail = self._log_decoder.decode(b"", final=True)
        if tail:
            self._consume_output_text(tail)
        if self._pending_log_text:
            clean_line = self._pending_log_text.strip()
            self._process_status_line(clean_line)
            self._process_chat_line(clean_line)
            self._pending_log_text = ""
        was_ready = self._ready
        was_stopping = self._stop_requested
        self.process = None
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.mic_test_button.configure(state="disabled" if self._mic_test_running else "normal")
        self.calibrate_button.configure(state="normal")
        self._started_at = None
        self._stop_deadline = None
        self._stop_requested = False
        self._pending_log_text = ""
        self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        config.STOP_FILE.unlink(missing_ok=True)
        self._ready = False
        self._chat_session = False
        self._whisper_state = "fermo"
        self._piper_state = "fermo"
        self._ollama_state = "non precaricato"

        if return_code != 0:
            self._set_status("Avvio non riuscito" if not was_ready else "Phis si è fermata",
                             self._error_summary(), RED)
        elif was_stopping:
            self._set_status("Spenta", "Microfono rilasciato. Premi Avvia ascolto per ripartire.", MUTED)
        else:
            self._set_status("Phis si è fermata", "Puoi riavviarla con Avvia ascolto.", MUTED)
        if self._closing:
            self.destroy()

    def _post_ui(self, func) -> None:
        """Thread-safe UI update: after() non è sicuro dai worker thread."""
        self._ui_queue.put(func)

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                func = self._ui_queue.get_nowait()
            except queue.Empty:
                return
            try:
                func()
            except (RuntimeError, tk.TclError):
                pass

    def _poll_process(self) -> None:
        try:
            self._drain_ui_queue()
            self._read_new_output()
            if self.process:
                return_code = self.process.poll()
                if return_code is not None:
                    self._read_new_output()
                    self._finish_process(return_code)
                    if self._closing:
                        return
                elif self._stop_deadline and time.monotonic() >= self._stop_deadline:
                    try:
                        self.process.terminate()
                        self._append_log("Arresto forzato dopo 10 secondi.\n")
                    except OSError as exc:
                        self._append_log(f"Chiusura del processo non riuscita: {exc}\n")
                    self._stop_deadline = None
                elif (not self._ready and self._started_at
                      and time.monotonic() - self._started_at > 45):
                    self._set_status(
                        "Avvio lento", "Phis sta ancora caricando. Controlla il registro qui sotto.", AMBER)
            self.after(300, self._poll_process)
        except tk.TclError:
            return

    def open_log(self) -> None:
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.log_path.touch(exist_ok=True)
        try:
            os.startfile(str(self.log_path))
        except OSError as exc:
            self._set_status("Registro non disponibile", str(exc), RED)

    def open_guide(self) -> None:
        if not self.functions_path.is_file():
            self._set_status(
                "Guida non trovata", "FUNZIONI_PROGETTO.md non è presente nella cartella Phis.", RED)
            return
        try:
            os.startfile(str(self.functions_path))
        except OSError as exc:
            self._set_status("Guida non disponibile", str(exc), RED)

    def close_window(self) -> None:
        if self._calibration_running:
            self._close_calibration()
        if self.process and self.process.poll() is None:
            self._closing = True
            self.stop_phis()
        else:
            self.destroy()


if __name__ == "__main__":
    PhisLauncher().mainloop()
