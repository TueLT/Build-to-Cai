"""Chạy Chromium và ứng dụng desktop trong sandbox (Spec 170 §3, ADR 032 §2).

- Backend local: bubblewrap — namespace riêng (`--unshare-all --share-net`), `/usr` chỉ đọc, chỉ một danh sách
  `/etc` cần thiết, `/tmp` riêng, home của phiên là thư mục duy nhất ghi được. Mạng dùng chung namespace của host nhưng
  Chromium chỉ ra ngoài qua proxy egress của phiên.
- Container ECS (`Dockerfile.desktop`): task Fargate là sandbox (`mode="none"`), process chạy user không phải root.
- Chính sách enterprise của Chromium bind vào `/etc/chromium/policies/managed` trong sandbox: chặn `file://` và trang
  nội bộ, tắt trình quản lý mật khẩu, autofill, đồng bộ, thông báo, camera, micro, hộp chọn file.
"""

import functools
import json
import os
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field

CHROMIUM_ENV = "CAI_COMPUTER_CHROMIUM"
SANDBOX_HOME = "/home/cai"
POLICY_DIR_IN_SANDBOX = "/etc/chromium/policies"

# /etc tối thiểu cho Chromium, GTK, font, DNS, chứng chỉ; không bind cả /etc (shadow, credstore, cấu hình host…).
_ETC_ENTRIES = ("alternatives", "ca-certificates", "ca-certificates.conf", "ssl", "pki", "fonts", "ld.so.cache",
                "ld.so.conf", "ld.so.conf.d", "localtime", "nsswitch.conf", "hosts", "host.conf", "resolv.conf",
                "gai.conf", "mime.types", "passwd", "group", "X11", "gtk-3.0", "xdg", "machine-id", "os-release",
                "lsb-release", "locale.alias", "pango", "gtk-2.0")

CHROMIUM_POLICY = {
    "URLBlocklist": ["file://*", "view-source:*", "chrome://*", "chrome-untrusted://*", "devtools://*",
                     "chrome-extension://*"],
    "URLAllowlist": ["chrome://newtab", "chrome://new-tab-page", "about:blank"],
    "PasswordManagerEnabled": False,
    "AutofillAddressEnabled": False,
    "AutofillCreditCardEnabled": False,
    "BrowserSignin": 0,
    "SyncDisabled": True,
    "DefaultNotificationsSetting": 2,
    "DefaultGeolocationSetting": 2,
    "AudioCaptureAllowed": False,
    "VideoCaptureAllowed": False,
    "AllowFileSelectionDialogs": False,
    "PromptForDownloadLocation": False,
    "MetricsReportingEnabled": False,
    "BackgroundModeEnabled": False,
    "TranslateEnabled": False,
    "SearchSuggestEnabled": False,
    "NetworkPredictionOptions": 2,
    "SpellcheckEnabled": False,
    "UrlKeyedAnonymizedDataCollectionEnabled": False,
    "HomepageLocation": "about:blank",
    "NewTabPageLocation": "about:blank",
}


class SandboxUnavailable(RuntimeError):
    """Không có sandbox dùng được ở môi trường này (fail closed theo Spec 170 §3)."""


def find_chromium() -> str:
    explicit = os.environ.get(CHROMIUM_ENV, "").strip()
    if explicit:
        if not os.access(explicit, os.X_OK):
            raise SandboxUnavailable(f"{CHROMIUM_ENV} không trỏ tới file chạy được")
        return explicit
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        path = shutil.which(name)
        if path:
            return path
    for candidate in _installed_browsers():  # máy của chính người dùng (helper, Spec 173 §4): Chrome/Edge đã cài
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ""), "/opt/pw-browsers",
             os.path.expanduser("~/.cache/ms-playwright")]
    for root in filter(None, roots):
        if not os.path.isdir(root):
            continue
        for entry in sorted(os.listdir(root), reverse=True):
            if not entry.startswith("chromium-"):
                continue
            for sub in ("chrome-linux64", "chrome-linux"):
                candidate = os.path.join(root, entry, sub, "chrome")
                if os.access(candidate, os.X_OK):
                    return candidate
    raise SandboxUnavailable("Không tìm thấy Chromium; đặt CAI_COMPUTER_CHROMIUM")


