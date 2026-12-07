import sqlite3
c = sqlite3.connect("data/procurement.db")
c.execute("UPDATE requests SET budget_vnd = 40000000 WHERE id = 'REQ-003'")
c.commit()
print(c.execute("SELECT id, budget_vnd, status FROM requests WHERE id = 'REQ-003'").fetchall())