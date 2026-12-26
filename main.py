import sys
import traceback


def _show_error_and_wait(exc_type, exc, tb):
    traceback.print_exception(exc_type, exc, tb)
    print("\nPress any key to exit...")
    try:
        import msvcrt
        msvcrt.getch()
    except ImportError:
        input()
    sys.exit(1)


sys.excepthook = _show_error_and_wait

import time
import threading
import os
import ctypes
from datetime import datetime
from PeriodicWorker import PeriodicWorker
from core import Core
from database import Database
from config import Config
import logging

from prompt_toolkit import Application
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.styles import Style


logging.getLogger("paramiko").setLevel(logging.CRITICAL)
logging.getLogger("netmiko").setLevel(logging.CRITICAL)


ctypes.windll.kernel32.SetConsoleTitleW("CiscoApp vG244-2612")

os.system("")


startup_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

app_state = {"last_worker_run": startup_time, "worker_status": "Waiting"}

state_lock = threading.Lock()
state_changed = threading.Event()


def get_worker_state():
    with state_lock:
        return (app_state["last_worker_run"], app_state["worker_status"])


def run_switch_ips_worker():
    with state_lock:
        app_state["worker_status"] = "Running"
    state_changed.set()

    try:
        cr.switch_ips_worker()

    except Exception as error:
        with state_lock:
            app_state["worker_status"] = f"Error: {error}"
        state_changed.set()

    else:
        with state_lock:
            app_state["last_worker_run"] = datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S")
            app_state["worker_status"] = "Completed"
        state_changed.set()


def clear_console():
    os.system("cls")


def get_menu_input():
    clear_console()
    MENU_ITEMS = cr.MENU_ITEMS
    last_worker_run, worker_status = get_worker_state()

    if hasattr(cr, "show_menu_header"):
        header = cr.show_menu_header(
            last_worker_run=last_worker_run,
            worker_status=worker_status
        )
    else:
        menu_text = cr.show_menu(
            last_worker_run=last_worker_run,
            worker_status=worker_status
        )
        option_keys = set("0123456789scr")
        header_lines = []
        for line in menu_text.splitlines():
            stripped = line.strip()
            is_option_line = (
                len(stripped) >= 2
                and stripped[0].lower() in option_keys
                and stripped[1] in "-)"
            )
            is_prompt_line = stripped.lower().startswith("please insert option")
            if is_option_line or is_prompt_line:
                break
            header_lines.append(line)
        header = "\n".join(header_lines).rstrip()

    selected_index = 0
    result = {"key": None}

    kb = KeyBindings()

    @kb.add("up")
    def _up(event):
        nonlocal selected_index
        if selected_index > 0:
            selected_index -= 1
        else:
            selected_index = len(MENU_ITEMS) - 1
        event.app.invalidate()

    @kb.add("down")
    def _down(event):
        nonlocal selected_index
        if selected_index < len(MENU_ITEMS) - 1:
            selected_index += 1
        else:
            selected_index = 0
        event.app.invalidate()

    @kb.add("enter")
    def _enter(event):
        result["key"] = MENU_ITEMS[selected_index][0]
        event.app.exit()

    @kb.add("c-c")
    @kb.add("escape")
    def _cancel(event):
        result["key"] = "e"
        event.app.exit()

    def get_text():
        parts = []

        last_worker_run, worker_status = get_worker_state()
        header = cr.show_menu_header(
            last_worker_run=last_worker_run,
            worker_status=worker_status
        )
        header_parts = header.splitlines()

        if header_parts:
            for line in header_parts[:-1]:
                if "Running" in line:
                    before, after = line.split("Running", 1)
                    parts.append(("class:status", before))
                    parts.append(("class:running", "Running"))
                    parts.append(("class:status", after + "\n"))
                elif "Completed" in line:
                    before, after = line.split("Completed", 1)
                    parts.append(("class:status", before))
                    parts.append(("class:completed", "Completed"))
                    parts.append(("class:status", after + "\n"))
                else:
                    parts.append(("class:status", line + "\n"))
            parts.append(("class:header", header_parts[-1] + "  "))
            parts.append(
                ("class:hint", "(Use ↑/↓ to scroll, Enter to select)\n"))

        for i, (_, label) in enumerate(MENU_ITEMS):
            if i == selected_index:
                parts.append(("class:pointer", " * "))
                parts.append(("class:selected", label + "\n"))
            else:
                parts.append(("class:normal", "   " + label + "\n"))

        return parts

    style = Style.from_dict({
        "highlight": "",
        "status": "",
        "header": "fg:#92D050 bold",
        "hint": "fg:#808080",
        "pointer": "fg:#00CED1 bold",
        "selected": "fg:#00CED1 bold bg:default noreverse",
        "normal": "",
        "running": "fg:#FFA500 bold",
        "completed": "fg:#008000 bold",
    })

    class NoCursorControl(FormattedTextControl):
        def get_cursor_position(self):
            return None

    control = NoCursorControl(get_text, focusable=False)
    window = Window(
        content=control,
        wrap_lines=False,
        always_hide_cursor=True,
        dont_extend_height=True,
    )

    layout = Layout(window)

    app = Application(
        layout=layout,
        key_bindings=kb,
        style=style,
        full_screen=False,
        mouse_support=False,
        erase_when_done=False,
    )

    def refresh_status():
        while True:
            state_changed.wait()
            state_changed.clear()
            app.invalidate()

    threading.Thread(
        target=refresh_status,
        daemon=True
    ).start()

    app.run()

    return result["key"] if result["key"] is not None else "e"


