import os
import mysql.connector
from mysql.connector import Error, errorcode
from config import Config
import bcrypt
from datetime import datetime, timedelta

class Database:
    def __init__(self):
        self.connection = None
    
    def connect(self):
        try:
            self.connection = mysql.connector.connect(
                host=Config.MYSQL_HOST,
                user=Config.MYSQL_USER,
                password=Config.MYSQL_PASSWORD,
                database=Config.MYSQL_DATABASE,
                port=Config.MYSQL_PORT,
                autocommit=False
            )
            return self.connection
        except Error as e:
            print(f"Error connecting to MySQL: {e}")
            return None
    
    def get_cursor(self, dictionary=True):
        if not self.connection or not self.connection.is_connected():
            self.connect()
        return self.connection.cursor(dictionary=dictionary)
    
    def commit(self):
        if self.connection and self.connection.is_connected():
            self.connection.commit()
    
    def rollback(self):
        if self.connection and self.connection.is_connected():
            self.connection.rollback()
    
    def close(self):
        if self.connection and self.connection.is_connected():
            self.connection.close()

db = Database()


def get_db_connection():
    """Return a raw mysql.connector connection using the shared Database helper.

    Many modules in the project expect a plain connection object from
    get_db_connection() so we return the raw connection created by
    Database.connect(). If the connection cannot be established, None is
    returned.
    """
    conn = db.connect()
    # If connection failed, db.connect() returns None. Raise a clear exception
    # so callers can handle it explicitly (instead of dereferencing None).
    if conn is None:
        raise ConnectionError("Could not connect to MySQL. Check your configuration and that the server is running.")
    return conn


def init_db():
    """Initialize the database schema from database.sql if needed.

    This will attempt to connect to the MySQL server and execute the
    statements contained in `database.sql` (located in the project root).
    The SQL file already includes `CREATE DATABASE IF NOT EXISTS ...`, so
    running it is safe even if the database already exists.
    """
    try:
        # Connect to server (without specifying database) so CREATE DATABASE works
        conn = mysql.connector.connect(
            host=Config.MYSQL_HOST,
            user=Config.MYSQL_USER,
            password=Config.MYSQL_PASSWORD,
            port=Config.MYSQL_PORT,
        )
        cursor = conn.cursor()

        sql_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'database.sql')
        if os.path.exists(sql_path):
            with open(sql_path, 'r', encoding='utf-8') as f:
                sql = f.read()
            # Simple split on semicolon - good enough for most schema files
            statements = [s.strip() for s in sql.split(';') if s.strip()]
            for stmt in statements:
                try:
                    cursor.execute(stmt)
                except mysql.connector.Error as e:
                    # Ignore errors caused by empty statements or if a statement
                    # cannot be executed as-is (log for debugging).
                    print(f"SQL execution error (continuing): {e}")

            conn.commit()
        else:
            print(f"database.sql not found at: {sql_path}")

        cursor.close()
        conn.close()
    except mysql.connector.Error as err:
        # Common friendly messages for troubleshooting
        if err.errno == errorcode.ER_ACCESS_DENIED_ERROR:
            print("MySQL access denied: check MYSQL_USER/MYSQL_PASSWORD in config.py")
        elif err.errno == errorcode.ER_BAD_DB_ERROR:
            print("Database does not exist and could not be created.")
        else:
            print(f"init_db error: {err}")

# Password hashing utilities
def hash_password(password):
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode('utf-8'), salt)

def verify_password(password, hashed):
    return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8') if isinstance(hashed, str) else hashed)

# User management
def get_user_by_username(username):
    cursor = db.get_cursor()
    try:
        cursor.execute("SELECT * FROM users WHERE username = %s", (username,))
        return cursor.fetchone()
    except Error as e:
        print(f"Error fetching user: {e}")
        return None
    finally:
        cursor.close()

def get_user_by_id(user_id):
    cursor = db.get_cursor()
    try:
        cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
        return cursor.fetchone()
    except Error as e:
        print(f"Error fetching user: {e}")
        return None
    finally:
        cursor.close()

def create_user(username, password, firstname, lastname, role='user'):
    cursor = db.get_cursor()
    try:
        hashed_pwd = hash_password(password)
        cursor.execute(
            "INSERT INTO users (username, password, firstname, lastname, role) VALUES (%s, %s, %s, %s, %s)",
            (username, hashed_pwd, firstname, lastname, role)
        )
        db.commit()
        return cursor.lastrowid
    except Error as e:
        db.rollback()
        print(f"Error creating user: {e}")
        return None
   
