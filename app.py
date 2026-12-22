import ctypes
from ctypes import wintypes
import html
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tkinter import BOTH, END, LEFT, RIGHT, TOP, X, Y, filedialog, messagebox, ttk
import tkinter as tk
from urllib.parse import unquote, urljoin, urlparse

import requests

APP_VERSION = "v0.1 Beta"
REPO_URL = "https://github.com/felipe-cale/fast-downloader"
DEFAULT_DOWNLOAD_DIR = r"D:\downloads" if (os.name == "nt" and os.path.isdir("D:\\")) else str(Path.home() / "Downloads")
APP_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
CONFIG_PATH = APP_DIR / "config.json"
QUEUE_PATH = APP_DIR / "queue.json"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 FastDownloader/2.0"

STATUS_LABELS = {
    "queued": "Na fila",
    "probing": "Analisando...",
    "downloading": "Baixando",
    "paused": "Pausado",
    "completed": "Concluído",
    "error": "Erro",
}


def load_saved_dir() -> str:
    try:
        if CONFIG_PATH.exists():
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            saved = data.get("download_dir", "").strip()
            if saved:
                return saved
    except Exception:
        pass
    return DEFAULT_DOWNLOAD_DIR


def save_dir(path: str) -> None:
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps({"download_dir": path}, indent=2), encoding="utf-8")
    except Exception:
        pass


def send_to_recycle_bin(filepath: str) -> bool:
    """Move a file to the Windows Recycle Bin using SHFileOperationW."""
    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", wintypes.WORD),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE = 3
    FOF_ALLOWUNDO = 0x0040
    FOF_NOCONFIRMATION = 0x0010
    FOF_SILENT = 0x0004

    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = os.path.abspath(filepath) + "\0\0"
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return result == 0


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return cleaned or "download.bin"


def unwrap_url(url: str) -> str:
    """Strip common dereferrer wrappers like https://href.li/?..."""
    url = url.strip()
    dereferrers = (
        "https://href.li/?",
        "http://href.li/?",
        "https://anonym.to/?",
        "http://anonym.to/?",
        "https://nullrefer.ir/?",
        "http://nullrefer.ir/?",
    )
    for prefix in dereferrers:
        if url.lower().startswith(prefix):
            inner = url[len(prefix):].strip()
            if inner.startswith(("http://", "https://")):
                return inner
    return url


def extract_meta_refresh(html_text: str, base_url: str) -> str | None:
    match = re.search(
        r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\'][^"\']*url=([^"\'>\s]+)',
        html_text,
        re.IGNORECASE,
    )
    if match:
        target = html.unescape(match.group(1).strip())
        return urljoin(base_url, target)
    return None


def get_filename(url: str, headers: dict) -> str:
    cd = headers.get("Content-Disposition", "")
    match = re.findall(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd, re.IGNORECASE)
    if match:
        return sanitize_filename(unquote(match[0].strip()))
    path = urlparse(url).path
    name = unquote(os.path.basename(path))
    return sanitize_filename(name) if name else "download.bin"


def unique_filepath(directory: str, filename: str) -> str:
    base, ext = os.path.splitext(filename)
    candidate = os.path.join(directory, filename)
    counter = 1
    while os.path.exists(candidate):
        candidate = os.path.join(directory, f"{base} ({counter}){ext}")
        counter += 1
    return candidate


def format_bytes(num_bytes: float) -> str:
    if num_bytes <= 0:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num_bytes < 1024 or unit == "TB":
            return f"{num_bytes:.2f} {unit}" if unit != "B" else f"{int(num_bytes)} B"
        num_bytes /= 1024
    return f"{num_bytes:.2f} TB"


def format_eta(seconds: float) -> str:
    if seconds <= 0 or seconds > 86400 * 7:
        return "--:--"
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:d}h {mins:02d}m {secs:02d}s"
    return f"{mins:02d}m {secs:02d}s"


