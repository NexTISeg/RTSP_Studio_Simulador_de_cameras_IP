import os, re, json, time, uuid, base64, hashlib, secrets, subprocess as sp, urllib.request
from functools import lru_cache
from fastapi import FastAPI, Request, UploadFile, HTTPException
from fastapi.responses import FileResponse, Response, RedirectResponse
from pydantic import BaseModel, Field
from common import *

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
sessions = {}
NAME = r"^[A-Za-z0-9_.!@#$*+=-]{1,40}$"
RES = r"^(\d{2,4}x\d{2,4})?$"

def phash(p, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.pbkdf2_hmac("sha256", p.encode(), salt.encode(), 200000).hex()
if not get("admin"): put("admin", phash("admin")); put("must_change", "1")

@app.middleware("http")
async def auth(req: Request, call_next):
    path = req.url.path
    public = ("/login", "GET"), ("/api/login", "POST"), ("/api/recover/questions", "POST"), ("/api/recover/reset", "POST"), ("/api/about", "GET")
    if (path, req.method) not in public and path not in ("/login-art.png", "/theme.css", "/theme.js", "/favicon.svg"):
        if sessions.get(req.cookies.get("sid"), 0) < time.time():
            if path.startswith(("/api/", "/hls/")): return Response("Autenticação necessária", 401)
            return RedirectResponse("/login")
        if get("must_change") == "1" and path not in ("/api/first-setup", "/api/logout"):
            if path.startswith(("/api/", "/hls/")): return Response("Troca de senha obrigatória", 403)
            return RedirectResponse("/login")
    if req.method != "GET" and req.headers.get("x-app") != "1":
        return Response("Requisição inválida", 403)
    return await call_next(req)

class Login(BaseModel):
    user: str = Field(max_length=60)
    password: str = Field(max_length=200)

@app.get("/theme.{ext}")
def theme(ext: str):
    if ext not in ("css", "js"): raise HTTPException(404)
    return FileResponse(f"theme.{ext}")

@app.get("/login-art.png")
def login_art(): return FileResponse("login-art.png")

@app.get("/login")
def login_page(): return FileResponse("login.html")

@app.post("/api/login")
def login(l: Login, request: Request):
    lock_check(cip(request))
    stored = get("admin") or ":"
    if l.user != "admin" or not secrets.compare_digest(phash(l.password, stored.split(":")[0]), stored):
        syslog("WARN", "auth", "tentativa de login inválida"); lock_fail(cip(request)); time.sleep(1); raise HTTPException(401, "Usuário ou senha inválidos")
    for k in [k for k, v in sessions.items() if v < time.time()]: del sessions[k]
    sid = secrets.token_urlsafe(32); sessions[sid] = time.time() + 86400
    syslog("INFO", "auth", "login realizado"); lockd.pop(cip(request), None)
    r = Response(json.dumps({"must_change": get("must_change") == "1"}), media_type="application/json")
    r.set_cookie("sid", sid, httponly=True, samesite="strict", max_age=86400, secure=get("https") == "1")
    return r

@app.post("/api/logout")
def logout(req: Request):
    sessions.pop(req.cookies.get("sid"), None); return {}

@app.get("/hls/{p:path}")
def hls(p: str, request: Request):
    if not re.match(r"^camera\d{1,2}(_sub)?/[\w.-]*$", p): raise HTTPException(404)
    u = f"http://127.0.0.1:{ENV.get('HLS_PORT', '18888')}/{p}" + ("?" + request.url.query if request.url.query else "")
    r = urllib.request.Request(u, headers={"Authorization": "Basic " + base64.b64encode(f"publisher:{ENV['PUB_PASS']}".encode()).decode()})
    try:
        with urllib.request.urlopen(r, timeout=20) as x: return Response(x.read(), x.status, media_type=x.headers.get("Content-Type"))
    except urllib.error.HTTPError as e: return Response(e.read(), e.code)
    except OSError: raise HTTPException(502, "HLS indisponível")

@app.get("/api/videos/{name}/file")
def vfile(name: str):
    if not vinfo(name): raise HTTPException(404, "Vídeo não encontrado")
    return FileResponse(f"{VIDEOS}/{name}")

@app.get("/")
def index(): return FileResponse("index.html")

@lru_cache(512)
def info(name, mtime):
    o = sp.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=codec_name,width,height,avg_frame_rate:format=duration", "-of", "json", f"{VIDEOS}/{name}"], capture_output=True, timeout=30).stdout
    d = json.loads(o or b"{}")
    if not d.get("streams"): return None
    s = d["streams"][0]
    n, m = s.get("avg_frame_rate", "0/1").split("/")
    return {"codec": s["codec_name"], "resolution": f"{s['width']}x{s['height']}",
            "fps": round(int(n) / int(m)) if int(m) else 0, "duration": round(float(d.get("format", {}).get("duration", 0)))}

def vinfo(n):
    p = f"{VIDEOS}/{n}"
    return info(n, os.path.getmtime(p)) if os.path.basename(n) == n and os.path.isfile(p) else None

@app.get("/api/videos")
def videos():
    used = [c["video"] for c in cameras()]
    return [dict(vinfo(n) or {}, name=n, used=used.count(n)) for n in sorted(os.listdir(VIDEOS)) if not n.startswith(".")]

@app.post("/api/videos")
def upload(file: UploadFile):
    n = re.sub(r"[^\w.-]", "_", os.path.basename(file.filename)).lstrip(".")
    if not n or os.path.exists(f"{VIDEOS}/{n}"): raise HTTPException(400, "Nome inválido ou já existente")
    tmp = f"{VIDEOS}/.{uuid.uuid4().hex}"
    try:
        with open(tmp, "wb") as f:
            while chunk := file.file.read(1 << 20): f.write(chunk)
        os.replace(tmp, f"{VIDEOS}/{n}")
    finally:
        if os.path.exists(tmp): os.remove(tmp)
    if not vinfo(n):
        os.remove(f"{VIDEOS}/{n}"); raise HTTPException(400, "O arquivo não é um vídeo válido")
    syslog("INFO", "web", f"vídeo enviado: {n}")
    return {"name": n}

@app.delete("/api/videos/{name}")
def delete_video(name: str, force: int = 0):
    if os.path.basename(name) != name or not os.path.isfile(f"{VIDEOS}/{name}"): raise HTTPException(404, "Vídeo não encontrado")
    if not force and any(c["video"] == name for c in cameras()): raise HTTPException(409, "Vídeo em uso")
    os.remove(f"{VIDEOS}/{name}"); syslog("INFO", "web", f"vídeo excluído: {name}")
    return {}

class Cam(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    video: str
    user: str = Field("camera", pattern=NAME)
    password: str = ""
    auth: bool = True
    auth_onvif: bool = True
    auth_rtsp: bool = True
    manufacturer: str = Field("SimCCTV", max_length=40)
    model: str = Field("VirtualCam", max_length=40)
    resolution: str = Field("", pattern=RES)
    fps: int = Field(0, ge=0, le=60)
    bitrate: int = Field(0, ge=0, le=50000)
    sub: bool = False
    sub_resolution: str = Field("640x360", pattern=r"^\d{2,4}x\d{2,4}$")
    sub_fps: int = Field(10, ge=1, le=60)
    sub_bitrate: int = Field(512, ge=64, le=20000)
    audio: bool = False
    codec: str = Field("h264", pattern="^(h264|h265)$")
    ev_mode: str = Field("off", pattern="^(off|periodic|random)$")
    ev_min: int = Field(30, ge=1, le=86400)
    ev_max: int = Field(120, ge=1, le=86400)
    fault_every: int = Field(0, ge=0, le=10080)
    fault_dur: int = Field(0, ge=0, le=86400)
    enabled: bool = True

def free_id():
    used = {c["id"] for c in cameras()}
    i = next((i for i in range(1, 65) if i not in used), None)
    if not i: raise HTTPException(400, "Limite de 64 câmeras atingido")
    return i

def save(c: Cam, cid=None):
    old = next((x for x in cameras() if x["id"] == cid), None)
    v = vinfo(c.video)
    if not v: raise HTTPException(400, "Vídeo inválido")
    d = c.model_dump(exclude={"enabled"})
    if c.password:
        if not re.match(NAME, c.password): raise HTTPException(400, "Senha com caracteres não permitidos")
        d["password"] = enc(c.password)
    elif old: d["password"] = old["password"]
    elif c.auth_onvif or c.auth_rtsp: raise HTTPException(400, "Informe a senha da câmera")
    else: d["password"] = enc(secrets.token_hex(8))
    if c.user in ("publisher", "any"): raise HTTPException(400, "Usuário reservado")
    d["auth"] = c.auth_onvif or c.auth_rtsp
    d.update(src_resolution=v["resolution"], src_fps=v["fps"],
             uuid=old["uuid"] if old else str(uuid.uuid4()), serial=old["serial"] if old else secrets.token_hex(6).upper())
    if old: q("UPDATE cam SET data=?, enabled=? WHERE id=?", json.dumps(d), c.enabled, cid)
    else: q("INSERT INTO cam(id,data,enabled) VALUES(?,?,?)", cid or free_id(), json.dumps(d), c.enabled)
    return {}

@app.post("/api/cameras")
def add(c: Cam):
    save(c); syslog("INFO", "web", f"câmera adicionada: {c.name}"); return {}

@app.put("/api/cameras/{cid}")
def edit(cid: int, c: Cam):
    save(c, cid); syslog("INFO", "web", f"câmera {cid} editada: {c.name}"); return {}

@app.delete("/api/cameras/{cid}")
def remove(cid: int):
    q("DELETE FROM cam WHERE id=?", cid); syslog("INFO", "web", f"câmera {cid} excluída"); return {}

@app.post("/api/cameras/{cid}/{action}")
def act(cid: str, action: str, sec: int = 60):
    where, a = ("", ()) if cid == "all" else (" WHERE id=?", (int(cid),))
    if action == "start": q("UPDATE cam SET enabled=1" + where, *a)
    elif action == "stop": q("UPDATE cam SET enabled=0" + where, *a)
    elif action == "restart": q("UPDATE cam SET enabled=1, restart=restart+1" + where, *a)
    elif action == "duplicate" and a:
        r = q("SELECT data FROM cam WHERE id=?", *a)
        if not r: raise HTTPException(404, "Câmera não encontrada")
        d = json.loads(r[0][0]); i = free_id()
        d.update(name=f"{d['name']} (cópia)"[:60], uuid=str(uuid.uuid4()), serial=secrets.token_hex(6).upper())
        q("INSERT INTO cam(id,data,enabled) VALUES(?,?,0)", i, json.dumps(d))
    elif action == "motion" and a: put(f"trig:{cid}", time.time())
    elif action == "fault" and a: put(f"down:{cid}", time.time() + max(1, min(sec, 86400)))
    else: raise HTTPException(404)
    syslog("INFO", "web", f"ação '{action}' na câmera {cid}")
    return {}

cpu_prev = [0, 0]
def system():
    try:
        import psutil
        return round(psutil.cpu_percent()), round(psutil.virtual_memory().percent)
    except ImportError: pass
    v = list(map(int, open("/proc/stat").readline().split()[1:9]))
    total, idle = sum(v), v[3] + v[4]
    dt, di = total - cpu_prev[0], idle - cpu_prev[1]
    cpu_prev[:] = total, idle
    m = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
    return round(100 * (1 - di / dt)) if dt else 0, round(100 * (1 - m["MemAvailable"] / m["MemTotal"]))

@app.get("/api/status")
def status():
    paths, mtx = {}, False
    try:
        r = urllib.request.Request(f"http://127.0.0.1:{ENV['API_PORT']}/v3/paths/list?itemsPerPage=200",
            headers={"Authorization": "Basic " + base64.b64encode(f"publisher:{ENV['PUB_PASS']}".encode()).decode()})
        paths = {p["name"]: p for p in json.load(urllib.request.urlopen(r, timeout=2))["items"]}; mtx = True
    except OSError: pass
    out = []
    for c in cameras():
        n = f"camera{c['id']}"
        s = c["status"]
        if s == "running": s = "online" if paths.get(n, {}).get("ready") else "iniciando"
        c.pop("password")
        c.update(status=s, clients=sum(len(paths.get(x, {}).get("readers", [])) for x in (n, n + "_sub")),
                 rtsp=f"rtsp://{ip()}:{RTSP_PORT}/{n}", onvif=f"http://{ip()}:{ONVIF_BASE+c['id']-1}/onvif/device_service")
        out.append(c)
    cpu, mem = system()
    alive = lambda k: time.time() - float(get(k, 0)) < 15
    return {"cameras": out, "cpu": cpu, "mem": mem, "ip": ip(),
            "services": {"RTSP": mtx, "Vídeo": alive("hb_streamer"), "ONVIF": alive("hb_onvif")}}

UP = r"^([A-Za-z0-9_.!@#$*+=-]{1,40})?$"
class Settings(BaseModel):
    ip: str = Field(pattern=r"^(\d{1,3}\.){3}\d{1,3}$")
    password: str = ""
    def_user: str = Field("", pattern=UP)
    def_pass: str = Field("", pattern=UP)
    lock_on: bool = False
    lock_max: int = Field(5, ge=2, le=50)
    lock_min: int = Field(15, ge=1, le=1440)
    onvif_debug: bool = False
    rtsp_auth: str = Field("basic", pattern="^(both|basic|digest)$")

@app.get("/api/settings")
def get_settings():
    p = get("def_pass")
    return {"ip": ip(), "def_user": get("def_user", ""), "def_pass": dec(p) if p else "", "ifaces": ifaces(), "sec_set": bool(get("sec")), "https": get("https") == "1",
            "lock_on": get("lock_on") == "1", "lock_max": int(get("lock_max", 5)), "lock_min": int(get("lock_min", 15)), "onvif_debug": get("onvif_debug") == "1", "rtsp_auth": get("rtsp_auth", "basic")}

@app.put("/api/settings")
def settings(s: Settings):
    if s.password: check_pw(s.password)
    syslog("INFO", "web", "configurações gerais salvas"); put("ip", s.ip); put("lock_on", int(s.lock_on)); put("lock_max", s.lock_max); put("lock_min", s.lock_min); put("onvif_debug", int(s.onvif_debug)); put("rtsp_auth", s.rtsp_auth); put("def_user", s.def_user); put("def_pass", enc(s.def_pass) if s.def_pass else "")
    if s.password:
        put("admin", phash(s.password)); sessions.clear(); syslog("INFO", "auth", "senha do administrador alterada")
    return {}

def check_pw(p):
    if len(p) < 6 or not re.search(r"[A-Z]", p) or not re.search(r"\d", p) or not re.search(r"[^A-Za-z0-9]", p):
        raise HTTPException(400, "A senha deve ter no mínimo 6 caracteres, 1 letra maiúscula, 1 número e 1 caractere especial.")

norm = lambda a: " ".join(a.lower().split())
fails = []

class QA(BaseModel):
    q: str = Field(min_length=1, max_length=120)
    a: str = Field(min_length=2, max_length=100)

class Setup(BaseModel):
    password: str = Field(max_length=200)
    skip: bool = False
    questions: list[QA] = []

@app.post("/api/first-setup")
def first_setup(s: Setup):
    if get("must_change") != "1": raise HTTPException(400, "A troca de senha inicial já foi concluída")
    check_pw(s.password)
    if not s.skip:
        if len(s.questions) != 3 or len({x.q for x in s.questions}) != 3: raise HTTPException(400, "Informe três perguntas diferentes")
        put("sec", json.dumps([{"q": x.q, "h": phash(norm(x.a))} for x in s.questions]))
    put("admin", phash(s.password)); put("must_change", "0"); syslog("INFO", "auth", "senha inicial definida")
    return {}

class Rec(BaseModel):
    answers: list[str] = Field(min_length=3, max_length=3)
    password: str = Field(max_length=200)

@app.post("/api/recover/questions")
def rec_q():
    sec = get("sec")
    return {"configured": bool(sec), "questions": [x["q"] for x in json.loads(sec)] if sec else []}

@app.post("/api/recover/reset")
def rec_reset(r: Rec):
    sec = get("sec")
    if not sec: raise HTTPException(400, "As perguntas de segurança não foram configuradas. Entre em contato com o suporte técnico.")
    now = time.time(); fails[:] = [t for t in fails if now - t < 600]
    if len(fails) >= 5: raise HTTPException(429, "Muitas tentativas. Aguarde alguns minutos.")
    ok = True
    for x, a in zip(json.loads(sec), r.answers): ok &= secrets.compare_digest(phash(norm(a), x["h"].split(":")[0]), x["h"])
    if not ok:
        fails.append(now); syslog("WARN", "auth", "recuperação de senha: respostas inválidas"); time.sleep(1)
        raise HTTPException(400, "Não foi possível validar suas respostas de segurança. Entre em contato com o suporte técnico.")
    check_pw(r.password)
    put("admin", phash(r.password)); put("must_change", "0"); sessions.clear(); syslog("INFO", "auth", "senha redefinida por perguntas de segurança")
    return {}

@app.get("/favicon.svg")
def favicon(): return FileResponse("favicon.svg")

@app.get("/api/about")
def about(): return json.load(open("about.json", encoding="utf-8"))

def logrows(level, src, qs, start, end, limit):
    w, a = ["1=1"], []
    if level: w.append("level=?"); a.append(level)
    if src: w.append("src=?"); a.append(src)
    if qs: w.append("instr(lower(msg),?)>0"); a.append(qs.lower())
    if start: w.append("ts>=?"); a.append(start)
    if end: w.append("ts<=?"); a.append(end)
    return q(f"SELECT ts,level,src,msg FROM logs WHERE {' AND '.join(w)} ORDER BY ts DESC, id DESC LIMIT {int(limit)}", *a)

@app.get("/api/logs")
def logs(level: str = "", src: str = "", qs: str = "", start: float = 0, end: float = 0, tz: int = 0):
    return {"rows": [dict(ts=r[0], level=r[1], src=r[2], msg=r[3]) for r in logrows(level, src, qs, start, end, 1000)],
            "sources": [r[0] for r in q("SELECT DISTINCT src FROM logs ORDER BY src")]}

@app.get("/api/logs/export")
def logs_export(level: str = "", src: str = "", qs: str = "", start: float = 0, end: float = 0, tz: int = 0, fmt: str = "csv"):
    import csv, io
    from datetime import datetime, timezone
    f = lambda t: datetime.fromtimestamp(t - tz * 60, timezone.utc).strftime("%d/%m/%Y %H:%M:%S")
    rows, o = logrows(level, src, qs, start, end, 100000), io.StringIO()
    if fmt == "csv":
        w = csv.writer(o, delimiter=";"); w.writerow(["Data/Hora", "Tipo", "Origem", "Mensagem"])
        for r in rows: w.writerow([f(r[0]), r[1], r[2], r[3]])
    else:
        for r in rows: o.write(f"{f(r[0])} [{r[1]}] {r[2]}: {r[3]}\n")
    ext = "csv" if fmt == "csv" else "txt"
    return Response("\ufeff" + o.getvalue(), media_type=f"text/{'csv' if fmt == 'csv' else 'plain'}; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="logs-rtsp-studio.{ext}"'})

syslog("INFO", "web", "serviço web iniciado")

def ifaces():
    import socket
    try:
        import psutil
        return [{"name": n, "ip": a.address} for n, al in psutil.net_if_addrs().items() for a in al if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254."))]
    except ImportError: pass
    import fcntl, struct
    out, s = [], socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for _, n in socket.if_nameindex():
        try: a = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", n[:15].encode()))[20:24])
        except OSError: continue
        if not a.startswith("127."): out.append({"name": n, "ip": a})
    return out

lockd = {}
def lock_check(h):
    v = lockd.get(h)
    if get("lock_on") == "1" and v and v[1] > time.time():
        raise HTTPException(429, f"Muitas tentativas. Tente novamente em {int((v[1] - time.time()) // 60) + 1} min.")
def lock_fail(h):
    if get("lock_on") != "1": return
    v = lockd.setdefault(h, [0, 0]); v[0] += 1
    if v[0] >= int(get("lock_max", 5)):
        v[:] = [0, time.time() + int(get("lock_min", 15)) * 60]; syslog("WARN", "auth", f"login bloqueado temporariamente para {h}")

class SecIn(BaseModel):
    current: str = Field(max_length=200)
    questions: list[QA] = Field(min_length=3, max_length=3)

@app.put("/api/security")
def set_sec(s: SecIn):
    st = get("admin")
    if not secrets.compare_digest(phash(s.current, st.split(":")[0]), st): time.sleep(1); raise HTTPException(400, "Senha atual incorreta")
    if len({x.q for x in s.questions}) != 3: raise HTTPException(400, "Informe três perguntas diferentes")
    put("sec", json.dumps([{"q": x.q, "h": phash(norm(x.a))} for x in s.questions])); syslog("INFO", "auth", "perguntas de segurança atualizadas")
    return {}

def selfsigned(addr):
    import datetime, ipaddress
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    n, now = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "RTSP Studio")]), datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=3650))
         .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(addr)), x509.DNSName("localhost")]), False).sign(k, hashes.SHA256()))
    return c.public_bytes(serialization.Encoding.PEM), k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption())

