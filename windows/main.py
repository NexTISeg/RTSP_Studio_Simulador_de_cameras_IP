import os, sys, time, socket, secrets, subprocess, webbrowser, urllib.request, ssl, ctypes, traceback
APP = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(APP)
def _base():
    try:
        p = open(os.path.join(ROOT, "datapath.txt"), encoding="mbcs").read().strip()
        if p: return p
    except OSError: pass
    return os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "RTSP Studio")
BASE = _base()
DATA = os.path.join(BASE, "data"); CFG = os.path.join(DATA, "config.env")
BIN, PYD = os.path.join(ROOT, "bin"), os.path.join(ROOT, "python")
PY, PYW = os.path.join(PYD, "python.exe"), os.path.join(PYD, "pythonw.exe")
NOW = 0x08000000
WINSW = os.path.join(ROOT, "RTSPStudio.exe")
if sys.stdout is None: sys.stdout = sys.stderr = open(os.devnull, "w")
os.chdir(APP)

def logerr(msg):
    try:
        os.makedirs(BASE, exist_ok=True)
        open(os.path.join(BASE, "error.log"), "a", encoding="utf-8").write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception: pass
def slog(msg):
    try: open(os.path.join(BASE, "supervisor.log"), "a", encoding="utf-8").write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception: pass
_r0 = sys.argv[1] if len(sys.argv) > 1 else "open"
sys.excepthook = lambda t, v, tb: logerr(_r0 + ": " + "".join(traceback.format_exception(t, v, tb)))

def sh(cmd): return subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, creationflags=NOW)
def load_cfg():
    for i in range(6):
        try: return dict(l.strip().split("=", 1) for l in open(CFG) if "=" in l)
        except PermissionError as e: slog(f"leitura de config.env negada (tentativa {i + 1}): {e}"); time.sleep(1)
    slog("permissões atuais: " + sh(f'icacls "{CFG}"').stdout.decode(errors="ignore"))
    raise PermissionError("não foi possível ler " + CFG)
def free(p):
    s = socket.socket()
    try: s.bind(("0.0.0.0", p)); return True
    except OSError: return False
    finally: s.close()

def make_cfg():
    try: s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("10.255.255.255", 1)); ip = s.getsockname()[0]
    except OSError: ip = "127.0.0.1"
    def pick(p):
        while not free(p): p += 1
        return p
    web, rtsp, api, hls = pick(8080), pick(8554), pick(9997), pick(18888)
    ob = 8001
    while any(not free(p) or p in (web, rtsp) for p in range(ob, ob + 64)): ob += 100
    cfg = dict(HOST_IP=ip, WEB_PORT=web, RTSP_PORT=rtsp, RTP_PORT=18000, API_PORT=api, HLS_PORT=hls, ONVIF_BASE=ob, PUB_PASS=secrets.token_hex(16))
    open(CFG, "w").write("\n".join(f"{k}={v}" for k, v in cfg.items()) + "\n")
    r = sh(f'icacls "{DATA}" /grant:r *S-1-5-18:(OI)(CI)F *S-1-5-32-544:(OI)(CI)F')
    if r.returncode == 0:
        sh(f'icacls "{DATA}" /inheritance:r')
        try: open(CFG).close()
        except Exception as e: slog(f"a proteção bloqueou o próprio serviço ({e}); restaurando permissões"); sh(f'icacls "{DATA}" /reset /T')
    else: slog("icacls falhou: " + r.stderr.decode(errors="ignore"))

def is_admin():
    try: return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception: return False

