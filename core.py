from config import Config
from datetime import datetime
from database import Database
from encrypt import Encryption
from decorators import method_logger, lg
from concurrent.futures import ThreadPoolExecutor
from netmiko.base_connection import BaseConnection
from netmiko import ConnectHandler, NetmikoTimeoutException, NetMikoAuthenticationException, ReadTimeout
from openpyxl import Workbook
from openpyxl.styles import PatternFill, Alignment, Font, Border, Side
from openpyxl.utils import get_column_letter
from prompt_toolkit.formatted_text import FormattedText

import os
import re
import csv
import time
import json
import socket
import getpass
import platform
import ipaddress
import subprocess
import threading
import sys

if sys.platform == 'win32':
    import msvcrt

    def _get_key():
        key = msvcrt.getch()
        if key == b'\r':
            return 'enter'
        elif key == b'\x1b':
            return 'esc'
        elif key.lower() == b'e':
            return 'e'
        elif key.isdigit():
            return key.decode()
        return None

else:
    import termios
    import tty

    def _get_key():
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            ch = sys.stdin.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)

        if ch in ('\r', '\n'):
            return 'enter'
        elif ch == '\x1b':
            return 'esc'
        elif ch.lower() == 'e':
            return 'e'
        elif ch.isdigit():
            return ch
        return None

RED_FILL = PatternFill("solid", fgColor="E53935")
GREEN_FILL = PatternFill("solid", fgColor="43A047")
WHITE_BOLD = Font(bold=True, color="FFFFFF", size=12)
THIN_BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)