class Https(BaseModel):
    enabled: bool
    mode: str = Field("auto", pattern="^(auto|custom)$")
    cert: str = Field("", max_length=20000)
    key: str = Field("", max_length=20000)

@app.post("/api/https")
def https(h: Https):
    import ssl, threading
    d = f"{DATA}/certs"; os.makedirs(d, exist_ok=True)
    if h.enabled:
        if h.mode == "custom":
            cp, kp = f"{d}/new-cert.pem", f"{d}/new-key.pem"
            open(cp, "w").write(h.cert); open(kp, "w").write(h.key)
            try: ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cp, kp)
            except Exception:
                os.remove(cp); os.remove(kp); raise HTTPException(400, "Certificado ou chave inválidos")
            os.replace(cp, f"{d}/cert.pem"); os.replace(kp, f"{d}/key.pem")
        else:
            c, k = selfsigned(ip())
            open(f"{d}/cert.pem", "wb").write(c); open(f"{d}/key.pem", "wb").write(k)
        os.chmod(f"{d}/key.pem", 0o600)
    put("https", int(h.enabled)); syslog("INFO", "web", "HTTPS " + ("ativado" if h.enabled else "desativado") + "; painel reiniciando")
    threading.Timer(1.5, lambda: os._exit(0)).start()
    return {}

