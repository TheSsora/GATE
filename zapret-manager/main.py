"""
Zapret UI – main GUI application.
A small, VPN-like interface to control zapret-discord-youtube without using service.bat.
"""

import ctypes
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent))

import backend
from power_button import PowerButton


# ---------------------------------------------------------------------------
# Small animated toggle switch widget (VPN-style)
# ---------------------------------------------------------------------------

def _blend_color(c1: str, c2: str, t: float) -> str:
    """Linearly blend two #rrggbb colors, t in [0, 1]."""
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    return "#%02x%02x%02x" % (
        round(r1 + (r2 - r1) * t),
        round(g1 + (g2 - g1) * t),
        round(b1 + (b2 - b1) * t),
    )


def _block_wheel(widget):
    """Prevent mouse wheel from changing combobox values."""
    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        widget.bind(seq, lambda e: "break", add=True)


def _no_select_highlight(combo):
    """ttk Combobox selects all text after a dropdown pick; clear it so the
    value doesn't look highlighted/copied."""
    def _clear(_e=None):
        try:
            combo.selection_clear()
        except tk.TclError:
            pass
    combo.bind("<<ComboboxSelected>>", _clear, add=True)
    combo.bind("<FocusIn>", lambda e: combo.after_idle(_clear), add=True)


