from config import Config
from encrypt import Encryption
from decorators import lg

import sqlite3

class Database:
    cf = Config()
    conn = None
    cursor = None
    db_open = False

    def __init__(self):
        try:
            self.create_tables()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def __open(self):
        try:
            cd = Config()
            self.conn = sqlite3.connect(cd.db_dir, check_same_thread=False)
            self.cursor = self.conn.cursor()
            self.db_open = True
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def __close(self):
        try:
            self.conn.commit()
            self.conn.close()
            self.db_open = False
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def create_tables(self):
        try:
            self.__open()
            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS ip_domain (
                                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                                    ip_subnet TEXT,
                                    domain TEXT)
                                """)

            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS admin_data (
                                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                                    username TEXT NOT NULL,
                                    password TEXT NOT NULL,
                                    secret TEXT,
                                    tag TEXT NOT NULL)
                                """)

            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS switch_links (
                                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                                    link TEXT NOT NULL,
                                    insert_date TEXT NOT NULL,
                                    update_date TEXT NOT NULL)
                                """)

            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS switches_list (
                                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                                    ip TEXT NOT NULL,
                                    hostname TEXT NOT NULL,
                                    model TEXT NOT NULL,
                                    mac TEXT NOT NULL,
                                    ports TEXT NOT NULL,
                                    ios_version TEXT NOT NULL,
                                    ios_type TEXT NOT NULL,
                                    insert_date TEXT NOT NULL,
                                    update_date TEXT NOT NULL)
                                """)

            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS ip_data (
                                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                                    imsp TEXT NOT NULL,
                                    insert_date TEXT NOT NULL,
                                    update_date TEXT NOT NULL,
                                    edit_field TEXT NOT NULL)
                                """)

            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS dns_data (
                                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                                    imsp TEXT NOT NULL,
                                    insert_date TEXT NOT NULL,
                                    update_date TEXT NOT NULL)
                                """)
            
            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS app_variables (
                                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                                    call_dns INTEGER,
                                    interval_switch_ip TEXT NOT NULL)
                                """)
            
            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS sw_statuses (
                                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                                    unixt TEXT NOT NULL,
                                    sw_ip TEXT NOT NULL,
                                    pname TEXT NOT NULL,
                                    value TEXT NOT NULL)
                                """)
            
            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS sw_traffics (
                                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                                    ts TEXT NOT NULL,
                                    td TEXT NOT NULL,
                                    sw TEXT NOT NULL,
                                    port TEXT NOT NULL,
                                    vl INTEGER NOT NULL,
                                    ip TEXT NOT NULL,
                                    mac TEXT NOT NULL,
                                    type TEXT NOT NULL,
                                    send REAL NOT NULL,
                                    receive REAL NOT NULL,
                                    status TEXT,
                                    speed TEXT,
                                    ip_count INTEGER,
                                    state TEXT,
                                    source TEXT,
                                    rxb_raw INTEGER,
                                    txb_raw INTEGER,
                                    vlan_str TEXT)
                                """)
            self.__close()
            
            self.init_app_variables()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def init_app_variables(self):
        if not self.db_open:
            self.__open()
        self.cursor.execute("SELECT * FROM app_variables")
        row = self.cursor.fetchone()
        if not row:
            self.cursor.execute("""INSERT INTO app_variables (call_dns, interval_switch_ip) VALUES (?, ?)""", (0, "240",))
        self.__close()
        
    def insert_sw_traffics(self, switch, data: dict):
        if not self.db_open:
            self.__open()

        for key in data.keys():
            self.cursor.execute(
                """INSERT INTO sw_traffics (
                        ts, td, sw, port, vl, ip, mac, type, send, receive,
                        status, speed, ip_count, state, source, rxb_raw, txb_raw, vlan_str
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    data[key]['unix'],
                    data[key]['datetime'],
                    switch,
                    key,
                    int(data[key]['vlan']),
                    data[key]['ip'],
                    data[key]['mac'],
                    data[key]['type'],
                    float(data[key]['send']),
                    float(data[key]['receive']),
                    data[key].get('status'),          
                    data[key].get('speed'),
                    data[key].get('ip_count'),
                    data[key].get('state'),
                    data[key].get('source'),
                    data[key].get('rxb_raw'),
                    data[key].get('txb_raw'),
                    data[key].get('vlan_str'),
                )
            )
        self.__close()
            
    def get_app_variables(self):
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute("SELECT * FROM app_variables WHERE id = 1")
            row = self.cursor.fetchone()
            self.__close()
            return row
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return (1, "240")
        
    def set_app_variables(self, value):
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute("UPDATE app_variables SET interval_switch_ip = ? WHERE id = 1", (value,))
            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            pass
        
    def insert_switch_data(self, data):
        try:
            self.cursor.execute(
                """INSERT INTO switches_list (
                        ip,
                        hostname,
                        model,
                        mac,
                        ports,
                        ios_version,
                        ios_type,
                        insert_date,
                        update_date
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
                    data['ip'],
                    data['hostname'],
                    data['model'],
                    data['mac'],
                    data['ports'],
                    data['ios_version'],
                    data['ios_type'],
                    data['insert_date'],
                    data['update_date']
                ))
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def manage_switch_data(self, data):
        update = False
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute("SELECT * FROM switches_list WHERE mac = ?", (data['mac'],))

            row = self.cursor.fetchone()
            if row:
                self.cursor.execute("UPDATE switches_list SET update_date = ? WHERE mac = ?", (data['update_date'], data['mac']))
                update = True
            else:
                self.insert_switch_data(data)
                lg(f"Insert {data}")

            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

        return update

    def insert_switch_link(self, link, datetime):
        try:
            self.cursor.execute("INSERT INTO switch_links (link, insert_date, update_date) VALUES (?, ?, ?)", (link, datetime, datetime))
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def manage_switch_link(self, link, datetime):
        update = False
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute("SELECT * FROM switch_links WHERE link = ?", (link,))

            row = self.cursor.fetchone()
            if row:
                self.cursor.execute("UPDATE switch_links SET update_date = ? WHERE link = ?", (datetime, link))
                lg(f"Insert {link}")
                update = True
            else:
                self.insert_switch_link(link, datetime)

            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

        return update

    def set_ipsubnet_data(self, data):
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute("SELECT * FROM ip_domain WHERE ip_subnet = ?", (data['ip_subnet'],))
            row = self.cursor.fetchone()

            if not row:
                self.cursor.execute(
                    """INSERT INTO ip_domain (
                            ip_subnet,
                            domain
                        ) VALUES (?, ?)""", (
                        data['ip_subnet'],
                        data['domain'],
                    ))
            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def set_admin_data(self, data):
        try:
            en = Encryption()
            if not self.db_open:
                self.__open()
            self.cursor.execute(
                """INSERT INTO admin_data (
                        username,
                        password,
                        secret,
                        tag
                    ) VALUES (?, ?, ?, ?)""", (
                    en.encode(data['username']),
                    en.encode(data['password']),
                    en.encode(data['secret']),
                    en.encode(data['tag'])
                ))
            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def get_admin_data(self):
        if not self.db_open:
            self.__open()
        try:
            self.cursor.execute("SELECT * FROM admin_data")
            rows = self.cursor.fetchall()
            self.__close()
            return rows
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def del_admin_data(self, username):
        if not self.db_open:
            self.__open()
        try:
            self.cursor.execute("DELETE FROM admin_data WHERE username = ?", (username,))
            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def set_dict_admin_data(self):
        try:

            en = Encryption()
            if not self.db_open:
                self.__open()
            self.cursor.execute("SELECT * FROM admin_data")
            rows = self.cursor.fetchall()

            for i, row in enumerate(rows):
                self.cf.auth_dict.update({i: {
                    "type": en.decode(row[4]),
                    "username": en.decode(row[1]),
                    "password": en.decode(row[2]),
                    "secret": en.decode(row[3])
                }})

        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def set_dict_ipsubnet_data(self):
            try:
                if not self.db_open:
                    self.__open()
                ip_subnet = {}
                self.cursor.execute("SELECT * FROM ip_domain")
                rows = self.cursor.fetchall()

                for i, row in enumerate(rows):
                    ip_subnet.update({i: {
                        "ip_subnet": row[1],
                        "domain": row[2],
                    }})

                if rows:
                    Config.ssh_switch_range = rows[0][1]
                    Config.domain = rows[0][2]

                self.__close()
                return ip_subnet
            except Exception as e:
                lg(f"{type(e).__name__} - {e}")
                return False

    def del_ipsubnet_data(self, ipsubnet):
        if not self.db_open:
            self.__open()
        try:
            self.cursor.execute("DELETE FROM ip_domain WHERE ip_subnet = ?", (ipsubnet,))
            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def insert_ipdata(self, data:dict, sw_statuses:dict, date_time, edit_field):
        try:
            if not self.db_open:
                self.__open()
            for imsp in data.values():
                self.cursor.execute("SELECT * FROM ip_data WHERE imsp = ?", (imsp,))
                row = self.cursor.fetchone()

                if not row:
                    self.cursor.execute("INSERT INTO ip_data (imsp, insert_date, update_date, edit_field) VALUES (?, ?, ?, ?)", (imsp, date_time, date_time, edit_field,))
                    lg(f"Insert {imsp}")
                else:
                    self.cursor.execute("UPDATE ip_data SET update_date = ?, edit_field = ? WHERE imsp = ?", (date_time, edit_field, imsp,))
                                    
            for ip in sw_statuses.keys():
                self.cursor.execute("INSERT INTO sw_statuses (unixt, sw_ip, pname, value) VALUES (?, ?, ?, ?)", (date_time, ip, "temp", sw_statuses[ip]['tmp'],))
                self.cursor.execute("INSERT INTO sw_statuses (unixt, sw_ip, pname, value) VALUES (?, ?, ?, ?)", (date_time, ip, "cpu", sw_statuses[ip]['cpu'],))
                self.cursor.execute("INSERT INTO sw_statuses (unixt, sw_ip, pname, value) VALUES (?, ?, ?, ?)", (date_time, ip, "ram", sw_statuses[ip]['ram'],))

            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False
            
    def insert_dnsdata(self, imsp, date_time):
        try:
            new_imsp = False
            if not self.db_open:
                self.__open()
            self.cursor.execute("SELECT * FROM dns_data WHERE imsp = ?", (imsp,))
            row = self.cursor.fetchone()

            if not row:
                new_imsp = True
                self.cursor.execute("""INSERT INTO dns_data (imsp, insert_date, update_date) VALUES (?, ?, ?)""", (imsp, date_time, date_time,))
                lg(f"Insert {imsp}")
            else:
                self.cursor.execute("UPDATE dns_data SET update_date = ? WHERE imsp = ?", (date_time, imsp))

            self.__close()
            return new_imsp
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return False

    def databaseGetIpData(self):
        if not self.db_open:
            self.__open()
        self.cursor.execute("SELECT * FROM ip_data")
        rows = self.cursor.fetchall()
        self.__close()
        return rows

    def getDataFromIpDataTable(self, mini):
        if not self.db_open:
            self.__open()
        query = "SELECT * FROM ip_data WHERE imsp LIKE ? ORDER BY update_date DESC"
        #self.cursor.execute(query, ('%' + mini + '|%',))
        self.cursor.execute(query, ('%' + mini + '%',))
        rows = self.cursor.fetchall()
        self.__close()
        return rows

    def dbRunSqlQuery(self, query):
        if not self.db_open:
            self.__open()

        try:
            self.cursor.execute(query)

            query_type = query.strip().split()[0].upper()

            if query_type == "SELECT":
                result = self.cursor.fetchall()
                self.__close()
                return result
            else:
                row_count = self.cursor.rowcount
                self.__close()
                return f"Success! {row_count} rows affected."

        except sqlite3.Error as e:
            lg(f"{type(e).__name__} - {e}")
            return f"Database Error: {e}"
        
    def get_switch_statuses(self, duration, sw_ip, pname):
        if not self.db_open:
            self.__open()
        
        sql = ""
        if pname != None:
            sql = f"SELECT * FROM sw_statuses WHERE CAST(unixt AS INTEGER) >= {duration} AND pname = '{pname}'"
        else:
            sql = f"SELECT * FROM sw_statuses WHERE sw_ip = '{sw_ip}' AND CAST(unixt AS INTEGER) >= {duration}"
            
        cursor = self.cursor.execute(sql)
        columns = [column[0] for column in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        self.__close()
        return rows

    def get_all_tables(self):
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
            tables = [row[0] for row in self.cursor.fetchall()]
            self.__close()
            return tables
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return []

    def get_table_data(self, table_name):
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute(f"SELECT * FROM {table_name}")
            columns = [description[0] for description in self.cursor.description]
            rows = self.cursor.fetchall()
            self.__close()
            return columns, rows
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return [], []
    
    def get_switches_list(self):
        try:
            if not self.db_open:
                self.__open()

            self.cursor.execute("""
                SELECT hostname, ip, update_date
                FROM switches_list
                ORDER BY hostname
            """)
            rows = self.cursor.fetchall()
            self.__close()
            return rows

        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return []
        
    def get_call_dns(self):
        try:
            if not self.db_open:
                self.__open()

            self.cursor.execute("""SELECT * FROM app_variables""")
            rows = self.cursor.fetchall()
            self.__close()
            return rows

        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return []
        
    def set_call_dns(self, new_value):
        try:
            if not self.db_open:
                self.__open()

            self.cursor.execute("UPDATE app_variables SET call_dns = ? WHERE id = ?", (new_value, 1))
            self.__close()

        except Exception as e:
            lg(f"{type(e).__name__} - {e}")

    def init_menu_sorting(self, keys):
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute("""
                                CREATE TABLE IF NOT EXISTS menu_sorting (
                                    menu_key TEXT PRIMARY KEY,
                                    usage_count INTEGER NOT NULL DEFAULT 0)
                                """)
            self.cursor.executemany(
                "INSERT OR IGNORE INTO menu_sorting (menu_key, usage_count) VALUES (?, 0)",
                [(key,) for key in keys])
            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")

    def increment_menu_usage(self, key):
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute(
                "UPDATE menu_sorting SET usage_count = usage_count + 1 WHERE menu_key = ?", (key,))
            self.__close()
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")

    def get_menu_usage(self):
        try:
            if not self.db_open:
                self.__open()
            self.cursor.execute("SELECT menu_key, usage_count FROM menu_sorting")
            rows = self.cursor.fetchall()
            self.__close()
            return dict(rows)
        except Exception as e:
            lg(f"{type(e).__name__} - {e}")
            return {}