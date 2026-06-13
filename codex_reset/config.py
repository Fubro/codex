import os
import platform
import subprocess


BACKEND_API = "https://chatgpt.com/backend-api"
REFERRAL_KEY = "codex_referral_persistent_invite"
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "change_me_in_production")
SELF_USE_MODE = os.environ.get("SELF_USE_MODE", "true").strip().lower() in {"1", "true", "yes", "on"}


def resolve_proxy_url() -> str:
    """Resolve proxy from env or macOS system settings."""
    for key in ("CHATGPT_PROXY", "HTTPS_PROXY", "https_proxy"):
        if key in os.environ:
            return os.environ.get(key, "").strip()

    if platform.system() != "Darwin":
        return ""

    try:
        result = subprocess.run(
            ["networksetup", "-getwebproxy", "Wi-Fi"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if result.returncode == 0:
            lines = result.stdout.strip().split("\n")
            enabled = False
            server = None
            port = None
            for line in lines:
                if line.startswith("Enabled:"):
                    enabled = "Yes" in line
                elif line.startswith("Server:"):
                    server = line.split(":", 1)[1].strip()
                elif line.startswith("Port:"):
                    port = line.split(":", 1)[1].strip()
            if enabled and server and port:
                return f"http://{server}:{port}"
    except Exception:
        pass

    return ""


DEFAULT_PROXY = resolve_proxy_url()
PROXIES = {"https": DEFAULT_PROXY, "http": DEFAULT_PROXY} if DEFAULT_PROXY else {}