class Batch(BaseModel):
    video: str
    count: int = Field(ge=1, le=64)
    prefix: str = Field("Camera", min_length=1, max_length=50)
    user: str = Field("camera", pattern=NAME)
    password: str = ""
    auth: bool = True

@app.post("/api/cameras/batch")
def batch(b: Batch):
    n = len(cameras())
    if n + b.count > 64: raise HTTPException(400, f"Limite de 64 câmeras (restam {64 - n})")
    for i in range(b.count):
        save(Cam(name=f"{b.prefix} {n + i + 1}", video=b.video, user=b.user, password=b.password, auth=b.auth, auth_onvif=b.auth, auth_rtsp=b.auth))
    syslog("INFO", "web", f"{b.count} câmeras criadas em lote ({b.video})")
    return {}

def bkey(pw, salt): return base64.urlsafe_b64encode(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200000, 32))

class BkOut(BaseModel):
    passphrase: str = Field(min_length=6, max_length=100)

@app.post("/api/backup")
def backup(b: BkOut):
    cams = []
    for i, d, e in q("SELECT id,data,enabled FROM cam"):
        d = json.loads(d); d["password"] = dec(d["password"]); cams.append({"id": i, "d": d, "e": e})
    p = get("def_pass")
    body = json.dumps({"v": 1, "cams": cams, "def_user": get("def_user", ""), "def_pass": dec(p) if p else "",
                       "lock": [get("lock_on", "0"), get("lock_max", "5"), get("lock_min", "15")]})
    salt = os.urandom(16)
    syslog("INFO", "web", "backup exportado")
    return Response(base64.b64encode(salt).decode() + "." + Fernet(bkey(b.passphrase, salt)).encrypt(body.encode()).decode(),
                    media_type="application/octet-stream", headers={"Content-Disposition": 'attachment; filename="rtsp-studio-backup.rsb"'})

