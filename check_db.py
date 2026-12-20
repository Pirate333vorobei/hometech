import db

db.init()
print("База создана. Записей в таблицах:")
for t in ("users", "categories", "appliances", "receipts", "maintenance", "action_log"):
    print(f"  {t}: {db.one(f'SELECT COUNT(*) c FROM {t}')['c']}")

admin = db.check_login("admin", "admin123")
user = db.check_login("user", "user123")
print("Вход admin/admin123:", "OK" if admin else "ОШИБКА")
print("Неверный пароль отклонён:", "OK" if db.check_login("admin", "123") is None else "ОШИБКА")
print("Техника пользователя user:", len(db.list_appliances(user)), "шт. (должно быть 12)")
print("Сводка user:", db.stats(user))