cf = Config()
db = Database()
cr = Core()

interval_row = db.get_app_variables()
switch_ips_worker_interval = interval_row[2] if interval_row else "240"

def sort_menu_by_usage():
    usage = db.get_menu_usage()
    exit_items = [item for item in cr.MENU_ITEMS if item[0] == "e"]
    other_items = [item for item in cr.MENU_ITEMS if item[0] != "e"]
    other_items.sort(key=lambda item: -usage.get(item[0], 0))
    cr.MENU_ITEMS = other_items + exit_items


db.init_menu_sorting([key for key, _ in cr.MENU_ITEMS])
sort_menu_by_usage()

cr.show_banner()

time.sleep(2)
try:
    db.set_dict_admin_data()
    db.set_dict_ipsubnet_data()
    cr.set_call_dns()
    cr.scan_network()
except Exception as e:
    print(e)


ip_refresh_worker = PeriodicWorker(
    task=run_switch_ips_worker,
    interval=int(switch_ips_worker_interval),
    run_immediately=True
)

ip_refresh_worker.start()


def interval_watcher():
    while True:
        if Config.interval_changed_flag:
            Config.interval_changed_flag = False
            new_interval = db.get_app_variables()[1]
            ip_refresh_worker.set_interval(int(new_interval))
        time.sleep(0.5)


interval_watcher_thread = threading.Thread(
    target=interval_watcher,
    daemon=True,
    name="IntervalWatcherThread"
)
interval_watcher_thread.start()


while True:
    try:
        switch = get_menu_input()
        switch = switch.lower()
        if switch != "e":
            db.increment_menu_usage(switch)

        match switch:
            case "0":
                cr.app_settings_handler()

            case "1":
                cr.case_ip_scanner()

            case "2":
                cr.case_switch_scan()

            case "3":
                cr.switch_managments()

            case "4":
                cr.case_switch_link()

            case "5":
                cr.case_switch_ips()

            case "6":
                cr.case_switch_ips(dns_mode=True)

            case "7":
                cr.case_config_manager()

            case "8":
                cr.case_access_list_manager()

            case "9":
                cr.coreGetSwitchesBackup()

            case "s":
                cr.coreSearchSwitchesIPsDatabase()

            case "c":
                cr.coreCreateExportCsvFile()

            case "r":
                cr.coreRunSqlQuery()

            case "e":
                cr.ter_cls()
                break

            case _:
                continue

    except KeyboardInterrupt:
        cr.ter_cls()
        break