class BkIn(BaseModel):
    passphrase: str = Field(max_length=100)
    data: str = Field(max_length=20000000)

@app.post("/api/restore")
def restore(b: BkIn):
    try:
        salt, tok = b.data.strip().split(".", 1)
        o = json.loads(Fernet(bkey(b.passphrase, base64.b64decode(salt))).decrypt(tok.encode())); cams = o["cams"]
        assert len(cams) <= 64 and all(os.path.basename(c["d"]["video"]) == c["d"]["video"] for c in cams)
    except Exception: raise HTTPException(400, "Arquivo inválido ou senha do backup incorreta")
    q("DELETE FROM cam")
    for c in cams:
        d = c["d"]; d["password"] = enc(d["password"])
        q("INSERT INTO cam(id,data,enabled) VALUES(?,?,?)", int(c["id"]), json.dumps(d), int(bool(c["e"])))
    put("def_user", o.get("def_user", "")); put("def_pass", enc(o["def_pass"]) if o.get("def_pass") else "")
    for k, v in zip(("lock_on", "lock_max", "lock_min"), o.get("lock", ["0", "5", "15"])): put(k, v)
    syslog("INFO", "web", f"backup restaurado: {len(cams)} câmeras")
    return {"cameras": len(cams), "missing": sorted({c["d"]["video"] for c in cams if not os.path.isfile(f"{VIDEOS}/{c['d']['video']}")})}

