#!/usr/bin/env python3

import sqlite3
import random
import time
import psycopg2
import mysql.connector as mysql
from datetime import datetime
from typing import List, Dict, Any, Tuple

# ---------------------- CONFIG ----------------------
SQLITE_PATH = "./benchmark_sqlite.db"
POSTGRES_DSN = "dbname=benchmark_postgres"
MYSQL_CFG = {
    "host": "127.0.0.1",
    "port": 8889,
    "user": "python",
    "password": "password",
    "database": "benchmark_mysql",
}

ROWS  = 5_000_000
BATCH = 50_000
SEED  = 42

LOG_PATH = "./benchmark_full_run.log"
# -----------------------------------------------------


def log_console(msg: str):
    print(f"[bench] {msg}", flush=True)


def log_append(lines: List[str], path: str = LOG_PATH):
    with open(path, "a", encoding="utf-8") as f:
        for line in lines:
            f.write(line.rstrip("\n") + "\n")


def header_block(title: str) -> List[str]:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    bar = "=" * 80
    return [
        bar,
        f"{title} @ {now}",
        bar,
    ]


# -------- data generators --------
def make_rows_b(start: int, count: int):
    for i in range(start, start + count):
        yield (f"Nom{i}", f"Prenom{i}", bool(random.getrandbits(1)))


def make_rows_a(start: int, count: int, b_max_id: int):
    for i in range(start, start + count):
        yield (random.randint(1, b_max_id), f"Nom{i}", f"Prenom{i}")


# -------- per-DB setup --------
def setup_sqlite(conn):
    cur = conn.cursor()
    cur.execute("PRAGMA foreign_keys = ON;")
    cur.executescript("""
        DROP TABLE IF EXISTS a;
        DROP TABLE IF EXISTS b;
        CREATE TABLE b (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nom TEXT NOT NULL,
            prenom TEXT NOT NULL,
            is_active INTEGER NOT NULL
        );
        CREATE TABLE a (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            b_id INTEGER NOT NULL,
            nom TEXT NOT NULL,
            prenom TEXT NOT NULL,
            FOREIGN KEY (b_id) REFERENCES b(id)
        );
    """)
    conn.commit()


def setup_postgres(conn):
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS a CASCADE;")
    cur.execute("DROP TABLE IF EXISTS b CASCADE;")
    cur.execute("""
        CREATE TABLE b (
            id SERIAL PRIMARY KEY,
            nom VARCHAR(100) NOT NULL,
            prenom VARCHAR(100) NOT NULL,
            is_active BOOLEAN NOT NULL
        );
    """)
    cur.execute("""
        CREATE TABLE a (
            id SERIAL PRIMARY KEY,
            b_id INTEGER REFERENCES b(id),
            nom VARCHAR(100) NOT NULL,
            prenom VARCHAR(100) NOT NULL
        );
    """)
    conn.commit()


def setup_mysql(conn):
    cur = conn.cursor()
    cur.execute("SET FOREIGN_KEY_CHECKS=0;")
    cur.execute("DROP TABLE IF EXISTS a;")
    cur.execute("DROP TABLE IF EXISTS b;")
    cur.execute("SET FOREIGN_KEY_CHECKS=1;")
    cur.execute("""
        CREATE TABLE b (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            nom VARCHAR(100) NOT NULL,
            prenom VARCHAR(100) NOT NULL,
            is_active BOOLEAN NOT NULL
        ) ENGINE=InnoDB;
    """)
    cur.execute("""
        CREATE TABLE a (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            b_id BIGINT,
            nom VARCHAR(100) NOT NULL,
            prenom VARCHAR(100) NOT NULL,
            CONSTRAINT a_ibfk_1 FOREIGN KEY (b_id) REFERENCES b(id)
        ) ENGINE=InnoDB;
    """)
    conn.commit()


# -------- insert helper --------
def bulk_insert(conn, sql: str, rows_gen, total_rows, batch, name):
    cur = conn.cursor()
    t0 = time.perf_counter()
    done = 0
    while done < total_rows:
        n = min(batch, total_rows - done)
        cur.executemany(sql, list(rows_gen(done + 1, n)))
        done += n
        if done % (batch * 10) == 0 or done == total_rows:
            log_console(f"{name}: {done}/{total_rows}")
    conn.commit()
    t = time.perf_counter() - t0
    cur.close()
    return t


# -------- runners (step 1) --------
def run_sqlite() -> Tuple[str, float, float]:
    random.seed(SEED)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    setup_sqlite(conn)
    t_b = bulk_insert(conn, "INSERT INTO b(nom, prenom, is_active) VALUES(?, ?, ?)", make_rows_b, ROWS, BATCH, "SQLite b")
    t_a = bulk_insert(conn, "INSERT INTO a(b_id, nom, prenom) VALUES(?, ?, ?)", lambda s, c: make_rows_a(s, c, ROWS), ROWS, BATCH, "SQLite a")
    conn.close()
    return ("SQLite", t_b, t_a)


