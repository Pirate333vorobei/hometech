"""app.py — «ДомТех Учёт»: учёт домашней техники (гарантии, чеки, обслуживание).
Стек: Python 3.10+ · Tkinter · SQLite. Только стандартная библиотека.
Запуск:  python app.py     (БД и тестовые данные создаются автоматически)
"""
import csv
import datetime as dt
import math
import random
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import db

# ---------------------- ЗАМЕНИТЕ НА СВОИ ДАННЫЕ ----------------------
AUTHOR = "MATT"
GROUP = "Группа 22 О"
EMAIL = "j4ckvorobei@gmail.com"
GITHUB = "github.com/pirate333vorobei/hometech"
VERSION = "1.0.0"
# ---------------------------------------------------------------------

C = dict(bg="#F4F6FB", card="#FFFFFF", primary="#22304A", primary2="#31446B",
         accent="#2EC4B6", warn="#F4A259", danger="#E63946",
         text="#1B2430", muted="#6B7A90", line="#DDE3EE")
F = dict(body=("Segoe UI", 11), small=("Segoe UI", 9), h1=("Segoe UI Semibold", 18),
         h2=("Segoe UI Semibold", 13), btn=("Segoe UI Semibold", 11),
         big=("Segoe UI Semibold", 26), mono=("Consolas", 10))


# ======================= АНИМАЦИИ =======================
def lerp_color(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def tween(widget, dur_ms, step, done=None):
    t0 = time.perf_counter()
    def frame():
        try:
            if not widget.winfo_exists():
                return
            t = min(1.0, (time.perf_counter() - t0) / (dur_ms / 1000))
            if step(t) is False:
                return
            if t < 1:
                widget.after(16, frame)
            elif done:
                done()
        except tk.TclError:
            pass
    frame()


def ease_out(t):
    return 1 - (1 - t) ** 3


class AnimButton(tk.Label):
    def __init__(self, master, text, command=None, bg=None, fg="white",
                 font=None, padx=16, pady=8, anchor="center", **kw):
        bg = bg or C["accent"]
        super().__init__(master, text=text, bg=bg, fg=fg, font=font or F["btn"],
                         padx=padx, pady=pady, cursor="hand2", anchor=anchor, **kw)
        self.command = command
        self.base = bg
        self.hover = lerp_color(bg, "#ffffff", 0.16)
        self.press = lerp_color(bg, "#000000", 0.18)
        self._gen = 0
        self.bind("<Enter>", lambda e: self._fade(self.hover))
        self.bind("<Leave>", lambda e: self._fade(self.base))
        self.bind("<ButtonPress-1>", lambda e: self._fade(self.press, 70))
        self.bind("<ButtonRelease-1>", self._release)

    def set_base(self, color):
        self.base = color
        self.hover = lerp_color(color, "#ffffff", 0.16)
        self.press = lerp_color(color, "#000000", 0.18)
        self.configure(bg=color)

    def _fade(self, target, dur=150):
        self._gen += 1
        gen, cur = self._gen, self.cget("bg")
        def step(t):
            if self._gen != gen:
                return False
            self.configure(bg=lerp_color(cur, target, t))
        tween(self, dur, step)

    def _release(self, e):
        inside = 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height()
        self._fade(self.hover if inside else self.base)
        if inside and self.command:
            self.command()


class AnimatedBackground(tk.Canvas):
    def __init__(self, master, base=None, blob=None, n=10, **kw):
        self.base = base or C["primary"]
        super().__init__(master, highlightthickness=0, bg=self.base, **kw)
        self.blob_color = blob or C["primary2"]
        rnd = random.Random(7)
        self.blobs = [dict(x=rnd.random(), y=rnd.random(), r=rnd.uniform(22, 70),
                           dx=rnd.uniform(-.0007, .0007), dy=rnd.uniform(-.0005, .0005),
                           shade=rnd.uniform(0.3, 0.9)) for _ in range(n)]
        self.after(300, self._tick)

    def _tick(self):
        try:
            if not self.winfo_exists():
                return
            w, h = max(self.winfo_width(), 1), max(self.winfo_height(), 1)
            self.delete("blob")
            for b in self.blobs:
                b["x"] = (b["x"] + b["dx"]) % 1.1
                b["y"] = (b["y"] + b["dy"]) % 1.1
                x, y, r = b["x"] * w, b["y"] * h, b["r"]
                self.create_oval(x - r, y - r, x + r, y + r, tags="blob", outline="",
                                 fill=lerp_color(self.base, self.blob_color, b["shade"]))
            self.after(40, self._tick)
        except tk.TclError:
            pass


# ======================= ФОРМАТ / ВАЛИДАЦИЯ =======================
def fmt_money(v):
    return f"{v:,.2f}".replace(",", " ").replace(".", ",")


def v_text(v, field, required=True, maxlen=120):
    v = str(v).strip()
    if required and not v:
        raise ValueError(f"Поле «{field}» обязательно для заполнения.")
    if len(v) > maxlen:
        raise ValueError(f"Поле «{field}»: не длиннее {maxlen} символов.")
    return v


def v_date(v, field, required=True, not_future=False):
    v = str(v).strip()
    if not v and not required:
        return None
    d = None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            d = dt.datetime.strptime(v, fmt).date()
            break
        except ValueError:
            pass
    if d is None:
        raise ValueError(f"«{field}»: укажите дату в формате ДД.ММ.ГГГГ.")
    if not_future and d > dt.date.today():
        raise ValueError(f"«{field}»: дата не может быть в будущем.")
    return d.isoformat()


def v_money(v, field):
    try:
        x = float(str(v).replace(",", ".").replace(" ", ""))
    except ValueError:
        raise ValueError(f"«{field}»: введите число (например, 12990,50).")
    if not 0 <= x <= 10 ** 9:
        raise ValueError(f"«{field}»: значение должно быть от 0 до 1 млрд.")
    return round(x, 2)


def v_int(v, field, lo, hi):
    try:
        x = int(str(v).strip())
    except ValueError:
        raise ValueError(f"«{field}»: введите целое число.")
    if not lo <= x <= hi:
        raise ValueError(f"«{field}»: допустимо от {lo} до {hi}.")
    return x


# ======================= ТАБЛИЦА =======================
class Table(tk.Frame):
    def __init__(self, master, cols, on_open=None, height=12):
        super().__init__(master, bg=C["card"], highlightbackground=C["line"], highlightthickness=1)
        self.cols, self.on_open = cols, on_open
        self.rows, self._sorted = [], []
        self.sort_key, self.asc = None, True
        self.tv = ttk.Treeview(self, show="headings", columns=[c[0] for c in cols], height=height)
        vs = ttk.Scrollbar(self, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=vs.set)
        self.tv.pack(side="left", fill="both", expand=True)
        vs.pack(side="right", fill="y")
        for k, title, w, anchor in cols:
            self.tv.heading(k, text=title, command=lambda k=k: self.sort_by(k))
            self.tv.column(k, width=w, anchor=anchor)
        for tag, col in (("ok", C["text"]), ("warn", "#B26A00"),
                         ("danger", C["danger"]), ("muted", C["muted"])):
            self.tv.tag_configure(tag, foreground=col)
        if on_open:
            self.tv.bind("<Double-1>", lambda e: self._open())

    @staticmethod
    def _fmt(v):
        return fmt_money(v) if isinstance(v, float) else v

    def set_rows(self, rows):
        self.rows = rows
        self._render()

    def _render(self):
        self.tv.delete(*self.tv.get_children())
        rows = self.rows
        if self.sort_key:
            def key(r):
                v = r.get(self.sort_key, "")
                return (0, v) if isinstance(v, (int, float)) else (1, str(v))
            rows = sorted(rows, key=key, reverse=not self.asc)
        self._sorted = rows
        for r in rows:
            self.tv.insert("", "end", iid=str(r["_iid"]),
                           values=[self._fmt(r.get(k, "")) for k, *_ in self.cols],
                           tags=(r.get("_tag", "ok"),))

    def sort_by(self, k):
        if self.sort_key == k:
            self.asc = not self.asc
        else:
            self.sort_key, self.asc = k, True
        for key, title, *_ in self.cols:
            arrow = (" ▲" if self.asc else " ▼") if key == self.sort_key else ""
            self.tv.heading(key, text=title + arrow)
        self._render()

    def selected(self):
        sel = self.tv.selection()
        if not sel:
            return None
        return next((r for r in self.rows if str(r["_iid"]) == sel[0]), None)

    def _open(self):
        r = self.selected()
        if r and self.on_open:
            self.on_open(r)


# ======================= ДИАЛОГ-ФОРМА =======================
class FormDialog(tk.Toplevel):
    def __init__(self, master, title, fields, on_submit, initial=None):
        super().__init__(master)
        self.on_submit = on_submit
        self.title(title)
        self.configure(bg=C["bg"])
        self.resizable(False, False)
        self.transient(master)
        body = tk.Frame(self, bg=C["bg"], padx=22, pady=16)
        body.pack(fill="both", expand=True)
        tk.Label(body, text=title, font=F["h2"], bg=C["bg"], fg=C["text"])\
            .grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        self.vars = {}
        for i, f in enumerate(fields, start=1):
            key, label, kind = f[0], f[1], f[2]
            opts = f[3] if len(f) > 3 else {}
            init = (initial or {}).get(key, opts.get("default", ""))
            tk.Label(body, text=label, font=F["body"], bg=C["bg"], fg=C["muted"])\
                .grid(row=i, column=0, sticky="w", pady=4, padx=(0, 12))
            if kind == "combo":
                var = tk.StringVar(value=str(init))
                w = ttk.Combobox(body, textvariable=var, values=opts.get("values", []),
                                 state="readonly", width=28, font=F["body"])
            elif kind == "check":
                var = tk.IntVar(value=int(init or 0))
                w = tk.Checkbutton(body, variable=var, bg=C["bg"], activebackground=C["bg"])
            elif kind == "password":
                var = tk.StringVar(value=str(init))
                w = self._entry(body, var, show="•")
            else:
                var = tk.StringVar(value=str(init))
                w = self._entry(body, var)
            w.grid(row=i, column=1, sticky="we", pady=4)
            self.vars[key] = (var, kind)
        btns = tk.Frame(body, bg=C["bg"])
        btns.grid(row=len(fields) + 1, column=0, columnspan=2, pady=(16, 0), sticky="e")
        AnimButton(btns, "Отмена", command=self.destroy, bg=C["line"], fg=C["text"]).pack(side="right", padx=(8, 0))
        AnimButton(btns, "Сохранить", command=self._save).pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())
        try:
            self.attributes("-alpha", 0.0)
            tween(self, 220, lambda t: self.attributes("-alpha", t))
        except tk.TclError:
            pass
        self.wait_visibility()
        self.grab_set()

    @staticmethod
    def _entry(parent, var, show=None):
        return tk.Entry(parent, textvariable=var, show=show, width=30, font=F["body"],
                        relief="flat", highlightthickness=1,
                        highlightbackground=C["line"], highlightcolor=C["accent"])

    def _save(self):
        data = {}
        for k, (var, kind) in self.vars.items():
            data[k] = var.get() if kind == "check" else str(var.get()).strip()
        try:
            self.on_submit(data)
        except ValueError as e:
            messagebox.showerror("Проверка данных", str(e), parent=self)
            return
        self.destroy()


