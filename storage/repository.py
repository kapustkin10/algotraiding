import csv, json, os, sqlite3
from datetime import datetime, timezone
from config import settings

class Repository:
    def __init__(self, path=settings.db_path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True); self.path=path; self._init()
    def _conn(self): return sqlite3.connect(self.path)
    def _init(self):
        with self._conn() as c:
            c.execute('CREATE TABLE IF NOT EXISTS signals(id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, symbol TEXT, direction TEXT, payload TEXT, status TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, symbol TEXT, side TEXT, qty REAL, leverage REAL, entry REAL, sl REAL, tp REAL, order_id TEXT, status TEXT, pnl REAL, closed_at TEXT)')
    def add_signal(self,symbol,signal):
        with self._conn() as c:
            cur=c.execute('INSERT INTO signals(created_at,symbol,direction,payload,status) VALUES(?,?,?,?,?)',(datetime.now(timezone.utc).isoformat(),symbol,signal.direction,json.dumps(signal.__dict__,ensure_ascii=False),"NEW")); return cur.lastrowid
    def add_trade(self, **x):
        now=datetime.now(timezone.utc).isoformat()
        with self._conn() as c:
            cur=c.execute('INSERT INTO trades(created_at,symbol,side,qty,leverage,entry,sl,tp,order_id,status) VALUES(?,?,?,?,?,?,?,?,?,?)',(now,x['symbol'],x['side'],x['qty'],x['leverage'],x.get('entry'),x.get('sl'),x.get('tp'),x.get('order_id'),x.get('status','SUBMITTED'))); tid=cur.lastrowid
        self.append_stats({"event":"OPEN","trade_id":tid,"time":now,**x}); return tid
    def close_trade_event(self,symbol,pnl=None): self.append_stats({"event":"CLOSE","time":datetime.now(timezone.utc).isoformat(),"symbol":symbol,"pnl":pnl})
    def append_stats(self,row):
        path=settings.stats_csv; os.makedirs(os.path.dirname(path),exist_ok=True); exists=os.path.exists(path)
        fields=["event","trade_id","time","symbol","side","qty","leverage","entry","sl","tp","order_id","status","pnl"]
        with open(path,"a",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");
            if not exists: w.writeheader()
            w.writerow(row)