def run_postgres() -> Tuple[str, float, float]:
    random.seed(SEED)
    conn = psycopg2.connect(POSTGRES_DSN)
    conn.autocommit = False
    setup_postgres(conn)
    t_b = bulk_insert(conn, "INSERT INTO b(nom, prenom, is_active) VALUES(%s, %s, %s)", make_rows_b, ROWS, BATCH, "PostgreSQL b")
    t_a = bulk_insert(conn, "INSERT INTO a(b_id, nom, prenom) VALUES(%s, %s, %s)", lambda s, c: make_rows_a(s, c, ROWS), ROWS, BATCH, "PostgreSQL a")
    conn.close()
    return ("PostgreSQL", t_b, t_a)


def run_mysql() -> Tuple[str, float, float]:
    random.seed(SEED)
    conn = mysql.connect(**MYSQL_CFG)
    setup_mysql(conn)
    t_b = bulk_insert(conn, "INSERT INTO b(nom, prenom, is_active) VALUES(%s, %s, %s)", make_rows_b, ROWS, BATCH, "MySQL b")
    t_a = bulk_insert(conn, "INSERT INTO a(b_id, nom, prenom) VALUES(%s, %s, %s)", lambda s, c: make_rows_a(s, c, ROWS), ROWS, BATCH, "MySQL a")
    conn.close()
    return ("MySQL", t_b, t_a)


# -------- query & update execution --------
def execute_query(db_name, conn, query, params=None, fetch=True) -> Tuple[float, int]:
    cur = conn.cursor()
    t0 = time.perf_counter()
    cur.execute(query, params or ())
    if fetch:
        rows = cur.fetchall()
        count = len(rows)
    else:
        conn.commit()
        count = cur.rowcount
    t = time.perf_counter() - t0
    cur.close()
    return t, count


def run_query_all_collect(query: str, description: str, fetch=True) -> List[Dict[str, Any]]:
    """Exécute une requête sur les 3 SGBD, renvoie une liste de résultats (db, time, count)."""
    results: List[Dict[str, Any]] = []

    # SQLite
    conn_sqlite = sqlite3.connect(SQLITE_PATH)
    t, n = execute_query("SQLite", conn_sqlite, query, fetch=fetch)
    results.append({"db": "SQLite", "time": t, "count": n})
    conn_sqlite.close()

    # PostgreSQL (TRUE/FALSE lowercase)
    conn_pg = psycopg2.connect(POSTGRES_DSN)
    q_pg = query.replace("TRUE", "true").replace("FALSE", "false")
    t, n = execute_query("PostgreSQL", conn_pg, q_pg, fetch=fetch)
    results.append({"db": "PostgreSQL", "time": t, "count": n})
    conn_pg.close()

    # MySQL
    conn_my = mysql.connect(**MYSQL_CFG)
    t, n = execute_query("MySQL", conn_my, query, fetch=fetch)
    results.append({"db": "MySQL", "time": t, "count": n})
    conn_my.close()

    # Console pretty print
    print(f"\n=== Résultats : {description} ===")
    print(f"{'DB':<12} {'Temps (s)':>12} {'Lignes affectées':>18}")
    print("-" * 44)
    for r in results:
        print(f"{r['db']:<12} {r['time']:>12.2f} {r['count']:>18}")
    print()

    return results


# -------- INDEX MODE --------
def create_indexes_collect() -> Dict[str, float]:
    """Crée les index sur chaque SGBD et renvoie un dict db->temps_creation"""
    print("\n=== Création des index ===")

    queries = [
        "CREATE INDEX idx_b_nom ON b(nom);",
        "CREATE INDEX idx_b_is_active ON b(is_active);",
        "CREATE INDEX idx_a_nom ON a(nom);",
        "CREATE INDEX idx_a_b_id ON a(b_id);"
    ]

    times: Dict[str, float] = {}

    # SQLite
    conn = sqlite3.connect(SQLITE_PATH)
    cur = conn.cursor()
    t0 = time.perf_counter()
    for q in queries:
        try:
            cur.execute(q)
        except Exception as e:
            print(f"[SQLite] Warning: {e}")
    conn.commit()
    times["SQLite"] = time.perf_counter() - t0
    print(f"{'SQLite':<12} Index créés en {times['SQLite']:.2f}s")
    conn.close()

    # PostgreSQL
    conn = psycopg2.connect(POSTGRES_DSN)
    cur = conn.cursor()
    t0 = time.perf_counter()
    for q in queries:
        try:
            cur.execute(q)
        except Exception as e:
            print(f"[PostgreSQL] Warning: {e}")
    conn.commit()
    times["PostgreSQL"] = time.perf_counter() - t0
    print(f"{'PostgreSQL':<12} Index créés en {times['PostgreSQL']:.2f}s")
    conn.close()

    # MySQL
    conn = mysql.connect(**MYSQL_CFG)
    cur = conn.cursor()
    t0 = time.perf_counter()
    for q in queries:
        try:
            cur.execute(q)
        except Exception as e:
            print(f"[MySQL] Warning: {e}")
    conn.commit()
    times["MySQL"] = time.perf_counter() - t0
    print(f"{'MySQL':<12} Index créés en {times['MySQL']:.2f}s")
    conn.close()

    return times