# ======================= ОКНО ВХОДА =======================
class LoginWindow(tk.Toplevel):
    def __init__(self, root, on_success):
        super().__init__(root)
        self.on_success = on_success
        self.title("Вход — ДомТех Учёт")
        self.geometry("480x600")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", root.destroy)
        bg = AnimatedBackground(self, n=12)
        bg.pack(fill="both", expand=True)
        self.card = tk.Frame(bg, bg=C["card"], padx=30, pady=26,
                             highlightbackground=C["line"], highlightthickness=1)
        self.card.place(relx=0.5, rely=0.5, anchor="center", width=350)
        tk.Label(self.card, text="ДомТех Учёт", font=F["h1"], bg=C["card"], fg=C["primary"]).pack(anchor="w")
        tk.Label(self.card, text="Гарантии · Чеки · Обслуживание", font=F["small"],
                 bg=C["card"], fg=C["muted"]).pack(anchor="w", pady=(0, 16))
        tk.Label(self.card, text="Логин", font=F["body"], bg=C["card"], fg=C["muted"]).pack(anchor="w")
        self.login = tk.Entry(self.card, font=F["body"], relief="flat", highlightthickness=1,
                              highlightbackground=C["line"], highlightcolor=C["accent"])
        self.login.pack(fill="x", ipady=6, pady=(2, 10))
        tk.Label(self.card, text="Пароль", font=F["body"], bg=C["card"], fg=C["muted"]).pack(anchor="w")
        self.pw = tk.Entry(self.card, font=F["body"], show="•", relief="flat", highlightthickness=1,
                           highlightbackground=C["line"], highlightcolor=C["accent"])
        self.pw.pack(fill="x", ipady=6, pady=(2, 6))
        self.err = tk.Label(self.card, text="", font=F["small"], bg=C["card"], fg=C["danger"],
                            wraplength=280, justify="left")
        self.err.pack(anchor="w")
        AnimButton(self.card, "Войти", command=self.try_login).pack(fill="x", pady=(10, 8))
        tk.Label(self.card, text="Тестовые записи: admin / admin123 · user / user123",
                 font=F["small"], bg=C["card"], fg=C["muted"]).pack(anchor="w")
        self.bind("<Return>", lambda e: self.try_login())
        self.login.focus_set()
        self.card.place_configure(y=40)
        tween(self, 450, lambda t: self.card.place_configure(y=int(40 * (1 - ease_out(t)))))

    def try_login(self):
        user = db.check_login(self.login.get(), self.pw.get())
        if not user:
            self.err.configure(text="Неверный логин или пароль (либо учётная запись отключена).")
            self._shake()
            return
        self.on_success(user)
        self.destroy()

    def _shake(self):
        def step(t):
            dx = int(14 * math.sin(t * math.pi * 6) * (1 - t))
            self.card.place_configure(x=dx)
        tween(self, 450, step, done=lambda: self.card.place_configure(x=0))


