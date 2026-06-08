"""Print non-loopback IPv4 addresses of this machine (one per line)."""
import socket


def collect() -> list[str]:
    seen: set[str] = set()
    out: list[str] = []

    def add(ip: str) -> None:
        if ip.startswith("127.") or ip in seen:
            return
        seen.add(ip)
        out.append(ip)

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass

    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            add(ip)
    except OSError:
        pass

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        add(s.getsockname()[0])
        s.close()
    except OSError:
        pass

    return out


if __name__ == "__main__":
    for addr in collect():
        print(addr)