def bench_selects_2_to_7(with_indexes_note: bool = False) -> Dict[str, List[Dict[str, Any]]]:
    """
    Lance les requêtes 2→7 sur les 3 SGBD.
    Retourne un dict: description -> list of results per DB.
    """
    postfix = " (WITH INDEXES)" if with_indexes_note else ""
    queries_to_run = [
        ("SELECT * FROM b;", f"SELECT * FROM b{postfix}"),
        ("SELECT * FROM b WHERE is_active = TRUE;", f"SELECT * FROM b WHERE is_active = TRUE{postfix}"),
        ("SELECT * FROM b WHERE is_active = FALSE;", f"SELECT * FROM b WHERE is_active = FALSE{postfix}"),
        ("SELECT * FROM b ORDER BY nom ASC;", f"SELECT * FROM b ORDER BY nom ASC{postfix}"),
        ("SELECT * FROM b ORDER BY nom DESC;", f"SELECT * FROM b ORDER BY nom DESC{postfix}"),
        ("SELECT * FROM a JOIN b ON a.b_id = b.id;", f"JOIN a + b{postfix}")
    ]
    out: Dict[str, List[Dict[str, Any]]] = {}
    for q, desc in queries_to_run:
        out[desc] = run_query_all_collect(q, desc, fetch=True)
    return out


# -------- FULL SUITE: steps 1→10 with logging --------
def run_full_suite_and_log():
    # Start fresh log
    log_append(header_block("FULL BENCHMARK RUN 1→10"), LOG_PATH)

    # Step 1: Reset & Insert
    section = "Étape 1 - Réinitialisation et insertion 5 000 000 lignes"
    log_console(section)
    log_append(["", *header_block(section)], LOG_PATH)
    inserts: List[Tuple[str, float, float]] = []
    for func in [run_sqlite, run_postgres, run_mysql]:
        name, t_b, t_a = func()
        inserts.append((name, t_b, t_a))
        line = f"{name:<12} b_insert={t_b:.2f}s  a_insert={t_a:.2f}s  (5,000,000 lignes)"
        log_console(line)
        log_append([line], LOG_PATH)

    # Steps 2→7: SELECTs
    section = "Étapes 2→7 - SELECT (avant indexation)"
    log_console(section)
    log_append(["", *header_block(section)], LOG_PATH)
    results_before = bench_selects_2_to_7(with_indexes_note=False)
    # write results
    for desc, reslist in results_before.items():
        log_append([f"\n[Query] {desc}", f"{'DB':<12} {'Temps (s)':>12} {'Lignes':>12}"], LOG_PATH)
        for r in reslist:
            log_append([f"{r['db']:<12} {r['time']:>12.2f} {r['count']:>12}"], LOG_PATH)

    # Step 8: UPDATE b SET is_active = FALSE
    section = "Étape 8 - UPDATE b SET is_active = FALSE"
    log_console(section)
    log_append(["", *header_block(section)], LOG_PATH)
    upd8 = run_query_all_collect("UPDATE b SET is_active = FALSE;", "UPDATE b SET is_active = FALSE", fetch=False)
    log_append([f"\n[Update] UPDATE b SET is_active = FALSE", f"{'DB':<12} {'Temps (s)':>12} {'Lignes affectées':>18}"], LOG_PATH)
    for r in upd8:
        log_append([f"{r['db']:<12} {r['time']:>12.2f} {r['count']:>18}"], LOG_PATH)

    # Step 9: UPDATE a SET b_id = (CASE WHEN b_id = 5000000 THEN 1 ELSE b_id + 1 END)
    section = "Étape 9 - UPDATE a SET b_id = +1 (wrap to 1)"
    log_console(section)
    log_append(["", *header_block(section)], LOG_PATH)
    upd9 = run_query_all_collect(
        "UPDATE a SET b_id = (CASE WHEN b_id = 5000000 THEN 1 ELSE b_id + 1 END);",
        "UPDATE a +1 on FK",
        fetch=False
    )
    log_append([f"\n[Update] UPDATE a SET b_id = (CASE WHEN b_id = 5000000 THEN 1 ELSE b_id + 1 END)",
                f"{'DB':<12} {'Temps (s)':>12} {'Lignes affectées':>18}"], LOG_PATH)
    for r in upd9:
        log_append([f"{r['db']:<12} {r['time']:>12.2f} {r['count']:>18}"], LOG_PATH)

    # Step 10: INDEX + rerun 2→7
    section = "Étape 10 - INDEX + re-tests (2→7)"
    log_console(section)
    log_append(["", *header_block(section)], LOG_PATH)

    idx_times = create_indexes_collect()
    log_append(["\n[Index creation times]"], LOG_PATH)
    for db, t in idx_times.items():
        log_append([f"{db:<12} {t:.2f}s"], LOG_PATH)

    log_append(["\nNOTE: Les requêtes suivantes (2→7) sont exécutées APRÈS indexation."], LOG_PATH)
    results_after = bench_selects_2_to_7(with_indexes_note=True)
    for desc, reslist in results_after.items():
        log_append([f"\n[Query AFTER INDEX] {desc}",
                    f"{'DB':<12} {'Temps (s)':>12} {'Lignes':>12}"], LOG_PATH)
        for r in reslist:
            log_append([f"{r['db']:<12} {r['time']:>12.2f} {r['count']:>12}"], LOG_PATH)

    log_append(["", *header_block("FIN DU FULL BENCHMARK 1→10")], LOG_PATH)
    log_console(f"✅ Journal écrit dans {LOG_PATH}")


