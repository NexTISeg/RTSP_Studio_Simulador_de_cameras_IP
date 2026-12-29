import os, json, time, uuid, sqlite3
from cryptography.fernet import Fernet

ENV = os.environ
DATA = ENV.get("DATA_DIR", "/data"); VIDEOS = DATA + "/videos"
RTSP_PORT, ONVIF_BASE = int(ENV["RTSP_PORT"]), int(ENV["ONVIF_BASE"])

def _key():
    p = f"{DATA}/secret.key"
    if not os.path.exists(p):
        t = f"{p}.{uuid.uuid4().hex}"
        with open(os.open(t, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as f:
            f.write(Fernet.generate_key())
        try: os.link(t, p)
        except FileExistsError: pass
        os.remove(t)
    return Fernet(open(p, "rb").read())

F = _key()
enc = lambda s: F.encrypt(s.encode()).decode()
dec = lambda s: F.decrypt(s.encode()).decode()

def q(sql, *a):
    c = sqlite3.connect(f"{DATA}/sim.db", timeout=15)
    try:
        with c: return c.execute(sql, a).fetchall()
    finally: c.close()

q("PRAGMA journal_mode=WAL")
q("CREATE TABLE IF NOT EXISTS cam(id INTEGER PRIMARY KEY, data TEXT, enabled INT, restart INT DEFAULT 0, status TEXT DEFAULT 'offline', error TEXT DEFAULT '')")
q("CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT)")

def get(k, d=None):
    r = q("SELECT v FROM kv WHERE k=?", k)
    return r[0][0] if r else d
def put(k, v): q("INSERT OR REPLACE INTO kv VALUES(?,?)", k, str(v))
def ip(): return get("ip") or ENV["HOST_IP"]
def cameras():
    return [dict(json.loads(d), id=i, enabled=bool(e), restart=r, status=s, error=x)
            for i, d, e, r, s, x in q("SELECT * FROM cam ORDER BY id")]

q("CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY, ts REAL, level TEXT, src TEXT, msg TEXT)")
q("CREATE INDEX IF NOT EXISTS lg_ts ON logs(ts)")
_n = [0]
def syslog(level, src, msg):
    try:
        q("INSERT INTO logs(ts,level,src,msg) VALUES(?,?,?,?)", time.time(), level, src, str(msg)[:500])
        _n[0] += 1
        if _n[0] % 200 == 0: q("DELETE FROM logs WHERE id < (SELECT MAX(id) FROM logs) - 20000")
    except Exception: pass

REAL = {}
