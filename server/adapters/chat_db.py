"""Local message log. Legacy JSON files are retained as pre-migration snapshots."""
from contextlib import contextmanager, closing
import json
import sqlite3
from pathlib import Path


class ChatDB:
    def __init__(self, root: Path):
        self.path = root / "chat.sqlite3"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS migrated(cid TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS messages(
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, cid TEXT NOT NULL,
                    mid TEXT NOT NULL, body TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS history ON messages(cid,seq);
                CREATE INDEX IF NOT EXISTS identity ON messages(cid,mid);
                CREATE TABLE IF NOT EXISTS requests(
                    id TEXT PRIMARY KEY, cid TEXT, job TEXT, status TEXT, stamp REAL);
            """)
            try:
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(body, tokenize='trigram')")
                db.executescript("""
                    CREATE TRIGGER IF NOT EXISTS index_message AFTER INSERT ON messages BEGIN
                        INSERT INTO terms(rowid,body) VALUES(new.seq,new.body);
                    END;
                    CREATE TRIGGER IF NOT EXISTS remove_message AFTER DELETE ON messages BEGIN
                        DELETE FROM terms WHERE rowid=old.seq;
                    END;
                """)
                self.fts = True
            except sqlite3.OperationalError:
                self.fts = False

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            yield db

    @staticmethod
    def insert(db, cid, rows):
        db.executemany("INSERT INTO messages(cid,mid,body,payload) VALUES (?,?,?,?)", (
            (cid, str(m.get("id", "")), str(m.get("content", "")), json.dumps(m, ensure_ascii=False))
            for m in rows
        ))

    def migrated_ids(self):
        with self.connect() as db:
            return {row[0] for row in db.execute("SELECT cid FROM migrated")}

    def migrate(self, cid, legacy):
        with self.connect() as db:
            if db.execute("SELECT 1 FROM migrated WHERE cid=?", (cid,)).fetchone():
                return
            rows = json.loads(legacy.read_text("utf8")) if legacy.is_file() else []
            if not isinstance(rows, list):
                raise ValueError(f"无法迁移聊天记录 {cid}")
            if db.execute("INSERT OR IGNORE INTO migrated VALUES(?)", (cid,)).rowcount:
                self.insert(db, cid, rows)

    def replace(self, cid, rows):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO migrated VALUES(?)", (cid,))
            db.execute("DELETE FROM messages WHERE cid=?", (cid,))
            self.insert(db, cid, rows)

    def append(self, cid, row):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO migrated VALUES(?)", (cid,))
            if db.execute("SELECT 1 FROM messages WHERE cid=? AND mid=?", (cid, row["id"])).fetchone():
                return False
            self.insert(db, cid, [row])
            return True

    def load(self, cid):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute(
                "SELECT payload FROM messages WHERE cid=? ORDER BY seq", (cid,))]

    def context(self, cid, limit, eligible, selected=None):
        """Stop reading once the context is full. Quotes can be older than this window."""
        with self.connect() as db:
            if selected is not None:
                if not selected:
                    return []
                if len(selected) > 30:
                    raise ValueError("一次最多引用 30 条消息")
                placeholders = ",".join("?" for _ in selected)
                rows = db.execute("SELECT payload FROM messages WHERE cid=? AND mid IN (" +
                                  placeholders + ") ORDER BY seq", (cid, *selected))
                return [json.loads(raw) for raw, in rows]
            messages = []
            for raw, in db.execute("SELECT payload FROM messages WHERE cid=? ORDER BY seq DESC", (cid,)):
                row = json.loads(raw)
                if eligible(row):
                    messages.append(row)
                    if len(messages) == limit:
                        break
            return messages[::-1]

    def page(self, cid, max_bytes):
        """Read only the visible tail. The next page excludes the oldest returned sequence."""
        rows = []
        used = 2
        cursor = 0
        with self.connect() as db:
            for seq, raw in db.execute(
                    "SELECT seq,payload FROM messages WHERE cid=? ORDER BY seq DESC LIMIT 101", (cid,)):
                used += len(raw.encode("utf8")) + 2
                if len(rows) == 100 or (rows and used > max_bytes):
                    cursor = rows[-1][0]
                    break
                rows.append((seq, json.loads(raw)))
        return {"messages": [row[1] for row in reversed(rows)], "before": cursor}

    def find(self, cid="", query="", before=0, favorites=False):
        clauses, args = [], []
        if cid:
            clauses.append("cid=?")
            args.append(cid)
        if before:
            clauses.append("seq<?")
            args.append(int(before))
        if favorites:
            clauses.append("json_extract(payload,'$.starred')=1")
        if query:
            if self.fts and len(query) >= 3:
                clauses.append("seq IN (SELECT rowid FROM terms WHERE terms MATCH ?)")
                args.append('"' + query.replace('"', '""') + '"')
            else:
                clauses.append("instr(lower(body),lower(?))>0")
                args.append(query)
        sql = "SELECT seq,cid,payload FROM messages"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with self.connect() as db:
            rows = db.execute(sql + " ORDER BY seq DESC LIMIT 51", args).fetchall()
        return {"items": [{"seq": n, "conversationId": c, "message": json.loads(m)}
                          for n, c, m in rows[:50]], "before": rows[49][0] if len(rows)>50 else 0}

    def star(self, cid, mid, value):
        with self.connect() as db:
            db.execute("UPDATE messages SET payload=json_set(payload,'$.starred',json(?)) WHERE cid=? AND mid=?",
                       (json.dumps(bool(value)), cid, mid))

    def recent_jobs(self):
        with self.connect() as db:
            return [dict(conversationId=cid, jobId=job, status=status, stamp=stamp)
                    for cid, job, status, stamp in db.execute(
                        "SELECT cid,job,status,stamp FROM requests ORDER BY stamp DESC LIMIT 100")]

    def request(self, key):
        with self.connect() as db:
            return db.execute("SELECT cid,job,status FROM requests WHERE id=?", (key,)).fetchone()

    def record(self, key, job):
        with self.connect() as db:
            db.execute("INSERT INTO requests VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status",
                       (key, job.conversation_id, job.job_id, job.status, job.started_at))