@app.get("/api/clients")
def clients():
    try:
        r = urllib.request.Request(f"http://127.0.0.1:{ENV['API_PORT']}/v3/rtspsessions/list?itemsPerPage=500",
            headers={"Authorization": "Basic " + base64.b64encode(f"publisher:{ENV['PUB_PASS']}".encode()).decode()})
        items = json.load(urllib.request.urlopen(r, timeout=3))["items"]
    except (OSError, KeyError, ValueError): return []
    names = {f"camera{c['id']}": c["name"] for c in cameras()}
    out = []
    for s in items:
        if s.get("state") != "read": continue
        p = s.get("path", ""); base = p[:-4] if p.endswith("_sub") else p
        out.append({"ip": s.get("remoteAddr", "").rsplit(":", 1)[0], "camera": base, "name": names.get(base, ""),
                    "stream": "secundário" if p.endswith("_sub") else "principal", "transport": s.get("transport") or "",
                    "since": s.get("created", ""), "sent": s.get("bytesSent", 0)})
    return sorted(out, key=lambda x: (x["ip"], x["camera"]))

def cip(req):
    h, p = req.client.host, req.client.port
    return REAL.get(p, h) if h == "127.0.0.1" else h

@app.get("/api/manual")
def manual(): return Response(open("manual.html", encoding="utf-8").read(), media_type="text/html; charset=utf-8")
