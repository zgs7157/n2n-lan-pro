#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""n2n LAN · 房间出口（Room Egress）

把「已经在房间里」的这台电脑当成一个出口代理，让别的设备（例如 iPhone 上的
Tailscale）通过本机访问房间里的 10.x 网段。

用法：
    python room_egress.py                      # 自动探测 Tailscale 100.x 地址，端口 10808
    python room_egress.py --port 10808
    python room_egress.py --bind 0.0.0.0 --allow 10.0.0.0/8   # 更宽松的绑定
    python room_egress.py --user u --pass p    # 打开认证（HTTP Basic / SOCKS5 用户名密码）
    python room_egress.py --allow-any          # 放开目标限制（当作通用代理用，谨慎）

同一个端口同时说两种协议，自动识别：
    - SOCKS5（CONNECT，用户名密码可选）
    - HTTP 代理（CONNECT 隧道 + absolute-URI 请求）

默认只允许连到房间网段（10.0.0.0/8）与 Tailscale 自己的 100.64.0.0/10，
避免自己的电脑变成一个任人使用的开放代理。域名目标默认拒绝（房间里没有 DNS）。

只依赖 Python 标准库（3.8+）。
"""

import argparse
import asyncio
import base64
import ipaddress
import socket
import struct
import sys
import time

SOCKS5_VERSION = 0x05
DEFAULT_PORT = 10808
DEFAULT_ALLOW = ["10.0.0.0/8", "100.64.0.0/10"]
CONNECT_TIMEOUT = 15.0
BUF = 65536


# ---------------------------------------------------------------- 工具


def now():
    return time.strftime("%H:%M:%S")


def log(verbose, msg):
    if verbose:
        print("[%s] %s" % (now(), msg), flush=True)


def tailscale_ipv4():
    """从本机接口里找 100.64.0.0/10 的地址（Tailscale CGNAT 段）。"""
    candidates = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addr = info[4][0]
            if ipaddress.ip_address(addr) in ipaddress.ip_network("100.64.0.0/10"):
                candidates.append(addr)
    except Exception:
        pass
    if candidates:
        return candidates[0]
    # 兜底：连一个外部地址看本机出口 IP（Tailscale 开着时不一定命中，仅作补充）
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.0)
        s.connect(("100.100.100.100", 80))
        addr = s.getsockname()[0]
        s.close()
        if ipaddress.ip_address(addr) in ipaddress.ip_network("100.64.0.0/10"):
            return addr
    except Exception:
        pass
    return ""


def build_allowlist(items):
    nets = []
    for item in items:
        try:
            nets.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            print("忽略无法解析的网段：%s" % item, file=sys.stderr)
    return nets


def ip_allowed(ip_text, nets):
    try:
        ip = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    return any(ip in n for n in nets)


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%d B" % n


# ---------------------------------------------------------------- 双向泵


async def pump(reader, writer, label, stats):
    try:
        while True:
            chunk = await reader.read(BUF)
            if not chunk:
                break
            stats[label] += len(chunk)
            writer.write(chunk)
            await writer.drain()
    except (ConnectionResetError, BrokenPipeError, asyncio.IncompleteReadError):
        pass
    except OSError:
        pass
    finally:
        try:
            if writer.can_write_eof():
                writer.write_eof()
        except Exception:
            pass


async def pipe_both(client_r, client_w, remote_r, remote_w):
    stats = {"up": 0, "down": 0}
    await asyncio.gather(
        pump(client_r, remote_w, "up", stats),
        pump(remote_r, client_w, "down", stats),
    )
    return stats["up"], stats["down"]


# ---------------------------------------------------------------- 目标连接


class Egress:
    def __init__(self, allow_nets, allow_any, user, password, verbose):
        self.allow_nets = allow_nets
        self.allow_any = allow_any
        self.user = user
        self.password = password
        self.verbose = verbose

    def check_target(self, host, port):
        """返回 (ok, 提示)。域名默认拒绝：房间里没有 DNS。"""
        if port <= 0 or port > 65535:
            return False, "端口非法"
        if self.allow_any:
            return True, ""
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is None:
            return False, "域名目标被拒绝（房间内没有 DNS，请直接用 IP）"
        if not ip_allowed(str(ip), self.allow_nets):
            return False, "目标 %s 不在允许网段内" % ip
        return True, ""

    async def open_target(self, host, port):
        return await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout=CONNECT_TIMEOUT
        )

    def need_auth(self):
        return bool(self.user and self.password)

    def auth_ok(self, user, password):
        return user == self.user and password == self.password


# ---------------------------------------------------------------- SOCKS5


async def handle_socks5(reader, writer, peer, eg):
    # 已经读掉版本号 0x05
    try:
        nmethods = (await reader.readexactly(1))[0]
        methods = await reader.readexactly(nmethods)
    except asyncio.IncompleteReadError:
        return

    if eg.need_auth():
        if 0x02 not in methods:
            writer.write(b"\x05\xff")
            await writer.drain()
            writer.close()
            return
        writer.write(b"\x05\x02")
        await writer.drain()
        try:
            _ver = (await reader.readexactly(1))[0]
            ulen = (await reader.readexactly(1))[0]
            user = (await reader.readexactly(ulen)).decode("utf-8", "replace")
            plen = (await reader.readexactly(1))[0]
            password = (await reader.readexactly(plen)).decode("utf-8", "replace")
        except asyncio.IncompleteReadError:
            writer.close()
            return
        if not eg.auth_ok(user, password):
            writer.write(b"\x01\x01")
            await writer.drain()
            writer.close()
            return
        writer.write(b"\x01\x00")
        await writer.drain()
    else:
        if 0x00 not in methods:
            writer.write(b"\x05\xff")
            await writer.drain()
            writer.close()
            return
        writer.write(b"\x05\x00")
        await writer.drain()

    try:
        _ver, cmd, _rsv, atyp = await reader.readexactly(4)
        if atyp == 0x01:
            host = socket.inet_ntoa(await reader.readexactly(4))
        elif atyp == 0x04:
            host = socket.inet_ntop(socket.AF_INET6, await reader.readexactly(16))
        elif atyp == 0x03:
            ln = (await reader.readexactly(1))[0]
            host = (await reader.readexactly(ln)).decode("utf-8", "replace")
        else:
            writer.write(b"\x05\x08\x00\x01" + b"\x00" * 6)
            await writer.drain()
            writer.close()
            return
        port = struct.unpack("!H", await reader.readexactly(2))[0]
    except asyncio.IncompleteReadError:
        writer.close()
        return

    def reply(code, bind_host="0.0.0.0", bind_port=0):
        try:
            packed = socket.inet_aton(bind_host)
        except OSError:
            packed = b"\x00\x00\x00\x00"
        return b"\x05" + bytes([code, 0x00, 0x01]) + packed + struct.pack("!H", bind_port)

    if cmd != 0x01:  # 只支持 CONNECT
        writer.write(reply(0x07))
        await writer.drain()
        log(eg.verbose, "%s SOCKS5 拒绝：不支持命令 %d" % (peer, cmd))
        writer.close()
        return

    ok, why = eg.check_target(host, port)
    if not ok:
        writer.write(reply(0x02))
        await writer.drain()
        log(eg.verbose, "%s SOCKS5 拒绝 %s:%d — %s" % (peer, host, port, why))
        writer.close()
        return

    try:
        remote_r, remote_w = await eg.open_target(host, port)
    except Exception as exc:
        writer.write(reply(0x05))
        await writer.drain()
        log(eg.verbose, "%s SOCKS5 连不上 %s:%d — %s" % (peer, host, port, exc))
        writer.close()
        return

    t0 = time.time()
    writer.write(reply(0x00))
    await writer.drain()
    up, down = await pipe_both(reader, writer, remote_r, remote_w)
    log(eg.verbose, "%s SOCKS5 %s:%d 结束 ↑%s ↓%s %.1fs"
        % (peer, host, port, human(up), human(down), time.time() - t0))
    remote_w.close()
    writer.close()


# ---------------------------------------------------------------- HTTP 代理


async def handle_http(head, reader, writer, peer, eg):
    """head 是已经读到的请求头字节（不含正文）。"""
    while b"\r\n\r\n" not in head:
        chunk = await reader.read(4096)
        if not chunk:
            writer.close()
            return
        head += chunk
        if len(head) > 65536:
            writer.write(b"HTTP/1.1 431 Request Header Fields Too Large\r\n\r\n")
            await writer.drain()
            writer.close()
            return

    header_blob, rest = head.split(b"\r\n\r\n", 1)
    lines = header_blob.split(b"\r\n")
    try:
        method, target, version = lines[0].decode("latin-1").split(" ")
    except ValueError:
        writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
        await writer.drain()
        writer.close()
        return

    headers = []
    auth_value = ""
    for raw in lines[1:]:
        if not raw:
            continue
        name, _, value = raw.partition(b":")
        key = name.strip().lower()
        if key in (b"proxy-connection", b"proxy-authorization"):
            if key == b"proxy-authorization":
                auth_value = value.strip().decode("latin-1")
            continue
        headers.append((name.strip(), value.strip()))

    if eg.need_auth():
        ok = False
        if auth_value.lower().startswith("basic "):
            try:
                raw = base64.b64decode(auth_value.split(None, 1)[1]).decode("utf-8", "replace")
                user, _, password = raw.partition(":")
                ok = eg.auth_ok(user, password)
            except Exception:
                ok = False
        if not ok:
            writer.write(
                b"HTTP/1.1 407 Proxy Authentication Required\r\n"
                b"Proxy-Authenticate: Basic realm=\"n2n-lan room egress\"\r\n"
                b"Content-Length: 0\r\n\r\n"
            )
            await writer.drain()
            writer.close()
            return

    if method.upper() == "CONNECT":
        host, _, port_text = target.rpartition(":")
        try:
            port = int(port_text)
        except ValueError:
            writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            await writer.drain()
            writer.close()
            return
        host = host.strip("[]")
        ok, why = eg.check_target(host, port)
        if not ok:
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            log(eg.verbose, "%s CONNECT 拒绝 %s:%d — %s" % (peer, host, port, why))
            writer.close()
            return
        try:
            remote_r, remote_w = await eg.open_target(host, port)
        except Exception as exc:
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            log(eg.verbose, "%s CONNECT 连不上 %s:%d — %s" % (peer, host, port, exc))
            writer.close()
            return
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()
        if rest:
            remote_w.write(rest)
            await remote_w.drain()
        t0 = time.time()
        up, down = await pipe_both(reader, writer, remote_r, remote_w)
        log(eg.verbose, "%s CONNECT %s:%d 结束 ↑%s ↓%s %.1fs"
            % (peer, host, port, human(up), human(down), time.time() - t0))
        remote_w.close()
        writer.close()
        return

    # 普通代理请求：absolute-URI → origin-form
    if not target.lower().startswith("http://"):
        writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
        await writer.drain()
        writer.close()
        return
    without_scheme = target[len("http://"):]
    hostport, _, path = without_scheme.partition("/")
    path = "/" + path if path else "/"
    host, _, port_text = hostport.partition(":")
    port = int(port_text) if port_text.isdigit() else 80
    ok, why = eg.check_target(host, port)
    if not ok:
        writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
        await writer.drain()
        log(eg.verbose, "%s HTTP 拒绝 %s:%d — %s" % (peer, host, port, why))
        writer.close()
        return
    try:
        remote_r, remote_w = await eg.open_target(host, port)
    except Exception as exc:
        writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
        await writer.drain()
        log(eg.verbose, "%s HTTP 连不上 %s:%d — %s" % (peer, host, port, exc))
        writer.close()
        return

    out = [b"%s %s HTTP/1.1" % (method.encode(), path.encode("latin-1"))]
    for name, value in headers:
        out.append(name + b": " + value)
    out.append(b"Connection: close")
    remote_w.write(b"\r\n".join(out) + b"\r\n\r\n")
    if rest:
        remote_w.write(rest)
    await remote_w.drain()
    t0 = time.time()
    up, down = await pipe_both(reader, writer, remote_r, remote_w)
    log(eg.verbose, "%s HTTP %s%s 结束 ↑%s ↓%s %.1fs"
        % (peer, host, path, human(up), human(down), time.time() - t0))
    remote_w.close()
    writer.close()


# ---------------------------------------------------------------- 入口


async def handle_client(reader, writer, eg):
    peer = "%s:%s" % writer.get_extra_info("peername")[:2]
    try:
        first = await reader.readexactly(1)
    except (asyncio.IncompleteReadError, ConnectionResetError):
        writer.close()
        return

    if first == b"\x05":
        await handle_socks5(reader, writer, peer, eg)
        return
    head = first
    try:
        await handle_http(head, reader, writer, peer, eg)
    except (ConnectionResetError, BrokenPipeError, OSError):
        try:
            writer.close()
        except Exception:
            pass


async def main_async(args):
    allow_nets = build_allowlist(args.allow)
    eg = Egress(allow_nets, args.allow_any, args.user, args.password, args.verbose)

    bind_ip = args.bind
    if not bind_ip:
        guessed = tailscale_ipv4()
        bind_ip = guessed or "127.0.0.1"
        if not guessed:
            print("提示：没探测到 Tailscale 地址，先绑到 127.0.0.1；可用 --bind 指定。", flush=True)

    server = await asyncio.start_server(
        lambda r, w: handle_client(r, w, eg), host=bind_ip, port=args.port, reuse_address=True
    )
    allow_text = ", ".join(str(n) for n in allow_nets) + (" + 任意" if args.allow_any else "")
    print("房间出口已启动", flush=True)
    print("  监听       : %s:%d  (SOCKS5 + HTTP 代理共用)" % (bind_ip, args.port), flush=True)
    print("  允许目标   : %s" % allow_text, flush=True)
    print("  认证       : %s" % ("用户名密码" if eg.need_auth() else "无"), flush=True)
    print("  使用前提   : 这台电脑已经连上房间（TAP 网卡拿到 10.x 地址）", flush=True)
    print("  用法示例   : 手机 Wi-Fi 代理填 %s 端口 %d；或 App 里填 socks5://%s:%d"
          % (bind_ip, args.port, bind_ip, args.port), flush=True)
    print("  Ctrl+C 退出", flush=True)
    async with server:
        await server.serve_forever()


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="n2n LAN 房间出口：SOCKS5 + HTTP 代理")
    p.add_argument("--bind", default="", help="监听地址，默认自动用 Tailscale 的 100.x 地址")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="监听端口，默认 %d" % DEFAULT_PORT)
    p.add_argument("--allow", action="append", default=None,
                   help="允许的目标网段，可重复；默认 %s" % ",".join(DEFAULT_ALLOW))
    p.add_argument("--allow-any", action="store_true", help="放开目标限制（当通用代理用）")
    p.add_argument("--user", default="", help="认证用户名（与 --pass 同时给才启用）")
    p.add_argument("--pass", dest="password", default="", help="认证密码")
    p.add_argument("--verbose", action="store_true", help="打印每条连接")
    p.add_argument("--show-ip", action="store_true", help="只打印探测到的 Tailscale 地址后退出")
    args = p.parse_args(argv)
    if args.allow is None:
        args.allow = list(DEFAULT_ALLOW)
    return args


def main(argv=None):
    args = parse_args(argv)
    if args.show_ip:
        print(tailscale_ipv4() or "(未探测到)")
        return 0
    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        print("\n已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