# -------- interactive CLI --------
def main():
    while True:
        print("\n=== MENU BENCHMARK ===")
        print("[1]  Réinitialiser et insérer 5 millions de lignes")
        print("[2]  SELECT * FROM b")
        print("[3]  SELECT * FROM b WHERE is_active = TRUE")
        print("[4]  SELECT * FROM b WHERE is_active = FALSE")
        print("[5]  SELECT * FROM b ORDER BY nom ASC")
        print("[6]  SELECT * FROM b ORDER BY nom DESC")
        print("[7]  SELECT * FROM a JOIN b ON a.b_id = b.id")
        print("[8]  UPDATE b SET is_active = FALSE")
        print("[9]  UPDATE a SET b_id = (CASE WHEN b_id = 5000000 THEN 1 ELSE b_id + 1 END)")
        print("[10] INDEX + all requests (2→7)")
        print("[11] Tout exécuter (1→10) et écrire un .log")
        print("[12] Quitter")
        choice = input("Choix > ").strip()

        if choice == "1":
            print("\n=== Réinitialisation et insertion ===")
            for func in [run_sqlite, run_postgres, run_mysql]:
                name, t_b, t_a = func()
                print(f"{name:<12} b={t_b:.2f}s a={t_a:.2f}s (5,000,000 lignes)")
        elif choice == "2":
            run_query_all_collect("SELECT * FROM b;", "SELECT * FROM b", fetch=True)
        elif choice == "3":
            run_query_all_collect("SELECT * FROM b WHERE is_active = TRUE;", "SELECT * FROM b WHERE is_active = TRUE", fetch=True)
        elif choice == "4":
            run_query_all_collect("SELECT * FROM b WHERE is_active = FALSE;", "SELECT * FROM b WHERE is_active = FALSE", fetch=True)
        elif choice == "5":
            run_query_all_collect("SELECT * FROM b ORDER BY nom ASC;", "SELECT * FROM b ORDER BY nom ASC", fetch=True)
        elif choice == "6":
            run_query_all_collect("SELECT * FROM b ORDER BY nom DESC;", "SELECT * FROM b ORDER BY nom DESC", fetch=True)
        elif choice == "7":
            run_query_all_collect("SELECT * FROM a JOIN b ON a.b_id = b.id;", "JOIN a + b", fetch=True)
        elif choice == "8":
            run_query_all_collect("UPDATE b SET is_active = FALSE;", "UPDATE b SET is_active = FALSE", fetch=False)
        elif choice == "9":
            run_query_all_collect(
                "UPDATE a SET b_id = (CASE WHEN b_id = 5000000 THEN 1 ELSE b_id + 1 END);",
                "UPDATE a +1 on FK",
                fetch=False
            )
        elif choice == "10":
            create_indexes_collect()
            bench_selects_2_to_7(with_indexes_note=True)
        elif choice == "11":
            run_full_suite_and_log()
        elif choice == "12":
            print("Fin du benchmark.")
            break
        else:
            print("Option invalide.")


if __name__ == "__main__":
    main()
