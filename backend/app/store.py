"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        # 当前 edit 事务内写入过的台账键→最终值。放在 ContextVar 里做事务级隔离，
        # 线程池并发请求各自独立，领域异常回滚后据此重放留痕。
        self.ledger_writes = ContextVar("workbench_ledger_writes", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            # 跨模块领域台账（勘正沿革、搁置申请等），与模块卡片分表存放，
            # 保证重编号历史不会被后续登记覆盖或丢弃。
            db.execute(
                "CREATE TABLE IF NOT EXISTS ledger (key TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        # 模块卡片在事务内按快照校验，领域异常则整体回滚，绝不写入半成品状态；
        # 但勘正沿革/搁置申请等台账属于必须保留的留痕：异常回滚卡片后，用新连接
        # 把异常前写入的台账按最终值重放提交，申请不会被静默抹掉。
        db = self.connect()
        db.execute("BEGIN IMMEDIATE")
        records = self.read(db, module)
        token = self.active.set((db, module, records))
        ledger_writes: dict[str, object] = {}
        self.ledger_writes.set(ledger_writes)
        closed = False
        try:
            yield
            db.execute(
                "UPDATE modules SET records=? WHERE name=?",
                (json.dumps(records, ensure_ascii=False), module),
            )
            db.commit()
        except Exception as exc:
            db.rollback()
            db.close()
            closed = True
            if isinstance(exc, (ValueError, LookupError, RuntimeError)) and ledger_writes:
                # 回滚已释放写锁，新连接重放台账留痕（模块卡片保持改动前状态）。
                with closing(self.connect()) as replay, replay:
                    for key, payload in ledger_writes.items():
                        self._upsert_ledger(replay, key, payload)
            raise
        except BaseException:
            db.rollback()
            db.close()
            closed = True
            raise
        finally:
            if not closed:
                db.close()
            self.active.reset(token)
            self.ledger_writes.set(None)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            db, current, records = active
            return records if module == current else self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    # ---- 跨模块领域台账（勘正沿革、搁置申请） --------------------------------
    def ledger_get(self, key):
        """读取台账键；事务内优先看未提交的事务连接，保证同事务读到自己的写入。"""
        active = self.active.get()
        db = active[0] if active else None
        if db is None:
            with closing(self.connect()) as connection:
                row = connection.execute(
                    "SELECT payload FROM ledger WHERE key=?", (key,)
                ).fetchone()
        else:
            row = db.execute(
                "SELECT payload FROM ledger WHERE key=?", (key,)
            ).fetchone()
        return json.loads(row[0]) if row else []

    @staticmethod
    def _upsert_ledger(db, key: str, payload: object) -> None:
        db.execute(
            "INSERT INTO ledger(key, payload) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET payload=excluded.payload",
            (key, json.dumps(payload, ensure_ascii=False)),
        )

    def ledger_put(self, key, payload):
        """写入台账键。

        事务内写入事务连接（同事务立即可见、无锁竞争），并登记到待重放集合：
        若外层事务因领域异常回滚，``edit`` 会在回滚后用新连接重放这些台账，
        保证勘正沿革、搁置申请等留痕不被回滚抹掉。无事务时独立提交。
        """
        active = self.active.get()
        tracked = self.ledger_writes.get()
        if active:
            db = active[0]
            self._upsert_ledger(db, key, payload)
            if tracked is not None:
                tracked[key] = payload
        else:
            with closing(self.connect()) as connection, connection:
                self._upsert_ledger(connection, key, payload)

    def persist_foreign_module(self, module, records):
        """在当前 edit 事务内提交另一个模块的就地变更，保证跨模块联动原子落库。"""
        active = self.active.get()
        if active is None:
            raise RuntimeError("persist_foreign_module 必须在 store.edit 事务内调用")
        db = active[0]
        db.execute(
            "UPDATE modules SET records=? WHERE name=?",
            (json.dumps(records, ensure_ascii=False), module),
        )

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
