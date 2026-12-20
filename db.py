"""db.py — слой данных приложения «ДомТех Учёт» (SQLite, без внешних зависимостей)."""
import calendar
import datetime as dt
import hashlib
import os
import secrets
import shutil
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hometech.db")
conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    login         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin','user')),
    is_active     INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS categories (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS appliances (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    model           TEXT DEFAULT '',
    serial_number   TEXT DEFAULT '',
    category_id     INTEGER NOT NULL REFERENCES categories(id),
    user_id         INTEGER NOT NULL REFERENCES users(id),
    room            TEXT DEFAULT '',
    purchase_date   TEXT NOT NULL,
    price           REAL NOT NULL DEFAULT 0 CHECK (price >= 0),
    warranty_months INTEGER NOT NULL DEFAULT 12 CHECK (warranty_months >= 0),
    notes           TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS receipts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    appliance_id  INTEGER NOT NULL REFERENCES appliances(id) ON DELETE CASCADE,
    number        TEXT DEFAULT '',
    store         TEXT DEFAULT '',
    purchase_date TEXT NOT NULL,
    amount        REAL NOT NULL CHECK (amount >= 0)
);
CREATE TABLE IF NOT EXISTS maintenance (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    appliance_id INTEGER NOT NULL REFERENCES appliances(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end   TEXT NOT NULL,
    done_date    TEXT,
    status       TEXT NOT NULL DEFAULT 'запланировано'
                 CHECK (status IN ('запланировано','выполнено','выполнено с опозданием','просрочено'))
);
CREATE TABLE IF NOT EXISTS action_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action     TEXT NOT NULL,
    details    TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""


def connect():
    global conn
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")


def q(sql, args=()):
    return [dict(r) for r in conn.execute(sql, args)]


def one(sql, args=()):
    r = conn.execute(sql, args).fetchone()
    return dict(r) if r else None


def ex(sql, args=()):
    cur = conn.execute(sql, args)
    conn.commit()
    return cur


def refresh_statuses():
    ex("""UPDATE maintenance SET status = CASE
            WHEN done_date IS NOT NULL AND done_date <> '' AND done_date > period_end
                THEN 'выполнено с опозданием'
            WHEN done_date IS NOT NULL AND done_date <> '' THEN 'выполнено'
            WHEN period_end < date('now','localtime') THEN 'просрочено'
            ELSE 'запланировано' END""")


def migrate():
    cols = {r["name"] for r in q("PRAGMA table_info(maintenance)")}
    if "period_start" not in cols:
        ex("ALTER TABLE maintenance ADD COLUMN period_start TEXT")
        ex("ALTER TABLE maintenance ADD COLUMN period_end TEXT")
        ex("UPDATE maintenance SET period_start=date(due_date,'-30 days'), period_end=due_date "
           "WHERE period_start IS NULL")
        for c in ("due_date", "cost"):
            try:
                ex(f"ALTER TABLE maintenance DROP COLUMN {c}")
            except sqlite3.OperationalError:
                pass
    schema_sql = one("SELECT sql AS s FROM sqlite_master WHERE type='table' AND name='maintenance'")["s"]
    if "выполнено с опозданием" not in schema_sql:
        ex("""CREATE TABLE maintenance_new (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                appliance_id INTEGER NOT NULL REFERENCES appliances(id) ON DELETE CASCADE,
                kind         TEXT NOT NULL,
                period_start TEXT NOT NULL,
                period_end   TEXT NOT NULL,
                done_date    TEXT,
                status       TEXT NOT NULL DEFAULT 'запланировано'
                             CHECK (status IN ('запланировано','выполнено','выполнено с опозданием','просрочено')))""")
        ex("""INSERT INTO maintenance_new (id, appliance_id, kind, period_start, period_end, done_date, status)
              SELECT id, appliance_id, kind, period_start, period_end, done_date, status FROM maintenance""")
        ex("DROP TABLE maintenance")
        ex("ALTER TABLE maintenance_new RENAME TO maintenance")
    refresh_statuses()


def init():
    fresh = not os.path.exists(DB_PATH)
    connect()
    conn.executescript(SCHEMA)
    migrate()
    if fresh or one("SELECT COUNT(*) c FROM users")["c"] == 0:
        seed()


# ---------- пароли ----------
def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 120_000).hex()
    return h, salt


def check_login(login, password):
    u = one("SELECT * FROM users WHERE login=? AND is_active=1", (login.strip(),))
    if not u:
        return None
    h, _ = hash_password(password, u["salt"])
    if not secrets.compare_digest(h, u["password_hash"]):
        return None
    log(u["id"], "Вход в систему")
    return u


# ---------- даты / гарантии ----------
def add_months(d, months):
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def enrich(r):
    end = add_months(dt.date.fromisoformat(r["purchase_date"]), r["warranty_months"])
    left = (end - dt.date.today()).days
    r["warranty_end"] = end.isoformat()
    r["days_left"] = left
    r["wstatus"] = "Истекла" if left < 0 else ("Истекает" if left <= 30 else "Действует")
    return r


def _own(user, alias="a"):
    return "" if user["role"] == "admin" else f" AND {alias}.user_id = {int(user['id'])}"


# ---------- техника ----------
def list_appliances(user, category_id=None, wstatus=None, text=None):
    sql = """SELECT a.*, c.name AS category, u.full_name AS owner
             FROM appliances a JOIN categories c ON c.id=a.category_id
             JOIN users u ON u.id=a.user_id WHERE 1=1""" + _own(user)
    args = []
    if category_id:
        sql += " AND a.category_id=?"; args.append(category_id)
    if text:
        sql += " AND (a.name LIKE ? OR a.model LIKE ? OR a.serial_number LIKE ?)"
        args += [f"%{text}%"] * 3
    rows = [enrich(r) for r in q(sql + " ORDER BY a.name", args)]
    if wstatus:
        rows = [r for r in rows if r["wstatus"] == wstatus]
    return rows


def get_appliance(aid):
    return enrich(one("""SELECT a.*, c.name AS category FROM appliances a
                         JOIN categories c ON c.id=a.category_id WHERE a.id=?""", (aid,)))


def save_appliance(data, aid=None):
    fields = ("name", "model", "serial_number", "category_id", "user_id",
              "room", "purchase_date", "price", "warranty_months", "notes")
    vals = [data.get(k, "") for k in fields]
    if aid:
        ex(f"UPDATE appliances SET {','.join(k+'=?' for k in fields)} WHERE id=?", vals + [aid])
        return aid
    return ex(f"INSERT INTO appliances ({','.join(fields)}) VALUES ({','.join('?'*len(fields))})", vals).lastrowid


def delete_appliance(aid):
    ex("DELETE FROM appliances WHERE id=?", (aid,))


# ---------- чеки ----------
def list_receipts(user, appliance_id=None):
    sql = """SELECT r.*, a.name AS appliance FROM receipts r
             JOIN appliances a ON a.id=r.appliance_id WHERE 1=1""" + _own(user)
    args = []
    if appliance_id:
        sql += " AND r.appliance_id=?"; args.append(appliance_id)
    return q(sql + " ORDER BY r.purchase_date DESC", args)


def save_receipt(data, rid=None):
    fields = ("appliance_id", "number", "store", "purchase_date", "amount")
    vals = [data.get(k, "") for k in fields]
    if rid:
        ex(f"UPDATE receipts SET {','.join(k+'=?' for k in fields)} WHERE id=?", vals + [rid])
        return rid
    return ex(f"INSERT INTO receipts ({','.join(fields)}) VALUES (?,?,?,?,?)", vals).lastrowid


def delete_receipt(rid):
    ex("DELETE FROM receipts WHERE id=?", (rid,))


# ---------- обслуживание ----------
def list_maintenance(user, status=None, appliance_id=None):
    refresh_statuses()
    sql = """SELECT m.*, a.name AS appliance FROM maintenance m
             JOIN appliances a ON a.id=m.appliance_id WHERE 1=1""" + _own(user)
    args = []
    if status:
        sql += " AND m.status=?"; args.append(status)
    if appliance_id:
        sql += " AND m.appliance_id=?"; args.append(appliance_id)
    return q(sql + " ORDER BY m.period_end", args)


def save_maintenance(data, mid=None):
    fields = ("appliance_id", "kind", "period_start", "period_end", "done_date")
    vals = [data.get(k) for k in fields]
    if mid:
        ex(f"UPDATE maintenance SET {','.join(k+'=?' for k in fields)} WHERE id=?", vals + [mid])
    else:
        mid = ex(f"INSERT INTO maintenance ({','.join(fields)}) VALUES (?,?,?,?,?)", vals).lastrowid
    refresh_statuses()
    return mid


def mark_done(mid):
    ex("UPDATE maintenance SET done_date=date('now','localtime') WHERE id=?", (mid,))
    refresh_statuses()


def delete_maintenance(mid):
    ex("DELETE FROM maintenance WHERE id=?", (mid,))


# ---------- справочник категорий ----------
def list_categories():
    return q("""SELECT c.*, (SELECT COUNT(*) FROM appliances a WHERE a.category_id=c.id) AS cnt
                FROM categories c ORDER BY c.name""")


def add_category(name):
    try:
        return ex("INSERT INTO categories(name) VALUES (?)", (name,)).lastrowid
    except sqlite3.IntegrityError:
        raise ValueError("Категория с таким названием уже существует.")


def rename_category(cid, name):
    try:
        ex("UPDATE categories SET name=? WHERE id=?", (name, cid))
    except sqlite3.IntegrityError:
        raise ValueError("Категория с таким названием уже существует.")


def delete_category(cid):
    try:
        ex("DELETE FROM categories WHERE id=?", (cid,))
    except sqlite3.IntegrityError:
        raise ValueError("Нельзя удалить: категория используется в карточках техники.")


# ---------- пользователи ----------
def list_users():
    return q("SELECT id, login, full_name, role, is_active FROM users ORDER BY login")


def _admin_count(exclude_id=None):
    sql = "SELECT COUNT(*) c FROM users WHERE role='admin' AND is_active=1"
    if exclude_id:
        sql += f" AND id != {int(exclude_id)}"
    return one(sql)["c"]


def save_user(data, uid=None):
    login, name, role, active = data["login"], data["full_name"], data["role"], int(data["is_active"])
    pw = data.get("password") or ""
    try:
        if uid:
            target = one("SELECT * FROM users WHERE id=?", (uid,))
            if target["role"] == "admin" and target["is_active"] and (role != "admin" or not active) \
                    and _admin_count(uid) == 0:
                raise ValueError("Это последний активный администратор — понижать/блокировать нельзя.")
            ex("UPDATE users SET login=?, full_name=?, role=?, is_active=? WHERE id=?",
               (login, name, role, active, uid))
            if pw:
                h, s = hash_password(pw)
                ex("UPDATE users SET password_hash=?, salt=? WHERE id=?", (h, s, uid))
            return uid
        if not pw:
            raise ValueError("Для нового пользователя задайте пароль.")
        h, s = hash_password(pw)
        return ex("INSERT INTO users(login, full_name, role, is_active, password_hash, salt) VALUES (?,?,?,?,?,?)",
                  (login, name, role, active, h, s)).lastrowid
    except sqlite3.IntegrityError:
        raise ValueError("Логин уже занят.")


def delete_user(uid, current_id):
    if uid == current_id:
        raise ValueError("Нельзя удалить собственную учётную запись.")
    u = one("SELECT * FROM users WHERE id=?", (uid,))
    if u["role"] == "admin" and u["is_active"] and _admin_count(uid) == 0:
        raise ValueError("Нельзя удалить последнего активного администратора.")
    try:
        ex("DELETE FROM users WHERE id=?", (uid,))
    except sqlite3.IntegrityError:
        raise ValueError("Нельзя удалить: за пользователем закреплена техника. Сначала передайте её другому владельцу.")


# ---------- журнал ----------
def log(user_id, action, details=""):
    ex("INSERT INTO action_log(user_id, action, details) VALUES (?,?,?)", (user_id, action, details))


def list_log(text=None, limit=500):
    sql = """SELECT l.*, COALESCE(u.login,'—') AS login FROM action_log l
             LEFT JOIN users u ON u.id=l.user_id"""
    args = []
    if text:
        sql += " WHERE l.action LIKE ? OR l.details LIKE ?"; args = [f"%{text}%"] * 2
    sql += f" ORDER BY l.id DESC LIMIT {int(limit)}"
    return q(sql, args)


# ---------- сводка / события ----------
def stats(user):
    refresh_statuses()
    rows = list_appliances(user)
    overdue = one("""SELECT COUNT(*) c FROM maintenance m JOIN appliances a ON a.id=m.appliance_id
                     WHERE m.status='просрочено'""" + _own(user))["c"]
    return dict(count=len(rows), total=round(sum(r["price"] for r in rows), 2),
                expiring=sum(1 for r in rows if r["wstatus"] == "Истекает"), overdue=overdue)


def upcoming(user, days=30):
    out = []
    for r in list_appliances(user):
        if 0 <= r["days_left"] <= days:
            out.append(dict(kind="Гарантия", obj=f"{r['name']} ({r['model']})",
                            date=r["warranty_end"], left=r["days_left"]))
    for m in list_maintenance(user):
        if m["done_date"]:
            continue
        left = (dt.date.fromisoformat(m["period_end"]) - dt.date.today()).days
        if left <= days:
            out.append(dict(kind="Обслуживание", obj=f"{m['appliance']}: {m['kind']}",
                            date=m["period_end"], left=left))
    return sorted(out, key=lambda r: r["date"])


# ---------- отчёты ----------
def report_warranties(user, days=30):
    return [r for r in list_appliances(user) if r["days_left"] <= days]


def report_costs(user):
    apps = list_appliances(user)
    rec = {a["id"]: 0.0 for a in apps}
    for r in list_receipts(user):
        rec[r["appliance_id"]] = rec.get(r["appliance_id"], 0) + r["amount"]
    agg = {}
    for a in apps:
        g = agg.setdefault(a["category"], dict(category=a["category"], cnt=0, purchase=0.0, receipts=0.0))
        g["cnt"] += 1
        g["purchase"] += a["price"]
        g["receipts"] += rec.get(a["id"], 0)
    out = sorted(agg.values(), key=lambda g: g["category"])
    for g in out:
        g["purchase"] = round(g["purchase"], 2)
        g["receipts"] = round(g["receipts"], 2)
        g["saved"] = round(g["purchase"] - g["receipts"], 2)
    return out


# ---------- сквозной поиск ----------
def search_all(text, user):
    t = f"%{text}%"
    out = []
    for r in q("""SELECT a.id, a.name, a.model, a.purchase_date FROM appliances a
                  WHERE (a.name LIKE ? OR a.model LIKE ? OR a.serial_number LIKE ?)""" + _own(user) + " LIMIT 50", (t, t, t)):
        out.append(dict(type="Техника", rid=r["id"], title=f"{r['name']} {r['model']}", info="Карточка техники", date=r["purchase_date"]))
    for r in q("""SELECT r.id, r.number, r.store, r.purchase_date, a.name ap FROM receipts r
                  JOIN appliances a ON a.id=r.appliance_id
                  WHERE (r.number LIKE ? OR r.store LIKE ?)""" + _own(user) + " LIMIT 50", (t, t)):
        out.append(dict(type="Чек", rid=r["id"], title=f"{r['number']} · {r['store']}", info=r["ap"], date=r["purchase_date"]))
    for r in q("""SELECT m.id, m.kind, m.period_end, a.name ap FROM maintenance m
                  JOIN appliances a ON a.id=m.appliance_id WHERE m.kind LIKE ?""" + _own(user) + " LIMIT 50", (t,)):
        out.append(dict(type="Обслуживание", rid=r["id"], title=r["kind"], info=r["ap"], date=m["period_end"]))
    if user["role"] == "admin":
        for r in q("SELECT id, login, full_name FROM users WHERE login LIKE ? OR full_name LIKE ? LIMIT 50", (t, t)):
            out.append(dict(type="Пользователь", rid=r["id"], title=r["login"], info=r["full_name"], date=""))
    return out


# ---------- резервное копирование ----------
def backup(path):
    dest = sqlite3.connect(path)
    conn.backup(dest)
    dest.close()


def restore(path):
    with open(path, "rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise ValueError("Файл не является базой SQLite.")
    conn.close()
    shutil.copyfile(path, DB_PATH)
    connect()
    migrate()


# ---------- тестовые данные ----------
def seed():
    users = [("admin", "admin123", "Администратор Системы", "admin"),
             ("user", "user123", "Иван Петров", "user"),
             ("maria", "maria123", "Мария Смирнова", "user"),
             ("oleg", "oleg123", "Олег Кузнецов", "user"),
             ("anna", "anna123", "Анна Соколова", "user")]
    for login, pw, name, role in users:
        h, s = hash_password(pw)
        ex("INSERT INTO users(login, password_hash, salt, full_name, role) VALUES (?,?,?,?,?)", (login, h, s, name, role))
    cats = ["Холодильники", "Стиральные машины", "Телевизоры", "Пылесосы",
            "Микроволновки", "Кофемашины", "Кондиционеры", "Посудомоечные машины"]
    for c in cats:
        ex("INSERT INTO categories(name) VALUES (?)", (c,))
    items = [
        ("Холодильник", "Bosch KGN39", 1, "Кухня", 710, 64990, 24, 2),
        ("Стиральная машина", "LG F2J3", 2, "Ванная", 720, 32990, 24, 2),
        ("Телевизор", "Samsung UE55", 3, "Гостиная", 300, 54990, 12, 2),
        ("Пылесос", "Dyson V11", 4, "Кладовая", 350, 44990, 12, 2),
        ("Микроволновка", "Panasonic NN-GT", 5, "Кухня", 100, 12990, 12, 2),
        ("Кофемашина", "DeLonghi ECAM", 6, "Кухня", 400, 74990, 24, 2),
        ("Кондиционер", "Ballu BSO", 7, "Спальня", 1060, 38990, 36, 2),
        ("Посудомоечная машина", "Bosch SPV", 8, "Кухня", 1100, 41990, 36, 2),
        ("Телевизор", "LG OLED55", 3, "Спальня", 90, 119990, 24, 2),
        ("Робот-пылесос", "Xiaomi Mi Robot", 4, "Гостиная", 500, 24990, 12, 2),
        ("Холодильник", "Atlant ХМ-4624", 1, "Дача", 200, 28990, 36, 2),
        ("Кофемашина", "Philips EP2231", 6, "Кухня", 60, 54990, 24, 2),
        ("Стиральная машина", "Samsung WW70", 2, "Ванная", 690, 29990, 24, 3),
        ("Телевизор", "Sony Bravia KD", 3, "Гостиная", 800, 89990, 24, 3),
        ("Микроволновка", "LG MS2042", 5, "Кухня", 150, 9990, 12, 3),
        ("Кондиционер", "Electrolux EACM", 7, "Спальня", 330, 45990, 12, 3),
        ("Пылесос", "Samsung VC18", 4, "Коридор", 1000, 15990, 24, 3),
        ("Холодильник", "Liebherr CTN", 1, "Кухня", 50, 94990, 36, 4),
        ("Посудомоечная машина", "Electrolux ESL", 8, "Кухня", 700, 36990, 24, 4),
        ("Телевизор", "Philips 50PUS", 3, "Гостиная", 1200, 39990, 24, 4),
        ("Кофемашина", "Bosch TES503", 6, "Офис", 250, 49990, 12, 5),
        ("Кондиционер", "Daikin FTXB", 7, "Спальня", 430, 89990, 36, 5),
        ("Стиральная машина", "Indesit IWSB", 2, "Ванная", 1500, 21990, 12, 1),
        ("Телевизор", "Hyundai H-LED32", 3, "Кухня", 20, 18990, 12, 1),
    ]
    stores = ["М.Видео", "DNS", "Ситилинк", "Эльдорадо", "Ozon", "Wildberries"]
    kinds = ["Профилактика", "Чистка фильтров", "Замена расходников", "Диагностика",
             "Декальцинация", "Чистка барабана"]
    offsets = [-45, -5, 10, 25, 40, -20, 55, 70, -35, 15, 30, 60]
    today = dt.date.today()
    for i, (name, model, cat, room, days, price, wm, owner) in enumerate(items):
        pd = (today - dt.timedelta(days=days)).isoformat()
        aid = ex("""INSERT INTO appliances(name, model, serial_number, category_id, user_id, room,
                    purchase_date, price, warranty_months, notes) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                 (name, model, f"SN{4500 + i * 37}", cat, owner, room, pd, price, wm, "")).lastrowid
        amount = round(price * (0.95 if i % 5 == 0 else 1.0), 2)
        ex("INSERT INTO receipts(appliance_id, number, store, purchase_date, amount) VALUES (?,?,?,?,?)",
           (aid, f"ЧК-{1000 + i}", stores[i % len(stores)], pd, amount))
        if i % 3 == 0:
            ps = (today - dt.timedelta(days=70)).isoformat()
            pe = (today - dt.timedelta(days=40)).isoformat()
            done = (today - dt.timedelta(days=50 if i % 6 == 0 else 20)).isoformat()
            ex("""INSERT INTO maintenance(appliance_id, kind, period_start, period_end, done_date)
                  VALUES (?,?,?,?,?)""", (aid, kinds[i % len(kinds)], ps, pe, done))
        else:
            off = offsets[i % len(offsets)]
            ps = (today + dt.timedelta(days=off)).isoformat()
            pe = (today + dt.timedelta(days=off + 30)).isoformat()
            ex("""INSERT INTO maintenance(appliance_id, kind, period_start, period_end)
                  VALUES (?,?,?,?)""", (aid, kinds[i % len(kinds)], ps, pe))
    ex("""INSERT INTO maintenance(appliance_id, kind, period_start, period_end)
          VALUES (1,'Замена уплотнителя',?,?)""",
       ((today + dt.timedelta(days=7)).isoformat(), (today + dt.timedelta(days=21)).isoformat()))
    ex("""INSERT INTO maintenance(appliance_id, kind, period_start, period_end)
          VALUES (6,'Замена жерновов',?,?)""",
       ((today + dt.timedelta(days=21)).isoformat(), (today + dt.timedelta(days=35)).isoformat()))
    refresh_statuses()
    log(1, "Инициализация БД", "Созданы таблицы и тестовые данные: 24 устройства, чеки, обслуживание")