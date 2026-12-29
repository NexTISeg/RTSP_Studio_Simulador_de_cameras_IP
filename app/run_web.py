import os, re, asyncio, socket, uvicorn
from common import get, put, syslog, REAL

PORT = int(os.environ["WEB_PORT"]); d = os.environ.get("DATA_DIR", "/data") + "/certs"
tls = get("https") == "1" and os.path.exists(f"{d}/cert.pem") and os.path.exists(f"{d}/key.pem")

async def pipe(r, w):
    try:
        while True:
            b = await r.read(65536)
            if not b: break
            w.write(b); await w.drain()
    except Exception: pass
    finally:
        try: w.close()
        except Exception: pass

def make_handler(internal):
    async def handle(r, w):
        try: first = await asyncio.wait_for(r.readexactly(1), 10)
        except Exception: w.close(); return
        peer = (w.get_extra_info("peername") or ("?", 0))[0]
        if first == b"\x16":  # TLS: repassa para o servidor HTTPS interno
            try: ur, uw = await asyncio.open_connection("127.0.0.1", internal)
            except OSError: w.close(); return
            sp = uw.get_extra_info("sockname")[1]; REAL[sp] = peer
            uw.write(first)
            try: await asyncio.gather(pipe(r, uw), pipe(ur, w))
            finally: REAL.pop(sp, None)
            return
        try: head = first + await asyncio.wait_for(r.read(4096), 5)  # HTTP simples: redireciona para HTTPS
        except Exception: head = first
        m, h = re.match(rb"[A-Z]+ (\S+) HTTP", head), re.search(rb"\r\nHost: *([^\r\n]+)", head, re.I)
        host = h.group(1).decode(errors="ignore").strip() if h else ""
        if m and re.fullmatch(r"[A-Za-z0-9.\-:\[\]]+", host):
            path = m.group(1).decode(errors="ignore")
            if not path.startswith("/") or re.search(r"[\x00-\x1f]", path): path = "/"
            w.write(f"HTTP/1.1 302 Found\r\nLocation: https://{host}{path}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        else: w.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        try: await w.drain()
        except Exception: pass
        w.close()
    return handle

async def main():
    if not tls:
        await uvicorn.Server(uvicorn.Config("web:app", host="0.0.0.0", port=PORT, access_log=False)).serve(); return
    s = socket.socket(); s.bind(("127.0.0.1", 0)); internal = s.getsockname()[1]; s.close()
    cfg = uvicorn.Config("web:app", host="127.0.0.1", port=internal, access_log=False, ssl_certfile=f"{d}/cert.pem", ssl_keyfile=f"{d}/key.pem")
    front = await asyncio.start_server(make_handler(internal), "0.0.0.0", PORT)
    tasks = [asyncio.create_task(uvicorn.Server(cfg).serve()), asyncio.create_task(front.serve_forever())]
    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for t in tasks: t.cancel()
    for t in done: t.result()

try: asyncio.run(main())
except Exception as e:
    if tls: put("https", 0); syslog("ERROR", "web", f"HTTPS falhou; voltando para HTTP: {e}"); os._exit(1)
    raise
