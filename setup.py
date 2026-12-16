"""First-time setup and safe upgrade for the KARYASETU database.

Run with: py setup.py
This script creates the database, upgrades the earlier table layout if found,
keeps existing records, and asks for an administrator only when none exists.
"""
import os
import re
import secrets
from datetime import datetime
from getpass import getpass
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
load_dotenv(ENV_FILE)


def connect_server():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
    )


def connect_database():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "karyasetu"),
    )


def table_exists(cursor, table):
    cursor.execute("SHOW TABLES LIKE %s", (table,))
    return cursor.fetchone() is not None


def get_columns(cursor, table):
    cursor.execute(f"SHOW COLUMNS FROM `{table}`")
    return {row[0] for row in cursor.fetchall()}


def add_column(cursor, table, column, definition):
    if column not in get_columns(cursor, table):
        cursor.execute(f"ALTER TABLE `{table}` ADD COLUMN `{column}` {definition}")
        print(f"  Added {table}.{column}")


def rename_or_add(cursor, table, old_name, new_name, definition):
    columns = get_columns(cursor, table)
    if new_name in columns:
        return
    if old_name in columns:
        cursor.execute(f"ALTER TABLE `{table}` CHANGE COLUMN `{old_name}` `{new_name}` {definition}")
        print(f"  Updated {table}.{old_name} to {new_name}")
    else:
        cursor.execute(f"ALTER TABLE `{table}` ADD COLUMN `{new_name}` {definition}")
        print(f"  Added {table}.{new_name}")


def get_table_names(cursor):
    cursor.execute("SHOW TABLES")
    return {row[0] for row in cursor.fetchall()}


def backup_old_tables(cursor):
    """Copy existing application tables before the first legacy upgrade."""
    old_layout = (
        "users" in get_table_names(cursor)
        and (({"name", "password"} & get_columns(cursor, "users")) or "role_id" not in get_columns(cursor, "users"))
    )
    if not old_layout:
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    print("Older database layout found. Creating a safety copy first...")
    for table in ("departments", "users", "tasks", "workflow_history", "documents", "notifications", "activity_logs"):
        if table_exists(cursor, table):
            backup_name = f"backup_{table}_{stamp}"
            cursor.execute(f"CREATE TABLE `{backup_name}` LIKE `{table}`")
            cursor.execute(f"INSERT INTO `{backup_name}` SELECT * FROM `{table}`")
    print("  Safety copies created inside the karyasetu database.")


def run_schema(cursor):
    schema_path = BASE_DIR / "schema.sql"
    sql_text = schema_path.read_text(encoding="utf-8")
    for statement in sql_text.split(";"):
        statement = statement.strip()
        if statement and not statement.upper().startswith("USE ") and not statement.upper().startswith("CREATE DATABASE"):
            cursor.execute(statement)


def ensure_foreign_key(cursor, table, column, referenced_table, referenced_column, name):
    cursor.execute(
        """SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE
           WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND COLUMN_NAME=%s
           AND REFERENCED_TABLE_NAME=%s""",
        (table, column, referenced_table),
    )
    if cursor.fetchone() is None:
        cursor.execute(
            f"ALTER TABLE `{table}` ADD CONSTRAINT `{name}` "
            f"FOREIGN KEY (`{column}`) REFERENCES `{referenced_table}` (`{referenced_column}`)"
        )