def probe_url(session: requests.Session, url: str) -> tuple[int, bool, str, str]:
    """Probe URL for size, byte-range support, final URL, and filename. Follows meta-refresh."""
    current_url = unwrap_url(url)
    headers = {"User-Agent": USER_AGENT}

    for _ in range(3):
        resp = session.head(current_url, headers=headers, allow_redirects=True, timeout=20)
        ct = resp.headers.get("Content-Type", "").lower()

        if resp.status_code >= 400 or "Content-Length" not in resp.headers or "text/html" in ct:
            resp = session.get(
                current_url,
                headers={**headers, "Range": "bytes=0-0"},
                stream=True,
                allow_redirects=True,
                timeout=20,
            )
            ct = resp.headers.get("Content-Type", "").lower()
            if "text/html" in ct and "Content-Disposition" not in resp.headers:
                snippet = resp.raw.read(4096).decode("utf-8", errors="ignore")
                resp.close()
                next_url = extract_meta_refresh(snippet, resp.url)
                if next_url and next_url != current_url:
                    current_url = unwrap_url(next_url)
                    continue
            else:
                resp.close()

        resolved_url = current_url
        resp_headers = resp.headers
        filename = get_filename(resp.url, resp_headers)

        accept_ranges = resp_headers.get("Accept-Ranges", "").lower() == "bytes"
        content_range = resp_headers.get("Content-Range", "")
        if "/" in content_range:
            total_part = content_range.split("/")[-1].strip()
            total_size = int(total_part) if total_part.isdigit() else 0
            accept_ranges = True
        else:
            cl = resp_headers.get("Content-Length", "0")
            total_size = int(cl) if cl.isdigit() else 0

        return total_size, accept_ranges, resolved_url, filename

    raise RuntimeError("Não foi possível resolver o redirecionamento da URL.")


class DownloadItem:
    def __init__(self, data: dict):
        self.id: str = data.get("id") or str(uuid.uuid4())[:8]
        self.url: str = data["url"]
        self.final_url: str = data.get("final_url", "")
        self.filename: str = data.get("filename", "")
        self.dest_dir: str = data.get("dest_dir", DEFAULT_DOWNLOAD_DIR)
        self.connections: int = int(data.get("connections", 16))
        self.status: str = data.get("status", "queued")
        self.total_size: int = int(data.get("total_size", 0))
        self.downloaded: int = int(data.get("downloaded", 0))
        self.supports_range: bool = bool(data.get("supports_range", False))
        self.chunks: list[list[int]] = data.get("chunks", [])
        self.error_msg: str = data.get("error_msg", "")
        self.speed_bps: float = 0.0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "url": self.url,
            "final_url": self.final_url,
            "filename": self.filename,
            "dest_dir": self.dest_dir,
            "connections": self.connections,
            "status": self.status,
            "total_size": self.total_size,
            "downloaded": self.downloaded,
            "supports_range": self.supports_range,
            "chunks": self.chunks,
            "error_msg": self.error_msg,
        }

    @property
    def part_path(self) -> str:
        name = self.filename or "download.bin"
        return os.path.join(self.dest_dir, f"{name}.part")

    @property
    def final_path(self) -> str:
        name = self.filename or "download.bin"
        return os.path.join(self.dest_dir, name)


class FastDownloaderApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"Fast Downloader {APP_VERSION} - Fila & Retomada")
        self.root.geometry("940x710")
        self.root.minsize(820, 610)

        self.download_dir_var = tk.StringVar(value=load_saved_dir())
        self.url_var = tk.StringVar()
        self.connections_var = tk.IntVar(value=16)
        self.max_concurrent_var = tk.IntVar(value=1)

        # Detail editor vars
        self.det_url_var = tk.StringVar()
        self.det_name_var = tk.StringVar()
        self.det_dir_var = tk.StringVar()
        self.det_conn_var = tk.IntVar(value=16)
        self.det_info_var = tk.StringVar(value="Selecione um item na fila para ver ou editar os detalhes.")

        self._lock = threading.Lock()
        self.items: list[DownloadItem] = []
        self.selected_id: str | None = None
        self._pause_events: dict[str, threading.Event] = {}
        self._active_threads: dict[str, threading.Thread] = {}
        self._last_save_time = 0.0

        os.makedirs(self.download_dir_var.get(), exist_ok=True)
        self._load_queue()
        self._build_ui()
        self._refresh_tree()
        self._poll_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _load_queue(self):
        try:
            if QUEUE_PATH.exists():
                raw = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
                for entry in raw:
                    item = DownloadItem(entry)
                    if item.status in ("downloading", "probing"):
                        item.status = "paused"
                    self.items.append(item)
        except Exception:
            pass

    def _save_queue(self):
        try:
            with self._lock:
                data = [it.to_dict() for it in self.items]
            QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
            QUEUE_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _build_ui(self):
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except Exception:
            pass

        main = ttk.Frame(self.root, padding=12)
        main.pack(fill=BOTH, expand=True)

        # Top Add Box
        add_frame = ttk.LabelFrame(main, text="Novo Download", padding=10)
        add_frame.pack(fill=X, pady=(0, 8))

        url_row = ttk.Frame(add_frame)
        url_row.pack(fill=X, pady=(0, 6))
        ttk.Label(url_row, text="URL:", width=12).pack(side=LEFT)
        self.url_entry = ttk.Entry(url_row, textvariable=self.url_var, font=("Segoe UI", 10))
        self.url_entry.pack(side=LEFT, fill=X, expand=True, padx=(0, 6))
        self.url_entry.bind("<Return>", lambda _e: self.add_to_queue(start_immediately=True))
        ttk.Button(url_row, text="Colar", command=self.paste_url, width=8).pack(side=LEFT, padx=(0, 6))
        ttk.Button(url_row, text="+ Adicionar à Fila", command=lambda: self.add_to_queue(False), width=16).pack(
            side=LEFT, padx=(0, 6)
        )
        ttk.Button(url_row, text="Baixar Agora", command=lambda: self.add_to_queue(True), width=14).pack(side=LEFT)

        dir_row = ttk.Frame(add_frame)
        dir_row.pack(fill=X)
        ttk.Label(dir_row, text="Pasta padrão:", width=12).pack(side=LEFT)
        ttk.Entry(dir_row, textvariable=self.download_dir_var, font=("Segoe UI", 9)).pack(
            side=LEFT, fill=X, expand=True, padx=(0, 6)
        )
        ttk.Button(dir_row, text="Alterar...", command=self.choose_default_dir, width=10).pack(side=LEFT, padx=(0, 6))
        ttk.Button(dir_row, text="Abrir pasta", command=self.open_default_dir, width=11).pack(side=LEFT, padx=(0, 14))

        ttk.Label(dir_row, text="Conexões:").pack(side=LEFT)
        ttk.Combobox(
            dir_row, textvariable=self.connections_var, values=[4, 8, 16, 24, 32], state="readonly", width=4
        ).pack(side=LEFT, padx=(4, 12))

        ttk.Label(dir_row, text="Simultâneos na fila:").pack(side=LEFT)
        ttk.Combobox(
            dir_row, textvariable=self.max_concurrent_var, values=[1, 2, 3], state="readonly", width=3
        ).pack(side=LEFT, padx=(4, 0))

        # Queue Toolbar
        tb = ttk.Frame(main)
        tb.pack(fill=X, pady=(2, 6))
        self.open_item_dir_btn = ttk.Button(
            tb, text="📂 Abrir Diretório", command=self.open_selected_dir, state="disabled", width=16
        )
        self.open_item_dir_btn.pack(side=LEFT, padx=(0, 6))
        ttk.Button(tb, text="▶ Iniciar / Retomar", command=self.resume_selected, width=18).pack(side=LEFT, padx=(0, 6))
        ttk.Button(tb, text="⏸ Pausar", command=self.pause_selected, width=12).pack(side=LEFT, padx=(0, 6))
        ttk.Button(tb, text="▶ Iniciar Fila", command=self.start_queue, width=14).pack(side=LEFT, padx=(0, 6))
        ttk.Button(tb, text="🗑 Remover", command=self.remove_selected, width=12).pack(side=LEFT, padx=(0, 6))
        ttk.Button(tb, text="Limpar Concluídos", command=self.clear_completed, width=17).pack(side=RIGHT)

        # Queue Treeview
        tree_frame = ttk.Frame(main)
        tree_frame.pack(fill=BOTH, expand=True, pady=(0, 8))

        cols = ("name", "status", "progress", "size", "speed", "eta", "conn")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse", height=9)
        self.tree.heading("name", text="Arquivo")
        self.tree.heading("status", text="Status")
        self.tree.heading("progress", text="Progresso")
        self.tree.heading("size", text="Baixado / Total")
        self.tree.heading("speed", text="Taxa")
        self.tree.heading("eta", text="Restante")
        self.tree.heading("conn", text="Conexões")

        self.tree.column("name", width=240, anchor="w")
        self.tree.column("status", width=95, anchor="center")
        self.tree.column("progress", width=75, anchor="center")
        self.tree.column("size", width=155, anchor="center")
        self.tree.column("speed", width=150, anchor="center")
        self.tree.column("eta", width=85, anchor="center")
        self.tree.column("conn", width=70, anchor="center")

        scroll_y = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll_y.set)
        self.tree.pack(side=LEFT, fill=BOTH, expand=True)
        scroll_y.pack(side=RIGHT, fill=Y)
        self.tree.bind("<<TreeviewSelect>>", self.on_select_item)

        # Details / Edit Panel
        det_frame = ttk.LabelFrame(main, text="Detalhes e Parâmetros do Item Selecionado (clique na fila para editar)", padding=10)
        det_frame.pack(fill=X)

        r1 = ttk.Frame(det_frame)
        r1.pack(fill=X, pady=(0, 6))
        ttk.Label(r1, text="URL:", width=11).pack(side=LEFT)
        self.det_url_entry = ttk.Entry(r1, textvariable=self.det_url_var, font=("Segoe UI", 9))
        self.det_url_entry.pack(side=LEFT, fill=X, expand=True)

        r2 = ttk.Frame(det_frame)
        r2.pack(fill=X, pady=(0, 6))
        ttk.Label(r2, text="Nome:", width=11).pack(side=LEFT)
        self.det_name_entry = ttk.Entry(r2, textvariable=self.det_name_var, font=("Segoe UI", 9), width=32)
        self.det_name_entry.pack(side=LEFT, padx=(0, 10))

        ttk.Label(r2, text="Pasta:").pack(side=LEFT)
        self.det_dir_entry = ttk.Entry(r2, textvariable=self.det_dir_var, font=("Segoe UI", 9))
        self.det_dir_entry.pack(side=LEFT, fill=X, expand=True, padx=(4, 6))
        ttk.Button(r2, text="...", command=self.choose_detail_dir, width=4).pack(side=LEFT, padx=(0, 10))

        ttk.Label(r2, text="Conexões:").pack(side=LEFT)
        self.det_conn_combo = ttk.Combobox(
            r2, textvariable=self.det_conn_var, values=[1, 4, 8, 16, 24, 32], state="readonly", width=4
        )
        self.det_conn_combo.pack(side=LEFT, padx=(4, 0))

        r3 = ttk.Frame(det_frame)
        r3.pack(fill=X)
        ttk.Label(r3, textvariable=self.det_info_var, font=("Segoe UI", 9)).pack(side=LEFT, fill=X, expand=True)
        ttk.Button(r3, text="Salvar Alterações", command=self.save_item_details, width=18).pack(side=RIGHT)

        # Footer branding
        footer = ttk.Frame(main)
        footer.pack(fill=X, pady=(8, 0))
        ttk.Label(
            footer,
            text=f"By Calé  |  {APP_VERSION}  |  ",
            font=("Segoe UI", 8),
            foreground="#555555",
        ).pack(side=LEFT)
        link_lbl = tk.Label(
            footer,
            text="github.com/felipe-cale/fast-downloader",
            font=("Segoe UI", 8, "underline"),
            fg="#0969da",
            cursor="hand2",
        )
        link_lbl.pack(side=LEFT)
        link_lbl.bind("<Button-1>", lambda _e: webbrowser.open(REPO_URL))

    def paste_url(self):
        try:
            text = self.root.clipboard_get().strip()
            if text:
                self.url_var.set(text)
        except Exception:
            pass

    def choose_default_dir(self):
        initial = self.download_dir_var.get()
        if not os.path.isdir(initial):
            initial = "D:\\" if os.path.isdir("D:\\") else str(Path.home())
        chosen = filedialog.askdirectory(initialdir=initial, title="Escolher pasta padrão")
        if chosen:
            chosen = os.path.normpath(chosen)
            os.makedirs(chosen, exist_ok=True)
            self.download_dir_var.set(chosen)
            save_dir(chosen)

    def open_default_dir(self):
        folder = self.download_dir_var.get().strip()
        if folder:
            os.makedirs(folder, exist_ok=True)
            self._open_folder(folder)

    def choose_detail_dir(self):
        initial = self.det_dir_var.get() or self.download_dir_var.get()
        chosen = filedialog.askdirectory(initialdir=initial, title="Escolher pasta do item")
        if chosen:
            self.det_dir_var.set(os.path.normpath(chosen))

    def _get_item(self, item_id: str | None) -> DownloadItem | None:
        if not item_id:
            return None
        for it in self.items:
            if it.id == item_id:
                return it
        return None

    def add_to_queue(self, start_immediately: bool):
        raw_url = self.url_var.get().strip()
        if not raw_url or not raw_url.startswith(("http://", "https://")):
            messagebox.showwarning("URL inválida", "Informe uma URL válida começando com http:// ou https://")
            return

        dest_dir = self.download_dir_var.get().strip() or DEFAULT_DOWNLOAD_DIR
        os.makedirs(dest_dir, exist_ok=True)
        save_dir(dest_dir)

        clean_url = unwrap_url(raw_url)
        guess_name = get_filename(clean_url, {})
        item = DownloadItem(
            {
                "url": clean_url,
                "filename": guess_name,
                "dest_dir": dest_dir,
                "connections": int(self.connections_var.get() or 16),
                "status": "queued",
            }
        )

        with self._lock:
            self.items.append(item)

        self.url_var.set("")
        self._save_queue()
        self._refresh_tree()
        self.tree.selection_set(item.id)
        self.selected_id = item.id
        self._populate_details(item)

        if start_immediately:
            self._start_item(item)
        else:
            self._schedule_queue()

    def on_select_item(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            self.selected_id = None
            self.open_item_dir_btn.configure(state="disabled")
            return
        self.selected_id = sel[0]
        item = self._get_item(self.selected_id)
        if item:
            self.open_item_dir_btn.configure(state="normal")
            self._populate_details(item)
        else:
            self.open_item_dir_btn.configure(state="disabled")

    def open_selected_dir(self):
        item = self._get_item(self.selected_id)
        if not item:
            return
        target_dir = item.dest_dir or self.download_dir_var.get().strip() or DEFAULT_DOWNLOAD_DIR
        os.makedirs(target_dir, exist_ok=True)
        if os.name == "nt" and os.path.exists(item.final_path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(item.final_path)])
        elif platform.system() == "Darwin" and os.path.exists(item.final_path):
            subprocess.Popen(["open", "-R", item.final_path])
        else:
            self._open_folder(target_dir)

    def _open_folder(self, folder: str):
        if os.name == "nt":
            os.startfile(folder)
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])

    def _populate_details(self, item: DownloadItem):
        self.det_url_var.set(item.url)
        self.det_name_var.set(item.filename)
        self.det_dir_var.set(item.dest_dir)
        self.det_conn_var.set(item.connections)

        range_txt = "Sim (HTTP Range)" if item.supports_range else ("Não (conexão única)" if item.total_size else "A verificar")
        info = f"Status: {STATUS_LABELS.get(item.status, item.status)}  |  Retomada: {range_txt}"
        if item.error_msg:
            info += f"  |  Detalhe: {item.error_msg}"
        self.det_info_var.set(info)

    def save_item_details(self):
        item = self._get_item(self.selected_id)
        if not item:
            return
        if item.status in ("downloading", "probing"):
            messagebox.showinfo("Item em andamento", "Pause o download antes de editar os parâmetros deste item.")
            return

        new_url = unwrap_url(self.det_url_var.get().strip())
        new_name = sanitize_filename(self.det_name_var.get().strip())
        new_dir = self.det_dir_var.get().strip() or DEFAULT_DOWNLOAD_DIR
        new_conn = int(self.det_conn_var.get() or 16)

        if not new_url.startswith(("http://", "https://")):
            messagebox.showwarning("URL inválida", "A URL precisa começar com http:// ou https://")
            return

        os.makedirs(new_dir, exist_ok=True)

        # If URL changed, reset probe/chunks; if filename/dir changed and .part exists, move it
        if new_url != item.url:
            item.url = new_url
            item.final_url = ""
            item.chunks = []
            item.downloaded = 0
            item.total_size = 0
            item.supports_range = False
        elif (new_name != item.filename or new_dir != item.dest_dir) and os.path.exists(item.part_path):
            old_part = item.part_path
            item.filename = new_name
            item.dest_dir = new_dir
            try:
                os.replace(old_part, item.part_path)
            except OSError:
                pass

        item.filename = new_name
        item.dest_dir = new_dir
        item.connections = new_conn
        item.error_msg = ""
        if item.status == "error":
            item.status = "paused" if item.chunks else "queued"

        self._save_queue()
        self._refresh_tree()
        self._populate_details(item)

    def start_queue(self):
        self._schedule_queue()

    def resume_selected(self):
        item = self._get_item(self.selected_id)
        if not item:
            self.start_queue()
            return
        if item.status in ("queued", "paused", "error"):
            self._start_item(item)

    def pause_selected(self):
        item = self._get_item(self.selected_id)
        if not item:
            return
        ev = self._pause_events.get(item.id)
        if ev:
            ev.set()

    def remove_selected(self):
        item = self._get_item(self.selected_id)
        if not item:
            return
        if item.status in ("downloading", "probing"):
            ev = self._pause_events.get(item.id)
            if ev:
                ev.set()
            messagebox.showinfo("Pausando", "O download foi pausado. Clique em Remover novamente para excluí-lo da fila.")
            return

        existing_files = [p for p in (item.final_path, item.part_path) if os.path.exists(p)]

        dlg = tk.Toplevel(self.root)
        dlg.title("Confirmar remoção")
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.resizable(False, False)

        body = ttk.Frame(dlg, padding=16)
        body.pack(fill=BOTH, expand=True)

        ttk.Label(
            body,
            text=f"Deseja remover '{item.filename or 'este item'}' da fila de download?",
            font=("Segoe UI", 10),
            wraplength=420,
        ).pack(anchor="w", pady=(0, 10))

        delete_disk_var = tk.BooleanVar(value=False)
        if existing_files:
            ttk.Checkbutton(
                body,
                text="Apagar também o arquivo do diretório (enviar para a Lixeira)",
                variable=delete_disk_var,
            ).pack(anchor="w", pady=(0, 12))

        confirmed = {"ok": False}

        def on_confirm():
            confirmed["ok"] = True
            dlg.destroy()

        btns = ttk.Frame(body)
        btns.pack(fill=X)
        ttk.Button(btns, text="Cancelar", command=dlg.destroy, width=12).pack(side=RIGHT)
        ttk.Button(btns, text="Remover", command=on_confirm, width=12).pack(side=RIGHT, padx=(0, 8))

        self.root.wait_window(dlg)
        if not confirmed["ok"]:
            return

        if delete_disk_var.get():
            for path in existing_files:
                if os.path.exists(path):
                    if not send_to_recycle_bin(path):
                        try:
                            os.remove(path)
                        except OSError:
                            pass

        with self._lock:
            self.items = [it for it in self.items if it.id != item.id]
        self.selected_id = None
        self.open_item_dir_btn.configure(state="disabled")
        self._save_queue()
        self._refresh_tree()

    def clear_completed(self):
        with self._lock:
            self.items = [it for it in self.items if it.status != "completed"]
        self._save_queue()
        self._refresh_tree()

    def _active_count(self) -> int:
        return sum(1 for it in self.items if it.status in ("downloading", "probing"))

    def _schedule_queue(self):
        max_conc = int(self.max_concurrent_var.get() or 1)
        for it in self.items:
            if self._active_count() >= max_conc:
                break
            if it.status == "queued":
                self._start_item(it)

    def _start_item(self, item: DownloadItem):
        if item.id in self._active_threads and self._active_threads[item.id].is_alive():
            return
        ev = threading.Event()
        self._pause_events[item.id] = ev
        item.status = "probing"
        item.error_msg = ""
        t = threading.Thread(target=self._run_item, args=(item, ev), daemon=True)
        self._active_threads[item.id] = t
        t.start()

    def _run_item(self, item: DownloadItem, pause_event: threading.Event):
        try:
            session = requests.Session()
            adapter = requests.adapters.HTTPAdapter(pool_connections=item.connections, pool_maxsize=item.connections)
            session.mount("http://", adapter)
            session.mount("https://", adapter)

            # Probe only if we don't already have metadata + chunks for resume
            if not item.final_url or item.total_size == 0 or not item.chunks:
                total_size, supports_range, final_url, detected_name = probe_url(session, item.url)
                with self._lock:
                    item.total_size = total_size
                    item.supports_range = supports_range
                    item.final_url = final_url
                    if not item.filename or item.filename == "download.bin":
                        item.filename = detected_name
                    if item.id == self.selected_id:
                        self.root.after(0, lambda: self._populate_details(item))
            else:
                # Re-probe final_url in case signed CDN token expired, keeping chunks intact!
                try:
                    _, _, fresh_url, _ = probe_url(session, item.url)
                    item.final_url = fresh_url
                except Exception:
                    pass

            os.makedirs(item.dest_dir, exist_ok=True)
            part_path = item.part_path
            item.status = "downloading"

            if not item.supports_range or item.total_size < 1024 * 1024:
                item.downloaded = 0
                item.chunks = []
                self._download_single(session, item, part_path, pause_event)
            else:
                self._download_multi(session, item, part_path, pause_event)

            if pause_event.is_set():
                item.status = "paused"
                item.speed_bps = 0.0
                self._save_queue()
                return

            # Completed! Rename .part -> final filename
            final_dest = unique_filepath(item.dest_dir, item.filename)
            os.replace(part_path, final_dest)
            item.filename = os.path.basename(final_dest)
            item.status = "completed"
            item.speed_bps = 0.0
            item.chunks = []
            self._save_queue()
            self.root.after(0, self._schedule_queue)

        except Exception as exc:
            item.status = "error"
            item.speed_bps = 0.0
            item.error_msg = str(exc)
            self._save_queue()
            self.root.after(0, self._schedule_queue)

    def _download_single(self, session: requests.Session, item: DownloadItem, part_path: str, pause_event: threading.Event):
        headers = {"User-Agent": USER_AGENT}
        last_t = time.time()
        last_bytes = 0
        with session.get(item.final_url, headers=headers, stream=True, timeout=30) as r:
            r.raise_for_status()
            with open(part_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=256 * 1024):
                    if pause_event.is_set():
                        return
                    if chunk:
                        f.write(chunk)
                        with self._lock:
                            item.downloaded += len(chunk)
                            now = time.time()
                            dt = now - last_t
                            if dt >= 0.3:
                                item.speed_bps = (item.downloaded - last_bytes) / dt
                                last_t = now
                                last_bytes = item.downloaded

    def _download_multi(self, session: requests.Session, item: DownloadItem, part_path: str, pause_event: threading.Event):
        total = item.total_size
        # Initialize chunks and pre-allocate .part if fresh or size mismatch
        if not item.chunks or not os.path.exists(part_path) or os.path.getsize(part_path) != total:
            with open(part_path, "wb") as f:
                f.truncate(total)
            conns = max(1, item.connections)
            part_size = total // conns
            item.chunks = []
            for i in range(conns):
                s = i * part_size
                e = total - 1 if i == conns - 1 else (s + part_size - 1)
                item.chunks.append([s, s, e])  # [start, current_pos, end]
            item.downloaded = 0
            self._save_queue()
        else:
            # Recompute downloaded from persisted chunks
            item.downloaded = sum(max(0, c[1] - c[0]) for c in item.chunks)

        speed_state = {"t": time.time(), "bytes": item.downloaded}

        def worker(chunk_idx: int):
            c = item.chunks[chunk_idx]
            if c[1] > c[2]:
                return  # Already finished

            retries = 4
            for attempt in range(retries):
                if pause_event.is_set():
                    return
                try:
                    cur = c[1]
                    end = c[2]
                    if cur > end:
                        return
                    headers = {"User-Agent": USER_AGENT, "Range": f"bytes={cur}-{end}"}
                    with session.get(item.final_url, headers=headers, stream=True, timeout=30) as r:
                        if r.status_code in (401, 403, 404, 410, 416):
                            r.raise_for_status()
                        r.raise_for_status()
                        with open(part_path, "r+b") as f:
                            f.seek(cur)
                            for data in r.iter_content(chunk_size=256 * 1024):
                                if pause_event.is_set():
                                    return
                                if data:
                                    f.write(data)
                                    n = len(data)
                                    with self._lock:
                                        c[1] += n
                                        item.downloaded += n
                                        now = time.time()
                                        dt = now - speed_state["t"]
                                        if dt >= 0.35:
                                            item.speed_bps = (item.downloaded - speed_state["bytes"]) / dt
                                            speed_state["t"] = now
                                            speed_state["bytes"] = item.downloaded
                    return
                except requests.HTTPError as http_err:
                    status = http_err.response.status_code if http_err.response is not None else 0
                    if status in (401, 403, 404, 410, 416) or attempt == retries - 1 or pause_event.is_set():
                        raise
                    time.sleep(1.5 * (attempt + 1))
                except Exception:
                    if attempt == retries - 1 or pause_event.is_set():
                        raise
                    time.sleep(1.5 * (attempt + 1))

        with ThreadPoolExecutor(max_workers=len(item.chunks)) as executor:
            futures = [executor.submit(worker, idx) for idx in range(len(item.chunks))]
            for fut in as_completed(futures):
                fut.result()

    def _format_row(self, it: DownloadItem) -> tuple:
        status_str = STATUS_LABELS.get(it.status, it.status)
        if it.total_size > 0:
            pct = min(100.0, (it.downloaded * 100.0) / it.total_size)
            prog_str = f"{pct:5.1f}%"
            size_str = f"{format_bytes(it.downloaded)} / {format_bytes(it.total_size)}"
        else:
            prog_str = "100.0%" if it.status == "completed" else "--"
            size_str = format_bytes(it.downloaded)

        if it.status == "downloading" and it.speed_bps > 0:
            mbs = it.speed_bps / (1024 * 1024)
            mbps = (it.speed_bps * 8) / 1_000_000
            speed_str = f"{mbs:.2f} MB/s ({mbps:.1f} Mbps)"
            eta_str = format_eta((it.total_size - it.downloaded) / it.speed_bps) if it.total_size > it.downloaded else "--"
        else:
            speed_str = "--"
            eta_str = "00m 00s" if it.status == "completed" else "--"

        return (it.filename or "download.bin", status_str, prog_str, size_str, speed_str, eta_str, str(it.connections))

    def _refresh_tree(self):
        existing = set(self.tree.get_children())
        current_ids = {it.id for it in self.items}

        for old_id in existing - current_ids:
            self.tree.delete(old_id)

        for it in self.items:
            vals = self._format_row(it)
            if it.id in existing:
                self.tree.item(it.id, values=vals)
            else:
                self.tree.insert("", END, iid=it.id, values=vals)

    def _poll_ui(self):
        self._refresh_tree()
        if self.selected_id:
            sel_item = self._get_item(self.selected_id)
            if sel_item and sel_item.status in ("downloading", "probing", "completed", "error"):
                range_txt = "Sim (HTTP Range)" if sel_item.supports_range else ("Não (conexão única)" if sel_item.total_size else "A verificar")
                info = f"Status: {STATUS_LABELS.get(sel_item.status, sel_item.status)}  |  Retomada: {range_txt}"
                if sel_item.status == "downloading" and sel_item.speed_bps > 0 and sel_item.total_size > sel_item.downloaded:
                    info += f"  |  Restante: {format_eta((sel_item.total_size - sel_item.downloaded) / sel_item.speed_bps)}"
                if sel_item.error_msg:
                    info += f"  |  Detalhe: {sel_item.error_msg}"
                self.det_info_var.set(info)

        # Periodically persist chunk progress while downloading so even power loss / crash can resume
        now = time.time()
        if any(it.status == "downloading" for it in self.items) and now - self._last_save_time >= 2.0:
            self._last_save_time = now
            self._save_queue()

        self.root.after(250, self._poll_ui)

    def _on_close(self):
        for ev in self._pause_events.values():
            ev.set()
        self._save_queue()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = FastDownloaderApp(root)
    root.mainloop()
