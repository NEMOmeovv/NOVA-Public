import socket
from datetime import datetime

from ..instance_config import llm_host, llm_port, network_probe_host


def _port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def get_runtime_status() -> dict:
    return {
        "nova_backend": _port_open("127.0.0.1", 8765),
        "local_llm": _port_open(llm_host(), llm_port()),
        "caddy_admin": _port_open("127.0.0.1", 2019),
    }


def get_datetime_status() -> dict:
    now = datetime.now().astimezone()
    return {
        "iso": now.isoformat(timespec="seconds"),
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M:%S"),
        "timezone": now.tzname(),
        "weekday": now.strftime("%A"),
    }


def get_network_status() -> dict:
    hostname = socket.gethostname()
    addresses = []
    try:
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip not in addresses and not ip.startswith("127."):
                addresses.append(ip)
    except OSError:
        pass

    if not addresses:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((network_probe_host(), 9))
                addresses.append(sock.getsockname()[0])
        except OSError:
            pass

    return {
        "hostname": hostname,
        "ipv4": addresses,
    }