class ToggleSwitch(tk.Canvas):
    """Minimal dark toggle switch with a smooth slide animation."""

    OFF_TRACK = "#3a3e4a"
    KNOB_OFF  = "#8b90a0"
    KNOB_ON   = "#ffffff"

    def __init__(self, master, command=None, on_color="#3ddc84",
                 bg="#20222a", width=46, height=24, **kwargs):
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, **kwargs)
        self._cw, self._ch = width, height
        self.on_color = on_color
        self.command = command
        self.value = False
        self._pos = 0.0            # animated position 0..1
        self._anim_job = None
        self.configure(cursor="hand2")
        self.bind("<Button-1>", lambda e: self.toggle())
        self._draw()

    def set(self, value):
        """Sync state without firing the command (used by status refresh)."""
        value = bool(value)
        if value == self.value:
            return
        self.value = value
        self._animate(1.0 if value else 0.0)

    def toggle(self):
        self.value = not self.value
        self._animate(1.0 if self.value else 0.0)
        if self.command:
            try:
                self.command(self.value)
            except Exception:
                pass

    def _animate(self, target):
        if self._anim_job:
            self.after_cancel(self._anim_job)
            self._anim_job = None

        def step():
            diff = target - self._pos
            if abs(diff) < 0.08:
                self._pos = target
                self._draw()
                self._anim_job = None
                return
            # ease-out slide
            self._pos += diff * 0.35
            self._draw()
            self._anim_job = self.after(16, step)

        step()

    def _stadium(self, x0, y0, x1, y1, r):
        """Smooth polygon approximating a rounded rectangle (pill)."""
        import math
        pts = []
        corners = [(x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                   (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)]
        for cx, cy, start in corners:
            for i in range(6):
                a = math.radians(start + i * (90 / 5))
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        return pts

    def _draw(self):
        self.delete("all")
        w, h = self._cw, self._ch
        pad = 1
        t = self._pos
        track = _blend_color(self.OFF_TRACK, self.on_color, t)
        knob = _blend_color(self.KNOB_OFF, self.KNOB_ON, t)
        r = h / 2 - pad
        # track (pill)
        self.create_polygon(self._stadium(pad, pad, w - pad, h - 1 - pad, r),
                            smooth=True, fill=track, outline="")
        # knob
        kr = r - 3
        kx0, kx1 = pad + r, w - pad - r
        kx = kx0 + (kx1 - kx0) * t
        cy = h / 2 - 0.5
        self.create_oval(kx - kr, cy - kr, kx + kr, cy + kr,
                         fill=knob, outline="")


# ---------------------------------------------------------------------------
# Main Application
# ---------------------------------------------------------------------------

class ZapretApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Zapret UI")
        self._win_w, self._win_h_full = 410, 580
        # Center on screen (overrideredirect windows get no default placement)
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - self._win_w) // 2)
        y = max(0, (sh - self._win_h_full) // 2 - 24)  # bias up a bit (taskbar)
        self.root.geometry(f"{self._win_w}x{self._win_h_full}+{x}+{y}")
        self.root.minsize(self._win_w, self._win_h_full)
        self.root.resizable(False, False)

        # Borderless modern look: custom title bar in the header (drag + close)
        self.root.overrideredirect(True)
        self.root.configure(highlightthickness=1,
                            highlightbackground="#2a2d37",
                            highlightcolor="#2a2d37")

        # Style
        self.style = ttk.Style()
        try:
            self.style.theme_use("vista")
        except tk.TclError:
            self.style.theme_use("clam")

        self.zapret_dir = backend.get_zapret_dir()

        # Remove a leftover .old exe from a previous self-update.
        backend.cleanup_old_update()

        # State (init first)
        self.strategies = []
        self.selected_strategy = tk.StringVar(value="")

        # UI build
        self._setup_theme()

        # First run: try to install the zapret core before building the UI.
        # On failure (offline, etc.) the app still starts — the user can
        # retry the install from Tools → Reinstall Core.
        self.core_ok = backend.core_installed()
        if not self.core_ok:
            self._install_core_wizard()
            self.core_ok = backend.core_installed()
        self.zapret_dir = backend.get_zapret_dir()

        self._build_ui()
        self._create_tools_win()

        # Borderless windows have no taskbar button by default: register one
        # so the window has a permanent taskbar entry and the minimized
        # window can be restored from the taskbar
        self.root.after(300, lambda: (self._register_taskbar_button(force=True),
                                      self._set_window_icon(),
                                      self._install_taskbar_toggle()))
        self.root.bind("<Map>", self._on_root_map)

        # Refresh strategies and update combo after UI created
        self.strategies = backend.list_strategies(self.zapret_dir)
        self.selected_strategy.set(self.strategies[0] if self.strategies else "")
        self.combo_strategies["values"] = self.strategies
        self.combo_strategies.current(0 if self.strategies else -1)

        # Initial status fetch
        self._start_status_thread()

        # App-as-service: if autostart is enabled, launch the last strategy
        if backend.get_autostart():
            self.root.after(1200, self._auto_start_last)

    # ------------------------------------------------------------------
    # First-run core installer wizard
    # ------------------------------------------------------------------
    def _install_core_wizard(self) -> bool:
        """Download the zapret core from GitHub on first run.
        Returns True when the core is ready."""
        return self._download_core_dialog("First run setup",
                                          "Downloading zapret core\u2026")

    def _progress_dialog(self, title: str, subtitle: str, task) -> bool:
        """Show a borderless progress dialog and run a blocking task on it.
        task(progress_cb) must return {'ok': bool, 'output': str}.
        Run on the UI thread (the dialog pumps events itself).
        On failure an error messagebox with the task output is shown."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Zapret UI Setup")
        dlg.configure(bg=self.BG)
        dlg.resizable(False, False)
        try:
            # Borderless, same look as the main window
            dlg.overrideredirect(True)
            dlg.transient(self.root)
        except tk.TclError:
            pass
        dlg.configure(highlightthickness=1,
                      highlightbackground=self.CARD_HI,
                      highlightcolor=self.CARD_HI)
        dlg.attributes("-topmost", True)

        w, h = self._win_w, 180
        x = self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - h) // 2
        dlg.geometry(f"{w}x{h}+{max(x, 0)}+{max(y, 0)}")

        tk.Label(dlg, text=title, bg=self.BG, fg=self.FG,
                 font=("Segoe UI", 11, "bold")).pack(pady=(24, 2))
        tk.Label(dlg, text=subtitle, bg=self.BG,
                 fg=self.MUTED, font=("Segoe UI", 9)).pack()

        try:
            self.style.configure("Horizontal.TProgressbar",
                                 background=self.ACCENT,
                                 troughcolor=self.CARD_HI,
                                 bordercolor=self.BG,
                                 lightcolor=self.ACCENT,
                                 darkcolor=self.ACCENT)
        except tk.TclError:
            pass
        bar = ttk.Progressbar(dlg, length=w - 80, mode="determinate",
                              maximum=100)
        bar.pack(pady=(16, 8))

        status = tk.Label(dlg, text="Connecting to GitHub\u2026", bg=self.BG,
                          fg=self.MUTED, font=("Segoe UI", 8))
        status.pack()

        def progress(percent, text):
            if percent >= 0:
                bar["value"] = percent
            status.config(text=text)
            self.root.update_idletasks()

        # Force the dialog to be mapped and painted BEFORE the blocking
        # task starts — otherwise it may never appear on screen.
        dlg.deiconify()
        dlg.lift()
        try:
            dlg.focus_force()
        except tk.TclError:
            pass
        self.root.update()

        t0 = time.monotonic()
        result = task(progress)

        # Keep the dialog visible briefly so a fast task is still seen.
        elapsed = time.monotonic() - t0
        if elapsed < 0.8:
            dlg.after(int((0.8 - elapsed) * 1000), dlg.destroy)
            self.root.wait_window(dlg)
        dlg.destroy()

        if not result["ok"]:
            messagebox.showerror("Zapret UI \u2014 Error", result["output"])
            return False
        return True

    def _download_core_dialog(self, title: str, subtitle: str) -> bool:
        """Download/replace the zapret core inside a progress dialog."""
        def task(progress_cb):
            # Force-stop any active strategy first so core files
            # (winws2.exe / WinDivert driver) are not locked during the swap.
            progress_cb(-1, "Stopping active strategy\u2026")
            self.root.update()
            stop = backend.stop_for_core_update()
            if not stop["ok"]:
                return {"ok": False,
                        "output": "Could not stop the running zapret "
                                  f"strategy:\n\n{stop['output']}\n\n"
                                  "Stop it manually and try again."}
            r = backend.download_core(progress_cb=progress_cb)
            if not r["ok"]:
                return {"ok": False,
                        "output": "Could not download the zapret core:\n\n"
                                  f"{r['output']}\n\n"
                                  "Check your internet connection and "
                                  "try again."}
            return r
        return self._progress_dialog(title, subtitle, task)

    # ------------------------------------------------------------------
    # App self-update (the app itself)
    # ------------------------------------------------------------------
    def _on_update_app(self):
        self.btn_update_app.config(state="disabled", text="Checking...")
        self.root.update_idletasks()
        self._log("Checking for updates...")
        try:
            res = backend.check_app_update()
        finally:
            self.btn_update_app.config(state="normal", text="Update App")
        if not res["ok"]:
            self._log_err(res["output"])
            return
        self._log(f"Installed: v{res['local']}  |  Latest: v{res['remote']}")
        if res["up_to_date"]:
            self._log_ok("You are running the latest version.")
            return
        if not res["frozen"]:
            self._log("Self-update is only available in the packaged "
                      "exe (not in dev mode).")
            return
        if not messagebox.askyesno(
                "Zapret UI",
                f"Version {res['remote']} is available "
                f"(you have {res['local']}).\n\n"
                "Download and install it now? The app will restart to "
                "finish the update.\n\nContinue?"):
            return
        # Dialogs must be created on the UI thread.
        self.root.after(0, lambda: self._do_update_app(res))

    def _do_update_app(self, res):
        url = res["download_url"]

        def task(progress_cb):
            r = backend.download_app_update(url, progress_cb=progress_cb)
            if not r["ok"]:
                return {"ok": False,
                        "output": "Could not download the update:\n\n"
                                  f"{r['output']}"}
            ap = backend.apply_app_update(r["path"])
            if not ap["ok"]:
                return {"ok": False, "output": ap["output"]}
            return {"ok": True, "output": ""}

        if not self._progress_dialog("Update App",
                                     f"Updating to version "
                                     f"{res['remote']}\u2026", task):
            return
        self._log_ok(f"App updated to v{res['remote']}.")
        if messagebox.askyesno("Zapret UI",
                               "Update installed.\n\nRestart now?"):
            backend.restart_app()

    def _core_installed_ok(self) -> bool:
        """Post-download housekeeping shared by install/update/reinstall."""
        self.core_ok = True
        self._log_ok("Core installed successfully.")
        self.zapret_dir = backend.get_zapret_dir()
        self._refresh_strategies()
        self._update_status_ui()
        return True

    def _on_reinstall_core(self):
        if not messagebox.askyesno(
                "Zapret UI",
                "Re-download and replace the zapret core?\n\n"
                "The active strategy will be stopped automatically, then the\n"
                "current core will be backed up and replaced atomically.\n\n"
                "Continue?"):
            return
        if self._download_core_dialog("Reinstall core",
                                      "Downloading zapret core\u2026"):
            self._core_installed_ok()

    # ------------------------------------------------------------------
    # Dark VPN-style theme palette
    # ------------------------------------------------------------------
    BG      = "#17181d"   # window background
    CARD    = "#20222a"   # card background
    CARD_HI = "#2a2d37"   # raised / hover surface
    FG      = "#e6e8ee"   # main text
    MUTED   = "#9aa0ad"   # secondary text
    ACCENT  = "#4f8cff"   # primary action blue
    GREEN   = "#3ddc84"   # running / ok
    ORANGE  = "#ffb347"   # pending / warn
    RED     = "#ff5c5c"   # error / danger

    def _setup_theme(self):
        s = ttk.Style()
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass

        self.root.configure(bg=self.BG)

        s.configure(".", background=self.BG, foreground=self.FG,
                    fieldbackground=self.CARD_HI, borderwidth=0)
        s.configure("TFrame", background=self.BG)
        s.configure("TLabel", background=self.BG, foreground=self.FG,
                    font=("Segoe UI", 10))

        # Flat buttons
        s.configure("TButton", background=self.CARD_HI, foreground=self.FG,
                    borderwidth=0, padding=(10, 8), font=("Segoe UI", 9),
                    focuscolor=self.BG)
        s.map("TButton",
              background=[("active", "#343845"), ("disabled", self.CARD)],
              foreground=[("disabled", self.MUTED)])

        s.configure("Accent.TButton", background=self.ACCENT, foreground="#ffffff")
        s.map("Accent.TButton",
              background=[("active", "#6b9eff"), ("disabled", "#3a4a68")],
              foreground=[("disabled", "#c8d4ea")])

        s.configure("Danger.TButton", background="#3a2530", foreground=self.RED)
        s.map("Danger.TButton",
              background=[("active", "#4d2f3e"), ("disabled", self.CARD)],
              foreground=[("disabled", self.MUTED)])

        # Comboboxes / entries
        s.configure("TCombobox", fieldbackground=self.CARD_HI, background=self.CARD_HI,
                    foreground=self.FG, arrowcolor=self.MUTED, borderwidth=0,
                    padding=6, font=("Segoe UI", 9))
        s.map("TCombobox",
              fieldbackground=[("readonly", self.CARD_HI), ("disabled", self.CARD)],
              foreground=[("readonly", self.FG)])

        # Checkbuttons
        s.configure("TCheckbutton", background=self.BG, foreground=self.FG,
                    font=("Segoe UI", 9))
        s.map("TCheckbutton",
              background=[("active", self.BG)],
              indicatorbackground=[("selected", self.ACCENT), ("!selected", self.CARD_HI)])

        # Dark dropdown list for comboboxes
        self.root.option_add("*TCombobox*Listbox.background", self.CARD_HI)
        self.root.option_add("*TCombobox*Listbox.foreground", self.FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", self.ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.root.option_add("*TCombobox*Listbox.borderWidth", 0)

    def _build_ui(self):
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        main = tk.Frame(self.root, bg=self.BG)
        main.grid(sticky="nsew", padx=16, pady=(14, 12))
        main.columnconfigure(0, weight=1)

        # ---------- Header: custom title bar (drag area + close) ----------
        header = tk.Frame(main, bg=self.BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        header.columnconfigure(0, weight=1)

        title_box = tk.Frame(header, bg=self.BG)
        title_box.grid(row=0, column=0, sticky="w")
        self.title_lbl = tk.Label(title_box, text="Zapret UI", bg=self.BG, fg=self.FG,
                                  font=("Segoe UI", 15, "bold"))
        self.title_lbl.pack(side="left")
        self.ver_lbl = tk.Label(title_box, text=f"v{backend.APP_VERSION}",
                                bg=self.BG, fg=self.MUTED, font=("Segoe UI", 10))
        self.ver_lbl.pack(side="left", padx=(6, 0), pady=(7, 0))

        self.pill = tk.Label(header, text=" \u25cf checking\u2026 ", bg=self.CARD_HI,
                             fg=self.MUTED, font=("Segoe UI", 9), padx=8, pady=3)
        self.pill.grid(row=0, column=1, sticky="e", padx=(0, 10))

        min_lbl = tk.Label(header, text="\u2013", bg=self.BG, fg=self.MUTED,
                           font=("Segoe UI", 12, "bold"), cursor="hand2")
        min_lbl.grid(row=0, column=2, sticky="e", padx=(0, 14))
        min_lbl.bind("<Button-1>", lambda e: self._minimize_app())
        min_lbl.bind("<Enter>", lambda e: min_lbl.config(fg=self.FG))
        min_lbl.bind("<Leave>", lambda e: min_lbl.config(fg=self.MUTED))

        close_lbl = tk.Label(header, text="\u2715", bg=self.BG, fg=self.MUTED,
                             font=("Segoe UI", 11), cursor="hand2")
        close_lbl.grid(row=0, column=3, sticky="e")
        close_lbl.bind("<Button-1>", lambda e: self.root.destroy())
        close_lbl.bind("<Enter>", lambda e: close_lbl.config(fg=self.RED))
        close_lbl.bind("<Leave>", lambda e: close_lbl.config(fg=self.MUTED))

        # Drag the borderless window by its header
        for w in (header, title_box, self.title_lbl, self.ver_lbl, self.pill):
            w.bind("<Button-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)

        # ---------- VPN power block ----------
        vpn_card = tk.Frame(main, bg=self.CARD)
        vpn_card.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        vpn_card.columnconfigure(0, weight=1)

        self._power_state = "NOT_INSTALLED"
        self._power_busy = False
        self._direct_mode = False

        self.power_btn = PowerButton(vpn_card, size=118, bg=self.CARD,
                                     color_on=self.GREEN, color_busy=self.ORANGE,
                                     disc=self.CARD_HI, on_click=self._on_power)
        self.power_btn.grid(row=0, column=0, pady=(8, 0))

        self.power_status_label = tk.Label(vpn_card, text="checking\u2026", bg=self.CARD,
                                           fg=self.MUTED, font=("Segoe UI", 13, "bold"))
        self.power_status_label.grid(row=1, column=0)

        self.power_strategy_label = tk.Label(vpn_card, text="", bg=self.CARD,
                                             fg=self.ACCENT, font=("Segoe UI", 9, "bold"))
        self.power_strategy_label.grid(row=2, column=0, pady=(1, 0))

        self.val_windivert = tk.Label(vpn_card, text="WinDivert \u00b7 \u2026", bg=self.CARD,
                                      fg=self.MUTED, font=("Segoe UI", 8))
        self.val_windivert.grid(row=3, column=0, pady=(2, 8))

        self._draw_power()

        # ---------- Strategy selector card ----------
        strat_card = tk.Frame(main, bg=self.CARD)
        strat_card.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        strat_card.columnconfigure(0, weight=1)

        tk.Label(strat_card, text="Strategy", bg=self.CARD, fg=self.MUTED,
                 font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w",
                                            padx=12, pady=(6, 2))
        self.combo_strategies = ttk.Combobox(strat_card, textvariable=self.selected_strategy,
                                             values=self.strategies, state="readonly")
        self.combo_strategies.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        self.combo_strategies.bind("<<ComboboxSelected>>", lambda e: self._on_strategy_selected())
        _block_wheel(self.combo_strategies)
        _no_select_highlight(self.combo_strategies)

        # ---------- Settings card ----------
        cfg_card = tk.Frame(main, bg=self.CARD)
        cfg_card.grid(row=3, column=0, sticky="ew", pady=(0, 6))
        cfg_card.columnconfigure(1, weight=1)

        self.game_mode = tk.StringVar(value="all")
        self.entry_game_tcp = tk.StringVar(value="1024-65535")
        self.entry_game_udp = tk.StringVar(value="1024-65535")

        # Game Filter row: label + animated toggle
        tk.Label(cfg_card, text="Game Filter", bg=self.CARD, fg=self.FG,
                 font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w",
                                            padx=(12, 8), pady=(8, 3))
        self.tgl_game = ToggleSwitch(cfg_card, command=self._on_game_toggle,
                                     on_color=self.GREEN, bg=self.CARD)
        self.tgl_game.grid(row=0, column=1, sticky="e", padx=(8, 12), pady=(8, 3))

        # Game filter details: mode + port ranges (indented sub-row)
        gf_row = tk.Frame(cfg_card, bg=self.CARD)
        gf_row.grid(row=1, column=0, columnspan=2, sticky="ew", padx=(24, 12), pady=(0, 4))
        gf_row.columnconfigure(3, weight=1)

        self.combo_gf_mode = ttk.Combobox(gf_row, textvariable=self.game_mode,
                                          values=["all", "tcp", "udp"],
                                          state="disabled", width=5)
        self.combo_gf_mode.grid(row=0, column=0, sticky="w")
        self.combo_gf_mode.bind("<<ComboboxSelected>>", lambda e: self._save_game_filter())
        _block_wheel(self.combo_gf_mode)
        _no_select_highlight(self.combo_gf_mode)

        tk.Label(gf_row, text="TCP", bg=self.CARD, fg=self.MUTED,
                 font=("Segoe UI", 8)).grid(row=0, column=1, padx=(10, 4))
        self.entry_tcp = tk.Entry(gf_row, textvariable=self.entry_game_tcp,
                                  width=11, bg=self.BG, fg=self.MUTED,
                                  insertbackground=self.FG, relief="flat",
                                  font=("Consolas", 9), justify="center",
                                  disabledbackground=self.CARD)
        self.entry_tcp.grid(row=0, column=2)

        tk.Label(gf_row, text="UDP", bg=self.CARD, fg=self.MUTED,
                 font=("Segoe UI", 8)).grid(row=0, column=3, padx=(10, 4), sticky="e")
        self.entry_udp = tk.Entry(gf_row, textvariable=self.entry_game_udp,
                                  width=11, bg=self.BG, fg=self.MUTED,
                                  insertbackground=self.FG, relief="flat",
                                  font=("Consolas", 9), justify="center",
                                  disabledbackground=self.CARD)
        self.entry_udp.grid(row=0, column=4, sticky="e")

        for ent, which in ((self.entry_tcp, "tcp"), (self.entry_udp, "udp")):
            ent.bind("<Return>", lambda e, w=which: self._on_port_commit(w))
            ent.bind("<FocusOut>", lambda e, w=which: self._on_port_commit(w))

        # YouTube WS row
        tk.Label(cfg_card, text="YouTube WS", bg=self.CARD, fg=self.FG,
                 font=("Segoe UI", 9)).grid(row=2, column=0, sticky="w",
                                            padx=(12, 8), pady=5)
        self.yt_mode = tk.StringVar(value="ws-disorder")
        yt_combo = ttk.Combobox(cfg_card, textvariable=self.yt_mode,
                                values=["disabled", "ws-fake", "ws-disorder", "ws-disorder2"],
                                state="readonly", width=15)
        yt_combo.grid(row=2, column=1, sticky="e", padx=(8, 12), pady=5)
        yt_combo.bind("<<ComboboxSelected>>", lambda e: self._on_yt_mode_selected())
        _block_wheel(yt_combo)
        _no_select_highlight(yt_combo)

        # Auto-update row
        tk.Label(cfg_card, text="Auto-Update Check", bg=self.CARD, fg=self.FG,
                 font=("Segoe UI", 9)).grid(row=3, column=0, sticky="w",
                                            padx=(12, 8), pady=(4, 6))
        self.tgl_updates = ToggleSwitch(cfg_card, command=self._on_updates_toggle,
                                        on_color=self.ACCENT, bg=self.CARD)
        self.tgl_updates.grid(row=3, column=1, sticky="e", padx=(8, 12), pady=(4, 6))

        # Autostart row — the app itself acts as the "service"
        tk.Label(cfg_card, text="Run at Startup", bg=self.CARD, fg=self.FG,
                 font=("Segoe UI", 9)).grid(row=4, column=0, sticky="w",
                                            padx=(12, 8), pady=(0, 8))
        self.tgl_autostart = ToggleSwitch(cfg_card, command=self._on_autostart_toggle,
                                          on_color=self.GREEN, bg=self.CARD)
        self.tgl_autostart.grid(row=4, column=1, sticky="e", padx=(8, 12), pady=(0, 8))

        # ---------- Primary actions ----------
        act = tk.Frame(main, bg=self.BG)
        act.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        act.columnconfigure(0, weight=1)

        self.btn_ipset = ttk.Button(act, text="Toggle IPSet",
                                    command=self._on_ipset_toggle)
        self.btn_ipset.grid(row=0, column=0, sticky="ew")

        # Opens the attached Tools window (utilities + log console)
        self.btn_tools = ttk.Button(act, text="Tools \u25b8",
                                    command=self._toggle_tools_win)
        self.btn_tools.grid(row=0, column=1, sticky="e", padx=(8, 0))

    # ------------------------------------------------------------------
    # Attached Tools window (utilities + log console), glued to main window
    # ------------------------------------------------------------------
    _tools_w = 320

    def _create_tools_win(self):
        """Secondary window with tools and the log console. Created hidden so
        self.log_text always exists; toggled by the Tools button."""
        win = tk.Toplevel(self.root)
        win.title("Zapret Tools")
        win.configure(bg=self.BG)
        try:
            # Borderless panel: no Windows frame, looks like part of the app
            win.overrideredirect(True)
            win.transient(self.root)  # always above the main window
        except tk.TclError:
            pass
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW",
                    lambda: (setattr(self, "_tools_user_open", False), win.withdraw()))

        # Custom slim header (replaces the Windows title bar)
        hdr_bar = tk.Frame(win, bg=self.BG)
        hdr_bar.grid(row=0, column=0, sticky="ew")
        hdr_bar.columnconfigure(0, weight=1)
        tk.Label(hdr_bar, text="Zapret Tools", bg=self.BG, fg=self.FG,
                 font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w",
                                                     padx=14, pady=(12, 6))
        close_lbl = tk.Label(hdr_bar, text="\u2715", bg=self.BG, fg=self.MUTED,
                             font=("Segoe UI", 11), cursor="hand2")
        close_lbl.grid(row=0, column=1, sticky="e", padx=(8, 14))
        close_lbl.bind("<Button-1>",
                       lambda e: (setattr(self, "_tools_user_open", False), win.withdraw()))
        close_lbl.bind("<Enter>", lambda e: close_lbl.config(fg=self.RED))
        close_lbl.bind("<Leave>", lambda e: close_lbl.config(fg=self.MUTED))

        body = tk.Frame(win, bg=self.BG)
        body.grid(row=1, column=0, sticky="nsew", padx=14, pady=(2, 10))
        win.columnconfigure(0, weight=1)
        win.rowconfigure(1, weight=1)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(12, weight=1)  # console stretches

        def section(row, text):
            tk.Label(body, text=text, bg=self.BG, fg=self.MUTED,
                     font=("Segoe UI", 9)).grid(row=row, column=0, sticky="w",
                                                pady=(4 if row else 0, 4))

        section(0, "Updates")
        self.btn_update_ipset = ttk.Button(
            body, text="Update IPSet Lists",
            command=lambda: threading.Thread(target=self._on_update_ipset, daemon=True).start())
        self.btn_update_ipset.grid(row=1, column=0, sticky="ew", pady=3)

        self.btn_update_hosts = ttk.Button(body, text="Update Hosts File",
                                           command=self._on_update_hosts)
        self.btn_update_hosts.grid(row=2, column=0, sticky="ew", pady=3)

        self.btn_check_ver = ttk.Button(
            body, text="Check Version",
            command=lambda: threading.Thread(target=self._on_check_version, daemon=True).start())
        self.btn_check_ver.grid(row=3, column=0, sticky="ew", pady=3)

        self.btn_update_app = ttk.Button(
            body, text="Update App",
            command=lambda: threading.Thread(target=self._on_update_app, daemon=True).start())
        self.btn_update_app.grid(row=4, column=0, sticky="ew", pady=3)

        self.btn_reinstall_core = ttk.Button(
            body, text="Reinstall Core",
            command=self._on_reinstall_core)
        self.btn_reinstall_core.grid(row=5, column=0, sticky="ew", pady=(3, 12))

        section(6, "Utilities")
        self.btn_diag = ttk.Button(body, text="Run Diagnostics",
                                   command=self._on_diagnostics)
        self.btn_diag.grid(row=7, column=0, sticky="ew", pady=3)

        self.btn_tests = ttk.Button(
            body, text="Run Tests",
            command=lambda: threading.Thread(target=self._on_run_tests, daemon=True).start())
        self.btn_tests.grid(row=8, column=0, sticky="ew", pady=3)

        self.btn_clear_discord = ttk.Button(
            body, text="Clear Discord Cache",
            command=lambda: threading.Thread(target=self._on_clear_discord, daemon=True).start())
        self.btn_clear_discord.grid(row=9, column=0, sticky="ew", pady=3)

        self.btn_replace_fakes = ttk.Button(body, text="Replace Fakes",
                                            command=self._on_replace_fakes)
        self.btn_replace_fakes.grid(row=10, column=0, sticky="ew", pady=(3, 10))

        # Console header: label + clear button
        hdr = tk.Frame(body, bg=self.BG)
        hdr.grid(row=11, column=0, sticky="ew", pady=(4, 2))
        hdr.columnconfigure(0, weight=1)
        tk.Label(hdr, text="Console", bg=self.BG, fg=self.MUTED,
                 font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w")
        ttk.Button(hdr, text="Clear", width=8,
                   command=self._clear_log).grid(row=0, column=1, sticky="e")

        self.log_text = scrolledtext.ScrolledText(
            body, wrap="word", state="disabled", height=5, width=30,
            bg=self.CARD_HI, fg=self.MUTED, insertbackground=self.FG,
            font=("Consolas", 9), relief="flat", padx=8, pady=6,
            highlightthickness=0)
        self.log_text.grid(row=11, column=0, sticky="nsew")
        self.log_text.tag_config("ok", foreground=self.GREEN)
        self.log_text.tag_config("err", foreground=self.RED)

        win.withdraw()  # hidden until the Tools button is pressed
        self._tools_win = win
        # User intent for the panel; survives minimize/restore cycles even
        # when Windows hides transient children on its own.
        self._tools_user_open = False
        # Follow main window moves/resizes instantly (no polling lag)
        self.root.bind("<Configure>", lambda e: self._place_tools_win(check=True))

    def _place_tools_win(self, check=False):
        """Glue the tools panel to the right edge of the main window.
        Same height as the main window so both look like one app."""
        win = getattr(self, "_tools_win", None)
        if not win or not win.winfo_exists():
            return
        try:
            if check and win.state() == "withdrawn":
                return  # only reposition while visible (Configure fires a lot)
            self.root.update_idletasks()
            h = max(self.root.winfo_height(), 200)
            x = self.root.winfo_rootx() + self.root.winfo_width()
            y = self.root.winfo_rooty()
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            if x + self._tools_w > sw:  # no room on the right — put it on the left
                x = max(4, self.root.winfo_rootx() - self._tools_w)
            y = min(y, sh - 200)
            win.geometry(f"{self._tools_w}x{h}+{int(x)}+{int(max(4, y))}")
        except tk.TclError:
            pass

    def _toggle_tools_win(self):
        win = getattr(self, "_tools_win", None)
        if not win or not win.winfo_exists():
            return
        if win.state() == "withdrawn":
            self._place_tools_win()
            win.deiconify()
            win.lift()
            self._tools_user_open = True
        else:
            win.withdraw()
            self._tools_user_open = False

    # ------------------------------------------------------------------
    # Minimize / restore (borderless window + attached tools panel)
    # ------------------------------------------------------------------
    def _get_main_hwnd(self):
        """Native HWND of the main window wrapper (the visible top-level one)."""
        import ctypes
        user32 = ctypes.windll.user32
        return user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()

    def _set_window_icon(self):
        """Set the app icon on the window so the taskbar button uses it
        (borderless windows would otherwise show a generic icon)."""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32  # ExtractIconEx lives in shell32
            wid = self.root.winfo_id()
            par = user32.GetParent(wid) or wid

            big = ctypes.c_void_p()
            small = ctypes.c_void_p()
            count = 0
            if getattr(sys, "frozen", False):
                # Take the icon from the exe's own embedded icon resource
                count = shell32.ExtractIconExW(str(sys.executable), 0,
                                               ctypes.byref(big), ctypes.byref(small), 1)
            if not count:
                icon_path = (Path(getattr(sys, "_MEIPASS", ".")) if getattr(sys, "frozen", False)
                             else Path(__file__).resolve().parent) / "gate.ico"
                if icon_path.exists():
                    count = shell32.ExtractIconExW(str(icon_path), 0,
                                                   ctypes.byref(big), ctypes.byref(small), 1)
            if count:
                WM_SETICON = 0x0080
                for hwnd in (par, wid):
                    user32.SendMessageW(hwnd, WM_SETICON, 1, big)   # ICON_BIG
                    user32.SendMessageW(hwnd, WM_SETICON, 0, small) # ICON_SMALL
        except Exception:
            pass

    def _register_taskbar_button(self, force=False):
        """Force a taskbar button for the borderless window (Windows only).
        Tk marks its wrapper as WS_EX_TOOLWINDOW, which hides the button;
        the flag must be removed for WS_EX_APPWINDOW to take effect.
        With force=True the window is also hidden and re-shown once, because
        the shell only re-reads window styles on visibility changes."""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = self._get_main_hwnd()
            GWL_EXSTYLE = -20
            WS_EX_APPWINDOW = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            # WS_MINIMIZEBOX makes the shell treat the button as a normal
            # minimize/restore toggle (borderless windows lack it by default)
            GWL_STYLE = -16
            WS_MINIMIZEBOX = 0x00020000
            st = user32.GetWindowLongW(hwnd, GWL_STYLE)
            if not (st & WS_MINIMIZEBOX):
                user32.SetWindowLongW(hwnd, GWL_STYLE, st | WS_MINIMIZEBOX)
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_ex = (ex & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
            if new_ex != ex or force:
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_ex)
                SWP_NOSIZE = 0x0001; SWP_NOMOVE = 0x0002
                SWP_NOZORDER = 0x0004; SWP_NOACTIVATE = 0x0010
                SWP_FRAMECHANGED = 0x0020
                user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER |
                                    SWP_NOACTIVATE | SWP_FRAMECHANGED)
            if force and not getattr(self, "_taskbar_forced", False):
                self._taskbar_forced = True
                user32.ShowWindow(hwnd, 0)  # SW_HIDE
                user32.ShowWindow(hwnd, 5)  # SW_SHOW
        except Exception:
            pass

    def _minimize_app(self):
        """Minimize the app to the taskbar (tools panel hides with it).
        Tk forbids iconify() on override-redirect windows, so the minimize
        is done directly through the WinAPI ShowWindow call."""
        win = getattr(self, "_tools_win", None)
        if win and win.winfo_exists() and win.state() != "withdrawn":
            win.withdraw()
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = self._get_main_hwnd()
            # Re-apply the taskbar style right before minimizing: Tk may
            # restore WS_EX_TOOLWINDOW at any time (e.g. on window re-map)
            self._register_taskbar_button()
            user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        except Exception:
            pass

    def _on_root_map(self, event=None):
        """When the window is restored from the taskbar, bring the tools
        panel back if it was open before minimizing."""
        self._on_sys_restore()

    def _install_taskbar_toggle(self):
        """Browser-style taskbar toggle: clicking the taskbar button while
        the window is visible minimizes it, clicking again restores it.
        Intercepts WM_SYSCOMMAND (SC_MINIMIZE / SC_RESTORE) sent by the
        shell, plus a lightweight IsIconic poll as a fallback, and keeps
        the attached tools panel in sync with the window state."""
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            hwnd = self._get_main_hwnd()
            GWLP_WNDPROC = -4

            self._call_prev = user32.CallWindowProcW
            self._call_prev.restype = wintypes.LPARAM
            self._call_prev.argtypes = [wintypes.LPARAM, wintypes.HWND, wintypes.UINT,
                                        wintypes.WPARAM, wintypes.LPARAM]
            proto = ctypes.WINFUNCTYPE(wintypes.LPARAM, wintypes.HWND, wintypes.UINT,
                                       wintypes.WPARAM, wintypes.LPARAM)
            # Keep the callback referenced for the lifetime of the window,
            # otherwise ctypes garbage-collects it and the app crashes.
            self._wndproc_cb = proto(self._wndproc_handler)
            self._wndproc_prev = user32.SetWindowLongPtrW(
                hwnd, GWLP_WNDPROC, ctypes.cast(self._wndproc_cb, ctypes.c_void_p).value)
        except Exception:
            pass
        # The poll must run even if the subclass install above failed:
        # it is the safety net that keeps the tools panel in sync.
        self._last_iconic = None
        self.root.after(600, self._iconic_poll)

    def _wndproc_handler(self, hwnd, msg, wp, lp):
        try:
            if msg == 0x0112:  # WM_SYSCOMMAND
                cmd = wp & 0xFFF0
                if cmd == 0xF020:   # SC_MINIMIZE
                    res = self._call_prev(self._wndproc_prev, hwnd, msg, wp, lp)
                    self.root.after(0, self._on_sys_minimize)
                    return res
                if cmd == 0xF120:   # SC_RESTORE
                    res = self._call_prev(self._wndproc_prev, hwnd, msg, wp, lp)
                    self.root.after(0, self._on_sys_restore)
                    return res
        except Exception:
            pass
        return self._call_prev(self._wndproc_prev, hwnd, msg, wp, lp)

    def _iconic_poll(self):
        """Fallback sync: if the shell minimized/restored the window without
        a WM_SYSCOMMAND we can hook, react to the iconic state change."""
        try:
            import ctypes
            hwnd = self._get_main_hwnd()
            iconic = bool(ctypes.windll.user32.IsIconic(hwnd))
            prev = self._last_iconic
            self._last_iconic = iconic
            if prev is not None and iconic != prev:
                if iconic:
                    self._on_sys_minimize()
                else:
                    self._on_sys_restore()
            # Safety net: even without a state transition event, if the
            # main window is visible and the user had the tools panel open
            # but Windows hid it, force it back.
            if (not iconic and getattr(self, "_tools_user_open", False)):
                win = getattr(self, "_tools_win", None)
                if win and win.winfo_exists():
                    thwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
                    if not ctypes.windll.user32.IsWindowVisible(thwnd):
                        self._on_sys_restore()
        except Exception:
            pass
        try:
            if self.root.winfo_exists():
                self.root.after(500, self._iconic_poll)
        except tk.TclError:
            pass

    def _on_sys_minimize(self):
        """Window got minimized (taskbar button or - button): hide the
        tools panel. Restore is driven by _tools_user_open, so no flag
        bookkeeping is needed here."""
        win = getattr(self, "_tools_win", None)
        if win and win.winfo_exists() and win.state() != "withdrawn":
            win.withdraw()

    def _on_sys_restore(self):
        """Window restored from the taskbar: bring the tools panel back if
        the user had it open. Deliberately does NOT gate on Tk state: when
        the shell minimizes the owner, Windows hides owned/transient windows
        on its own, so the panel can be natively hidden while Tk still
        reports 'normal'. Force-show it through the WinAPI instead."""
        if not getattr(self, "_tools_user_open", False):
            return
        win = getattr(self, "_tools_win", None)
        if not win or not win.winfo_exists():
            return

        def _reshow():
            try:
                import ctypes
                user32 = ctypes.windll.user32
                self._place_tools_win()
                win.deiconify()
                win.lift()
                thwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
                if not user32.IsWindowVisible(thwnd):
                    user32.ShowWindow(thwnd, 5)  # SW_SHOW
            except Exception:
                pass

        self.root.after(80, _reshow)

    # ------------------------------------------------------------------
    # Borderless window dragging (custom title bar)
    # ------------------------------------------------------------------
    def _drag_start(self, event):
        self._drag_off = (event.x_root - self.root.winfo_rootx(),
                          event.y_root - self.root.winfo_rooty())

    def _drag_move(self, event):
        ox, oy = getattr(self, "_drag_off", (0, 0))
        self.root.geometry(f"+{event.x_root - ox}+{event.y_root - oy}")

    def _clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.config(state="disabled")

    # --------------------------------------------------------------------------
    # Logic
    # --------------------------------------------------------------------------

    def _refresh_strategies(self):
        self.strategies = backend.list_strategies(self.zapret_dir)
        if not self.strategies:
            return
        # Prefer the currently installed/active strategy, else first in list
        cur = backend.get_current_strategy() or backend.get_last_direct_strategy()
        match = next((b for b in self.strategies if Path(b).stem == cur), None) if cur else None
        if match and not self.selected_strategy.get():
            self.selected_strategy.set(match)
        elif not self.selected_strategy.get():
            self.selected_strategy.set(self.strategies[0])

    def _log(self, text: str, tag=None):
        """Append a line to the log; optional tag colors the [OK]/[ERROR] prefix."""
        self.log_text.config(state="normal")
        if tag and " " in text:
            head, rest = text.split(" ", 1)
            self.log_text.insert("end", head, (tag,))
            self.log_text.insert("end", f" {rest}\n")
        else:
            self.log_text.insert("end", f"{text}\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")
        self.root.update_idletasks()

    def _log_ok(self, msg: str):
        self._log(f"[OK] {msg}", "ok")

    def _log_err(self, msg: str):
        self._log(f"[ERROR] {msg}", "err")

    def _start_status_thread(self):
        def loop():
            while True:
                self.root.after(0, self._update_status_ui)
                threading.Event().wait(5)
        t = threading.Thread(target=loop, daemon=True)
        t.start()

    # ------------------------------------------------------------------
    # Power button (VPN-style connect/disconnect)
    # ------------------------------------------------------------------
    def _state_color(self):
        st = self._power_state
        if st == "RUNNING":
            return self.GREEN
        if "PENDING" in st:
            return self.ORANGE
        return "#565b68"  # off-gray for stopped / not installed

    @staticmethod
    def _blend(c1, c2, t):
        """Blend two hex colors; t=0 -> c1, t=1 -> c2."""
        a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
        b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
        return "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(a, b))

    def _draw_power(self):
        self.power_btn.set_state(self._power_state, busy=self._power_busy)

    def _on_power(self):
        if self._power_busy:
            return
        state = self._power_state
        if state == "NOT_INSTALLED":
            # No service installed — just run the selected strategy directly,
            # no prompts.
            self._start_direct()
            return
        self._power_busy = True
        self._draw_power()
        target_stop = state == "RUNNING"
        self.power_status_label.config(
            text="Stopping\u2026" if target_stop else "Starting\u2026", fg=self.ORANGE)

        def work():
            if target_stop:
                res = (backend.stop_strategy_direct() if self._direct_mode
                       else backend.stop_service())
            else:
                res = backend.start_service()
            self.root.after(0, lambda: self._power_done(res, target_stop))

        threading.Thread(target=work, daemon=True).start()

    def _start_direct(self):
        """Run the selected strategy as a standalone winws2.exe process."""
        bat = self.selected_strategy.get()
        if not bat:
            if not getattr(self, "core_ok", True):
                messagebox.showwarning(
                    "Zapret UI",
                    "The zapret core is not installed.\n\n"
                    "Open Tools \u2192 Reinstall Core to download it.")
            else:
                messagebox.showwarning("Zapret UI", "Select a strategy first.")
            return
        self._power_busy = True
        self._draw_power()
        self.power_status_label.config(text="Starting\u2026", fg=self.ORANGE)

        def work():
            res = backend.run_strategy_direct(self.zapret_dir, bat)
            self.root.after(0, lambda: self._direct_done(res))

        threading.Thread(target=work, daemon=True).start()

    def _direct_done(self, res):
        self._power_busy = False
        if res.get("ok") == "1":
            self._log_ok(f"Started: {self.selected_strategy.get()}")
        else:
            self._log_err(res.get("output", "") or "Failed to start strategy.")
        self._update_status_ui()

    def _power_done(self, res, was_stop):
        self._power_busy = False
        if res.get("ok") == "1":
            self._log(f"Service {'stopped' if was_stop else 'started'} successfully.")
        else:
            self._log_err(res.get("output", "") or
                          f"Failed to {'stop' if was_stop else 'start'} service.")
        self._update_status_ui()

    def _update_status_ui(self):
        status = backend.get_service_status()
        raw_state = status["zapret"]
        # Direct mode: winws2.exe is running without the service being active
        if status.get("winws2_running") and raw_state != "RUNNING":
            self._direct_mode = True
            state = "RUNNING"
        else:
            self._direct_mode = False
            state = raw_state
        self._power_state = state
        self._draw_power()

        # Big status label under the button
        labels = {
            "RUNNING": ("Running", self.GREEN),
            "START_PENDING": ("Starting\u2026", self.ORANGE),
            "STOP_PENDING": ("Stopping\u2026", self.ORANGE),
            "STOPPED": ("Stopped", self.MUTED),
            "NOT_INSTALLED": ("Not installed", self.MUTED),
        }
        text, color = labels.get(state, (state.replace("_", " "), self.MUTED))
        core_ok = getattr(self, "core_ok", True)
        if not core_ok:
            text, color = "Core missing", self.ORANGE
        if not self._power_busy:
            self.power_status_label.config(text=text, fg=color)

        wd = status["windivert"]
        if wd == "RUNNING" and state != "RUNNING":
            # Driver stays loaded between strategy runs by design (instant
            # restarts); show it as idle rather than an alarming green RUNNING.
            wd_text = "idle"
            wd_color = self.MUTED
        else:
            wd_text = wd.replace("_PENDING", "").replace("_", " ")
            wd_color = self.GREEN if wd == "RUNNING" else (self.ORANGE if "PENDING" in wd else self.MUTED)
        self.val_windivert.config(text=f"WinDivert \u00b7 {wd_text}", foreground=wd_color)

        strategy = status["strategy"] or ""
        if not strategy and self._direct_mode:
            # Direct mode: fall back to the last directly-started strategy
            last = backend.get_last_direct_strategy()
            strategy = Path(last).stem if last else (
                Path(self.selected_strategy.get()).stem
                if self.selected_strategy.get() else "direct")

        # Keep the combobox in sync with the active strategy (registry stores stem)
        if (strategy and self.strategies and state == "RUNNING"
                and not getattr(self, "_switching", False) and not self._power_busy):
            match = next((b for b in self.strategies if Path(b).stem == strategy), None)
            if match and self.selected_strategy.get() != match:
                self.selected_strategy.set(match)
        self.power_strategy_label.config(
            text=(f"strategy \u00b7 {strategy}" if strategy else "no strategy installed"),
            fg=self.ACCENT if strategy else self.MUTED)

        # Header status pill
        if not core_ok:
            self.pill.config(text=" \u25cf core missing ", fg="#33240e",
                             bg=self.ORANGE)
        elif state == "RUNNING":
            self.pill.config(text=" \u25cf running ", fg="#0f2a1c", bg=self.GREEN)
        elif "PENDING" in state:
            self.pill.config(text=" \u25cf pending ", fg="#33240e", bg=self.ORANGE)
        else:
            self.pill.config(text=" \u25cf stopped ", fg=self.MUTED, bg=self.CARD_HI)

        # Update config UI to match current state (skip while user edits ports)
        focused = self.root.focus_get()
        editing_ports = focused in (getattr(self, "entry_tcp", None),
                                    getattr(self, "entry_udp", None))
        gf = backend.get_game_filter(self.zapret_dir)
        game_on = gf["mode"] != "disabled"
        self.tgl_game.set(game_on)
        if hasattr(self, "combo_gf_mode"):
            self._set_gf_controls_state(game_on)
            if not editing_ports:
                self.entry_game_tcp.set(gf["tcp_range"])
                self.entry_game_udp.set(gf["udp_range"])

        self.tgl_updates.set(backend.get_check_updates(self.zapret_dir))

        if hasattr(self, "tgl_autostart"):
            self.tgl_autostart.set(backend.get_autostart())

        yt = backend.get_youtube_ws_mode(self.zapret_dir)
        if not getattr(self, "_yt_changing", False):
            self.yt_mode.set(yt)

    def _on_refresh(self):
        self._update_status_ui()

    # --------------------------------------------------------------------------
    # Handlers
    # --------------------------------------------------------------------------

    def _on_strategy_selected(self):
        """Strategy picked from the list: switch to it automatically, no prompts."""
        bat = self.selected_strategy.get()
        if not bat or getattr(self, "_switching", False) or self._power_busy:
            return
        if self._power_state != "RUNNING":
            # Nothing active — selection means "start this strategy now"
            self._start_direct()
            return
        # Something is running — hot-switch to the newly selected strategy.
        self._switching = True
        self.power_status_label.config(text="Switching\u2026", fg=self.ORANGE)

        def work():
            res = backend.switch_strategy(self.zapret_dir, bat)
            self.root.after(0, lambda: self._switch_done(res))

        threading.Thread(target=work, daemon=True).start()

    def _switch_done(self, res):
        self._switching = False
        mode = res.get("mode", "")
        if str(res.get("ok")) == "1":
            if mode == "select":
                pass  # nothing was running; selection remembered silently
            else:
                self._log_ok(f"Switched to {self.selected_strategy.get()}.")
        else:
            self._log_err(res.get("output", "") or "Strategy switch failed.")
        self._update_status_ui()

    # ------------------------------------------------------------------
    # Settings card handlers (Game Filter / YouTube WS / Auto-Update)
    # ------------------------------------------------------------------

    def _set_gf_controls_state(self, enabled: bool):
        state = "normal" if enabled else "disabled"
        fg = self.FG if enabled else self.MUTED
        self.combo_gf_mode.config(state="readonly" if enabled else "disabled")
        for ent in (self.entry_tcp, self.entry_udp):
            ent.config(state=state, disabledforeground=self.MUTED, foreground=fg)

    def _on_game_toggle(self, on: bool):
        self._set_gf_controls_state(on)
        self._save_game_filter()

    def _save_game_filter(self):
        mode = self.game_mode.get() if self.tgl_game.value else "disabled"
        try:
            backend.save_game_filter(self.zapret_dir, mode,
                                     self.entry_game_tcp.get().strip(),
                                     self.entry_game_udp.get().strip())
            if mode == "disabled":
                self._log_ok("Game filter disabled.")
            else:
                self._log_ok(f"Game filter saved ({mode}, applies on next start).")
        except OSError as e:
            self._log_err(f"Failed to save game filter: {e}")

    def _on_port_commit(self, which: str):
        var = self.entry_game_tcp if which == "tcp" else self.entry_game_udp
        val = var.get().strip()
        gf = backend.get_game_filter(self.zapret_dir)
        saved = gf[f"{which}_range"]
        if not backend._validate_port_range(val):
            var.set(saved)
            self._log_err(f"Invalid {which.upper()} port range, reverted to {saved}.")
            return
        if val == saved:
            return
        # Persist immediately (mode stays as-is; disabled filter just stores values)
        mode = self.game_mode.get() if self.tgl_game.value else "disabled"
        tcp = self.entry_game_tcp.get().strip()
        udp = self.entry_game_udp.get().strip()
        try:
            backend.save_game_filter(self.zapret_dir, mode, tcp, udp)
            self._log_ok(f"{which.upper()} range saved: {val}")
        except OSError as e:
            self._log_err(f"Failed to save port range: {e}")

    def _on_yt_mode_selected(self):
        mode = self.yt_mode.get()
        try:
            backend.save_youtube_ws_mode(self.zapret_dir, mode)
            self._log_ok(f"YouTube WS mode: {mode} (applies on next start).")
        except OSError as e:
            self._log_err(f"Failed to save YouTube WS mode: {e}")

    def _on_updates_toggle(self, on: bool):
        try:
            backend.set_check_updates(self.zapret_dir, on)
            self._log_ok("Auto-update check enabled." if on
                         else "Auto-update check disabled.")
        except OSError as e:
            self._log_err(f"Failed to update auto-update setting: {e}")

    def _on_autostart_toggle(self, on: bool):
        try:
            backend.set_autostart(on)
            if on:
                self._log_ok("Added to startup — app will launch with Windows "
                             "and start the active strategy automatically.")
            else:
                self._log_ok("Removed from startup.")
        except OSError as e:
            self._log_err(f"Failed to change autostart: {e}")

    def _auto_start_last(self):
        """Launch the last directly-started strategy on app start (autostart mode)."""
        if self._power_busy or self._power_state == "RUNNING":
            return
        last = backend.get_last_direct_strategy()
        if not last:
            return
        # Match by stem — the path may have moved between sessions
        match = next((b for b in self.strategies
                      if Path(b).stem == Path(last).stem), None)
        if not match:
            return
        self.selected_strategy.set(match)
        self._log(f"Autostart: launching {Path(match).name}…")
        self._start_direct()

    def _on_ipset_toggle(self):
        # any → loaded may download the list, so run off the UI thread
        self.btn_ipset.config(state="disabled")
        self.root.update_idletasks()

        def work():
            before = backend.get_ipset_status(self.zapret_dir)
            after = backend.toggle_ipset(self.zapret_dir)
            self.root.after(0, lambda: self._ipset_toggle_done(before, after))

        threading.Thread(target=work, daemon=True).start()

    def _ipset_toggle_done(self, before: str, after: str):
        self._log(f"IPSet: {before} → {after}")
        if before == after == "any":
            self._log_err("IPSet list could not be restored: no backup and "
                          "the download failed. Try 'Update IPSet Lists'.")
        self.btn_ipset.config(state="normal")
        self._update_status_ui()

    def _on_update_ipset(self):
        self.btn_update_ipset.config(state="disabled", text="Updating...")
        self.root.update_idletasks()
        try:
            self._log("Downloading ipset-all.txt...")
            result = backend.update_ipset(self.zapret_dir)
            if result["ok"]:
                self._log_ok(result["output"])
            else:
                self._log_err(result["output"])
        finally:
            self.btn_update_ipset.config(state="normal", text="Update IPSet Lists")
            self._update_status_ui()

    def _on_update_hosts(self):
        self.btn_update_hosts.config(state="disabled", text="Updating...")
        self.root.update_idletasks()
        try:
            self._log("Checking hosts file...")
            result = backend.update_hosts(self.zapret_dir)
            if not result["ok"]:
                self._log_err(result["output"])
            elif not result["needs_update"]:
                self._log_ok("Hosts file is up to date.")
            else:
                self._log("Update available. Opening editor...")
                import subprocess
                subprocess.run(["notepad.exe", result["hosts_path"]], check=False)
                subprocess.run(["explorer.exe", "/select,", result["hosts_path"]], check=False)
        finally:
            self.btn_update_hosts.config(state="normal", text="Update Hosts File")
            self._update_status_ui()

    def _on_check_version(self):
        self.btn_check_ver.config(state="disabled", text="Checking...")
        self.root.update_idletasks()
        try:
            self._log("Checking version...")
            result = backend.check_updates()
            if not result["ok"]:
                self._log_err(result["output"])
                return
            self._log(f"Local version: {result['local']}")
            self._log(f"Remote version: {result['remote']}")
            if result["up_to_date"]:
                self._log_ok("You have the latest version.")
            else:
                self._log("Update available!")
                if messagebox.askyesno(
                        "Zapret UI",
                        f"Version {result['remote']} is available.\n\n"
                        "The active strategy will be stopped automatically,\n"
                        "then the new core will be downloaded and installed.\n\n"
                        "Continue?"):
                    # The dialog must be created on the UI thread.
                    self.root.after(0, lambda: (
                        self._download_core_dialog(
                            "Update core",
                            f"Updating to version {result['remote']}\u2026")
                        and self._core_installed_ok()))
        finally:
            self.btn_check_ver.config(state="normal", text="Check Version")
            self._update_status_ui()

    def _on_diagnostics(self):
        diag = backend.run_diagnostics(self.zapret_dir)
        msg = []
        for d in diag:
            icon = {"ok": "✔", "warn": "⚠", "error": "✖"}.get(d["status"], "?")
            line = f"{icon} {d['label']}: {d['detail'] or d['status'].upper()}"
            msg.append(line)
        messagebox.showinfo("Diagnostics", "\n".join(msg))

    def _on_run_tests(self):
        self.btn_tests.config(state="disabled", text="Starting...")
        self.root.update_idletasks()
        try:
            result = backend.run_tests(self.zapret_dir)
            self._log(result["output"])
        finally:
            self.btn_tests.config(state="normal", text="Run Tests")

    def _on_clear_discord(self):
        self.btn_clear_discord.config(state="disabled", text="Clearing...")
        self.root.update_idletasks()
        try:
            result = backend.clear_discord_cache()
            self._log(result["output"])
        finally:
            self.btn_clear_discord.config(state="normal", text="Clear Discord Cache")

    def _on_replace_fakes(self):
        fakes_info = backend.list_bin_fakes(self.zapret_dir)
        fakes = fakes_info["fakes"]

        if not fakes:
            messagebox.showinfo("Zapret UI", "No .bin files found in bin/ folder.")
            return

        # Create dialog
        win = tk.Toplevel(self.root)
        win.title("Replace Active Fakes")
        win.geometry("400x300")
        win.resizable(False, False)

        ttk.Label(win, text="Replace ACTIVE_DISCORD_UDP.bin").grid(row=0, column=0, padx=10, pady=(10, 0), sticky="w")
        combo_discord = ttk.Combobox(win, values=[f["name"] for f in fakes], state="readonly")
        combo_discord.grid(row=1, column=0, padx=10, pady=(0, 10), sticky="ew")
        _block_wheel(combo_discord)
        _no_select_highlight(combo_discord)

        ttk.Label(win, text="Replace ACTIVE_GAME_UDP.bin").grid(row=2, column=0, padx=10, pady=(0, 0), sticky="w")
        combo_game = ttk.Combobox(win, values=[f["name"] for f in fakes], state="readonly")
        combo_game.grid(row=3, column=0, padx=10, pady=(0, 10), sticky="ew")
        _block_wheel(combo_game)
        _no_select_highlight(combo_game)

        ttk.Button(win, text="Replace", command=lambda: self._do_replace(win, fakes, combo_discord, combo_game)).grid(
            row=4, column=0, padx=10, pady=(0, 10), sticky="ew"
        )

        # Show current hashes
        disc = fakes_info["discord_hash"]
        game = fakes_info["game_hash"]
        ttk.Label(win, text=f"Current ACTIVE_DISCORD_UDP.bin SHA256: {disc or 'not found'}", foreground="gray").grid(
            row=5, column=0, padx=10, pady=(0, 5), sticky="w"
        )
        ttk.Label(win, text=f"Current ACTIVE_GAME_UDP.bin SHA256: {game or 'not found'}", foreground="gray").grid(
            row=6, column=0, padx=10, pady=(0, 10), sticky="w"
        )

    def _do_replace(self, win, fakes, combo_discord, combo_game):
        choices = {}
        for target, combo in [("discord", combo_discord), ("game", combo_game)]:
            name = combo.get()
            if name:
                choices[target] = name

        if not choices:
            messagebox.showwarning("Zapret UI", "Select at least one replacement.")
            return

        for target, name in choices.items():
            result = backend.replace_active_fake(self.zapret_dir, target, name)
            self._log(f"{target.upper()}: {result['output']}")
            if not result["ok"]:
                self._log_err(f"Failed to replace {target} fake")

        win.destroy()
        self._update_status_ui()


# ---------------------------------------------------------------------------
# Admin elevation (service install, registry writes require admin rights)
# ---------------------------------------------------------------------------

def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def _relaunch_as_admin() -> bool:
    """Relaunch this app elevated via UAC. Returns True if launched."""
    if getattr(sys, "frozen", False):
        # Packaged exe: relaunch the executable itself
        exe = Path(sys.executable)
        params = "".join(f' "{a}"' for a in sys.argv[1:])
    else:
        script = str(Path(__file__).resolve())
        params = f'"{script}"' + "".join(f' "{a}"' for a in sys.argv[1:])
        exe = Path(sys.executable)
        # Prefer pythonw.exe so the elevated instance has no console window
        if exe.name.lower() == "python.exe":
            w = exe.with_name("pythonw.exe")
            if w.exists():
                exe = w

    try:
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", str(exe), params, str(Path(__file__).resolve().parent), None
        )
    except OSError:
        return False
    # ShellExecuteW returns > 32 on success; 5 means access denied (UAC cancelled)
    return rc > 32


def _warn_no_admin():
    root = tk.Tk()
    root.withdraw()
    messagebox.showwarning(
        "Zapret UI",
        "Administrator privileges are required.\n"
        "Please run the application again and accept the UAC prompt.",
    )
    root.destroy()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _heartbeat(message: str) -> None:
    """Append a timestamped line to startup.log (kept to last 30 lines).

    Helps diagnose cases where the app was launched (e.g. by Task Scheduler
    at logon) but died before the UI or error.log could be written.
    """
    try:
        log = backend._app_data_dir() / "startup.log"
        lines = []
        if log.exists():
            lines = log.read_text(encoding="utf-8").splitlines()[-29:]
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"{stamp}  {message}")
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def main():
    if os.name != "nt":
        print("Zapret UI runs only on Windows.")
        return 1

    _heartbeat(f"start (argv={sys.argv[1:]!r}, admin={_is_admin()})")

    # Service installation, registry writes and process control need admin rights.
    if not _is_admin():
        if _relaunch_as_admin():
            return 0  # elevated copy is starting; exit this one
        _warn_no_admin()
        return 1

    # NOTE: a missing core folder is NOT a startup error — the app builds
    # its UI and offers to install the core (first-run wizard / Tools).

    try:
        root = tk.Tk()
        app = ZapretApp(root)
        root.mainloop()
    except Exception:
        # --noconsole build: surface startup crashes instead of dying silently.
        import traceback
        log = backend._app_data_dir() / "error.log"
        try:
            log.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        tk.messagebox.showerror(
            "Zapret UI \u2014 Startup error",
            "Zapret UI failed to start. Details saved to:\n"
            f"{log}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
