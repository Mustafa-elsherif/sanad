"""The buyer's own books: suppliers, orders, deliveries and invoices already seen. SQLite, one file or in memory."""

import json
import sqlite3
from datetime import date, timedelta


class Books:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            create table if not exists suppliers(id text primary key, name text, domain text, phone text, account text);
            create table if not exists orders(id text primary key, supplier text, item text, quantity int, price real, date text);
            create table if not exists receipts(orderid text primary key, quantity int, date text);
            create table if not exists seen(id text primary key, supplier text, number text, orderid text, total real,
                                            date text, decision text);
            create table if not exists inbox(id text primary key, position int, body text);
            """
        )

    def load(self, month):
        with self.db:
            for s in month.suppliers.values():
                self.db.execute("insert or replace into suppliers values(?,?,?,?,?)",
                                (s["id"], s["name"], s["domain"], s["phone"], s["account"]))
            for o in month.orders.values():
                self.db.execute("insert or replace into orders values(?,?,?,?,?,?)",
                                (o["id"], o["supplier"], o["item"], o["quantity"], o["price"], o["date"]))
            for r in month.receipts.values():
                self.db.execute("insert or replace into receipts values(?,?,?)", (r["order"], r["quantity"], r["date"]))
            for n, i in enumerate(month.invoices):
                self.db.execute("insert or replace into inbox values(?,?,?)", (i["id"], n, json.dumps(i, ensure_ascii=False)))

    def _one(self, sql, *values):
        row = self.db.execute(sql, values).fetchone()
        return dict(row) if row else None

    def invoice(self, case):
        row = self._one("select body from inbox where id=?", case)
        if row is None:
            raise KeyError(f"no invoice {case}")
        return json.loads(row["body"])

    def inbox(self):
        return [json.loads(r["body"]) for r in self.db.execute("select body from inbox order by position")]

    def supplier_by_name(self, name):
        return self._one("select * from suppliers where lower(name)=lower(?)", name.strip())

    def order(self, number):
        return self._one("select * from orders where id=?", number)

    def received(self, number):
        row = self._one("select quantity from receipts where orderid=?", number)
        return row["quantity"] if row else 0

    def twins(self, case, supplier, number, order, total, on, days):
        """Earlier invoices that look like the same one. Refused ones don't count: they were never owed."""
        since = str(date.fromisoformat(on) - timedelta(days=days))
        rows = self.db.execute(
            "select * from seen where supplier=? and id<>? and decision<>'reject' and date<=? and "
            "(number=? or (orderid=? and abs(total-?)<0.01 and date>=?)) order by date",
            (supplier, case, on, number, order, total, since))
        return [dict(r) for r in rows]

    def recent(self, case, supplier, on, days, below):
        since = str(date.fromisoformat(on) - timedelta(days=days))
        rows = self.db.execute(
            "select * from seen where supplier=? and id<>? and decision<>'reject' and date between ? and ? and total<? order by date",
            (supplier, case, since, on, below))
        return [dict(r) for r in rows]

    def record(self, case, facts, supplier, decision):
        with self.db:
            self.db.execute("insert or replace into seen values(?,?,?,?,?,?,?)",
                            (case, supplier, facts["number"], facts["order"], facts["total"], facts["date"], decision))

    def decisions(self):
        return {r["id"]: r["decision"] for r in self.db.execute("select id, decision from seen")}