def _installed_browsers() -> list[str]:
    if os.name == "nt":
        roots = [os.environ.get(name, "") for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        relative = (r"Google\Chrome\Application\chrome.exe", r"Chromium\Application\chrome.exe",
                    r"Microsoft\Edge\Application\msedge.exe")
        return [os.path.join(root, rel) for root in filter(None, roots) for rel in relative]
    apps = ("Google Chrome.app/Contents/MacOS/Google Chrome", "Chromium.app/Contents/MacOS/Chromium",
            "Microsoft Edge.app/Contents/MacOS/Microsoft Edge")
    return [os.path.join(root, app) for root in ("/Applications", os.path.expanduser("~/Applications")) for app in apps]


@functools.lru_cache(maxsize=1)
def bubblewrap_available() -> bool:
    path = shutil.which("bwrap")
    if not path:
        return False
    try:
        result = subprocess.run([path, "--ro-bind", "/", "/", "--unshare-all", "--share-net", "--die-with-parent",
                                 "true"], capture_output=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


@dataclass
class SandboxSpec:
    """Một lần chạy trong sandbox: home ghi được, các bind thêm (socket X, Xauthority, chính sách Chromium)."""

    home: str
    mode: str = "bwrap"  # "bwrap" | "none"
    workdir: str | None = None  # thư mục làm việc dưới home
    ro_binds: list[tuple[str, str]] = field(default_factory=list)
    binds: list[tuple[str, str]] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)

    def command(self, argv: Sequence[str]) -> list[str]:
        if self.mode == "none":
            return list(argv)
        if self.mode != "bwrap":
            raise SandboxUnavailable(f"sandbox không hỗ trợ: {self.mode}")
        cmd = ["bwrap", "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64",
               "/lib64", "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin", "--proc", "/proc",
               "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/tmp/.X11-unix", "--dir", "/run",
               "--unshare-all", "--share-net", "--die-with-parent", "--new-session", "--cap-drop", "ALL"]
        for entry in _ETC_ENTRIES:
            source = os.path.join("/etc", entry)
            if os.path.exists(source):
                cmd += ["--ro-bind", source, source]
        if os.path.isdir("/opt"):
            for entry in sorted(os.listdir("/opt")):
                # Chỉ thư mục trình duyệt (Chromium của Playwright); không lộ phần còn lại của /opt.
                if entry in ("pw-browsers", "google", "chromium"):
                    cmd += ["--ro-bind", os.path.join("/opt", entry), os.path.join("/opt", entry)]
        cmd += ["--bind", self.home, SANDBOX_HOME, "--chdir", self.home_path(self.workdir or "")]
        for source, target in self.ro_binds:
            cmd += ["--ro-bind", source, target]
        for source, target in self.binds:
            cmd += ["--bind", source, target]
        cmd += ["--clearenv", "--setenv", "HOME", SANDBOX_HOME, "--setenv", "PATH", "/usr/bin:/bin",
                "--setenv", "LANG", "C.UTF-8", "--setenv", "TZ", os.environ.get("TZ", "Asia/Ho_Chi_Minh")]
        for key, value in self.env.items():
            cmd += ["--setenv", key, value]
        return cmd + ["--", *argv]

    def environ(self) -> dict[str, str]:
        """Environment cho chế độ `none` (bwrap tự đặt qua `--setenv`)."""
        if self.mode == "bwrap":
            return {}
        base = {"HOME": self.home, "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8",
                "TZ": os.environ.get("TZ", "Asia/Ho_Chi_Minh")}
        return {**base, **self.env}

    def cwd(self) -> str | None:
        """Thư mục làm việc cho chế độ `none` (bwrap dùng `--chdir`)."""
        return None if self.mode == "bwrap" else os.path.join(self.home, self.workdir or "")

    def home_path(self, *parts: str) -> str:
        """Đường dẫn bên trong sandbox (Chromium nhìn thấy) cho một mục dưới home."""
        root = SANDBOX_HOME if self.mode == "bwrap" else self.home
        return os.path.join(root, *parts)


def write_chromium_policy(directory: str, *, download_dir: str) -> str:
    """Ghi `managed/cai.json`; trả thư mục cha để bind vào `/etc/chromium/policies`."""
    managed = os.path.join(directory, "managed")
    os.makedirs(managed, exist_ok=True)
    policy = {**CHROMIUM_POLICY, "DownloadDirectory": download_dir}
    with open(os.path.join(managed, "cai.json"), "w", encoding="utf-8") as handle:
        json.dump(policy, handle)
    return directory


def chromium_args(*, profile_dir: str, proxy_port: int, viewport: tuple[int, int], headless: bool,
                  root: bool) -> list[str]:
    width, height = viewport
    args = [
        "--remote-debugging-pipe",
        f"--user-data-dir={profile_dir}",
        f"--proxy-server=http://127.0.0.1:{proxy_port}",
        "--proxy-bypass-list=<-loopback>",
        "--disable-quic",
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-default-apps",
        "--disable-domain-reliability",
        "--disable-breakpad",
        "--no-pings",
        "--disable-sync",
        "--disable-features=Translate,MediaRouter,OptimizationHints,AutofillServerCommunication,PasswordManagerOnboarding",
        "--no-first-run",
        "--no-default-browser-check",
        "--password-store=basic",
        "--use-mock-keychain",
        "--lang=vi-VN",
        "--disable-dev-shm-usage",
    ]
    if headless:
        args += ["--headless=new", f"--window-size={width},{height}", "--hide-scrollbars", "--mute-audio"]
    else:
        args += ["--start-maximized", "--window-position=0,0", f"--window-size={width},{height}"]
    if root:
        # Chạy dưới root trong sandbox ngoài (bubblewrap/Fargate): sandbox của Chromium cần user namespace lồng.
        # `--test-type` bỏ thanh cảnh báo cờ không hỗ trợ trên màn hình desktop.
        args += ["--no-sandbox", "--test-type"]
    return args + ["about:blank"]