def upgrade_legacy_tables(cursor):
    print("Checking and aligning database tables...")
    add_column(cursor, "departments", "description", "VARCHAR(255) NULL")
    add_column(cursor, "departments", "is_active", "TINYINT(1) NOT NULL DEFAULT 1")
    add_column(cursor, "departments", "created_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP")
    cursor.execute("SELECT department_id FROM departments ORDER BY department_id LIMIT 1")
    first_department = cursor.fetchone()
    if not first_department:
        cursor.execute(
            "INSERT INTO departments (department_name, description) VALUES (%s,%s)",
            ("Administration", "General administration and office coordination"),
        )
        first_department_id = cursor.lastrowid
    else:
        first_department_id = first_department[0]

    cursor.execute(
        """CREATE TABLE IF NOT EXISTS roles (
            role_id INT AUTO_INCREMENT PRIMARY KEY,
            role_name VARCHAR(30) NOT NULL UNIQUE
        ) ENGINE=InnoDB"""
    )
    cursor.executemany("INSERT IGNORE INTO roles (role_name) VALUES (%s)",
                       [("Admin",), ("Officer",), ("Employee",), ("Reviewer",)])
    cursor.execute(
        "UPDATE roles SET role_name=CASE LOWER(TRIM(role_name)) "
        "WHEN 'admin' THEN 'Admin' WHEN 'officer' THEN 'Officer' "
        "WHEN 'employee' THEN 'Employee' WHEN 'reviewer' THEN 'Reviewer' "
        "ELSE role_name END "
        "WHERE LOWER(TRIM(role_name)) IN ('admin','officer','employee','reviewer')"
    )

    rename_or_add(cursor, "users", "name", "full_name", "VARCHAR(120) NOT NULL DEFAULT 'User'")
    rename_or_add(cursor, "users", "password", "password_hash", "VARCHAR(255) NOT NULL DEFAULT ''")
    add_column(cursor, "users", "is_active", "TINYINT(1) NOT NULL DEFAULT 1")
    add_column(cursor, "users", "department_id", f"INT NULL DEFAULT {int(first_department_id)}")
    add_column(cursor, "users", "role_id", "INT NULL")
    add_column(cursor, "users", "phone", "VARCHAR(20) NULL")
    add_column(cursor, "users", "last_login", "DATETIME NULL")
    user_columns = get_columns(cursor, "users")
    if "role" in user_columns:
        cursor.execute(
            """UPDATE users u JOIN roles r ON LOWER(TRIM(r.role_name))=LOWER(TRIM(u.role))
               SET u.role_id=r.role_id WHERE u.role_id IS NULL"""
        )
        cursor.execute("ALTER TABLE users DROP COLUMN role")
    cursor.execute("UPDATE users SET department_id=%s WHERE department_id IS NULL", (first_department_id,))
    cursor.execute("UPDATE users SET role_id=3 WHERE role_id IS NULL")
    cursor.execute("ALTER TABLE users MODIFY COLUMN role_id INT NOT NULL")

    cursor.execute("SELECT user_id, password_hash FROM users")
    for user_id, saved_password in cursor.fetchall():
        value = saved_password or ""
        if not (value.startswith("pbkdf2:") or value.startswith("scrypt:")):
            cursor.execute("UPDATE users SET password_hash=%s WHERE user_id=%s",
                           (generate_password_hash(value), user_id))
    ensure_foreign_key(cursor, "users", "role_id", "roles", "role_id", "fk_user_role_setup")
    ensure_foreign_key(cursor, "users", "department_id", "departments", "department_id", "fk_user_department_setup")

    add_column(cursor, "tasks", "department_id", "INT NULL")
    add_column(cursor, "tasks", "importance", "TINYINT NOT NULL DEFAULT 3")
    add_column(cursor, "tasks", "updated_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP")
    add_column(cursor, "tasks", "completed_at", "DATETIME NULL")
    add_column(cursor, "tasks", "deadline_notice_date", "DATE NULL")
    task_columns = get_columns(cursor, "tasks")
    if not {"created_by", "assigned_to"}.issubset(task_columns):
        raise RuntimeError("The existing tasks table is missing created_by or assigned_to. Your data has not been deleted; please share its column list.")
    cursor.execute(
        """UPDATE tasks t
           LEFT JOIN users a ON a.user_id=t.assigned_to
           LEFT JOIN users c ON c.user_id=t.created_by
           SET t.department_id=COALESCE(t.department_id,a.department_id,c.department_id,%s)
           WHERE t.department_id IS NULL""",
        (first_department_id,),
    )
    cursor.execute("UPDATE tasks SET status='Assigned' WHERE status IN ('Created','Overdue')")
    cursor.execute("UPDATE tasks SET status='Assigned' WHERE status NOT IN ('Assigned','In Progress','Submitted','Under Review','Approved','Completed','Returned')")
    cursor.execute("ALTER TABLE tasks MODIFY COLUMN status ENUM('Assigned','In Progress','Submitted','Under Review','Approved','Completed','Returned') NOT NULL DEFAULT 'Assigned'")
    cursor.execute("UPDATE tasks SET priority='Medium' WHERE priority NOT IN ('Critical','High','Medium','Low')")
    cursor.execute("ALTER TABLE tasks MODIFY COLUMN priority ENUM('Critical','High','Medium','Low') NOT NULL DEFAULT 'Medium'")
    cursor.execute("ALTER TABLE tasks MODIFY COLUMN department_id INT NOT NULL")

    cursor.execute(
        """CREATE TABLE IF NOT EXISTS workflow_history (
            workflow_id INT AUTO_INCREMENT PRIMARY KEY, task_id INT NOT NULL,
            changed_by INT NOT NULL, old_status VARCHAR(30), new_status VARCHAR(30) NOT NULL,
            remarks TEXT, changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (task_id) REFERENCES tasks(task_id) ON DELETE CASCADE,
            FOREIGN KEY (changed_by) REFERENCES users(user_id)
        ) ENGINE=InnoDB"""
    )
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS documents (
            document_id INT AUTO_INCREMENT PRIMARY KEY, task_id INT NOT NULL,
            uploaded_by INT NOT NULL, original_name VARCHAR(255) NOT NULL,
            stored_name VARCHAR(300) NOT NULL UNIQUE, file_type VARCHAR(20),
            file_size BIGINT NOT NULL, uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (task_id) REFERENCES tasks(task_id) ON DELETE CASCADE,
            FOREIGN KEY (uploaded_by) REFERENCES users(user_id)
        ) ENGINE=InnoDB"""
    )
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS notifications (
            notification_id INT AUTO_INCREMENT PRIMARY KEY, user_id INT NOT NULL,
            task_id INT NULL, title VARCHAR(150) NOT NULL, message TEXT NOT NULL,
            notification_type VARCHAR(30) NOT NULL DEFAULT 'task',
            is_read TINYINT(1) NOT NULL DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
            FOREIGN KEY (task_id) REFERENCES tasks(task_id) ON DELETE SET NULL
        ) ENGINE=InnoDB"""
    )
    add_column(cursor, "notifications", "task_id", "INT NULL")
    add_column(cursor, "notifications", "title", "VARCHAR(150) NOT NULL DEFAULT 'Notification'")
    add_column(cursor, "notifications", "message", "TEXT NULL")
    add_column(cursor, "notifications", "notification_type", "VARCHAR(30) NOT NULL DEFAULT 'task'")
    add_column(cursor, "notifications", "is_read", "TINYINT(1) NOT NULL DEFAULT 0")
    add_column(cursor, "notifications", "created_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP")
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS activity_logs (
            log_id INT AUTO_INCREMENT PRIMARY KEY, user_id INT NOT NULL,
            task_id INT NULL, action VARCHAR(100) NOT NULL, description TEXT,
            ip_address VARCHAR(45), created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(user_id),
            FOREIGN KEY (task_id) REFERENCES tasks(task_id) ON DELETE SET NULL
        ) ENGINE=InnoDB"""
    )
    cursor.executemany("INSERT IGNORE INTO departments (department_name, description) VALUES (%s,%s)", [
        ("Administration", "General administration and office coordination"),
        ("Public Works", "Public works and infrastructure"),
        ("Education", "Education department"),
        ("Health", "Health department"),
    ])


def create_first_admin_if_needed(cursor, conn):
    cursor.execute(
        """SELECT COUNT(*) FROM users u JOIN roles r ON u.role_id=r.role_id
           WHERE r.role_name='Admin' AND u.is_active=1"""
    )
    if cursor.fetchone()[0]:
        print("An active administrator account already exists; keeping it unchanged.")
        return
    print("\nNo active administrator account was found. Create the first one now.")
    name = input("Administrator full name: ").strip()
    email = input("Administrator email: ").strip().lower()
    while True:
        password = getpass("Create password (at least 8 characters): ")
        if len(password) >= 8:
            confirm = getpass("Confirm password: ")
            if password == confirm:
                break
            print("Passwords do not match. Try again.")
        else:
            print("Password must contain at least 8 characters.")
    if len(name) < 2 or "@" not in email:
        raise RuntimeError("Please provide a valid name and email, then run py setup.py again.")
    cursor.execute("SELECT role_id FROM roles WHERE role_name='Admin'")
    admin_role_id = cursor.fetchone()[0]
    cursor.execute("SELECT department_id FROM departments ORDER BY department_id LIMIT 1")
    department_id = cursor.fetchone()[0]
    cursor.execute("INSERT INTO users (full_name,email,password_hash,role_id,department_id) VALUES (%s,%s,%s,%s,%s)",
                   (name, email, generate_password_hash(password), admin_role_id, department_id))
    conn.commit()
    print("Administrator account created successfully.")


def main():
    secret = os.getenv("SECRET_KEY", "")
    if not secret or "replace-with" in secret or secret == "generated-automatically-by-setup":
        current = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else ""
        new_secret = secrets.token_hex(32)
        if re.search(r"(?m)^SECRET_KEY=.*$", current):
            current = re.sub(r"(?m)^SECRET_KEY=.*$", f"SECRET_KEY={new_secret}", current)
        else:
            current = f"SECRET_KEY={new_secret}\n" + current
        ENV_FILE.write_text(current, encoding="utf-8")
        os.environ["SECRET_KEY"] = new_secret
    database_name = os.getenv("DB_NAME", "karyasetu")
    if not re.fullmatch(r"[A-Za-z0-9_]+", database_name):
        raise RuntimeError("DB_NAME may contain only letters, numbers and underscores.")
    server = connect_server()
    server_cursor = server.cursor()
    server_cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{database_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    server.commit()
    server_cursor.close()
    server.close()
    conn = connect_database()
    cursor = conn.cursor()
    try:
        backup_old_tables(cursor)
        run_schema(cursor)
        upgrade_legacy_tables(cursor)
        conn.commit()
        create_first_admin_if_needed(cursor, conn)
        print("\nKARYASETU setup completed.")
        print("Next: run start.bat, or use 'py app.py' to start the website.")
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    try:
        main()
    except mysql.connector.Error as error:
        print("\nMySQL error:", error)
        print("Check that MySQL Server is running and that the .env username/password are correct.")
        raise SystemExit(1)
    except Exception as error:
        print("\nSetup stopped:", error)
        print("No tables were intentionally deleted. If this was an older database, safety-copy tables may be available with a backup_ prefix.")
        raise SystemExit(1)