# ======================= ГЛАВНОЕ ОКНО =======================
class MainWindow(tk.Toplevel):
    def __init__(self, root, user, on_logout):
        super().__init__(root)
        self.user, self.on_logout = user, on_logout
        self.is_admin = user["role"] == "admin"
        self.title(f"ДомТех Учёт — {user['full_name']} ({'администратор' if self.is_admin else 'пользователь'})")
        self.geometry("1220x760")
        self.minsize(1100, 660)
        self.configure(bg=C["bg"])
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._style()
        self._build_chrome()
        self.show("dashboard")
        self._clock()

    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("Treeview", background=C["card"], fieldbackground=C["card"],
                     foreground=C["text"], rowheight=30, font=F["body"], borderwidth=0)
        st.configure("Treeview.Heading", background=C["primary"], foreground="white",
                     font=F["btn"], relief="flat", padding=6)
        st.map("Treeview", background=[("selected", C["accent"])], foreground=[("selected", "white")])
        st.map("Treeview.Heading", background=[("active", C["primary2"])])
        st.configure("TCombobox", fieldbackground="white", font=F["body"])
        st.configure("Vertical.TScrollbar", background=C["line"])

    def _build_chrome(self):
        h = AnimatedBackground(self, height=64, n=12)
        h.pack(side="top", fill="x")
        tk.Label(h, text="ДомТех Учёт", font=F["h1"], bg=C["primary"], fg="white")\
            .place(x=18, rely=0.5, anchor="w")
        tk.Label(h, text="гарантии · чеки · сервис", font=F["small"], bg=C["primary"], fg="#9FB0CC")\
            .place(x=210, rely=0.5, anchor="w")
        self.search_var = tk.StringVar()
        e = tk.Entry(h, textvariable=self.search_var, width=26, font=F["body"], relief="flat",
                     bg=C["primary2"], fg="white", insertbackground="white",
                     highlightthickness=1, highlightbackground=C["primary2"], highlightcolor=C["accent"])
        e.bind("<Return>", lambda ev: self.global_search())
        btn_find = AnimButton(h, "Найти", command=self.global_search, bg=C["accent"], padx=12, pady=5)
        btn_exit = AnimButton(h, "Выход", command=self.logout, bg=C["primary2"], padx=12, pady=5)
        name = self.user["full_name"]
        name = name if len(name) <= 28 else name[:27] + "…"
        name_lbl = tk.Label(h, text=name, font=F["body"], bg=C["primary"], fg="#DCE4F2")
        self.update_idletasks()
        w_exit = btn_exit.winfo_reqwidth()
        w_name = name_lbl.winfo_reqwidth()
        w_find = btn_find.winfo_reqwidth()
        x_exit = -14
        x_name = x_exit - w_exit - 14
        x_find = x_name - w_name - 14
        x_entry = x_find - w_find - 12
        btn_exit.place(relx=1.0, x=x_exit, rely=0.5, anchor="e")
        name_lbl.place(relx=1.0, x=x_name, rely=0.5, anchor="e")
        btn_find.place(relx=1.0, x=x_find, rely=0.5, anchor="e")
        e.place(relx=1.0, x=x_entry, rely=0.5, anchor="e", height=32)
        self.crumbs_bar = tk.Frame(self, bg=C["card"], height=34,
                                   highlightbackground=C["line"], highlightthickness=1)
        self.crumbs_bar.pack(side="top", fill="x")
        f = tk.Frame(self, bg=C["primary"], height=30)
        f.pack(side="bottom", fill="x")
        role = "администратор" if self.is_admin else "пользователь"
        tk.Label(f, text=f"Вы вошли: {self.user['login']} · роль: {role}", font=F["small"],
                 bg=C["primary"], fg="#9FB0CC").pack(side="left", padx=14)
        tk.Label(f, text=f"ДомТех Учёт v{VERSION} · SQLite", font=F["small"],
                 bg=C["primary"], fg="#9FB0CC").pack(side="left", expand=True)
        self.clock_lbl = tk.Label(f, text="", font=F["mono"], bg=C["primary"], fg="#DCE4F2")
        self.clock_lbl.pack(side="right", padx=14)
        body = tk.Frame(self, bg=C["bg"])
        body.pack(side="top", fill="both", expand=True)
        side = tk.Frame(body, bg=C["primary"], width=212)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self.content = tk.Frame(body, bg=C["bg"])
        self.content.pack(side="left", fill="both", expand=True)
        self.nav = {}
        items = [("dashboard", "Главная"), ("appliances", "Техника"), ("receipts", "Чеки"),
                 ("maintenance", "Обслуживание"), ("reports", "Отчёты и бэкап")]
        if self.is_admin:
            items += [("users", "Пользователи"), ("categories", "Справочники"), ("log", "Журнал действий")]
        for key, label in items:
            b = AnimButton(side, label, command=lambda k=key: self.show(k),
                           bg=C["primary"], fg="#DCE4F2", anchor="w", padx=20, pady=12)
            b.pack(fill="x")
            self.nav[key] = b
        AnimButton(side, "О программе", command=self.about, bg=C["primary2"],
                   fg="white", anchor="w", padx=20, pady=10).pack(side="bottom", fill="x", pady=10)

    def crumbs(self, *parts):
        for w in self.crumbs_bar.winfo_children():
            w.destroy()
        chain = [("Главная", lambda: self.show("dashboard"))] + list(parts)
        for i, (text, cb) in enumerate(chain):
            if i:
                tk.Label(self.crumbs_bar, text="›", font=F["body"], bg=C["card"],
                         fg=C["muted"]).pack(side="left")
            last = i == len(chain) - 1
            lbl = tk.Label(self.crumbs_bar, text=text, font=F["btn"] if last else F["body"],
                           bg=C["card"], fg=C["text"] if last else C["accent"],
                           cursor="" if last else "hand2")
            lbl.pack(side="left", padx=6, pady=4)
            if not last and cb:
                lbl.bind("<Button-1>", lambda e, cb=cb: cb())

    def show(self, name, arg=None):
        for w in self.content.winfo_children():
            w.destroy()
        for k, b in self.nav.items():
            b.set_base(C["accent"] if k == name else C["primary"])
            b.configure(fg="white" if k == name else "#DCE4F2")
        frame = tk.Frame(self.content, bg=C["bg"])
        frame.place(relx=0, rely=0, relwidth=1, relheight=1, x=60)
        builders = dict(dashboard=self.scr_dashboard, appliances=self.scr_appliances,
                        receipts=self.scr_receipts, maintenance=self.scr_maintenance,
                        reports=self.scr_reports, users=self.scr_users,
                        categories=self.scr_categories, log=self.scr_log)
        if name == "search":
            self.scr_search(frame, arg)
            self.crumbs((f"Поиск: «{arg}»", None))
        else:
            builders[name](frame)
            titles = dict(dashboard=None, appliances="Техника", receipts="Чеки",
                          maintenance="Обслуживание", reports="Отчёты и бэкап",
                          users="Пользователи", categories="Справочники", log="Журнал действий")
            self.crumbs(*([(titles[name], None)] if titles[name] else []))
        tween(frame, 280, lambda t: frame.place_configure(x=int(60 * (1 - ease_out(t)))))

    def _clock(self):
        try:
            if not self.winfo_exists():
                return
            self.clock_lbl.configure(text=dt.datetime.now().strftime("%d.%m.%Y  %H:%M:%S"))
            self.after(1000, self._clock)
        except tk.TclError:
            pass

    def _close(self):
        if messagebox.askyesno("Выход", "Закрыть приложение?", parent=self):
            self.master.destroy()

    def logout(self):
        if messagebox.askyesno("Выход", "Выйти из учётной записи?", parent=self):
            db.log(self.user["id"], "Выход из системы")
            self.destroy()
            self.on_logout()

    def _wrap(self, parent, title, subtitle=""):
        w = tk.Frame(parent, bg=C["bg"])
        w.pack(fill="both", expand=True, padx=20, pady=14)
        tk.Label(w, text=title, font=F["h1"], bg=C["bg"], fg=C["text"]).pack(anchor="w")
        if subtitle:
            tk.Label(w, text=subtitle, font=F["small"], bg=C["bg"], fg=C["muted"]).pack(anchor="w")
        return w

    def _btnrow(self, parent, buttons, side="right"):
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x", pady=8)
        for text, cmd, *color in reversed(buttons):
            AnimButton(row, text, command=cmd, bg=color[0] if color else C["accent"],
                       fg=C["text"] if color and color[0] == C["line"] else "white",
                       padx=12, pady=6).pack(side=side, padx=(8, 0))
        return row

    def _filter_combo(self, parent, label, values, onchange):
        tk.Label(parent, text=label, font=F["body"], bg=C["bg"], fg=C["muted"]).pack(side="left", padx=(0, 6))
        var = tk.StringVar(value=values[0])
        cb = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", width=26)
        cb.pack(side="left", padx=(0, 16))
        cb.bind("<<ComboboxSelected>>", lambda e: onchange())
        return var

    def _need_sel(self, table):
        r = table.selected()
        if not r:
            messagebox.showinfo("Выбор записи", "Сначала выберите строку в таблице.", parent=self)
        return r

    def export_table(self, table, name):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv",
                                            filetypes=[("CSV (Excel)", "*.csv")], initialfile=name)
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            wr = csv.writer(f, delimiter=";")
            wr.writerow([c[1] for c in table.cols])
            for r in table._sorted:
                row = []
                for k, *_ in table.cols:
                    v = r.get(k, "")
                    row.append(f"{v:.2f}".replace(".", ",") if isinstance(v, float) else v)
                wr.writerow(row)
        db.log(self.user["id"], "Экспорт CSV", name)
        messagebox.showinfo("Экспорт", f"Файл сохранён:\n{path}", parent=self)

    def _ap_choices(self):
        return [f"{a['id']} · {a['name']} {a['model']}" for a in db.list_appliances(self.user)]

    @staticmethod
    def _choice_id(s):
        return int(str(s).split("·")[0].strip())

    def global_search(self):
        q = self.search_var.get().strip()
        if len(q) < 2:
            messagebox.showinfo("Поиск", "Введите минимум 2 символа.", parent=self)
            return
        self.show("search", q)

    def scr_dashboard(self, p):
        w = self._wrap(p, "Главная", "Сводка по технике и ближайшие события")
        s = db.stats(self.user)
        row = tk.Frame(w, bg=C["bg"], height=112)
        row.pack(fill="x", pady=(12, 6))
        row.pack_propagate(False)
        cards = [("Техника на учёте", s["count"], False, C["accent"]),
                 ("Общая стоимость, ₽", s["total"], True, C["primary2"]),
                 ("Гарантии истекают ≤ 30 дн.", s["expiring"], False, C["warn"]),
                 ("Просроченное обслуживание", s["overdue"], False, C["danger"])]
        for i, (title, val, money, col) in enumerate(cards):
            card = tk.Frame(row, bg=C["card"], highlightbackground=C["line"], highlightthickness=1)
            card.place(relx=i * 0.25 + 0.004, rely=0, relwidth=0.242, relheight=1, y=28)
            tk.Frame(card, bg=col, width=5).pack(side="left", fill="y")
            inner = tk.Frame(card, bg=C["card"])
            inner.pack(side="left", fill="both", expand=True, padx=12, pady=8)
            tk.Label(inner, text=title, font=F["small"], bg=C["card"], fg=C["muted"]).pack(anchor="w")
            num = tk.Label(inner, text="0", font=F["big"] if not money else F["h1"],
                           bg=C["card"], fg=C["text"])
            num.pack(anchor="w")
            fmt = (lambda t, v=val: fmt_money(v * t)) if money else (lambda t, v=val: str(int(round(v * t))))
            self.after(120 + i * 110, lambda c=card: tween(c, 320,
                       lambda t: c.place_configure(y=int(28 * (1 - ease_out(t))))))
            tween(num, 750 + i * 110, lambda t, n=num, f=fmt: n.configure(text=f(ease_out(t))))
        self._btnrow(w, [("+ Добавить технику", lambda: self.appliance_dialog(None), C["accent"]),
                         ("Отчёты", lambda: self.show("reports"), C["primary2"]),
                         ("Резервная копия БД", self.backup_action, C["primary2"])], side="left")
        tk.Label(w, text="Ближайшие события (30 дней): окончания гарантий и обслуживание",
                 font=F["h2"], bg=C["bg"], fg=C["text"]).pack(anchor="w", pady=(6, 4))
        tbl = Table(w, [("kind", "Тип", 120, "w"), ("obj", "Объект", 430, "w"),
                        ("date", "Дата", 110, "center"), ("left", "Осталось", 110, "center")], height=8)
        tbl.pack(fill="both", expand=True)

        def load():
            rows = db.upcoming(self.user, 30)
            for i, r in enumerate(rows):
                r["_iid"] = i
                r["_tag"] = "danger" if r["left"] < 0 else ("warn" if r["left"] <= 7 else "ok")
                r["left"] = f"{r['left']} дн."
            tbl.set_rows(rows)
        load()
        self._reload = load
        self._btnrow(w, [("Обновить", load, C["line"]), ("Экспорт CSV", lambda: self.export_table(tbl, "события_30дней"), C["line"])])

    def scr_appliances(self, p):
        w = self._wrap(p, "Техника", "Карточки устройств: гарантия рассчитывается автоматически")
        bar = tk.Frame(w, bg=C["bg"])
        bar.pack(fill="x", pady=(10, 0))
        cats = db.list_categories()
        cat_names = ["Все категории"] + [c["name"] for c in cats]
        f_cat = self._filter_combo(bar, "Категория:", cat_names, lambda: load())
        f_ws = self._filter_combo(bar, "Гарантия:", ["Все", "Действует", "Истекает", "Истекла"], lambda: load())
        self._btnrow(w, [("+ Добавить", lambda: self.appliance_dialog(None)),
                         ("Изменить", lambda: self._edit_sel(tbl, self.appliance_dialog), C["primary2"]),
                         ("Удалить", lambda: self._del_appliance(tbl), C["danger"]),
                         ("Экспорт CSV", lambda: self.export_table(tbl, "техника"), C["line"])])
        tbl = Table(w, [("name", "Название", 145, "w"), ("model", "Модель", 105, "w"),
                        ("category", "Категория", 115, "w"), ("room", "Помещение", 85, "w"),
                        ("purchase_date", "Куплено", 90, "center"), ("price", "Цена, ₽", 90, "e"),
                        ("warranty_end", "Гарантия до", 95, "center"), ("wstatus", "Статус", 80, "center"),
                        ("owner", "Владелец", 105, "w")],
                    on_open=lambda r: self.appliance_dialog(db.get_appliance(r["id"])))
        tbl.pack(fill="both", expand=True)

        def load():
            cat = f_cat.get()
            cid = next((c["id"] for c in cats if c["name"] == cat), None)
            ws = f_ws.get()
            rows = db.list_appliances(self.user, cid, None if ws == "Все" else ws)
            for r in rows:
                r["_iid"] = r["id"]
                r["_tag"] = {"Истекла": "danger", "Истекает": "warn"}.get(r["wstatus"], "ok")
            tbl.set_rows(rows)
        load()
        self._reload = load

    def _edit_sel(self, tbl, dialog):
        r = self._need_sel(tbl)
        if r:
            dialog(r)

    def _del_appliance(self, tbl):
        r = self._need_sel(tbl)
        if not r:
            return
        if messagebox.askyesno("Подтверждение удаления",
                               f"Удалить «{r['name']} {r['model']}»?\nСвязанные чеки и записи обслуживания тоже будут удалены.",
                               parent=self):
            db.delete_appliance(r["id"])
            db.log(self.user["id"], "Удаление техники", f"{r['name']} {r['model']} (id {r['id']})")
            self._reload()

    def appliance_dialog(self, row):
        cats = db.list_categories()
        users = db.list_users()
        if not cats:
            messagebox.showinfo("Нет категорий",
                                "Справочник категорий пуст. Добавьте категорию в разделе «Справочники» (администратор).",
                                parent=self)
            return
        fields = [("name", "Название *", "entry"), ("model", "Модель", "entry"),
                  ("serial_number", "Серийный номер", "entry"),
                  ("category", "Категория *", "combo", {"values": [c["name"] for c in cats], "default": cats[0]["name"]}),
                  ("room", "Помещение", "entry"),
                  ("purchase_date", "Дата покупки *", "entry", {"default": dt.date.today().strftime("%d.%m.%Y")}),
                  ("price", "Цена, ₽ *", "entry", {"default": "0"}),
                  ("warranty_months", "Гарантия, мес. *", "entry", {"default": "12"}),
                  ("notes", "Заметки", "entry")]
        if self.is_admin:
            fields.append(("owner", "Владелец *", "combo",
                           {"values": [u["login"] for u in users], "default": self.user["login"]}))
        initial = None
        if row:
            initial = dict(row)
            initial["purchase_date"] = dt.date.fromisoformat(row["purchase_date"]).strftime("%d.%m.%Y")
            if self.is_admin:
                initial["owner"] = db.one("SELECT login FROM users WHERE id=?", (row["user_id"],))["login"]

        def submit(d):
            data = dict(name=v_text(d["name"], "Название"), model=v_text(d["model"], "Модель", False),
                        serial_number=v_text(d["serial_number"], "Серийный номер", False),
                        category_id=next(c["id"] for c in cats if c["name"] == d["category"]),
                        user_id=self.user["id"], room=v_text(d["room"], "Помещение", False),
                        purchase_date=v_date(d["purchase_date"], "Дата покупки", not_future=True),
                        price=v_money(d["price"], "Цена"),
                        warranty_months=v_int(d["warranty_months"], "Гарантия", 0, 240),
                        notes=v_text(d["notes"], "Заметки", False, 300))
            if self.is_admin:
                data["user_id"] = next(u["id"] for u in users if u["login"] == d["owner"])
            aid = db.save_appliance(data, row["id"] if row else None)
            db.log(self.user["id"], "Изменение техники" if row else "Добавление техники", f"{data['name']} (id {aid})")
            self._reload()
        FormDialog(self, "Карточка техники" + (f" №{row['id']}" if row else " (новая)"), fields, submit, initial)

    def scr_receipts(self, p):
        w = self._wrap(p, "Чеки", "Подтверждения покупки, привязанные к технике")
        bar = tk.Frame(w, bg=C["bg"])
        bar.pack(fill="x", pady=(10, 0))
        choices = ["Вся техника"] + self._ap_choices()
        f_ap = self._filter_combo(bar, "Техника:", choices, lambda: load())
        self._btnrow(w, [("+ Добавить", lambda: self.receipt_dialog(None)),
                         ("Изменить", lambda: self._edit_sel(tbl, self.receipt_dialog), C["primary2"]),
                         ("Удалить", lambda: self._del_row(tbl, db.delete_receipt, "чек", "Удаление чека"), C["danger"]),
                         ("Экспорт CSV", lambda: self.export_table(tbl, "чеки"), C["line"])])
        tbl = Table(w, [("appliance", "Техника", 220, "w"), ("number", "№ чека", 110, "w"),
                        ("store", "Магазин", 150, "w"), ("purchase_date", "Дата", 110, "center"),
                        ("amount", "Сумма, ₽", 120, "e")],
                    on_open=lambda r: self.receipt_dialog(r))
        tbl.pack(fill="both", expand=True)

        def load():
            sel = f_ap.get()
            aid = self._choice_id(sel) if sel != "Вся техника" else None
            rows = db.list_receipts(self.user, aid)
            for r in rows:
                r["_iid"] = r["id"]
            tbl.set_rows(rows)
        load()
        self._reload = load

    def _del_row(self, tbl, deleter, what, log_action):
        r = self._need_sel(tbl)
        if r and messagebox.askyesno("Подтверждение удаления", f"Удалить {what} №{r['id']}?", parent=self):
            deleter(r["id"])
            db.log(self.user["id"], log_action, f"id {r['id']}")
            self._reload()

    def receipt_dialog(self, row):
        choices = self._ap_choices()
        if not choices:
            messagebox.showinfo("Нет техники", "Сначала добавьте хотя бы одну карточку техники.", parent=self)
            return
        fields = [("appliance", "Техника *", "combo", {"values": choices, "default": choices[0]}),
                  ("number", "№ чека", "entry"), ("store", "Магазин", "entry"),
                  ("purchase_date", "Дата покупки *", "entry", {"default": dt.date.today().strftime("%d.%m.%Y")}),
                  ("amount", "Сумма, ₽ *", "entry", {"default": "0"})]
        initial = None
        if row:
            initial = dict(row)
            initial["appliance"] = next((c for c in choices if self._choice_id(c) == row["appliance_id"]), choices[0])
            initial["purchase_date"] = dt.date.fromisoformat(row["purchase_date"]).strftime("%d.%m.%Y")

        def submit(d):
            data = dict(appliance_id=self._choice_id(d["appliance"]),
                        number=v_text(d["number"], "№ чека", False, 40),
                        store=v_text(d["store"], "Магазин", False, 60),
                        purchase_date=v_date(d["purchase_date"], "Дата покупки", not_future=True),
                        amount=v_money(d["amount"], "Сумма"))
            rid = db.save_receipt(data, row["id"] if row else None)
            db.log(self.user["id"], "Изменение чека" if row else "Добавление чека", f"id {rid}")
            self._reload()
        FormDialog(self, "Чек" + (f" №{row['id']}" if row else " (новый)"), fields, submit, initial)

    def scr_maintenance(self, p):
        w = self._wrap(p, "Обслуживание",
                       "Статусы: запланировано / выполнено / выполнено с опозданием / просрочено — ставятся автоматически по датам")
        bar = tk.Frame(w, bg=C["bg"])
        bar.pack(fill="x", pady=(10, 0))
        f_st = self._filter_combo(bar, "Статус:",
                                  ["Все", "запланировано", "выполнено", "выполнено с опозданием", "просрочено"],
                                  lambda: load())
        self._btnrow(w, [("+ Добавить", lambda: self.maint_dialog(None)),
                         ("Изменить", lambda: self._edit_sel(tbl, self.maint_dialog), C["primary2"]),
                         ("Выполнено ✓", lambda: self._mark_done(tbl), C["accent"]),
                         ("Удалить", lambda: self._del_row(tbl, db.delete_maintenance, "запись обслуживания", "Удаление ТО"), C["danger"]),
                         ("Экспорт CSV", lambda: self.export_table(tbl, "обслуживание"), C["line"])])
        tbl = Table(w, [("appliance", "Техника", 190, "w"), ("kind", "Вид работ", 150, "w"),
                        ("period", "Период (с – по)", 190, "center"), ("done_date", "Выполнено", 100, "center"),
                        ("status", "Статус", 170, "center")],
                    on_open=lambda r: self.maint_dialog(r))
        tbl.pack(fill="both", expand=True)

        def load():
            st = f_st.get()
            rows = db.list_maintenance(self.user, None if st == "Все" else st)
            for r in rows:
                r["_iid"] = r["id"]
                r["period"] = f"{r['period_start']} – {r['period_end']}"
                r["done_date"] = r["done_date"] or "—"
                r["_tag"] = {"просрочено": "danger", "выполнено": "muted",
                             "выполнено с опозданием": "warn"}.get(r["status"], "ok")
            tbl.set_rows(rows)
        load()
        self._reload = load

    def _mark_done(self, tbl):
        r = self._need_sel(tbl)
        if r and messagebox.askyesno("Подтверждение", f"Отметить «{r['kind']}» как выполненное сегодня?", parent=self):
            db.mark_done(r["id"])
            db.log(self.user["id"], "Отметка о выполнении ТО", f"id {r['id']}")
            self._reload()

    def maint_dialog(self, row):
        choices = self._ap_choices()
        if not choices:
            messagebox.showinfo("Нет техники", "Сначала добавьте хотя бы одну карточку техники.", parent=self)
            return
        fields = [("appliance", "Техника *", "combo", {"values": choices, "default": choices[0]}),
                  ("kind", "Вид работ *", "entry"),
                  ("period_start", "Период с (ДД.ММ.ГГГГ) *", "entry"),
                  ("period_end", "Период по (ДД.ММ.ГГГГ) *", "entry"),
                  ("done_date", "Дата выполнения (пусто = не сделано)", "entry")]
        initial = None
        if row:
            initial = dict(row)
            initial["appliance"] = next((c for c in choices if self._choice_id(c) == row["appliance_id"]), choices[0])
            initial["period_start"] = dt.date.fromisoformat(row["period_start"]).strftime("%d.%m.%Y")
            initial["period_end"] = dt.date.fromisoformat(row["period_end"]).strftime("%d.%m.%Y")
            dd = row.get("done_date")
            initial["done_date"] = dt.date.fromisoformat(dd).strftime("%d.%m.%Y") if dd and dd != "—" else ""

        def submit(d):
            ps = v_date(d["period_start"], "Период с")
            pe = v_date(d["period_end"], "Период по")
            if pe < ps:
                raise ValueError("«Период по» не может быть раньше «Период с».")
            done = v_date(d["done_date"], "Дата выполнения", required=False, not_future=True)
            data = dict(appliance_id=self._choice_id(d["appliance"]),
                        kind=v_text(d["kind"], "Вид работ"),
                        period_start=ps, period_end=pe, done_date=done)
            mid = db.save_maintenance(data, row["id"] if row else None)
            db.log(self.user["id"], "Изменение ТО" if row else "Добавление ТО", f"{data['kind']} (id {mid})")
            self._reload()
        FormDialog(self, "Обслуживание" + (f" №{row['id']}" if row else " (новое)"), fields, submit, initial)

    def scr_reports(self, p):
        w = self._wrap(p, "Отчёты и резервное копирование", "Два отчёта с выгрузкой в CSV (открывается в Excel) + копия БД")
        b1 = tk.Frame(w, bg=C["bg"])
        b1.pack(fill="x", pady=(8, 0))
        tk.Label(b1, text="Отчёт 1. Гарантии, которые истекают (или уже истекли)", font=F["h2"],
                 bg=C["bg"], fg=C["text"]).pack(side="left")
        tk.Label(b1, text="горизонт, дней:", font=F["small"], bg=C["bg"], fg=C["muted"]).pack(side="left", padx=(16, 4))
        days = tk.Spinbox(b1, from_=1, to=365, width=5, font=F["body"])
        days.delete(0, "end")
        days.insert(0, "30")
        days.pack(side="left")
        t1 = Table(w, [("name", "Техника", 200, "w"), ("model", "Модель", 130, "w"),
                       ("category", "Категория", 140, "w"), ("purchase_date", "Куплено", 100, "center"),
                       ("warranty_end", "Гарантия до", 105, "center"), ("days_left", "Осталось дн.", 100, "center")], height=5)
        t1.pack(fill="x", pady=4)

        def load1():
            try:
                n = v_int(days.get(), "Горизонт", 1, 365)
            except ValueError as e:
                messagebox.showerror("Проверка данных", str(e), parent=self)
                return
            rows = db.report_warranties(self.user, n)
            for r in rows:
                r["_iid"] = r["id"]
                r["_tag"] = "danger" if r["days_left"] < 0 else "warn"
            t1.set_rows(rows)
        self._btnrow(w, [("Сформировать", load1), ("Сохранить CSV", lambda: self.export_table(t1, "отчёт_гарантии"), C["line"])])
        load1()
        tk.Label(w, text="Отчёт 2. Расходы по категориям (цены, оплаты, экономия)", font=F["h2"],
                 bg=C["bg"], fg=C["text"]).pack(anchor="w", pady=(10, 0))
        t2 = Table(w, [("category", "Категория", 200, "w"), ("cnt", "Устройств", 90, "center"),
                       ("purchase", "По карточкам, ₽", 140, "e"), ("receipts", "По чекам, ₽", 140, "e"),
                       ("saved", "Экономия, ₽", 120, "e")], height=5)
        t2.pack(fill="x", pady=4)

        def load2():
            rows = db.report_costs(self.user)
            for i, r in enumerate(rows):
                r["_iid"] = i
            t2.set_rows(rows)
        self._btnrow(w, [("Обновить", load2, C["primary2"]), ("Сохранить CSV", lambda: self.export_table(t2, "отчёт_расходы"), C["line"])])
        load2()
        bb = tk.Frame(w, bg=C["card"], highlightbackground=C["line"], highlightthickness=1)
        bb.pack(fill="x", pady=(12, 0))
        tk.Label(bb, text="Резервное копирование базы данных", font=F["h2"], bg=C["card"], fg=C["text"])\
            .pack(side="left", padx=12, pady=10)
        AnimButton(bb, "Создать копию", command=self.backup_action, padx=12, pady=6).pack(side="left", padx=8)
        if self.is_admin:
            AnimButton(bb, "Восстановить из копии", command=self.restore_action, bg=C["danger"], padx=12, pady=6)\
                .pack(side="left", padx=8)
        self._reload = lambda: (load1(), load2())

    def backup_action(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".db",
                                            filetypes=[("База SQLite", "*.db")],
                                            initialfile=f"hometech_backup_{dt.date.today().isoformat()}.db")
        if not path:
            return
        db.backup(path)
        db.log(self.user["id"], "Резервное копирование", path)
        messagebox.showinfo("Резервная копия", f"Копия БД сохранена:\n{path}", parent=self)

    def restore_action(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("База SQLite", "*.db")])
        if not path:
            return
        if not messagebox.askyesno("Восстановление", "Текущая БД будет заменена выбранной копией.\nПродолжить?", parent=self):
            return
        try:
            db.restore(path)
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e), parent=self)
            return
        messagebox.showinfo("Восстановление", "База восстановлена. Войдите в систему заново.", parent=self)
        self.destroy()
        self.on_logout()

    def scr_users(self, p):
        w = self._wrap(p, "Пользователи", "Управление учётными записями и ролями (только администратор)")
        self._btnrow(w, [("+ Добавить", lambda: self.user_dialog(None)),
                         ("Изменить", lambda: self._edit_sel(tbl, self.user_dialog), C["primary2"]),
                         ("Удалить", lambda: self._del_user(tbl), C["danger"])])
        tbl = Table(w, [("login", "Логин", 150, "w"), ("full_name", "ФИО", 250, "w"),
                        ("role", "Роль", 120, "center"), ("active_txt", "Активен", 100, "center")],
                    on_open=lambda r: self.user_dialog(r))
        tbl.pack(fill="both", expand=True)

        def load():
            rows = db.list_users()
            for r in rows:
                r["_iid"] = r["id"]
                r["active_txt"] = "Да" if r["is_active"] else "Нет"
                r["_tag"] = "muted" if not r["is_active"] else "ok"
            tbl.set_rows(rows)
        load()
        self._reload = load

    def _del_user(self, tbl):
        r = self._need_sel(tbl)
        if not r:
            return
        if messagebox.askyesno("Подтверждение удаления", f"Удалить пользователя «{r['login']}»?", parent=self):
            try:
                db.delete_user(r["id"], self.user["id"])
            except ValueError as e:
                messagebox.showerror("Удаление невозможно", str(e), parent=self)
                return
            db.log(self.user["id"], "Удаление пользователя", r["login"])
            self._reload()

    def user_dialog(self, row):
        fields = [("login", "Логин *", "entry"), ("full_name", "ФИО *", "entry"),
                  ("role", "Роль *", "combo", {"values": ["user", "admin"], "default": "user"}),
                  ("password", "Пароль (≥ 6 симв.)", "password"),
                  ("is_active", "Активен", "check", {"default": 1})]
        initial = dict(row) if row else None
        if row:
            initial["password"] = ""

        def submit(d):
            data = dict(login=v_text(d["login"], "Логин", maxlen=30),
                        full_name=v_text(d["full_name"], "ФИО"),
                        role=d["role"], is_active=d["is_active"], password=d["password"])
            if (not row or d["password"]) and len(d["password"]) < 6:
                raise ValueError("Пароль должен содержать не менее 6 символов.")
            uid = db.save_user(data, row["id"] if row else None)
            db.log(self.user["id"], "Изменение пользователя" if row else "Создание пользователя", f"{data['login']} (id {uid})")
            self._reload()
        FormDialog(self, "Пользователь" + (f" №{row['id']}" if row else " (новый)"), fields, submit, initial)

    def scr_categories(self, p):
        w = self._wrap(p, "Справочники", "Категории техники (только администратор)")
        bar = tk.Frame(w, bg=C["bg"])
        bar.pack(fill="x", pady=10)
        tk.Label(bar, text="Новая категория:", font=F["body"], bg=C["bg"], fg=C["muted"]).pack(side="left", padx=(0, 6))
        var = tk.StringVar()
        e = tk.Entry(bar, textvariable=var, width=30, font=F["body"], relief="flat",
                     highlightthickness=1, highlightbackground=C["line"], highlightcolor=C["accent"])
        e.pack(side="left", ipady=4)

        def add():
            try:
                name = v_text(var.get(), "Название", maxlen=60)
                db.add_category(name)
                db.log(self.user["id"], "Добавление категории", name)
                var.set("")
                self._reload()
            except ValueError as ex_:
                messagebox.showerror("Проверка данных", str(ex_), parent=self)
        e.bind("<Return>", lambda ev: add())
        AnimButton(bar, "Добавить", command=add, padx=12, pady=6).pack(side="left", padx=8)
        tbl = Table(w, [("name", "Категория", 300, "w"), ("cnt", "Устройств", 120, "center")])
        tbl.pack(fill="both", expand=True)

        def rename():
            r = self._need_sel(tbl)
            if not r:
                return

            def submit(d):
                name = v_text(d["name"], "Название", maxlen=60)
                db.rename_category(r["id"], name)
                db.log(self.user["id"], "Переименование категории", f"{r['name']} → {name}")
                self._reload()
            FormDialog(self, "Переименовать категорию", [("name", "Название *", "entry")], submit, {"name": r["name"]})

        def delete():
            r = self._need_sel(tbl)
            if r and messagebox.askyesno("Подтверждение удаления", f"Удалить категорию «{r['name']}»?", parent=self):
                try:
                    db.delete_category(r["id"])
                except ValueError as ex_:
                    messagebox.showerror("Удаление невозможно", str(ex_), parent=self)
                    return
                db.log(self.user["id"], "Удаление категории", r["name"])
                self._reload()
        self._btnrow(w, [("Переименовать", rename, C["primary2"]), ("Удалить", delete, C["danger"])])

        def load():
            rows = db.list_categories()
            for r in rows:
                r["_iid"] = r["id"]
            tbl.set_rows(rows)
        load()
        self._reload = load

    def scr_log(self, p):
        w = self._wrap(p, "Журнал действий", "Кто, что и когда сделал в системе (только администратор)")
        bar = tk.Frame(w, bg=C["bg"])
        bar.pack(fill="x", pady=10)
        tk.Label(bar, text="Фильтр:", font=F["body"], bg=C["bg"], fg=C["muted"]).pack(side="left", padx=(0, 6))
        var = tk.StringVar()
        e = tk.Entry(bar, textvariable=var, width=30, font=F["body"], relief="flat",
                     highlightthickness=1, highlightbackground=C["line"], highlightcolor=C["accent"])
        e.pack(side="left", ipady=4)
        e.bind("<Return>", lambda ev: load())
        AnimButton(bar, "Применить", command=lambda: load(), padx=12, pady=6).pack(side="left", padx=8)
        tbl = Table(w, [("created_at", "Время", 150, "center"), ("login", "Пользователь", 120, "w"),
                        ("action", "Действие", 220, "w"), ("details", "Подробности", 420, "w")], height=14)
        tbl.pack(fill="both", expand=True)
        self._btnrow(w, [("Обновить", lambda: load(), C["line"]),
                         ("Экспорт CSV", lambda: self.export_table(tbl, "журнал"), C["line"])])

        def load():
            rows = db.list_log(var.get().strip() or None)
            for r in rows:
                r["_iid"] = r["id"]
            tbl.set_rows(rows)
        load()
        self._reload = load

    def scr_search(self, p, query):
        w = self._wrap(p, f"Результаты поиска: «{query}»",
                       "Ищет по технике, чекам, обслуживанию" + (", пользователям" if self.is_admin else ""))
        rows = db.search_all(query, self.user)
        tk.Label(w, text=f"Найдено записей: {len(rows)}", font=F["h2"], bg=C["bg"], fg=C["text"]).pack(anchor="w", pady=8)
        tbl = Table(w, [("type", "Раздел", 130, "w"), ("title", "Найдено", 320, "w"),
                        ("info", "Связано с", 260, "w"), ("date", "Дата", 110, "center")],
                    on_open=lambda r: self.show({"Техника": "appliances", "Чек": "receipts",
                                                 "Обслуживание": "maintenance", "Пользователь": "users"}[r["type"]]))
        tbl.pack(fill="both", expand=True)
        for i, r in enumerate(rows):
            r["_iid"] = f"{r['type']}-{r['rid']}"
        tbl.set_rows(rows)
        self._btnrow(w, [("Экспорт CSV", lambda: self.export_table(tbl, "поиск"), C["line"])])
        self._reload = lambda: self.show("search", query)

    def about(self):
        AboutWindow(self)


