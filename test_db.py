import sqlite3

conn = sqlite3.connect("bot.db")
cursor = conn.cursor()

# создаём таблицы
cursor.execute("""CREATE TABLE IF NOT EXISTS bonuses (
    phone TEXT PRIMARY KEY,
    balance INTEGER DEFAULT 0
)""")

cursor.execute("""CREATE TABLE IF NOT EXISTS managers (
    user_id INTEGER PRIMARY KEY
)""")

conn.commit()

# проверяем список таблиц
cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
print("Таблицы:", cursor.fetchall())

# проверяем содержимое managers
cursor.execute("SELECT * FROM managers")
print("Содержимое managers:", cursor.fetchall())