"""
Zapret Manager – main GUI application.
A small, VPN-like interface to control zapret-discord-youtube without using service.bat.
"""

import ctypes
import os
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent))

import backend


# ---------------------------------------------------------------------------
# Main Application
# ---------------------------------------------------------------------------

class ZapretApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Zapret Manager")
        self.root.geometry("560x520")
        self.root.minsize(520, 480)
        self.root.resizable(False, True)

        # Style
        self.style = ttk.Style()
        try:
            self.style.theme_use("vista")
        except tk.TclError:
            self.style.theme_use("clam")

        self.root.iconbitmap(default=self._get_icon())
        self.zapret_dir = backend.get_zapret_dir()

        # State (init first)
        self.strategies = []
        self.selected_strategy = tk.StringVar(value="")
        self.chk_game_enabled = tk.BooleanVar()
        self.chk_updates = tk.BooleanVar()
        self.yt_mode = tk.StringVar(value="ws-disorder")

        # UI build
        self._build_ui()

        # Refresh strategies and update combo after UI created
        self.strategies = backend.list_strategies(self.zapret_dir)
        self.selected_strategy.set(self.strategies[0] if self.strategies else "")
        self.combo_strategies["values"] = self.strategies
        self.combo_strategies.current(0 if self.strategies else -1)

        # Initial status fetch
        self._start_status_thread()

    def _get_icon(self):
        """Return a 1x1 transparent PNG as icon to suppress default Tk icon."""
        import base64
        png = (
            b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        )
        path = Path(os.environ.get("TEMP", ".")) / "dummy.ico"
        path.write_bytes(base64.b64decode(png))
        return str(path)

    def _build_ui(self):
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        main = ttk.Frame(self.root, padding=10)
        main.grid(sticky="nsew")
        main.columnconfigure(0, weight=1)

        # Header
        title = ttk.Label(main, text="Zapret Manager v2.0", font=("Segoe UI", 14, "bold"))
        title.grid(row=0, column=0, pady=(0, 10))

        status_frame = ttk.LabelFrame(main, text="Service Status", padding=8)
        status_frame.grid(row=1, column=0, pady=(0, 10), sticky="ew")
        status_frame.columnconfigure(1, weight=1)

        self.label_zapret = ttk.Label(status_frame, text="Status: ...")
        self.label_zapret.grid(row=0, column=0, sticky="w")
        self.val_zapret = ttk.Label(status_frame, text="", foreground="gray")
        self.val_zapret.grid(row=0, column=1, sticky="w")

        self.label_windivert = ttk.Label(status_frame, text="WinDivert: ...")
        self.label_windivert.grid(row=1, column=0, sticky="w")
        self.val_windivert = ttk.Label(status_frame, text="", foreground="gray")
        self.val_windivert.grid(row=1, column=1, sticky="w")

        self.label_strategy = ttk.Label(status_frame, text="Strategy: ...")
        self.label_strategy.grid(row=2, column=0, sticky="w")
        self.val_strategy = ttk.Label(status_frame, text="", foreground="gray")
        self.val_strategy.grid(row=2, column=1, sticky="w")

        # Action buttons row
        actions = ttk.Frame(main)
        actions.grid(row=2, column=0, pady=(0, 10), sticky="ew")
        actions.columnconfigure((0, 1), weight=1)

        self.btn_refresh = ttk.Button(actions, text="Refresh Status", command=self._on_refresh)
        self.btn_refresh.grid(row=0, column=0, padx=(0, 5))

        self.btn_remove = ttk.Button(actions, text="Remove Services", command=self._on_remove_services)
        self.btn_remove.grid(row=0, column=1, padx=(5, 0))

        # Configuration section
        config_frame = ttk.LabelFrame(main, text="Configuration", padding=8)
        config_frame.grid(row=3, column=0, pady=(0, 10), sticky="ew")
        config_frame.columnconfigure(1, weight=1)

        # Strategy
        ttk.Label(config_frame, text="Strategy:").grid(row=0, column=0, sticky="w", pady=(0, 4))
        self.combo_strategies = ttk.Combobox(config_frame, textvariable=self.selected_strategy, values=self.strategies, state="readonly")
        self.combo_strategies.grid(row=0, column=1, sticky="ew", pady=(0, 8))
        self.combo_strategies.bind("<<ComboboxSelected>>", lambda e: self._maybe_install())

        # Game Filter
        self.chk_game_enabled = tk.BooleanVar()
        self.chk_game = ttk.Checkbutton(config_frame, text="Game Filter", variable=self.chk_game_enabled)
        self.chk_game.grid(row=1, column=0, sticky="w", pady=(0, 4))
        self.game_mode = tk.StringVar(value="all")
        self.entry_game_tcp = tk.StringVar(value="1024-65535")
        self.entry_game_udp = tk.StringVar(value="1024-65535")
        self.chk_game.bind("<Button-1>", self._on_game_check_toggle)

        # YouTube WS
        ttk.Label(config_frame, text="YouTube WS:").grid(row=2, column=0, sticky="w", pady=(0, 4))
        self.yt_mode = tk.StringVar(value="ws-disorder")
        yt_combo = ttk.Combobox(config_frame, textvariable=self.yt_mode, values=["disabled", "ws-fake", "ws-disorder", "ws-disorder2"], state="readonly", width=17)
        yt_combo.grid(row=2, column=1, sticky="w", pady=(0, 4))

        # Check updates
        self.chk_updates = tk.BooleanVar()
        self.chk_updates_check = ttk.Checkbutton(config_frame, text="Auto-Update Check", variable=self.chk_updates)
        self.chk_updates_check.grid(row=3, column=0, sticky="w", pady=(0, 4))

        # Service buttons
        service_frame = ttk.Frame(main)
        service_frame.grid(row=4, column=0, pady=(0, 10), sticky="ew")
        service_frame.columnconfigure(0, weight=1)

        self.btn_install = ttk.Button(service_frame, text="Install/Reinstall Service", command=self._on_install)
        self.btn_install.grid(row=0, column=0, padx=(0, 5))

        self.btn_ipset = ttk.Button(service_frame, text="Toggle IPSet", command=self._on_ipset_toggle)
        self.btn_ipset.grid(row=0, column=1, padx=5)

        # Update section
        update_frame = ttk.LabelFrame(main, text="Updates", padding=8)
        update_frame.grid(row=5, column=0, pady=(0, 10), sticky="ew")
        update_frame.columnconfigure(0, weight=1)

        self.btn_update_ipset = ttk.Button(update_frame, text="Update IPSet", command=lambda: threading.Thread(target=self._on_update_ipset, daemon=True).start())
        self.btn_update_ipset.grid(row=0, column=0, padx=(0, 5), sticky="ew")

        self.btn_update_hosts = ttk.Button(update_frame, text="Update Hosts", command=self._on_update_hosts)
        self.btn_update_hosts.grid(row=0, column=1, padx=(0, 5), sticky="ew")

        self.btn_check_ver = ttk.Button(update_frame, text="Check for Updates", command=lambda: threading.Thread(target=self._on_check_version, daemon=True).start())
        self.btn_check_ver.grid(row=0, column=2, sticky="ew")

        # Tools section
        tools_frame = ttk.LabelFrame(main, text="Tools", padding=8)
        tools_frame.grid(row=6, column=0, pady=(0, 10), sticky="ew")
        tools_frame.columnconfigure((0, 1), weight=1)

        self.btn_diag = ttk.Button(tools_frame, text="Diagnostics", command=self._on_diagnostics)
        self.btn_diag.grid(row=0, column=0, padx=(0, 5), sticky="ew")

        self.btn_tests = ttk.Button(tools_frame, text="Run Tests", command=lambda: threading.Thread(target=self._on_run_tests, daemon=True).start())
        self.btn_tests.grid(row=0, column=1, padx=(0, 5), sticky="ew")

        self.btn_clear_discord = ttk.Button(tools_frame, text="Clear Discord Cache", command=lambda: threading.Thread(target=self._on_clear_discord, daemon=True).start())
        self.btn_clear_discord.grid(row=1, column=0, padx=(0, 5), pady=(5, 0), sticky="ew")

        self.btn_replace_fakes = ttk.Button(tools_frame, text="Replace Active Fakes", command=self._on_replace_fakes)
        self.btn_replace_fakes.grid(row=1, column=1, padx=(0, 5), pady=(5, 0), sticky="ew")

        # Log area
        log_frame = ttk.LabelFrame(main, text="Log", padding=5)
        log_frame.grid(row=7, column=0, pady=(0, 0), sticky="nsew")
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)

        self.log_text = scrolledtext.ScrolledText(log_frame, height=6, wrap="word", state="disabled")
        self.log_text.grid(row=0, column=0, sticky="nsew")

        # Footer
        footer = ttk.Frame(main)
        footer.grid(row=8, column=0, pady=(10, 0))
        ttk.Button(footer, text="Exit", command=self.root.quit).pack()

    # --------------------------------------------------------------------------
    # Logic
    # --------------------------------------------------------------------------

    def _refresh_strategies(self):
        self.strategies = backend.list_strategies(self.zapret_dir)
        if self.strategies and not self.selected_strategy.get():
            self.selected_strategy.set(self.strategies[0])

    def _log(self, text: str):
        self.log_text.config(state="normal")
        self.log_text.insert("end", f"{text}\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")
        self.root.update_idletasks()

    def _log_ok(self, msg: str):
        self._log(f"[OK] {msg}")

    def _log_err(self, msg: str):
        self._log(f"[ERROR] {msg}")

    def _start_status_thread(self):
        def loop():
            while True:
                self.root.after(0, self._update_status_ui)
                threading.Event().wait(5)
        t = threading.Thread(target=loop, daemon=True)
        t.start()

    def _update_status_ui(self):
        status = backend.get_service_status()
        state = status["zapret"]
        state_text = state.replace("_PENDING", "").replace("_", " ")
        color = "green" if state == "RUNNING" else ("orange" if "PENDING" in state else "gray")
        self.val_zapret.config(text=state_text, foreground=color)

        wd = status["windivert"]
        wd_text = wd.replace("_PENDING", "").replace("_", " ")
        wd_color = "green" if wd == "RUNNING" else ("orange" if "PENDING" in wd else "gray")
        self.val_windivert.config(text=wd_text, foreground=wd_color)

        self.val_strategy.config(text=status["strategy"] or "not set", foreground="black")

        # Update config UI to match current state
        gf = backend.get_game_filter(self.zapret_dir)
        self.chk_game_enabled.set(gf["mode"] != "disabled")
        self.entry_game_tcp.set(gf["tcp_range"])
        self.entry_game_udp.set(gf["udp_range"])

        self.chk_updates.set(backend.get_check_updates(self.zapret_dir))

        yt = backend.get_youtube_ws_mode(self.zapret_dir)
        self.yt_mode.set(yt)

    def _on_refresh(self):
        self._update_status_ui()

    # --------------------------------------------------------------------------
    # Handlers
    # --------------------------------------------------------------------------

    def _on_install(self):
        if not self.selected_strategy.get():
            messagebox.showwarning("Zapret Manager", "Select a strategy first.")
            return

        self.btn_install.config(state="disabled", text="Installing...")
        self.root.update_idletasks()

        try:
            result = backend.install_service(self.zapret_dir, self.selected_strategy.get())
            self._log(f"Install {self.selected_strategy.get()}:")
            self._log(result["output"])
            if result["ok"]:
                self._log_ok("Service installed successfully.")
            else:
                self._log_err("Installation failed. Check log above.")
        finally:
            self.btn_install.config(state="normal", text="Install/Reinstall Service")
            self._update_status_ui()

    def _maybe_install(self):
        # Optional: auto-install on strategy change
        # For safety, ask first
        if messagebox.askyesno("Zapret Manager", f"Install strategy '{self.selected_strategy.get()}'?"):
            self._on_install()

    def _on_remove_services(self):
        if not messagebox.askyesno("Zapret Manager", "Remove zapret and WinDivert services? This will stop traffic interception."):
            return

        self.btn_remove.config(state="disabled", text="Removing...")
        self.root.update_idletasks()
        try:
            result = backend.remove_services()
            self._log("Remove Services:")
            self._log(result["output"])
            self._log_ok("Services removed.")
        finally:
            self.btn_remove.config(state="normal", text="Remove Services")
            self._update_status_ui()

    def _on_game_check_toggle(self, event):
        # Enable controls only if checked
        enabled = self.chk_game_enabled.get()
        # We don't have direct entry references stored, so rebuild controls when needed
        pass

    def _on_ipset_toggle(self):
        status_before = backend.get_ipset_status(self.zapret_dir)
        status_after = backend.toggle_ipset(self.zapret_dir)
        self._log(f"IPSet: {status_before} → {status_after}")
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
            self.btn_update_ipset.config(state="normal", text="Update IPSet")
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
            self.btn_update_hosts.config(state="normal", text="Update Hosts")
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
                if messagebox.askyesno("Zapret Manager", f"Version {result['remote']} is available.\n\nDownload from {result['download_url']}?"):
                    import webbrowser
                    webbrowser.open(result["download_url"])
        finally:
            self.btn_check_ver.config(state="normal", text="Check for Updates")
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
            messagebox.showinfo("Zapret Manager", "No .bin files found in bin/ folder.")
            return

        # Create dialog
        win = tk.Toplevel(self.root)
        win.title("Replace Active Fakes")
        win.geometry("400x300")
        win.resizable(False, False)

        ttk.Label(win, text="Replace ACTIVE_DISCORD_UDP.bin").grid(row=0, column=0, padx=10, pady=(10, 0), sticky="w")
        combo_discord = ttk.Combobox(win, values=[f["name"] for f in fakes], state="readonly")
        combo_discord.grid(row=1, column=0, padx=10, pady=(0, 10), sticky="ew")

        ttk.Label(win, text="Replace ACTIVE_GAME_UDP.bin").grid(row=2, column=0, padx=10, pady=(0, 0), sticky="w")
        combo_game = ttk.Combobox(win, values=[f["name"] for f in fakes], state="readonly")
        combo_game.grid(row=3, column=0, padx=10, pady=(0, 10), sticky="ew")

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
            messagebox.showwarning("Zapret Manager", "Select at least one replacement.")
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
    """Relaunch this script elevated via UAC. Returns True if launched."""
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
        "Zapret Manager",
        "Administrator privileges are required.\n"
        "Please run the application again and accept the UAC prompt.",
    )
    root.destroy()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    if os.name != "nt":
        print("Zapret Manager runs only on Windows.")
        return 1

    # Service installation, registry writes and process control need admin rights.
    if not _is_admin():
        if _relaunch_as_admin():
            return 0  # elevated copy is starting; exit this one
        _warn_no_admin()
        return 1

    if not backend.get_zapret_dir().exists():
        print(f"zapret-discord-youtube folder not found at: {backend.get_zapret_dir()}")
        return 1

    root = tk.Tk()
    app = ZapretApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
