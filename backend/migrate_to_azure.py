"""Copy everything from MySQL or Cloudflare D1 into Azure SQL Database (one time, safe to re-run).

    python migrate_to_azure.py                 # from MySQL (the MYSQL_* settings)
    python migrate_to_azure.py --from d1       # from Cloudflare D1 (the CLOUDFLARE_* settings)
    python migrate_to_azure.py --check         # only compare row counts (add --from d1 for D1)

Needs the source settings and the AZURE_SQL_* settings in .env. DB_BACKEND can already be azuresql.
Tables are created in Azure SQL if missing. Rows that already exist there (same key) are skipped, so running
it twice doesn't duplicate anything. Tables are copied parents first (users before conversations, etc.).
Auto-numbered ids (messages) keep their values. A `notes` table in the source is not copied (it was removed).
"""
import argparse
import os
import sys

from sqlalchemy import create_engine, func, select
from sqlalchemy.pool import NullPool

import db

BATCH = 200


def source_engine(kind: str):
    if kind == "d1":
        import d1

        return create_engine("sqlite://", module=d1, creator=d1.connect_from_env, poolclass=NullPool)
    saved = os.environ.pop("DATABASE_URL", None)
    try:
        return create_engine(db.database_url(), future=True)
    finally:
        if saved is not None:
            os.environ["DATABASE_URL"] = saved


def azure_engine():
    eng = create_engine(db.azure_sql_url(), pool_pre_ping=True)
    db.metadata.create_all(eng)  # creates the tables in Azure SQL
    db._add_missing_columns(eng)
    return eng


def counts(eng) -> dict[str, int]:
    with eng.connect() as c:
        return {t.name: c.execute(select(func.count()).select_from(t)).scalar() for t in db.metadata.sorted_tables}


def copy(src, dst) -> None:
    for t in db.metadata.sorted_tables:  # parents before children (foreign keys)
        with src.connect() as c:
            rows = [dict(r._mapping) for r in c.execute(select(t))]
        if not rows:
            print(f"  {t.name}: nothing to copy")
            continue
        key = [col.name for col in t.primary_key.columns]
        with dst.connect() as c:
            existing = {tuple(r) for r in c.execute(select(*[t.c[k] for k in key]))}
        new = [r for r in rows if tuple(r[k] for k in key) not in existing]
        for i in range(0, len(new), BATCH):
            with dst.begin() as c:  # explicit ids in messages: SQLAlchemy turns IDENTITY_INSERT on for this
                c.execute(t.insert(), new[i:i + BATCH])
        print(f"  {t.name}: {len(new)} copied, {len(rows) - len(new)} already there")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--from", dest="source", choices=["mysql", "d1"], default="mysql")
    p.add_argument("--check", action="store_true", help="only compare row counts")
    args = p.parse_args()

    src = source_engine(args.source)
    print("Source:", "Cloudflare D1" if args.source == "d1" else f"MySQL {src.url.database}")
    try:
        dst = azure_engine()
        with dst.connect() as c:
            print("Target: Azure SQL, database", c.exec_driver_sql("SELECT DB_NAME()").scalar())
    except Exception as e:  # show the readable reason, not a traceback
        sys.exit(f"Can't use Azure SQL: {getattr(e, 'orig', e)}\n"
                 "Check AZURE_SQL_SERVER, AZURE_SQL_DATABASE, AZURE_SQL_USER / AZURE_SQL_PASSWORD in .env, and that "
                 "the server's firewall allows this computer's IP (Azure portal -> SQL server -> Networking).")
    if not args.check:
        print("Copying...")
        copy(src, dst)
    a, b = counts(src), counts(dst)
    print(f"\n{'table':<20}{args.source:>8}{'azure':>8}")
    for name in a:
        flag = "" if b[name] >= a[name] else "   <- missing rows"
        print(f"{name:<20}{a[name]:>8}{b[name]:>8}{flag}")


if __name__ == "__main__":
    main()
