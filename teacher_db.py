import aiosqlite
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from config import DB_NAME
MSK=ZoneInfo('Europe/Moscow')
UTC=timezone.utc

def stamp(dt): return dt.astimezone(UTC).strftime('%Y-%m-%d %H:%M')
def local(s,tz): return datetime.strptime(s,'%Y-%m-%d %H:%M').replace(tzinfo=UTC).astimezone(tz)
async def query(sql,args=(),write=False):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory=aiosqlite.Row
        cur=await db.execute(sql,args)
        if write:
            await db.commit(); return cur.lastrowid
        return await cur.fetchall()
async def init_teacher():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.executescript('''
        CREATE TABLE IF NOT EXISTS t_students(id INTEGER PRIMARY KEY, owner INTEGER, name TEXT, rate INTEGER, duration INTEGER, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS t_rules(id INTEGER PRIMARY KEY, student INTEGER, weekday INTEGER, clock TEXT, since TEXT, until TEXT);
        CREATE TABLE IF NOT EXISTS t_lessons(id INTEGER PRIMARY KEY, student INTEGER, rule INTEGER, original TEXT, start TEXT, duration INTEGER, rate INTEGER, status TEXT DEFAULT 'plan', topic TEXT DEFAULT '', note TEXT DEFAULT '', charge INTEGER DEFAULT 0, paid INTEGER DEFAULT 0, notified INTEGER DEFAULT 0, UNIQUE(rule,original));
        CREATE TABLE IF NOT EXISTS t_settings(owner INTEGER PRIMARY KEY, offset INTEGER DEFAULT 3, morning TEXT DEFAULT '');
        '''); await db.commit()
async def tz_for(owner):
    r=await query('SELECT offset FROM t_settings WHERE owner=?',(owner,)); return timezone(timedelta(hours=r[0][0] if r else 3))
async def generate(owner,end):
    rules=await query('SELECT r.*,s.rate,s.duration FROM t_rules r JOIN t_students s ON s.id=r.student WHERE s.owner=?',(owner,))
    async with aiosqlite.connect(DB_NAME) as db:
        for r in rules:
            d=datetime.fromisoformat(r['since']).date(); stop=min(end,r['until'] and datetime.fromisoformat(r['until']).date() or end)
            d+=timedelta(days=(r['weekday']-d.weekday())%7)
            while d<=stop:
                start=stamp(datetime.fromisoformat(f'{d} {r["clock"]}').replace(tzinfo=MSK))
                await db.execute('INSERT OR IGNORE INTO t_lessons(student,rule,original,start,duration,rate) VALUES(?,?,?,?,?,?)',(r['student'],r['id'],start,start,r['duration'],r['rate']))
                d+=timedelta(days=7)
        await db.commit()
async def lessons(owner,a,b):
    await generate(owner,b.astimezone(MSK).date()+timedelta(days=1))
    return await query('SELECT l.*,s.name FROM t_lessons l JOIN t_students s ON s.id=l.student WHERE s.owner=? AND l.start>=? AND l.start<? ORDER BY l.start',(owner,stamp(a),stamp(b)))
async def conflict(owner,start,duration,exclude=0):
    dt=local(start,UTC); await generate(owner,dt.astimezone(MSK).date()+timedelta(days=1))
    return bool(await query("SELECT l.id FROM t_lessons l JOIN t_students s ON s.id=l.student WHERE s.owner=? AND l.id!=? AND l.status NOT IN ('cancel','miss') AND l.start<? AND datetime(l.start,'+'||l.duration||' minutes')>datetime(?)",(owner,exclude,stamp(dt+timedelta(minutes=duration)),start)))