class Core:
    cf = Config()
    db = Database()
    sw_con = {}
    sw_con_lock = threading.Lock()
    MENU_ITEMS = [
        ("0", "App Settings (Edit all app settings)"),
        ("1", "IP Scanner + Subnet (Get all ip by subnet)"),
        ("2", "Switch Scan (Get list of your switches)"),
        ("3", "Switch Managment (See all ports and insert commands)"),
        ("4", "Switches Link (Get uplink of your switches)"),
        ("5", "Switches IPs (Get list of your IP Address in your switch)"),
        ("6", "Get DNS name by IP"),
        ("7", "Switch Config Manager"),
        ("8", "Access-List Manager"),
        ("9", "Get Backup from Config/Interfaces/version/CDP details of switches"),
        ("s", "Search in Switches IPs database"),
        ("c", "Get CSV from database"),
        ("r", "Run SQL Query on database"),
        ("e", "Exit"),
    ]

    def __init__(self):
        if self.db is None:
            self.db = Database()

    def set_call_dns(self):
        dns_status = self.db.get_call_dns()[0][1]
        if int(dns_status) == 1:
            Config.call_dns = 1

    def ping(self, ip):
        param = "-n" if platform.system().lower() == "windows" else "-c"
        command = ["ping", param, "1", ip]
        try:
            result = subprocess.run(
                command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1)
            if result.returncode == 0:
                return ip
        except subprocess.TimeoutExpired as e:
            # lg(f"{ip}:{type(e).__name__}") Igored
            return None
        except Exception as e:
            lg(f"{ip}:{type(e).__name__}")
            return None

    def scan_network(self):
        ip_subnet = Config.ssh_switch_range
        network = ipaddress.ip_network(ip_subnet, strict=False)

        with ThreadPoolExecutor(max_workers=50) as executor:
            futures = [executor.submit(self.ping, str(host))
                       for host in network.hosts()]
            for future in futures:
                result = future.result()
                if result and result not in Config.all_switches:
                    self.cf.all_switches.append(result)

    def manage_content(self, content: str):
        content = content.split("-------------------------")
        del content[0]
        return content

    def switch_data(self, switch: list):
        result = {}
        deviveID_pattern = r".*Device ID:.*"
        deviveID_find = re.findall(deviveID_pattern, switch)[0]
        replacement = {"Device ID: ": "", Config.domain: ""}
        for i in replacement.keys():
            deviveID_find = deviveID_find.replace(i, replacement[i])
        result.update({"device": deviveID_find})

        port_pattern = r".*Interface:.*"
        port_find = re.findall(port_pattern, switch)[0]
        port_find = port_find.split(",")
        port_list = []
        for i in port_find:
            port = i.split(":")
            port[1] = port[1].replace(" ", "")
            port_list.append(port[1])
        result.update({"ports": port_list})

        return result

    def find_hostname(self, text):
        host_line = None
        for line in text.splitlines():
            if re.search(r"uptime\s+is", line, re.IGNORECASE):
                host_line = line.strip()

        host_line = host_line.split(" ")
        Config.hostname = host_line[0]
        return host_line[0]

    def find_model(self, text):
        model_line = None
        for line in text.splitlines():
            if re.search(r'Model Number', line, re.IGNORECASE):
                model_line = line.strip()

        model_line = model_line.split(":")
        result = model_line[1].replace(" ", "")
        return result

    def find_mac(self, text):
        mac_line = None
        for line in text.splitlines():
            if re.search(r'Base Ethernet MAC Address', line, re.IGNORECASE):
                mac_line = line.strip()
                mac_line = re.search(
                    r'([0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5})', mac_line)

        return mac_line.group(0)

    def get_uptime(self, text):
        uptime = {"years": 0, "weeks": 0, "days": 0, "hours": 0, "minutes": 0}

        for line in text.splitlines():
            if re.search(r"uptime\s+is", line, re.IGNORECASE):
                uptime_line = line.strip()
                pattern = r"(\d+)\s+(year|years|week|weeks|day|days|hour|hours|minute|minutes)"
                matches = re.findall(pattern, uptime_line)

                for value, unit in matches:
                    value = int(value)
                    if unit.startswith("year"):
                        uptime["years"] = value
                    elif unit.startswith("week"):
                        uptime["weeks"] = value
                    elif unit.startswith("day"):
                        uptime["days"] = value
                    elif unit.startswith("hour"):
                        uptime["hours"] = value
                    elif unit.startswith("minute"):
                        uptime["minutes"] = value

                all_days = (uptime['years'] * 365) + \
                    (uptime['weeks'] * 7) + uptime['days']
                return all_days, uptime['hours'], uptime['minutes']

    def get_current_text(self, prompt, text=True):
        while True:
            if text:
                value = input(prompt).strip()
            else:
                value = getpass.getpass(prompt).strip()

            if value:
                return value
            print("Insert a character!")

    def show_banner(self):
        print(Config.banner)
        message = f"Developer: github/mzarchi, Open-Source project\n"
        # G{CommitsCounts}-{YYMM}
        message += "First-Commit: G0-2508, version: G242-2612\n"
        message += "Repository: https://github.com/mzarchi/cisco-app\n"
        message += "Me at Twitter, Telegram and Instagram: @mhzarchi\n"
        message += "I always live in the depths of the Internet ❤️"
        print(message)

    def show_menu_header(self, last_worker_run, worker_status):
        return (
            f"Services last-run & status: {last_worker_run} ({worker_status})\n"
            f"Please select one of the options below:"
        )

    def ping_host(self, ip):
        cmd = ["ping", "-n", "1", "-w", "300", ip]
        result = subprocess.run(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return result.returncode == 0

    def check_ports(self, ip):
        open_ports = []
        for port in self.cf.COMMON_PORTS:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.3)
                if s.connect_ex((ip, port)) == 0:
                    open_ports.append(port)
                s.close()
            except Exception as e:
                lg(type(e).__name__)
                pass
        return open_ports

    def __get_switch_temp(self, ip) -> int:
        int_value = 0
        try:
            cnt = self.__cnt(ip)
            showenvall = cnt.send_command("show env all")
            if "FAULTY" in showenvall:
                lg(f"ip: {ip}, Switch should be check!")

            match_legacy = re.search(
                r"System Temperature Value:\s*(\d+)\s*Degree Celsius", showenvall)
            if match_legacy:
                return int(match_legacy.group(1))

            match_xe = re.search(
                r"SYSTEM HOTSPOT\s+\d+\s+\w+\s+(\d+)\s+Celsius", showenvall)
            if match_xe:
                return int(match_xe.group(1))

        except ReadTimeout as rt:
            lg(f"ip: {ip}, Error: ReadTimeout")
            0
        except Exception as e:
            lg(f"IP: {ip}, {type(e).__name__}")

        return int_value

    def __get_switch_ram(self, ip) -> int:
        try:
            cnt = self.__cnt(ip)
            showmemorystatistics = cnt.send_command("show memory statistics")
            pattern = r"^Processor\s+\S+\s+(\d+)\s+(\d+)\s+(\d+)"
            memory = re.search(pattern, showmemorystatistics, re.MULTILINE)
            ram_percent = 0
            if memory:
                total = int(memory.group(1))
                used = int(memory.group(2))
                ram_percent = int((used * 100) / total)

            return ram_percent
        except Exception as e:
            lg(f"IP: {ip}, {type(e).__name__}")
            return 0

    def __get_switch_cpu(self, ip) -> int:
        try:
            cnt = self.__cnt(ip)
            showprocesscpu = cnt.send_command(
                "show processes cpu | include CPU")
            cpu = re.search(r"five minutes:\s*(\d+%)", showprocesscpu)
            five_minutes_cpu = 0
            if cpu:
                five_minutes_cpu = int(cpu.group(1).replace("%", ""))

            return five_minutes_cpu

        except Exception as e:
            lg(f"IP: {ip}, {type(e).__name__}")
            return 0

    @method_logger
    def case_ip_scanner(self):
        base_ip_subnet = input("Insert your ip: ")
        dt = self.get_datetime()
        result_text = ""
        network = ipaddress.ip_network(f"{base_ip_subnet}", strict=False)
        print(f"Check {self.cf.COMMON_PORTS} on {base_ip_subnet}")
        message = ""
        for ip in network.hosts():
            try:
                ip = str(ip)
                alive = self.ping_host(ip)
                if alive:
                    message = ""
                    ports = self.check_ports(ip)
                    if ports:
                        message = f"[+] {ip:<15} alive | open ports: {ports}"
                        print(message)
                    else:
                        message = f"[+] {ip:<15} alive |"
                        print(message)
                    result_text += f"{message}\n"
                else:
                    print(f"[-] {ip:<15} down")

            except KeyboardInterrupt as e:
                message += "\nTask Killed!\n"
                lg(type(e).__name__)
                break

        with open(f"{self.cf.scanner_dir}IP-Scanner_{dt['date']}-{dt['time']}.txt", "a") as file:
            file.write(result_text)

        input(message + "Press any key to back ..")

    @method_logger
    def case_switch_link(self):
        db = Database()
        self.scan_network()
        result = ""
        switches = self.cf.all_switches
        dt = self.get_datetime()
        switch_al = []
        al = input("Do you get all link? (1:yes, 2:no) ")

        for i, ip in enumerate(switches):
            connect = self.__cnt(ip)
            if connect != None:
                try:
                    version_data = connect.send_command("show version")
                    hostname = self.find_hostname(version_data)

                    with open(f"{self.cf.version_dir}{hostname}-version_{dt['date']}-{dt['time']}.txt", "a") as file:
                        file.write(version_data)
                    content = connect.send_command("show cdp neighbors detail")
                    sw_text = self.manage_content(content)
                    with open(f"{self.cf.switchcdp_dir}{hostname}-CDP_{dt['date']}-{dt['time']}.txt", "a") as file:
                        file.write(content)

                    wr_result = ""
                    for j in range(0, len(sw_text)):
                        sw_data = self.switch_data(sw_text[j])
                        part_one = f"{Config.hostname + ':':<30} {sw_data['ports'][0]:<25}"
                        part_two = f"{sw_data['device'] + ':':<30} {sw_data['ports'][1]:<25}"
                        link1 = f"{Config.hostname}-{sw_data["ports"][0]}|{sw_data["device"]}-{sw_data["ports"][1]}"
                        link2 = f"{sw_data["device"]}-{sw_data["ports"][1]}|{Config.hostname}-{sw_data["ports"][0]}"
                        msl_dt = f"{dt['date']}-{dt['time']}"

                        if al == "1":
                            update = db.manage_switch_link(link1, msl_dt)
                            part_three = "Insert (New!)"
                            if update:
                                part_three = "Update"

                            print(f"{part_one} ----> {part_two} {part_three}")
                            wr_result += f"{part_one} ----> {part_two} {part_three}\n"

                        elif al == "2":
                            if link1 not in switch_al and link2 not in switch_al:
                                update = db.manage_switch_link(link1, msl_dt)
                                switch_al.append(link1)
                                part_three = "Insert (New!)"
                                if update:
                                    part_three = "Update"

                                print(
                                    f"{part_one} ----> {part_two} {part_three}")
                                wr_result += f"{part_one} ----> {part_two} {part_three}\n"

                    result += wr_result

                except Exception as e:
                    lg(type(e).__name__)
                    continue

        with open(f"{self.cf.switchlinks_dir}Switch-Links_{dt['date']}-{dt['time']}.txt", "a") as file:
            file.write(result)

        Config.counter = 0
        input("Task finished! press Enter to continue ..")
        os.system('cls')

    def get_datetime(self):
        result = {}
        now = datetime.now()
        result.update({"date": now.strftime("%Y%m%d")})
        result.update({"time": now.strftime("%H%M%S")})
        result.update({"log": now.strftime("%H:%M:%S")})
        result.update({"backup": now.strftime("%Y-%m-%d")})
        result.update({"dati": now.strftime("%Y-%m-%d %H%M%S")})
        result.update({"psc": now.strftime("%Y-%m-%d %H:%M:%S")})
        result.update({"unix": str(int(now.timestamp()))})
        return result

    def cudt(self, unixtime):
        dt_utc = datetime.fromtimestamp(unixtime)
        # dt_iran = dt_utc + timedelta(hours=3, minutes=30)
        return dt_utc.strftime('%Y-%m-%d %H:%M:%S')

    def ter_cls(self):
        os.system('cls')

    @method_logger
    def app_settings_handler(self):
        en = Encryption()
        self.ter_cls()
        message = "Please select one of the options below:\n"
        message += "\t1- Add/Remove SSH data\n"
        message += "\t2- Add/Remove SSH user login\n"
        message += "\t3- Set switch_ips_worker Interval\n"
        message += "\t4- Set call DNS for get IP-Domain name\n"
        message += "\t5- Show defs in all switches (write-in-file)\n"
        message += "\td- Debug Mode (Safe for user)\n"
        message += "\te- Exit from Settings\nPlease insert option number: "

        while True:
            case_number = input(message)

            if case_number == "e":
                self.ter_cls()
                break

            match case_number:
                case "1":
                    self.ter_cls()
                    c1_message = "Please select one of the options below:\n"
                    c1_message += "\t1- Add SSH Data\n"
                    c1_message += "\t2- Show SSH Data\n"
                    c1_message += "\t3- Remove SSH Data\n"
                    c1_message += "\te- Exit\nPlease insert option number: "
                    while True:
                        c1_case_number = input(c1_message)
                        if c1_case_number == "e":
                            self.ter_cls()
                            break

                        match c1_case_number:
                            case "1":
                                self.ter_cls()
                                ipsubnet_data = {}
                                ip_subnet = self.get_current_text(
                                    "Please enter ip and subnet (ex: 192.168.1.0/24): ")
                                domain = self.get_current_text(
                                    "Please enter domain: ")

                                ipsubnet_data.update({
                                    "ip_subnet": ip_subnet,
                                    "domain": domain
                                })

                                self.db.set_ipsubnet_data(ipsubnet_data)
                                input(
                                    "Data Added to Database!\nPress enter to back ..")
                                self.ter_cls()
                                continue

                            case "2":
                                self.ter_cls()
                                ip_subnet = self.db.set_dict_ipsubnet_data()

                                for key, value in ip_subnet.items():
                                    print(
                                        f"{key+1:<3} - IP: {value['ip_subnet']:<18} Domain: {value['domain']}")

                                input("\nPress any key to return ...")
                                continue

                            case "3":
                                self.ter_cls()
                                ip_subnet = self.get_current_text(
                                    "Please enter ip and subnet (ex: 192.168.1.0/24): ")
                                self.db.del_ipsubnet_data(ip_subnet)

                                input("\nPress any key to return ...")
                                continue
                        self.db.set_dict_ipsubnet_data()

                case "2":
                    self.ter_cls()
                    c2_message = "Please select one of the options below:\n"
                    c2_message += "\t1- Add Admin\n"
                    c2_message += "\t2- Show Admin\n"
                    c2_message += "\t3- Remove Admin\n"
                    c2_message += "\te- Exit\nPlease insert option number: "
                    while True:
                        c2_case_number = input(c2_message)
                        if c2_case_number == "e":
                            break

                        match c2_case_number:
                            case "1":
                                self.ter_cls()
                                user_data = {}
                                username = self.get_current_text(
                                    "Please inser your username: ")
                                password = self.get_current_text(
                                    "Please inser your password: ", False)
                                secret = self.get_current_text(
                                    "Please inser your secret: ", False)
                                tag = self.get_current_text(
                                    "Please inser admin tag: ")
                                user_data.update({
                                    "username": username,
                                    "password": password,
                                    "secret": secret,
                                    "tag": tag
                                })
                                lg("Admins Saves to database.")
                                self.db.set_admin_data(user_data)
                                lg("Admins Saves to app dict.")
                                self.db.set_dict_admin_data()
                                lg("IP/Sub is set.")
                                self.db.set_dict_ipsubnet_data()
                                lg("Networkscan Started!")
                                self.scan_network()

                                input(
                                    "User Added to Database!\nPress enter to back ..")
                                self.ter_cls()
                                continue

                            case "2":
                                self.ter_cls()
                                rows = self.db.get_admin_data()
                                for i, row in enumerate(rows):
                                    print(
                                        f"id:{i+1} - Username: {en.decode(row[1])}, Tag: {en.decode(row[4])}")
                                input("Press enter to back ..")
                                self.ter_cls()
                                continue

                            case "3":
                                self.ter_cls()
                                c3_username = input(
                                    "Input username for remove: ")
                                self.db.del_admin_data(en.encode(c3_username))

                case "3":
                    data = self.db.get_app_variables()
                    new_value = input(
                        f"Enter a switch_ips_worker interval (current:{data[2]}s, e:exit): ")
                    if new_value != "e":
                        self.db.set_app_variables(new_value)
                        Config.interval_changed_flag = True

                case "4":
                    dns_data = self.db.get_call_dns()
                    status = "Disable"
                    status_change = "For enable insert \"1\": "
                    current_number = 0
                    if int(dns_data[0][1]) == 1:
                        status = "Enable"
                        status_change = "For disable insert \"0\": "
                        current_number = 1

                    print(f"Current status: {status}")
                    change_number = input(status_change)
                    if int(current_number) != int(change_number):
                        Config.call_dns = int(change_number)
                        self.db.set_call_dns(change_number)
                    else:
                        print("No things chenged!")

                    input("Indert any key to exit ..")
                    self.ter_cls()

                case "5":
                    self.ter_cls()
                    user_imputs = input("Enter your Show Switch Method: ")
                    connect_failed = 0
                    switch_ips = []
                    switch_ips = self.cf.all_switches.copy()
                    for hip in switch_ips:
                        try:
                            connect = self.__cnt(hip)
                            if connect is None:
                                connect_failed += 1
                                if connect_failed == 3:
                                    break
                                else:
                                    continue

                            connect_failed = 0
                            show_result = connect.send_command(user_imputs)
                            self.coreWriteFile(
                                f"{self.cf.showDefResult}/{hip}-{user_imputs.replace(" ", "")}.txt", show_result)

                        except Exception as e:
                            lg(type(e).__name__)
                            if hip == switch_ips[-1]:
                                break
                            else:
                                continue

                case "d":
                    self.ter_cls()
                    dt = self.get_datetime()
                    cd_message = "Please select one of the options below:\n"
                    cd_message += "\tcct- Config Check Template\n"
                    cd_message += "\tpsc- Print Switches Connection (dict)\n"
                    cd_message += "\te- Exit\nPlease insert option number: "
                    while True:
                        cd_case_number = input(cd_message)
                        if cd_case_number == "e":
                            break

                        match cd_case_number:
                            case "cct":
                                self.ter_cls()
                                cct_message = "Please select one of the options below:\n"
                                cct_message += "1. All switch\n"
                                cct_message += "2. One switch\n"
                                cct_message += "e. Exit\nYour choose: "
                                while True:
                                    cct_user_input = input(cct_message)
                                    if cct_user_input == "e":
                                        break

                                    if cct_user_input == "1":
                                        self.scan_network()
                                        all_ip = self.cf.all_switches
                                    elif cct_user_input == "2":
                                        ip = input("Insert switch ip: ")
                                        all_ip = [ip]
                                    else:
                                        continue

                                    for i, ip in enumerate(all_ip):
                                        connect = self.__cnt(ip)
                                        if connect is None:
                                            continue

                                        version_data = connect.send_command(
                                            "show version")
                                        model = self.find_model(version_data)
                                        model_number = re.findall(
                                            r"\d{4}", model)
                                        switch_configs = connect.send_command(
                                            "show running-config")
                                        switch_configs_lines = self.coreConfigFormatChanger(
                                            switch_configs)
                                        cct_text_file = "\n".join(
                                            switch_configs_lines) + "\n"

                                        cct_file_name = f"{self.cf.debug_result}{dt['date']}_{dt['time']}_{ip:-<15}_{model_number[0]}.txt"
                                        print(f"{ip:<15}: {cct_file_name}")
                                        with open(cct_file_name, "a") as file:
                                            file.write(cct_text_file)

                            case "psc":
                                for ip in self.sw_con.keys():
                                    print(
                                        f"{ip:<15}, obj: {self.sw_con[ip]['obj']}, create: {self.sw_con[ip]['created']}, used: {self.sw_con[ip]['used']}")
                                input("\nPress any key to exit ...")

        self.db.set_dict_admin_data()

    @method_logger
    def case_switch_scan(self):
        super_putty = []
        show_result_file = {}
        show_result_console = {}
        self.scan_network()
        dt = self.get_datetime()

        total = len(Config.all_switches)
        current = 0

        for ip in Config.all_switches:
            try:
                current += 1
                percent = int((current / total) * 100) if total > 0 else 0
                print(
                    f"\rPlease wait ({current}/{total}) {percent}%", end="", flush=True)

                cnt = self.__cnt(ip)
                version_data = cnt.send_command("show version")
                self.find_hostname(version_data)
                model = self.find_model(version_data)
                sw_mac = self.find_mac(version_data)
                days, hours, minutes = self.get_uptime(version_data)
                ports, ios_version, ios_type = self.get_ios_details(
                    version_data)

                connect = 0
                sistatus = cnt.send_command("show interfaces status")
                status_dict = self.parse_interfaces_status(sistatus)
                for j in status_dict.keys():
                    if status_dict[j]["status"] == "connected":
                        connect += 1

                # full = len(status_dict)
                # ncnt = full - connect
                # ports_status = f"{connect}/{ncnt}/{full}"
                ports_status = f"{connect}"

                data = {
                    'ip': ip,
                    'hostname': self.cf.hostname,
                    'model': model,
                    'mac': sw_mac,
                    'ports': ports,
                    'ios_version': ios_version,
                    'ios_type': ios_type,
                    'insert_date': f"{dt['date']} {dt['time']}",
                    'update_date': f"{dt['date']} {dt['time']}"
                }
                update = self.db.manage_switch_data(data)
                update_msg = "update" if update else "insert (New!)"

                uptime_line_file = (
                    f"Hostname: {self.cf.hostname:<30} "
                    f"Model: {model:<20} "
                    f"cnt/ncnt/full: {ports_status:<10} "
                    f"Mac-Address: {sw_mac:<20} "
                    f"Uptime: {days:<4} d, {hours:<2} h, {minutes:<2} m, "
                    f"real-ports: {ports:<3} "
                    f"IOS-version: {ios_version:<15} "
                    f"IOS-type: {ios_type:<25} "
                    f"Action: {update_msg}"
                )
                uptime_line_console = (
                    f"Hostname: {self.cf.hostname:<30} "
                    f"Model: {model:<20} "
                    f"cnt-ports; {ports_status:<5} "
                    f"Mac-Address: {sw_mac:<20} "
                    f"Uptime: {days:<4} d, {hours:<2} h, {minutes:<2} m, "
                    f"Action: {update_msg}"
                )

                if model in show_result_file.keys():
                    show_result_file[model].append(uptime_line_file)
                else:
                    show_result_file.update({model: [uptime_line_file]})

                if model in show_result_console.keys():
                    show_result_console[model].append(uptime_line_console)
                else:
                    show_result_console.update({model: [uptime_line_console]})

                super_putty.append(
                    f'<SessionData SessionId="{self.cf.hostname}" SessionName="{self.cf.hostname}" ImageKey="computer" Host="{ip}" Port="22" Proto="SSH" PuttySession="Default Settings" Username="" ExtraArgs="" SPSLFileName="" RemotePath="" LocalPath="" />')
            except Exception as e:
                lg(type(e).__name__)
                continue

        print()

        all_file_lines = []
        all_console_lines = []
        for i in show_result_file.keys():
            all_file_lines.extend(show_result_file[i])
            all_console_lines.extend(show_result_console[i])

        with open(f"{self.cf.switchlist_dir}Switches-List_{dt['date']}-{dt['time']}.txt", "a", encoding="utf-8") as file:
            file.write("\n".join(all_file_lines) + "\n")

        xml_lines = ['<?xml version="1.0" encoding="utf-8"?>',
                     '<ArrayOfSessionData xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">']
        xml_lines.extend(f"  {switch}" for switch in super_putty)
        xml_lines.append('</ArrayOfSessionData>')

        with open(f"{self.cf.superputty_dir}super-putty_{dt['date']}-{dt['time']}.xml", "a", encoding="utf-8") as file:
            file.write("\n".join(xml_lines) + "\n")

        print("\n".join(all_console_lines))

        Config.counter = 0
        input("Press any key to exit ..")

    def get_ios_details(self, text):
        pattern = r"\*\s+\d+\s+(\d+)\s+\S+\s+(\S+)\s+(\S+)"
        match = re.search(pattern, text)
        if match:
            ports = match.group(1)        # Ports
            ios_version = match.group(2)  # SW Version
            ios_type = match.group(3)     # SW Image
            return ports, ios_version, ios_type
        else:
            return 0, 0, 0

    def __cnt(self, ip):
        connect = None
        dt = self.get_datetime()
        date_time = f"{dt['psc']}"

        with self.sw_con_lock:
            if ip in self.sw_con:
                connect = self.sw_con[ip]['obj']
                if connect.is_alive():
                    self.sw_con[ip]['used'] = date_time
                    return connect
                else:
                    del self.sw_con[ip]

        auth_index = 0
        while True:
            try:
                cisco_switch = {
                    'device_type': 'cisco_ios',
                    'host': ip,
                    'username': self.cf.auth_dict[auth_index]['username'],
                    'password': self.cf.auth_dict[auth_index]['password'],
                    'secret': self.cf.auth_dict[auth_index]['secret'],
                }

                connect = ConnectHandler(**cisco_switch)
                connect.enable()
                with self.sw_con_lock:
                    self.sw_con.update(
                        {ip: {"obj": connect, "created": date_time, "used": date_time}})
                return connect

            except NetmikoTimeoutException as nte:
                # lg(f"{ip}:{type(nte).__name__}") Ignored
                break

            except NetMikoAuthenticationException as nae:
                # lg(f"{ip}:{type(nae).__name__}") Ignored
                if auth_index < len(self.cf.auth_dict):
                    auth_index += 1
                    continue
                else:
                    break

            except ReadTimeout as rt:
                # lg(f"{ip}:{type(rt).__name__}") Ignored
                break

            except KeyError as ke:
                lg(f"{ip}:{type(ke).__name__}")
                with self.sw_con_lock:
                    if ip in self.sw_con:
                        del self.sw_con[ip]
                break

            except Exception as e:
                lg(f"{ip}:{type(e).__name__}")
                break

    def get_dns_name(self, ip, ignore_error=False):
        result = "*"
        try:
            name = socket.gethostbyaddr(ip)
            result = name[0].replace(self.cf.domain, "")
        except Exception as e:
            if ignore_error == False:
                lg(type(e).__name__)

        return result

    @method_logger
    def case_switch_ips(self, dns_mode=False) -> None:
        counter = 1
        connect_failed = 0
        ready_data = {}
        switch_ips = []
        user_special_ip = input("Enter Special Switch IP or Enter: ")
        if user_special_ip == "":
            self.scan_network()
            switch_ips = self.cf.all_switches
        else:
            switch_ips.append(user_special_ip)

        dns_i = 0
        dt = self.get_datetime()
        date_time = f"{dt['unix']}"
        ip_text_file = ""
        for hip in switch_ips:
            try:
                connect = self.__cnt(hip)
                if connect is None:
                    connect_failed += 1
                    if connect_failed == 3:
                        print(
                            f"--- - IP: {hip:<18} You can't connect to switch!")
                        break
                    else:
                        continue

                connect_failed = 0
                sidta = connect.send_command("show ip device tracking all")
                if "%" in sidta:
                    sidta = connect.send_command(
                        "show device-tracking database")

                pattern = re.compile(
                    r"(\d+\.\d+\.\d+\.\d+)"
                    r".*?"
                    r"([0-9A-Fa-f]{4}(?:\.[0-9A-Fa-f]{4}){2})"
                    r".*?"
                    r"(\S*\/\S*)"
                )

                # date_time = f"{dt['unix']}"
                actives = ["ACTIVE", "Active", "active",
                           "REACHABLE", "Reachable", "reachable"]
                for line in sidta.splitlines():
                    if any(state in line.split() for state in actives):
                        match = pattern.search(line)
                        if match:
                            ip, mac, port = match.groups()
                            if dns_mode:
                                dns_name = self.get_dns_name(ip)
                                imsp = f"{dns_name}|{hip}|{port}"
                                new_imsp = self.db.insert_dnsdata(
                                    imsp, date_time)
                                imsp_sec = "Update"
                                if new_imsp:
                                    imsp_sec = "Insert (New!)"

                                if dns_name != "---------------":
                                    dns_i += 1
                                    line = f"({counter:<3}, {dns_i:<3}) - IP: {ip:<18} Switch: {hip:<18} Port: {port:<25} PC-Name: {dns_name:<30} Action: {imsp_sec}"
                                else:
                                    line = f"({counter:<3}, ---) - IP: {ip:<18} Switch: {hip:<18} Port: {port:<25} PC-Name: {dns_name:<30} Action: {imsp_sec}"

                                ip_text_file += f"{line}\n"
                                print(line)
                                counter += 1

                            else:
                                imsp = f"{ip}|{mac}|{hip}|{port}"
                                ready_data.update({ip: imsp})
                                line = f"{counter:<4}- IP: {ip:<18} MAC: {mac:<18} Switch: {hip:<18} Port: {port:<25}"
                                ip_text_file += f"{line}\n"
                                print(line)
                                counter += 1

            except Exception as e:
                lg(type(e).__name__)
                pass

        if dns_mode == False:
            self.db.insert_ipdata(ready_data, {}, date_time, dt['dati'])
        if connect_failed < 3:
            if dns_mode:
                with open(f"{self.cf.recordDNS_dir}IP-DNS_{dt['date']}-{dt['time']}.txt", "a") as file:
                    file.write(ip_text_file)
            else:
                with open(f"{self.cf.ips_dir}IP-List_{dt['date']}-{dt['time']}.txt", "a") as file:
                    file.write(ip_text_file)

        input("Press any key to exit ..")

    def normalize_port(self, port_name: str) -> str:
        if not port_name:
            return ""

        port_name = port_name.strip()
        m = re.match(r'^([A-Za-z])', port_name)
        prefix = m.group(1).upper() if m else ""
        rest = re.sub(r'[A-Za-z]', '', port_name)
        rest = re.sub(r'[^0-9/]', '', rest)
        rest = rest.strip('/')
        return f"{prefix}{rest}"

    def convertBitToKilobyte(self, number):
        if number is None:
            return 0.0
        try:
            return round((number / 8) / 1024, 1)
        except (TypeError, ValueError):
            return 0.0

    def parse_interfaces_status(self, output: str) -> dict:
        if not output:
            return {}

        clean = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', output)
        clean = clean.replace('\r', '')

        statuses = (
            r'connected|notconnect|disabled|err-disabled|inactive|'
            r'routed|monitoring|suspended|unassigned|sfpAbsent|standby|'
            r'errdisabled|linkdown|up|down'
        )

        pattern = re.compile(
            r'^\s*'
            r'([A-Za-z]+\d[\w/.:-]*)'
            r'\s+.*?\s+'
            r'(' + statuses + r')'
            r'\s+'
            r'(\S+)'
            r'(?:\s+.*)?$',
            re.MULTILINE | re.IGNORECASE
        )

        mgmt_port_pattern = re.compile(
            r'^(Fa|Gi|Te|Et|Fo|Twe|Tw)0(/\d+)?$', re.IGNORECASE)

        result = {}

        for line in clean.splitlines():
            if not line.strip():
                continue
            if re.match(r'^\s*Port\s+Name\s+Status', line, re.IGNORECASE):
                continue

            m = pattern.match(line)
            if not m:
                continue

            port_raw = m.group(1)
            port = self.normalize_port(port_raw)
            if not port:
                continue

            if mgmt_port_pattern.match(port):
                continue

            status = m.group(2).lower()
            vlan_raw = m.group(3)

            rest = line[m.end():]
            speed_match = re.search(r'\b(a-\d+|auto|\d+)\b', rest)
            speed = speed_match.group(1) if speed_match else "auto"

            vlan_int = 0
            vlan_str = "0"
            port_type = "Unknown"
            vlan_lower = vlan_raw.lower()

            if vlan_lower == "trunk":
                port_type = "Trunk"
                vlan_str = "trunk"
            elif vlan_lower == "routed":
                port_type = "Routed"
                vlan_str = "routed"
            elif vlan_lower == "unassigned":
                port_type = "NotConnect"
                vlan_str = "unassigned"
            else:
                try:
                    vlan_int = int(vlan_raw)
                    vlan_str = str(vlan_int)
                    port_type = "Access"
                except ValueError:
                    port_type = "Unknown"

            result[port] = {
                'status': status,
                'vlan_int': vlan_int,
                'vlan_str': vlan_str,
                'speed': speed,
                'type': port_type,
            }

        return result

    def parse_interfaces_summary(self, output: str) -> dict:
        if not output:
            return {}

        pattern = re.compile(
            r'^\s*\*?\s*'
            r'(\S+)\s+'
            r'(\d+)\s+'
            r'(\d+)\s+'
            r'(\d+)\s+'
            r'(\d+)\s+'
            r'(\d+)\s+'
            r'(\d+)\s+'
            r'(\d+)\s+'
            r'(\d+)\s+'
            r'(\d+)\s*$',
            re.MULTILINE
        )

        result = {}

        for m in pattern.finditer(output):
            port_raw = m.group(1)

            if (port_raw.lower() == 'interface'
                or port_raw.lower().startswith('vlan')
                    or port_raw.lower().startswith('fastethernet0')):
                continue

            port = self.normalize_port(port_raw)
            if not port:
                continue

            try:
                rxbs = int(m.group(6))
                txbs = int(m.group(8))
            except ValueError:
                continue

            result[port] = {'RXBS': rxbs, 'TXBS': txbs, }
        return result

    def parse_ip_device_tracking(self, output: str) -> dict:
        if not output:
            return {}

        pattern = re.compile(
            r'^\s*'
            r'(\d{1,3}(?:\.\d{1,3}){3})\s+'
            r'([0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4})\s+'
            r'(\d+)\s+'
            r'(\S+)\s+'
            r'(\d+)\s+'
            r'(\S+)\s+'
            r'(\S+)\s*$',
            re.MULTILINE | re.IGNORECASE
        )

        result = {}
        for m in pattern.finditer(output):
            ip = m.group(1)
            mac = m.group(2)
            vlan = int(m.group(3))
            port_raw = m.group(4)
            state = m.group(6)
            source = m.group(7)

            port = self.normalize_port(port_raw)
            if not port:
                continue

            entry = {
                'IP': ip,
                'MAC': mac,
                'VLAN': vlan,
                'State': state,
                'Source': source,
            }

            if port not in result:
                result[port] = []
            result[port].append(entry)
        return result

    @method_logger
    def switch_ips_worker(self) -> None:
        lg("Started!")

        self.cf.renew_all_switches += 1
        if (self.cf.renew_all_switches > self.cf.renew_all_switches_interval):
            self.cf.renew_all_switches = 1
            self.scan_network()

        connect_failed = 0
        ready_data = {}
        sw_statuse = {}
        switch_ips = self.cf.all_switches.copy()

        dt = self.get_datetime()
        date_time = str(dt['unix'])
        traffic_datetime = dt.get('psc', dt['dati'])
        active_states = {"ACTIVE", "Active", "active",
                         "REACHABLE", "Reachable", "reachable"}
        tracking_pattern = re.compile(
            r"(\d+\.\d+\.\d+\.\d+)"
            r".*?"
            r"([0-9A-Fa-f]{4}(?:\.[0-9A-Fa-f]{4}){2})"
            r".*?"
            r"(\S*\/\S*)"
        )

        for hip in switch_ips:
            connect = None
            try:
                connect = self.__cnt(hip)
                if connect is None:
                    connect_failed += 1
                    if connect_failed == 3:
                        break
                    continue

                connect_failed = 0
                sw_statuse[hip] = {
                    "tmp": self.__get_switch_temp(hip),
                    "cpu": self.__get_switch_cpu(hip),
                    "ram": self.__get_switch_ram(hip),
                }

                sidta = connect.send_command("show ip device tracking all")
                if not sidta or "%" in sidta:
                    sidta = connect.send_command(
                        "show device-tracking database")

                for line in sidta.splitlines():
                    if not any(state in line.split() for state in active_states):
                        continue
                    match = tracking_pattern.search(line)
                    if match:
                        ip, mac, port = match.groups()
                        dns_name = "*"

                        if Config.call_dns == 1:
                            dns_name = self.get_dns_name(ip, ignore_error=True)

                        imsp = f"{ip}|{mac}|{hip}|{port}|{dns_name}"
                        ready_data[ip] = imsp

                sistatus = connect.send_command("show interfaces status")
                status_dict = self.parse_interfaces_status(sistatus)
                sisummary = connect.send_command("show interfaces summary")
                summary_dict = self.parse_interfaces_summary(sisummary)
                tracking_dict = self.parse_ip_device_tracking(sidta)
                all_ports = (set(status_dict) | set(
                    summary_dict) | set(tracking_dict))
                result = {}
                for port in all_ports:
                    entry = {
                        'unix': dt['unix'],
                        'datetime': traffic_datetime,
                        'vlan': 0,
                        'ip': "-",
                        'mac': "-",
                        'type': "Unknown",
                        'send': 0.0,
                        'receive': 0.0,
                        'status': None,
                        'speed': None,
                        'ip_count': None,
                        'state': None,
                        'source': None,
                        'rxb_raw': None,
                        'txb_raw': None,
                        'vlan_str': None,
                    }

                    if port in status_dict:
                        status = status_dict[port]
                        entry['vlan'] = status['vlan_int']
                        entry['type'] = status['type']
                        entry['status'] = status['status']
                        entry['speed'] = status['speed']
                        entry['vlan_str'] = status['vlan_str']

                    if port in summary_dict:
                        traffic = summary_dict[port]
                        rxb = traffic['RXBS']
                        txb = traffic['TXBS']
                        entry['rxb_raw'] = rxb
                        entry['txb_raw'] = txb
                        entry['receive'] = self.convertBitToKilobyte(rxb)
                        entry['send'] = self.convertBitToKilobyte(txb)

                    if port in tracking_dict:
                        entries = tracking_dict[port]
                        ips_list = [item['IP'] for item in entries]
                        macs_list = [item['MAC'] for item in entries]
                        states_list = [item['State'] for item in entries]
                        sources_list = [item['Source'] for item in entries]

                        if len(entries) == 1:
                            entry['ip'] = ips_list[0]
                            entry['mac'] = macs_list[0]
                        else:
                            entry['ip'] = json.dumps(
                                ips_list, ensure_ascii=False)
                            entry['mac'] = json.dumps(
                                macs_list, ensure_ascii=False)

                        entry['ip_count'] = len(entries)
                        entry['state'] = ",".join(set(states_list))
                        entry['source'] = ",".join(set(sources_list))

                        if entry['type'] == "Unknown":
                            entry['type'] = "Access"
                            if entry['vlan'] == 0:
                                entry['vlan'] = int(entries[0]['VLAN'])

                    result[port] = entry

                if result:
                    try:
                        self.db.insert_sw_traffics(hip, result)
                        # lg(f"ip: {hip}, ports: {len(result)}")
                    except Exception as db_err:
                        lg(f"{type(db_err).__name__} - {db_err}")
                else:
                    lg(f"[{hip}] SKIPPED: empty traffic result.")
            except Exception as e:
                lg(f"IP: {hip}, {type(e).__name__}: {e}")
                if hip == switch_ips[-1]:
                    break

        self.db.insert_ipdata(ready_data, sw_statuse, date_time, dt['dati'])

    @method_logger
    def case_access_list_manager(self) -> None:
        self.ter_cls()
        uc_msg = "Please select on of below:\n"
        uc_msg += "1. View switch access-list and rules\n"
        uc_msg += "2. Add switch access-list\n"
        uc_msg += "3. Add access-list rule\n"
        uc_msg += "4. Delete access-list\n"
        uc_msg += "5. Delete access-list rule\n"
        uc_msg += "d. Debug\n"
        uc_msg += "e. Exit\n"
        uc_msg += "Enter your choose: "
        while True:
            user_case = input(uc_msg)
            match user_case:
                case "1":
                    while True:
                        user_ip = input("Enter switch ip (e:exit): ")
                        print()
                        if user_ip == "e":
                            break
                        connect = self.__cnt(user_ip)
                        result = self.__get_switch_access_list_dict(connect)
                        for key, values in result.items():
                            print(key)
                            for index, value in enumerate(values):
                                branch = "└── " if index == len(
                                    values) - 1 else "├── "
                                print(f"{branch}{value}")
                            print()

                case "2":
                    user_ip = input("Enter switch ip (e:exit): ")
                    if user_ip == "e":
                        break

                    while True:
                        ia = 1
                        self.ter_cls()
                        print(f"Current Access-List (IP: {user_ip}):")
                        connect = self.__cnt(user_ip)
                        result = self.__get_switch_access_list_dict(connect)
                        for key in result.keys():
                            print(f"{ia:<2}. {key}")
                            ia += 1

                        al_hint = "\nAccess-List create hint:\n"
                        al_hint += "Type 1:\n"
                        al_hint += "├── access-list <name> permit 192.168.1.0 0.0.0.255\n"
                        al_hint += "└── access-list <name> deny any\n"
                        al_hint += "\nType 2:\n"
                        al_hint += "├── access-list <name> permit tcp 192.168.1.0 0.0.0.255 any eq 80\n"
                        al_hint += "└── access-list <name> deny ip any any\n"
                        al_hint += "\nType 3:\n"
                        al_hint += "├── ip access-list extended <name>\n"
                        al_hint += "├── permit tcp 192.168.1.0 0.0.0.255 any eq 80\n"
                        al_hint += "└── deny ip any any\n"
                        al_hint += "\nType 4:\n"
                        al_hint += "├── mac access-list extended <name>\n"
                        al_hint += "├── permit host aaaa.bbbb.cccc any\n"
                        al_hint += "└── deny any any\n"
                        al_hint += "\nEnter new access-list (e:exit): "
                        new_access_list = input(al_hint)
                        if new_access_list == "e":
                            break
                        connect.send_config_set(new_access_list)
                        connect.save_config()

                case "3":
                    user_ip = input("Enter switch ip (e:exit): ")
                    if user_ip == "e":
                        break

                    connect = self.__cnt(user_ip)
                    result = self.__get_switch_access_list_dict(connect)

                    print(f"Current Access-List (IP: {user_ip}):")
                    d_acl = {}
                    ia = 1
                    for key in result.keys():
                        print(f"{ia:<2}. {key}")
                        d_acl[ia] = key
                        ia += 1

                    try:
                        acl_num = int(input("Choose access-list number: "))
                    except ValueError:
                        print("Your number is invalid!")
                        continue

                    if acl_num not in d_acl:
                        print("Your acl not in switch")
                        continue

                    acl_name = d_acl[acl_num]

                    prefix = "Extended IP access list "
                    if acl_name.startswith(prefix):
                        acl_name = acl_name[len(prefix):].strip()

                    print("\nEnter rule to add below this ACL.")
                    print("Example:")
                    print("permit tcp any any eq 80")
                    print("deny ip any any")
                    rule = input("Enter rule: ")

                    config_commands = [
                        f"ip access-list extended {acl_name}", rule]
                    connect.send_config_set(config_commands)
                    self.__save(connect)

                case "4":
                    user_ip = input("Enter switch ip (e:exit): ")
                    if user_ip == "e":
                        break

                    connect = None
                    while True:
                        ia = 1
                        os.system('cls')
                        d_acl = {}
                        print(f"Current Access-List (IP: {user_ip}):")
                        if connect == None:
                            connect = self.__cnt(user_ip)
                        result = self.__get_switch_access_list_dict(connect)
                        for key in result.keys():
                            print(f"{ia:<2}. {key}")
                            d_acl.update({ia: key})
                            ia += 1
                        user_case_delete = input(
                            "Enter number of access-list for delete (e:exit): ")
                        if user_case_delete == "e":
                            break
                        user_case_delete = int(user_case_delete)
                        user_config = self.__set_aclConfig_aclComand(
                            d_acl[user_case_delete])
                        print(f"log: {user_config} is running ..")
                        connect.send_config_set(user_config)
                        print(f"log: saving switch config!")
                        self.__save(connect)

                case "5":
                    user_ip = input("Enter switch ip (e:exit): ")
                    if user_ip == "e":
                        break

                    connect = self.__cnt(user_ip)

                    while True:
                        self.ter_cls()
                        result = self.__get_switch_access_list_dict(connect)

                        if not result:
                            print("No access-list found.")
                            input("\nPress Enter to continue...")
                            break

                        print(
                            f"Current Access-List and Rules (IP: {user_ip}):\n")
                        rules_map = {}

                        for acl_index, (acl_name, rules) in enumerate(result.items(), start=1):
                            print(f"{acl_index}. {acl_name}")

                            for rule_index, rule in enumerate(rules, start=1):
                                rule_number = acl_index * 10 + rule_index
                                rules_map[rule_number] = (acl_name, rule)
                                branch = "└── " if rule_index == len(
                                    rules) else "├── "
                                print(f"   {branch}{rule_number}. {rule}")
                            print()

                        user_choice = input(
                            "Enter rule number to delete (e:exit): ").strip()
                        if user_choice.lower() == "e":
                            break

                        try:
                            rule_number = int(user_choice)
                        except ValueError:
                            print("Invalid number!")
                            time.sleep(1.5)
                            continue

                        if rule_number not in rules_map:
                            print("Rule number not found!")
                            time.sleep(1.5)
                            continue

                        target_acl, target_rule = rules_map[rule_number]
                        target_acl_clean = target_acl.split()[-1]
                        sequence_number = target_rule.strip().split()[0]
                        delete_commands = [
                            f"ip access-list extended {target_acl_clean}", f"no {sequence_number}",]
                        connect.send_config_set(delete_commands)
                        self.__save(connect)

                case "d":
                    user_ip = input("Enter switch ip (e:exit): ")
                    connect = self.__cnt(user_ip)
                    connect.config_mode()
                    input()

                case "e":
                    break

    def __save(self, connect: BaseConnection):
        output = connect.send_command_timing(
            "copy running-config startup-config")
        if "Destination filename" in output:
            output += connect.send_command_timing("\n")

    def __set_aclConfig_aclComand(self, sw_config):
        sw_conf_list = sw_config.split(" ")
        if sw_conf_list[0] == "Extended":
            return f"no ip access-list extended {sw_conf_list[-1]}"

    def __get_switch_access_list_dict(self, connect: BaseConnection):
        command_result = connect.send_command("show access-lists")
        result = {}
        current_key = None

        for line in command_result.splitlines():
            if not line.strip():
                continue

            if not line.startswith(" "):
                current_key = line.strip()
                result[current_key] = []
            else:
                result[current_key].append(line.strip())

        return result

    def clean_config_line(self, line):
        if ":" in line:
            head, tail = line.split(":", 1)
            if head.strip().isdigit() and len(head.strip()) == 4:
                return tail.strip()
        return line

    def build_missing_excel(self, path, lines, switch_results):
        wb = Workbook()
        ws = wb.active
        ws.title = "Compliance"
        ips = list(switch_results.keys())

        ws.row_dimensions[1].height = 120
        for col, ip in enumerate(ips, start=3):
            cell = ws.cell(row=1, column=col, value=ip)
            cell.font = Font(bold=True)
            cell.alignment = Alignment(
                text_rotation=90, horizontal="center", vertical="center")

        config_indexes = list(range(2, len(lines)))
        for row, idx in enumerate(config_indexes, start=2):
            ws.cell(row=row, column=1, value=idx).alignment = Alignment(
                horizontal="center", vertical="center")
            text_cell = ws.cell(row=row, column=2,
                                value=self.clean_config_line(lines[idx]).replace("____", "\n  "))
            text_cell.alignment = Alignment(wrap_text=True, vertical="center")

            for col, ip in enumerate(ips, start=3):
                is_missing = idx in switch_results[ip]["missing"]
                cell = ws.cell(row=row, column=col,
                               value="✗" if is_missing else "✓")
                cell.fill = RED_FILL if is_missing else GREEN_FILL
                cell.font = WHITE_BOLD
                cell.alignment = Alignment(
                    horizontal="center", vertical="center")

        ws.column_dimensions["A"].width = 6
        ws.column_dimensions["B"].width = 60
        for col in range(3, 3 + len(ips)):
            ws.column_dimensions[get_column_letter(col)].width = 6
        ws.freeze_panes = "C2"
        last_row = 1 + len(config_indexes)
        last_col = 2 + len(ips)
        for r in range(1, last_row + 1):
            for c in range(1, last_col + 1):
                ws.cell(row=r, column=c).border = THIN_BORDER
        wb.save(path)

    @method_logger
    def case_config_manager(self):
        """
        ### _Support Cases:_
        ```
        Method | Object | Obj-Type | Model | Which
        -------+--------+----------+-------+------
          VIEW | Switch |  ------  |  New  |  One
        -------+--------+----------+-------+------
          VIEW | Switch |  ------  |  New  |  All
        -------+--------+----------+-------+------
          VIEW | Switch |  ------  |  Old  |  One
        -------+--------+----------+-------+------
          VIEW | Switch |  ------  |  Old  |  All
        -------+--------+----------+-------+------
          SET  |  PORT  |  ACCESS  |  New  |  One
        -------+--------+----------+-------+------
          SET  |  PORT  |  ACCESS  |  New  |  All
        -------+--------+----------+-------+------
          SET  |  PORT  |  ACCESS  |  Old  |  One
        -------+--------+----------+-------+------
          SET  |  PORT  |  ACCESS  |  Old  |  All
        -------+--------+----------+-------+------
          SET  |  PORT  |  TRUNK   |  ALL  |  One
        -------+--------+----------+-------+------
          SET  |  PORT  |  TRUNK   |  ALL  |  All
        ```
        """
        os.system('cls')
        dt = self.get_datetime()
        files_dict = {}
        for root, dirs, files in os.walk(self.cf.config_dir):
            for i, name in enumerate(files):
                real_dir = str(os.path.join(root, name))
                files_dict.update({i+1: real_dir})

        for key in files_dict.keys():
            print(f"{key:3} {files_dict[key].replace(self.cf.data_dir, "./")}")

        key_file = int(input("Enter file number: "))
        lines = []
        with open(files_dict[key_file], "r", encoding="utf-8") as file:
            for line in file:
                lines.append(line.replace("\n", ""))

        print("Your Configs: ")
        txt_result = ""
        for i, fline in enumerate(lines[2:], start=2):
            txt_helper = f"{i:3}. {fline}"
            txt_result += f"{txt_helper}\n"
            print(txt_helper)
        user_agree = input("Start program with this config? [Y/N] ")
        if user_agree == 'Y' or user_agree == 'y':
            funcs = lines[1].split(":")
            switch_result = {}
            matches = (funcs[0], funcs[1], funcs[2], funcs[3])
            match matches:
                case ("view", "switch", "-", "all"):
                    if funcs[4] == "all":
                        self.scan_network()
                        all_ip = self.cf.all_switches
                    else:
                        all_ip = [funcs[4]]

                    for i, ip in enumerate(all_ip):
                        try:
                            connect = self.__cnt(ip)
                            if connect is None:
                                continue

                            version_data = connect.send_command("show version")
                            model = self.find_model(version_data)
                            model_number = re.findall(r"\d{4}", model)
                            current_model_num = model_number[0] if model_number else ""

                            switch_configs = connect.send_command(
                                "show running-config")
                            switch_configs_lines = self.coreConfigFormatChanger(
                                switch_configs)

                            nfind = []
                            for i, fline in enumerate(lines[2:], start=2):
                                target_command = fline

                                if ":" in fline:
                                    parts = fline.split(":", 1)
                                    target_model = parts[0].strip()
                                    actual_command = parts[1].strip()

                                    if target_model.isdigit() and len(target_model) == 4:
                                        if current_model_num != target_model:
                                            continue
                                        target_command = actual_command

                                if "****" in target_command:
                                    clean_keyword = target_command.replace(
                                        "****", "")
                                    if not any(clean_keyword in sline for sline in switch_configs_lines):
                                        nfind.append(i)
                                else:
                                    if target_command not in switch_configs_lines:
                                        nfind.append(i)

                            nfind_str = ""
                            for i in nfind:
                                line_to_show = lines[i]
                                if ":" in line_to_show:
                                    parts = line_to_show.split(":", 1)
                                    if parts[0].strip().isdigit() and len(parts[0].strip()) == 4:
                                        line_to_show = parts[1].strip()

                                nfind_str += f"{line_to_show.replace('____', '\n  ')}\n"

                            with open(f"{self.cf.logs_dir}{dt['unix']}-sw{ip}.txt", "a") as file:
                                file.write(nfind_str)

                            cases_str = ", ".join(
                                f"{item:<3}" for item in nfind)
                            txt_helper = f"ip: {ip:<18}, Model: {model:<20}, Count {len(nfind):<4}, Cases: {cases_str}"
                            txt_result += f"{txt_helper}\n"
                            print(txt_helper)
                            switch_result[ip] = {
                                "model": model, "missing": nfind}

                        except Exception as e:
                            lg(type(e).__name__)
                            continue

                    with open(f"{self.cf.logs_dir}{dt['unix']}-{funcs[0]}_{funcs[1]}_{funcs[2]}_{funcs[3]}_result.txt", "a") as file:
                        file.write(txt_result)
                    self.build_missing_excel(
                        f"{self.cf.logs_dir}{dt['unix']}-{funcs[0]}_{funcs[1]}_{funcs[2]}_{funcs[3]}_result.xlsx", lines, switch_result)
                    input("Press any key to back ..")

                case ("view", "switch", "-", "new"):
                    if funcs[4] == "all":
                        self.scan_network()
                        all_ip = self.cf.all_switches
                    else:
                        all_ip = [funcs[4]]

                    for i, ip in enumerate(all_ip):
                        connect = self.__cnt(ip)
                        if connect is None:
                            continue

                        version_data = connect.send_command("show version")
                        model = self.find_model(version_data)
                        model_number = re.findall(r"\d{4}", model)
                        if int(model_number[0]) < 9000:
                            continue

                        switch_configs = connect.send_command(
                            "show running-config")
                        switch_configs_lines = self.coreConfigFormatChanger(
                            switch_configs)

                        nfind = []
                        for i, fline in enumerate(lines[2:], start=2):
                            if "****" in fline:
                                clean_keyword = fline.replace("****", "")
                                if not any(clean_keyword in sline for sline in switch_configs_lines):
                                    nfind.append(i)
                            else:
                                if fline not in switch_configs_lines:
                                    nfind.append(i)

                        nfind_str = ""
                        for i in nfind:
                            nfind_str += f"{lines[i].replace('____', '\n  ')}\n"

                        with open(f"{self.cf.logs_dir}{dt['unix']}-sw{ip}.txt", "a") as file:
                            file.write(nfind_str)

                        cases_str = ", ".join(f"{item:<3}" for item in nfind)
                        txt_helper = f"ip: {ip:<18}, Model: {model:<20}, Count {len(nfind):<4}, Cases: {cases_str}"
                        txt_result += f"{txt_helper}\n"
                        print(txt_helper)

                    with open(f"{self.cf.logs_dir}{dt['unix']}-{funcs[0]}_{funcs[1]}_{funcs[2]}_{funcs[3]}_result.txt", "a") as file:
                        file.write(txt_result)
                    input("Press any key to back ..")

                case ("view", "switch", "-", "old"):
                    if funcs[4] == "all":
                        self.scan_network()
                        all_ip = self.cf.all_switches
                    else:
                        all_ip = [funcs[4]]

                    for i, ip in enumerate(all_ip):
                        connect = self.__cnt(ip)
                        if connect is None:
                            continue

                        version_data = connect.send_command("show version")
                        model = self.find_model(version_data)
                        model_number = re.findall(r"\d{4}", model)
                        if int(model_number[0]) > 3000:
                            continue

                        switch_configs = connect.send_command(
                            "show running-config")
                        switch_configs_lines = self.coreConfigFormatChanger(
                            switch_configs)

                        nfind = []
                        for i, fline in enumerate(lines[2:], start=2):
                            if "****" in fline:
                                clean_keyword = fline.replace("****", "")
                                if not any(clean_keyword in sline for sline in switch_configs_lines):
                                    nfind.append(i)
                            else:
                                if fline not in switch_configs_lines:
                                    nfind.append(i)

                        nfind_str = ""
                        for i in nfind:
                            nfind_str += f"{lines[i].replace('____', '\n  ')}\n"

                        with open(f"{self.cf.logs_dir}{dt['unix']}-sw{ip}.txt", "a") as file:
                            file.write(nfind_str)

                        cases_str = ", ".join(f"{item:<3}" for item in nfind)
                        txt_helper = f"ip: {ip:<18}, Model: {model:<20}, Count {len(nfind):<4}, Cases: {cases_str}"
                        txt_result += f"{txt_helper}\n"
                        print(txt_helper)

                    with open(f"{self.cf.logs_dir}{dt['unix']}-{funcs[0]}_{funcs[1]}_{funcs[2]}_{funcs[3]}_result.txt", "a") as file:
                        file.write(txt_result)
                    input("Press any key to back ..")

                case ("set", "port", "access", "new"):
                    if funcs[4] == "all":
                        self.scan_network()
                        all_ip = self.cf.all_switches
                    else:
                        all_ip = [funcs[4]]

                    for i, ip in enumerate(all_ip):
                        connect = self.__cnt(ip)
                        if connect is None:
                            continue

                        version_data = connect.send_command("show version")
                        model = self.find_model(version_data)
                        model_number = re.findall(r"\d{4}", model)
                        if int(model_number[0]) < 9000:
                            continue

                        print(f"- {ip} is opened!")
                        switch_configs = connect.send_command(
                            "show running-config")
                        switch_configs_lines = self.coreConfigFormatChanger(
                            switch_configs)
                        interfaces = self.parse_interfaces(
                            switch_configs_lines)
                        for key in interfaces.keys():
                            if "switchport mode access" in interfaces[key]:
                                for i, fline in enumerate(lines[2:], start=2):
                                    if fline not in interfaces[key]:
                                        connect.send_config_set(
                                            [f"interface {key}", fline,])
                                        print(f"{ip:15} - {key} is set!")
                                    else:
                                        print(f"{ip:15} - {key} already set!")
                        connect.save_config()

                case ("set", "port", "access", "old"):
                    if funcs[4] == "all":
                        self.scan_network()
                        all_ip = self.cf.all_switches
                    else:
                        all_ip = [funcs[4]]

                    for i, ip in enumerate(all_ip):
                        connect = self.__cnt(ip)
                        if connect is None:
                            continue

                        version_data = connect.send_command("show version")
                        model = self.find_model(version_data)
                        model_number = re.findall(r"\d{4}", model)
                        if int(model_number[0]) > 9000:
                            continue

                        print(f"- {ip} is opened!")
                        switch_configs = connect.send_command(
                            "show running-config")
                        switch_configs_lines = self.coreConfigFormatChanger(
                            switch_configs)
                        interfaces = self.parse_interfaces(
                            switch_configs_lines)
                        for key in interfaces.keys():
                            if "switchport mode access" in interfaces[key]:
                                for i, fline in enumerate(lines[2:], start=2):
                                    if fline not in interfaces[key]:
                                        connect.send_config_set(
                                            [f"interface {key}", fline,])
                                        print(f"{ip:15} - {key} is set!")
                                    else:
                                        print(f"{ip:15} - {key} already set!")
                        connect.save_config()

                case ("set", "switch", "-", "new"):
                    if funcs[4] == "all":
                        self.scan_network()
                        all_ip = self.cf.all_switches
                    else:
                        all_ip = [funcs[4]]

                    for i, ip in enumerate(all_ip):
                        connect = self.__cnt(ip)
                        if connect is None:
                            continue

                        print(f"- {ip} is opened!")
                        clines = lines[2:]
                        connect.send_config_set(clines)
                        connect.save_config()

                case ("set", "port", "trunk", "all"):
                    if funcs[4] == "all":
                        self.scan_network()
                        all_ip = self.cf.all_switches
                    else:
                        all_ip = [funcs[4]]

                    for i, ip in enumerate(all_ip):
                        connect = self.__cnt(ip)
                        if connect is None:
                            continue

                        version_data = connect.send_command("show version")
                        model = self.find_model(version_data)
                        model_number = re.findall(r"\d{4}", model)

                        print(f"- {ip} is opened!")
                        switch_configs = connect.send_command(
                            "show running-config")
                        switch_configs_lines = self.coreConfigFormatChanger(
                            switch_configs)
                        interfaces = self.parse_interfaces(
                            switch_configs_lines)
                        for key in interfaces.keys():
                            if "switchport mode trunk" in interfaces[key]:
                                for i, fline in enumerate(lines[2:], start=2):
                                    if fline not in interfaces[key]:
                                        connect.send_config_set(
                                            [f"interface {key}", fline,])
                                        print(f"{ip:15} - {key} is set!")
                                    else:
                                        print(f"{ip:15} - {key} already set!")
                        connect.save_config()

                case ("set", "switch", "-", "all"):
                    target_ips = self.cf.all_switches
                    if funcs[4] == "all":
                        for i, ip in enumerate(target_ips):
                            try:
                                connect = self.__cnt(ip)
                                if connect is None:
                                    continue

                                print(f"{i:<3} - {ip:<15} is opened: ", end="")
                                configs_lines = lines[2:]
                                connect.send_config_set(configs_lines)
                                connect.save_config()
                                print(f"set config and saved!")
                            except Exception as e:
                                lg(type(e).__name__)
                        input("press any key to continue ..")

    def coreConfigFormatChanger(self, config):
        output = []
        parent = None
        subs = []

        for line in config.splitlines():
            line = line.rstrip()
            if not line:
                continue
            if line.startswith(" "):
                subs.append(line.strip())
            else:
                if parent:
                    joined = parent + "".join("____" + s for s in subs)
                    output.append(joined)
                parent = line.strip()
                subs = []
        if parent:
            joined = parent + "".join("____" + s for s in subs)
            output.append(joined)

        output = [item for item in output if not set(item) <= {"!"}]
        return output

    def parse_interfaces(self, switch_config):
        interfaces = {}
        for line in switch_config:
            line = line.strip()
            if not line.startswith("interface "):
                continue

            parts = line.split("____", 1)
            key = parts[0].replace("interface ", "")
            if "Vlan" not in key:
                interfaces[key] = line
        return interfaces

    def coreWriteFile(self, dir_name, contents):
        with open(dir_name, "a") as file:
            file.write(contents)

    @method_logger
    def coreCreateExportCsvFile(self):
        tables = self.db.get_all_tables()
        if not tables:
            print("No tables found in database.")
            input("Press any key to return ..")
            return

        self.ter_cls()
        print("Available Tables in Database:")
        for i, table in enumerate(tables, 1):
            print(f"\t{i}. {table}")

        user_input = input(
            "\nEnter table number(s) to export (e.g., 1 or 1,3,5 - 'e' to exit): ").strip()

        if user_input.lower() == 'e':
            return

        selected_indices = []
        for part in user_input.replace(',', ' ').split():
            if part.isdigit():
                idx = int(part)
                if 1 <= idx <= len(tables):
                    selected_indices.append(idx - 1)

        if not selected_indices:
            print("\nInvalid selection or no tables selected.")
            input("Press any key to return ..")
            return

        export_dir = os.path.join(self.cf.data_dir, "Exports")
        os.makedirs(export_dir, exist_ok=True)
        dt = self.get_datetime()

        for idx in selected_indices:
            table_name = tables[idx]
            columns, rows = self.db.get_table_data(table_name)

            if not rows:
                print(f"[-] Table '{table_name}' is empty. Skipping.")
                continue

            file_path = os.path.join(
                export_dir, f"{table_name}_{dt['date']}_{dt['time']}.csv")

            try:
                with open(file_path, "w", newline="", encoding="utf-8-sig") as file:
                    writer = csv.writer(file)

                    if table_name == "ip_data":
                        writer.writerow(["IP Address", "MAC Address", "Switch IP",
                                        "Port", "Insert Date", "Update Date", "Edit Field"])
                        for row in rows:
                            imsp_value = row[1]
                            insert_date = row[2]
                            update_date = row[3]
                            edit_field = row[4] if len(row) > 4 else ""

                            parts = imsp_value.split("|")
                            parts += [""] * (4 - len(parts))
                            writer.writerow(
                                parts[:4] + [insert_date, update_date, edit_field])
                    else:
                        writer.writerow(columns)
                        writer.writerows(rows)

                print(f"[+] Exported: {table_name:<15} -> {file_path}")

            except PermissionError:
                print(
                    f"[!] Error: Cannot write to '{table_name}' file. Is it open in Excel?")
            except Exception as e:
                print(f"[!] Error exporting {table_name}: {e}")

        input("Press any key to continue ..")

    @method_logger
    def coreGetSwitchesBackup(self):
        self.scan_network()
        switches = self.cf.all_switches

        dt = self.get_datetime()
        counter = 1
        for ip in switches:
            connect = self.__cnt(ip)
            if connect != None:
                try:
                    version_data = connect.send_command("show version")
                    hostname = self.find_hostname(version_data)
                    print(f"{counter:<3} - {hostname:<30} create ", end="")
                    self.coreWriteFile(
                        f"{self.cf.version_dir}{hostname}-version_{dt['date']}-{dt['time']}.txt", version_data)
                    print("version, ", end="")

                    running_config_data = connect.send_command(
                        "show running-config")
                    self.coreWriteFile(
                        f"{self.cf.switchconfig_dir}{hostname}-config_{dt['date']}-{dt['time']}.txt", running_config_data)
                    print("config, ", end="")

                    interface_status_data = connect.send_command(
                        "show interfaces status")
                    self.coreWriteFile(
                        f"{self.cf.interface_dir}{hostname}-interface_{dt['date']}-{dt['time']}.txt", interface_status_data)
                    print("interfaces, ", end="")

                    vlan_brief_data = connect.send_command("show vlan brief")
                    self.coreWriteFile(
                        f"{self.cf.vlans_dir}{hostname}-vlan_{dt['date']}-{dt['time']}.txt", vlan_brief_data)
                    print("vlans, ", end="")

                    show_cdp_data = connect.send_command(
                        "show cdp neighbors detail")
                    self.coreWriteFile(
                        f"{self.cf.switchcdp_dir}{hostname}-cdp_{dt['date']}-{dt['time']}.txt", show_cdp_data)
                    print("cdp, ", end="")

                    ip_data = ""
                    try:
                        ip_data = connect.send_command(
                            "show ip device tracking all")

                    except Exception as e:
                        lg(type(e).__name__)
                        ip_data = connect.send_command(
                            "show device-tracking database")

                    self.coreWriteFile(
                        f"{self.cf.ips_dir}{hostname}-ip_{dt['date']}-{dt['time']}.txt", ip_data)
                    print("ip, ", end="")

                    backup_msg = running_config_data + "\n\n\n"
                    backup_msg += version_data + "\n\n\n"
                    backup_msg += interface_status_data + "\n\n\n"
                    backup_msg += vlan_brief_data + "\n\n\n"
                    backup_msg += show_cdp_data + "\n\n\n"
                    backup_msg += ip_data + "\n\n\n"
                    self.coreWriteFile(
                        f"{self.cf.backup_dir}{hostname}-backup_{dt['date']}-{dt['time']}.txt", backup_msg)
                    print("backup file successfully!")
                    counter += 1

                except Exception as e:
                    lg(type(e).__name__)
                    pass

        input("Task finished! press Enter to continue ..")
        os.system('cls')

    @method_logger
    def coreSearchSwitchesIPsDatabase(self):
        self.ter_cls()
        col_widths = []
        headers = []

        if Config.call_dns == 1:
            col_widths = [4, 16, 18, 20, 16, 22, 19, 19, 8]
            headers = ["#", "IP Address", "MAC Address",
                       "DNS Name (domain)", "Switch IP", "Port", "Inserted", "Updated", "IP Age"]
        else:
            col_widths = [4, 16, 18, 16, 22, 19, 19, 8]
            headers = ["#", "IP Address", "MAC Address",
                       "Switch IP", "Port", "Inserted", "Updated", "IP Age"]

        center_align_cols = {0, 7}
        sep_line = "+" + "+".join("-" * (w + 2) for w in col_widths) + "+"
        header_line = "|" + \
            "|".join(f" {h:^{w}} " for h, w in zip(headers, col_widths)) + "|"

        while True:
            key = input("Insert a IP, MAC, Switch, Name or 'e' for exit: ")
            if len(key) < 1:
                continue

            if key.lower() == "e":
                break

            if len(key) < 4:
                print("Insert a key more than 4 characters ..")
                continue

            try:
                line_data = self.db.getDataFromIpDataTable(key)

                if not line_data:
                    print("--- No results found! ---")
                    continue

                print(sep_line)
                print(header_line)
                print(sep_line)

                counter = 1
                for ld in line_data:
                    list_data = ld[1].split("|")
                    while len(list_data) < 4:
                        list_data.append("---")

                    ip_address = list_data[0]
                    mac_address = list_data[1]
                    switch_ip = list_data[2]
                    port = list_data[3]

                    try:
                        dns_name = list_data[4]
                        if dns_name == "*":
                            dns_name = "--------"
                    except Exception as e:
                        dns_name = "--------"

                    diff_seconds = int(ld[3]) - int(ld[2])
                    if diff_seconds < 3600:
                        ip_age = f"{max(1, diff_seconds // 60)} m"
                    elif diff_seconds < 86400:
                        ip_age = f"{diff_seconds // 3600} h"
                    else:
                        ip_age = f"{diff_seconds // 86400} d"

                    if Config.call_dns == 1:
                        row = [
                            f"{counter}",
                            f"{ip_address}",
                            f"{mac_address}",
                            f"{dns_name}",
                            f"{switch_ip}",
                            f"{port}",
                            f"{self.cudt(int(ld[2]))}",
                            f"{self.cudt(int(ld[3]))}",
                            f"{ip_age}",
                        ]
                    else:
                        row = [
                            f"{counter}",
                            f"{ip_address}",
                            f"{mac_address}",
                            f"{switch_ip}",
                            f"{port}",
                            f"{self.cudt(int(ld[2]))}",
                            f"{self.cudt(int(ld[3]))}",
                            f"{ip_age}",
                        ]
                        

                    aligned_cells = []
                    for i, (val, w) in enumerate(zip(row, col_widths)):
                        if i in center_align_cols:
                            aligned_cells.append(f" {val:^{w}} ")
                        else:
                            aligned_cells.append(f" {val:<{w}} ")

                    row_line = "|" + "|".join(aligned_cells) + "|"
                    print(row_line)
                    print(sep_line)
                    counter += 1
            except Exception as e:
                lg(type(e).__name__)
                input("An error occurred. Press any key to continue ..")
                continue
            print()

    @method_logger
    def coreRunSqlQuery(self):
        while True:
            user_sql = input("Enter SQL Query (exit:e, again:a): ").strip()

            if user_sql.lower() == 'e':
                return
            elif user_sql.lower() == 'a':
                continue
            else:
                try:
                    result = self.db.dbRunSqlQuery(user_sql)
                    if isinstance(result, list):
                        if not result:
                            print("--- No results found ---\n")
                        else:
                            print("\n" + "="*30)
                            for row in result:
                                print(row)
                            print("="*30)
                            print(f"Total rows: {len(result)}\n")
                    else:
                        print(f"Done. Result: {result}\n")

                except Exception as e:
                    lg(type(e).__name__)
                    print(f"Error executing query: {e}\n")

    def _build_table(self, headers, rows):
        widths = [len(h) for h in headers]
        for row in rows:
            for i, cell in enumerate(row):
                widths[i] = max(widths[i], len(str(cell)))

        sep = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
        row_sep = "+" + "+".join("-" * (w + 2) for w in widths) + "+"

        lines = []
        lines.append(sep)
        lines.append(
            "|" + "|".join(f" {h:<{widths[i]}} " for i, h in enumerate(headers)) + "|")
        lines.append(sep)
        for row in rows:
            lines.append(
                "|" + "|".join(f" {str(row[i]):<{widths[i]}} " for i in range(len(headers))) + "|")
            lines.append(row_sep)
        return "\n".join(lines)

    def _switch_detail_menu(self, switch_item):
        name, ip, last_seen = switch_item

        con = self.sw_con.get(ip)
        if not con:
            self.ter_cls()
            print(f"Switch {name} ({ip}) is not connected.")
            _get_key()
            return

        obj = con.get('obj')
        if not obj:
            self.ter_cls()
            print(f"No connection object for {name} ({ip}).")
            _get_key()
            return

        self.ter_cls()
        print(f"Switch: {name} ({ip})\n")

        # --- DNS name ---
        dns_name = "-"
        try:
            dns_cfg = obj.send_command(
                "show running-config | include domain name")
            for line in dns_cfg.splitlines():
                parts = line.split()
                if len(parts) >= 4 and parts[0] == "ip" and parts[1] == "domain" and parts[2] == "name":
                    dns_name = parts[3]
                    break
        except Exception:
            pass

        # --- IP per interface ---
        ip_map = {}
        try:
            int_brief = obj.send_command("show ip interface brief")
            for line in int_brief.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0].lower().startswith(("gi", "fa", "te", "eth", "po", "vl")):
                    ip_map[parts[0]] = parts[1]
        except Exception:
            pass

        # --- MAC per interface ---
        mac_map = {}
        try:
            mac_table = obj.send_command("show mac address-table")
            for line in mac_table.splitlines():
                parts = line.split()
                if len(parts) >= 4 and parts[0].isdigit():
                    mac, port = parts[1], parts[3]
                    if port.lower().startswith(("gi", "fa", "te", "eth", "po")):
                        mac_map[port] = mac
        except Exception:
            pass

        # --- interfaces status ---
        try:
            status_out = obj.send_command("show interfaces status")
        except Exception as ex:
            print(f"Error: {ex}")
            _get_key()
            return

        rows = []
        for line in status_out.splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[0].lower().startswith(("gi", "fa", "te", "eth", "po")):
                port = parts[0]
                # Name ممکن است چند کلمه باشد؛ از parts[1] تا قبل از status
                # status یکی از connected/notconnect/disabled/routed است
                status_idx = None
                for j, p in enumerate(parts):
                    if p.lower() in ("connected", "notconnect", "disabled", "routed", "err-disabled"):
                        status_idx = j
                        break
                if status_idx is None:
                    continue
                name_col = " ".join(parts[1:status_idx])
                status = parts[status_idx]
                vlan = parts[status_idx +
                             1] if len(parts) > status_idx + 1 else "-"
                ips = ip_map.get(port, "-")
                mac = mac_map.get(port, "-")
                rows.append((port, name_col, status, vlan, ips, mac, dns_name))

        headers = ["port", "Name", "Status", "vlan", "IPs", "MACs", "DNS name"]
        print(self._build_table(headers, rows))

        print("\nPress any key to go back...")
        _get_key()

    @method_logger
    def switch_managments(self):
        self.ter_cls()
        switches = self.db.get_switches_list()
        sorted_data = sorted(switches, key=lambda x: int(x[1].split('.')[-1]))

        if not sorted_data:
            print("No switches found.")
            _get_key()
            return

        page_size = 40
        page = 0
        total_pages = (len(sorted_data) + page_size - 1) // page_size

        while True:
            start = page * page_size
            end = start + page_size
            current = sorted_data[start:end]

            self.ter_cls()
            print("\"Enter\": next page. \"Esc\": before page. \"e\": exit")
            print("\"Number\": open switch menu\n")
            for i, item in enumerate(current, start=start + 1):
                ip = item[1]
                con = self.sw_con.get(ip)
                if con:
                    created = con.get('created')
                    used = con.get('used')
                else:
                    created = None
                    used = None
                print(
                    f"{i:<2}. {ip:<15} : {item[0]:<30} | create: {str(created):<19} | used: {str(used):<19}")

            print(f"\n--- Page {page + 1}/{total_pages} ---")

            key = _get_key()

            if key == 'e':
                break
            elif key == 'enter':
                if page < total_pages - 1:
                    page += 1
                else:
                    print("This is last page")
                    _get_key()
            elif key == 'esc':
                if page > 0:
                    page -= 1
                else:
                    print("This is first page")
                    _get_key()
            elif key and key.isdigit():
                num_str = key
                while True:
                    nxt = _get_key()
                    if nxt and nxt.isdigit():
                        num_str += nxt
                    elif nxt == 'enter':
                        break
                    else:
                        num_str = None
                        break

                if num_str:
                    idx = int(num_str) - 1
                    if 0 <= idx < len(sorted_data):
                        self._switch_detail_menu(sorted_data[idx])
                    else:
                        print("Invalid switch number")
                        _get_key()
            else:
                print("Invalid key. Use Enter, Esc, e or a number.")
                _get_key()