def supervisor():
    slog("supervisor iniciado")
    if not is_admin():
        logerr("O supervisor precisa rodar como administrador (ou pelo serviço do Windows). Abra o Prompt de Comando com 'Executar como administrador'."); return
    for d in ("videos", "cache", "logs", "certs"): os.makedirs(os.path.join(DATA, d), exist_ok=True)
    if not os.path.exists(CFG): make_cfg()
    cfg = load_cfg(); open(os.path.join(BASE, "panel.port"), "w").write(cfg["WEB_PORT"])
    env = dict(os.environ, **cfg, DATA_DIR=DATA.replace("\\", "/"), PATH=BIN + os.pathsep + os.environ.get("PATH", ""))
    yml = os.path.join(DATA, "mediamtx.yml")
    specs = {n: [PY, os.path.join(APP, "main.py"), n] for n in ("web", "streamer", "onvif")}
    specs["mediamtx"] = [os.path.join(BIN, "mediamtx.exe"), yml]
    procs, nxt = {}, {}
    while True:
        for n, cmd in specs.items():
            p = procs.get(n)
            if (p and p.poll() is None) or time.time() < nxt.get(n, 0) or (n == "mediamtx" and not os.path.exists(yml)): continue
            if p: slog(f"{n} encerrou (código {p.returncode}); reiniciando")
            lp = os.path.join(DATA, "logs", n + ".out.log")
            if os.path.exists(lp) and os.path.getsize(lp) > 5_000_000: os.remove(lp)
            procs[n] = subprocess.Popen(cmd, cwd=APP, env=env, stdin=subprocess.DEVNULL, stdout=open(lp, "ab"), stderr=subprocess.STDOUT, creationflags=NOW)
            slog(f"iniciado {n}")
            nxt[n] = time.time() + 3
        time.sleep(2)

def stop():
    sh(f'"{WINSW}" stop')
    sh('schtasks /end /tn "RTSP Studio"')
    sh(f"powershell -NoProfile -Command \"Get-Process | Where-Object {{ $_.Path -like '{ROOT}\\*' -and $_.Id -ne {os.getpid()} }} | Stop-Process -Force\"")
    sh("taskkill /F /IM mediamtx.exe")

def fw(add):
    sh('netsh advfirewall firewall delete rule name="RTSP Studio"')
    if add:
        for prog in (PY, os.path.join(BIN, "mediamtx.exe")):
            sh(f'netsh advfirewall firewall add rule name="RTSP Studio" dir=in action=allow program="{prog}" enable=yes profile=any')

def open_panel():
    pf = os.path.join(BASE, "panel.port"); ctx = ssl._create_unverified_context()
    for _ in range(90):
        port = open(pf).read().strip() if os.path.exists(pf) else ""
        for sch in ("http", "https") if port else ():
            try: urllib.request.urlopen(f"{sch}://127.0.0.1:{port}/login", timeout=2, context=ctx); webbrowser.open(f"{sch}://localhost:{port}/"); return
            except Exception: pass
        time.sleep(1)
    tail = ""
    for f in ("error.log", "supervisor.log"):
        fp = os.path.join(BASE, f)
        if os.path.exists(fp): tail += f + ":\n" + open(fp, encoding="utf-8", errors="ignore").read()[-500:] + "\n"
    ctypes.windll.user32.MessageBoxW(0, "O painel do RTSP Studio não respondeu.\n\n" + (tail or "Nenhum registro de erro encontrado.") + "\nArquivos em " + BASE, "RTSP Studio", 0x10)

if role := (sys.argv[1] if len(sys.argv) > 1 else "open"):
    if role in ("web", "streamer", "onvif"): sys.path.insert(0, APP); __import__("run_web" if role == "web" else role)
    elif role == "supervisor": supervisor()
    elif role == "open": open_panel()
    elif role == "stop": stop()
    elif role == "setup":
        stop(); fw(True); sh('schtasks /delete /tn "RTSP Studio" /f')
        sh(f'"{WINSW}" uninstall'); sh(f'"{WINSW}" install'); sh(f'"{WINSW}" start')
    elif role == "remove": stop(); fw(False); sh(f'"{WINSW}" uninstall'); sh('schtasks /delete /tn "RTSP Studio" /f')