class AboutWindow(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("О программе — ДомТех Учёт")
        self.geometry("520x600")
        self.resizable(False, False)
        self.configure(bg=C["bg"])
        self.transient(master)
        w = tk.Frame(self, bg=C["bg"], padx=24, pady=18)
        w.pack(fill="both", expand=True)
        tk.Label(w, text="ДомТех Учёт", font=F["h1"], bg=C["bg"], fg=C["primary"]).pack(anchor="w")
        tk.Label(w, text=f"Версия {VERSION} · учебный проект", font=F["small"], bg=C["bg"], fg=C["muted"]).pack(anchor="w")
        info = tk.Frame(w, bg=C["card"], highlightbackground=C["line"], highlightthickness=1)
        info.pack(fill="x", pady=12)
        for label, value in (("Автор (ФИО)", AUTHOR), ("Группа", GROUP), ("E-mail", EMAIL), ("GitHub", GITHUB)):
            r = tk.Frame(info, bg=C["card"])
            r.pack(fill="x", padx=14, pady=4)
            tk.Label(r, text=label + ":", font=F["btn"], bg=C["card"], fg=C["muted"], width=12, anchor="w").pack(side="left")
            tk.Label(r, text=value, font=F["body"], bg=C["card"], fg=C["text"]).pack(side="left")
        tk.Label(w, text="Стек: Python 3 · Tkinter · SQLite (только стандартная библиотека).\n"
                         "Роли: пользователь и администратор. Пароли — PBKDF2-SHA256 с солью.",
                 font=F["body"], bg=C["bg"], fg=C["text"], justify="left").pack(anchor="w")
        tk.Label(w, text="Палитра интерфейса", font=F["h2"], bg=C["bg"], fg=C["text"]).pack(anchor="w", pady=(12, 4))
        pal = tk.Canvas(w, height=56, bg=C["bg"], highlightthickness=0)
        pal.pack(fill="x")
        for i, key in enumerate(["primary", "accent", "warn", "danger", "bg"]):
            x = i * 96
            pal.create_rectangle(x, 0, x + 88, 34, fill=C[key], outline=C["line"])
            pal.create_text(x + 44, 46, text=C[key], font=F["mono"], fill=C["muted"])
        btns = tk.Frame(w, bg=C["bg"])
        btns.pack(fill="x", pady=14)
        AnimButton(btns, "Скопировать e-mail", command=self._copy_email, bg=C["primary2"], padx=12, pady=6).pack(side="left")
        AnimButton(btns, "Закрыть", command=self.destroy, padx=12, pady=6).pack(side="right")
        try:
            self.attributes("-alpha", 0.0)
            tween(self, 220, lambda t: self.attributes("-alpha", t))
        except tk.TclError:
            pass
        self.wait_visibility()
        self.grab_set()

    def _copy_email(self):
        self.clipboard_clear()
        self.clipboard_append(EMAIL)
        messagebox.showinfo("Контакты", "E-mail скопирован в буфер обмена.", parent=self)


# ======================= ЗАПУСК =======================
class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        db.init()
        self.show_login()

    def show_login(self):
        LoginWindow(self.root, self.on_login)

    def on_login(self, user):
        MainWindow(self.root, user, self.show_login)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App().run()