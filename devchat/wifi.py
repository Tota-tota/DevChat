import ipaddress
import json
import os
import re
import ssl
import subprocess
import threading
from pathlib import Path

from .http_server import DevChatServer, handler_for


def home_ip(settings, network):
    if not settings.get("adapter"):
        return settings["address"]
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    query = """
    $ErrorActionPreference='Stop'
    $profile=Get-NetConnectionProfile | Where-Object {
        $_.InstanceID -eq $env:DEVCHAT_ADAPTER -and $_.Name -eq $env:DEVCHAT_HOME
    }
    if ($profile) {
        Get-NetIPAddress -InterfaceIndex $profile.InterfaceIndex -AddressFamily IPv4 -AddressState Preferred |
            Where-Object PrefixLength -eq 24 | Select-Object -ExpandProperty IPAddress
    }
    """
    result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", query],
        env=dict(os.environ, DEVCHAT_ADAPTER=settings["adapter"], DEVCHAT_HOME=settings["profile"]),
        capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    if not result.returncode:
        for ip in result.stdout.decode("ascii").split():
            if ipaddress.IPv4Address(ip) in network:
                return ip
    return None


def watch_wifi(app, folder, stop):
    config = folder / "lan.json"
    if not config.is_file():
        return
    lan = None
    try:
        settings, network, password, tls = _load_wifi_config(folder, config)
        while not stop.is_set():
            try:
                ip = home_ip(settings, network)
            except Exception:
                ip = None
            if lan and ip != lan.server_address[0]:
                lan.shutdown()
                lan.server_close()
                lan = None
            if ip and not lan:
                try:
                    handler = handler_for(app, ip, password, settings.get("dns"))
                    lan = DevChatServer((ip, 8766), handler, tls, network)
                    threading.Thread(target=lan.serve_forever, daemon=True).start()
                    print(f"DevChat Wi-Fi: https://{settings.get('dns') or ip}:8766 ({ip})", flush=True)
                except OSError:
                    print("DevChat Wi-Fi: адрес недоступен, повторю подключение.", flush=True)
            stop.wait(20)
    except (OSError, ValueError, KeyError):
        print("DevChat Wi-Fi: проверь настройки и сертификат. Чат доступен на ПК.", flush=True)
    finally:
        if lan:
            lan.shutdown()
            lan.server_close()


def _load_wifi_config(folder, config):
    settings = json.loads(config.read_text(encoding="utf-8-sig"))
    address = ipaddress.IPv4Address(settings["address"])
    if not any(address in ipaddress.IPv4Network(n) for n in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError()
    network = ipaddress.IPv4Network(f"{address}/24", strict=False)
    password = (folder / "lan-password.txt").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", password):
        raise ValueError()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(folder / "lan-server.pem", folder / "lan-server-key.pem")
    return settings, network, password, tls
