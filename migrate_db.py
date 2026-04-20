#!/usr/bin/env python3
"""
migrate_db.py — One-time migration to add new columns to existing database.
Run this ONCE before starting the bot:  python migrate_db.py
"""
import sqlite3
import os
import sys

DB_PATH = "data/bot.db"

if not os.path.exists(DB_PATH):
    print(f"Database not found at {DB_PATH} — nothing to migrate.")
    print("It will be created fresh when you run main.py.")
    sys.exit(0)

conn = sqlite3.connect(DB_PATH)
cur  = conn.cursor()

# Get existing columns in users table
cur.execute("PRAGMA table_info(users)")
existing_columns = {row[1] for row in cur.fetchall()}
print(f"Existing columns in 'users': {existing_columns}")

migrations = [
    ("last_digest_sent", "ALTER TABLE users ADD COLUMN last_digest_sent DATETIME"),
    ("news_topics",      "ALTER TABLE users ADD COLUMN news_topics VARCHAR(500) DEFAULT ''"),
    ("digest_hour",      "ALTER TABLE users ADD COLUMN digest_hour INTEGER DEFAULT 8"),
    ("digest_enabled",   "ALTER TABLE users ADD COLUMN digest_enabled BOOLEAN DEFAULT 0"),
]

for col_name, sql in migrations:
    if col_name not in existing_columns:
        try:
            cur.execute(sql)
            print(f"✅ Added column: {col_name}")
        except Exception as e:
            print(f"⚠️  Could not add '{col_name}': {e}")
    else:
        print(f"   Skipped (already exists): {col_name}")

# Check reminders table
cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='reminders'")
if not cur.fetchone():
    cur.execute("""
        CREATE TABLE reminders (
            id INTEGER PRIMARY KEY,
            user_id INTEGER REFERENCES users(id),
            message TEXT,
            remind_at DATETIME NOT NULL,
            is_sent BOOLEAN DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    print("✅ Created table: reminders")
else:
    print("   Skipped (already exists): reminders")

# Check expense_splits table
cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='expense_splits'")
if not cur.fetchone():
    cur.execute("""
        CREATE TABLE expense_splits (
            id INTEGER PRIMARY KEY,
            user_id INTEGER REFERENCES users(id),
            description TEXT,
            total FLOAT,
            per_person FLOAT,
            num_people INTEGER,
            people JSON,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    print("✅ Created table: expense_splits")
else:
    print("   Skipped (already exists): expense_splits")

conn.commit()
conn.close()

print("\n✅ Migration complete! You can now run: python main.py")
