"""Campus Connect V2 - Dark campus issue management application.

Install: pip install customtkinter pillow
Run:    python campus_connect_v2.py

The application upgrades the existing campus_connect_v2.db in place. Back up the
DB before first launch if it contains important production data.
"""
from __future__ import annotations

import hashlib
import shutil
import sqlite3
import uuid
from datetime import datetime, timedelta
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR / "campus_connect_v2.db"
UPLOAD_DIR = APP_DIR / "campus_uploads"
PROFILE_DIR = UPLOAD_DIR / "profiles"
ISSUE_DIR = UPLOAD_DIR / "issues"
for folder in (UPLOAD_DIR, PROFILE_DIR, ISSUE_DIR):
    folder.mkdir(parents=True, exist_ok=True)

# Palette
BG = "#F2F6FC"
SIDEBAR = "#172F50"
SURFACE = "#FFFFFF"
SURFACE_2 = "#F5F8FD"
SURFACE_3 = "#E7EEF8"
BLUE = "#287BFF"
BLUE_HOVER = "#1767E8"
BLUE_SOFT = "#DCEAFF"
TEXT = "#172B4D"
MUTED = "#64748B"
BORDER = "#D9E3F0"
GREEN = "#16845D"
AMBER = "#A96A00"
RED = "#C44555"
PURPLE = "#7454C7"
FONT = "Aptos"

ROLES = ("Student", "Faculty", "Staff", "Technician", "Admin")
CATEGORIES = (
    "Electricity", "Plumbing", "Carpentry", "Painting", "Furniture",
    "Wi-Fi / Internet", "Projector", "Mess Problems", "Cleanliness",
    "Staff-related Issues", "Laundry", "Lost and Found", "Student Welfare", "Other"
)
LOCATIONS = ("Hostel", "Mess", "Academic Block", "Library", "Laboratory", "Campus", "Other")
STATUSES = ("Pending", "Assigned", "In Progress", "Resolved", "Escalated")
EXPECTED = ("Within 24 hours", "Within 2 days", "Within 3 days", "Within 1 week")


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def password_hash(password: str) -> str:
    # SHA-256 is retained for compatibility with the original database.
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def department(category: str) -> str:
    mapping = {
        "Electricity": "Electrical Department", "Plumbing": "Maintenance Department",
        "Carpentry": "Carpentry Department", "Painting": "Painting Department",
        "Furniture": "Maintenance Department", "Wi-Fi / Internet": "IT Department",
        "Projector": "IT Department", "Mess Problems": "Mess Management",
        "Cleanliness": "Housekeeping Department", "Staff-related Issues": "Administration",
        "Laundry": "Laundry Department", "Lost and Found": "Security Department",
        "Student Welfare": "Student Welfare Department", "Other": "General Administration",
    }
    return mapping.get(category, "General Administration")

def detect_priority(category, description):
    text = (category + " " + description).lower()

    urgent_keywords = [
        "fire", "smoke", "sparks", "electric shock",
        "exposed wire", "short circuit", "flooding",
        "major leakage", "gas leak", "emergency",
        "life threatening", "ceiling collapse"
    ]

    high_keywords = [
        "electricity failure", "power cut", "water leakage",
        "no water", "wifi not working", "internet down",
        "severe", "overflow", "unhygienic", "broken pipe"
    ]

    low_keywords = [
        "minor", "small scratch", "cosmetic",
        "paint touch up", "decoration"
    ]

    if any(word in text for word in urgent_keywords):
        return "Urgent"

    elif any(word in text for word in high_keywords):
        return "High"

    elif any(word in text for word in low_keywords):
        return "Low"

    return "Normal"

def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def database() -> None:
    """Create tables and add missing columns without deleting existing records."""
    with connect() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT, username TEXT UNIQUE, password TEXT, role TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT, category TEXT, description TEXT, location TEXT,
            department TEXT, expected TEXT, status TEXT, created TEXT, updated TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER,
            action TEXT, action_time TEXT)""")

        # Additive migrations: old columns and rows are preserved.
        additions = {
            "users": {
                "phone": "TEXT DEFAULT ''", "email": "TEXT DEFAULT ''",
                "student_id": "TEXT DEFAULT ''",
                "course": "TEXT DEFAULT ''", "staff_id": "TEXT DEFAULT ''",
                "designation": "TEXT DEFAULT ''", "profile_image": "TEXT DEFAULT ''",
            },
            "tickets": {
                "issue_image": "TEXT DEFAULT ''", "assigned_to": "TEXT DEFAULT ''",
                "resolution_notes": "TEXT DEFAULT ''", "resolved_at": "TEXT DEFAULT ''",
                "priority": "TEXT DEFAULT 'Normal'", "hostel_block": "TEXT DEFAULT ''",
                "room_number": "TEXT DEFAULT ''", "due_at": "TEXT DEFAULT ''",
                "recurring_key": "TEXT DEFAULT ''", "is_recurring": "INTEGER DEFAULT 0",
            },
        }
        for table, columns in additions.items():
            existing = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            for column, definition in columns.items():
                if column not in existing:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

        con.execute("CREATE INDEX IF NOT EXISTS idx_tickets_username ON tickets(username)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_history_ticket ON history(ticket_id)")
        legacy = con.execute("SELECT id,created,expected,due_at FROM tickets WHERE due_at='' OR due_at IS NULL").fetchall()
        for item in legacy:
            try:
                base = datetime.strptime(item["created"], "%Y-%m-%d %H:%M:%S")
                expected = (item["expected"] or "Within 24 hours").lower()
                hours = 24 if "24" in expected else 48 if "2 days" in expected else 72 if "3 days" in expected else 168
                due = (base + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
                con.execute("UPDATE tickets SET due_at=? WHERE id=?", (due, item["id"]))
            except (TypeError, ValueError):
                pass
        repeated = con.execute("""SELECT category,location,COUNT(*) n FROM tickets
            WHERE created>=datetime('now','localtime','-30 days')
            GROUP BY lower(category),lower(location) HAVING COUNT(*)>=3""").fetchall()
        for group in repeated:
            key = f"{group['category'].strip().lower()}|{group['location'].strip().lower()}"
            con.execute("UPDATE tickets SET is_recurring=1,recurring_key=? WHERE lower(category)=lower(?) AND lower(location)=lower(?) AND created>=datetime('now','localtime','-30 days')",
                        (key, group['category'], group['location']))
        admin = con.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        if not admin:
            con.execute("INSERT INTO users(name,username,password,role) VALUES(?,?,?,?)",
                        ("Administrator", "admin", password_hash("admin123"), "Admin"))
        con.commit()


def add_history(ticket_id: int, action: str, cur: sqlite3.Cursor) -> None:
    cur.execute("INSERT INTO history(ticket_id,action,action_time) VALUES(?,?,?)",
                (ticket_id, action, now_text()))


def copy_image(source: str, target_dir: Path) -> str:
    if not source:
        return ""
    src = Path(source)
    if not src.exists():
        return ""
    suffix = src.suffix.lower() or ".png"
    target = target_dir / f"{uuid.uuid4().hex}{suffix}"
    shutil.copy2(src, target)
    return str(target)


class CampusConnect(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")
        self.title("Campus Connect | Campus Issue Management")
        self.geometry("1440x900")
        self.minsize(1120, 720)
        self.configure(fg_color=BG)
        self.user = None
        self.current_image = ""
        self.current_profile_image = ""
        self.selected_ticket_id = None
        self._image_refs = []
        self.show_login()

    # ---------- UI primitives ----------
    def clear(self):
        for child in self.winfo_children():
            child.destroy()
        self._image_refs.clear()

    def label(self, parent, text, size=13, color=TEXT, weight="normal", **kwargs):
        return ctk.CTkLabel(parent, text=text, font=(FONT, size, weight), text_color=color, **kwargs)

    def button(self, parent, text, command, kind="primary", **kwargs):
        styles = {
            "primary": (BLUE, "#FFFFFF", BLUE_HOVER),
            "secondary": (SURFACE_3, TEXT, SURFACE_2),
            "danger": ("#512631", "#FFDDE1", "#68303D"),
            "success": ("#124936", "#C8FFE9", "#176044"),
            "ghost": (SURFACE, MUTED, SURFACE_2),
        }
        fg, txt, hover = styles[kind]
        height = kwargs.pop("height", 39)
        return ctk.CTkButton(parent, text=text, command=command, fg_color=fg,
                             text_color=txt, hover_color=hover, corner_radius=11,
                             height=height, font=(FONT, 12, "bold"), **kwargs)

    def card(self, parent, **kwargs):
        return ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=17,
                            border_width=1, border_color=BORDER, **kwargs)

    def entry(self, parent, placeholder="", **kwargs):
        return ctk.CTkEntry(parent, placeholder_text=placeholder, height=42,
                            corner_radius=10, border_color=BORDER,
                            fg_color="#F7F9FD", text_color=TEXT,
                            placeholder_text_color="#667B9E", **kwargs)

    def option(self, parent, values, **kwargs):
        return ctk.CTkComboBox(parent, values=list(values), height=42,
                               corner_radius=10, border_color=BORDER,
                               fg_color="#F7F9FD", button_color=BLUE,
                               text_color=TEXT, dropdown_fg_color=SURFACE_2,
                               dropdown_text_color=TEXT, **kwargs)

    def scroll(self, parent, **kwargs):
        return ctk.CTkScrollableFrame(parent, fg_color="transparent",
                                      scrollbar_button_color=SURFACE_3, **kwargs)

    def image_widget(self, parent, path, size=(54, 54), fallback="👤", radius=18):
        if path and Path(path).exists():
            try:
                img = ctk.CTkImage(light_image=Image.open(path), dark_image=Image.open(path), size=size)
                self._image_refs.append(img)
                return ctk.CTkLabel(parent, text="", image=img, corner_radius=radius)
            except Exception:
                pass
        return ctk.CTkLabel(parent, text=fallback, width=size[0], height=size[1],
                            fg_color=SURFACE_3, corner_radius=radius,
                            font=(FONT, max(16, size[0] // 2)))

    def section_title(self, parent, title, subtitle=""):
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        self.label(wrap, title, 24, TEXT, "bold").pack(anchor="w")
        if subtitle:
            self.label(wrap, subtitle, 12, MUTED).pack(anchor="w", pady=(4, 0))
        return wrap

    def field(self, parent, title, widget):
        wrapper = ctk.CTkFrame(parent, fg_color="transparent")
        self.label(wrapper, title, 11, MUTED, "bold").pack(anchor="w", pady=(10, 6))
        widget.pack(fill="x")
        return wrapper

    # ---------- Authentication ----------
    def show_login(self):
        self.clear()
        outer = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        outer.pack(fill="both", expand=True, padx=34, pady=34)
        left = ctk.CTkFrame(outer, fg_color="#E8F0FC", corner_radius=24, width=520)
        left.pack(side="left", fill="both", padx=(0, 18))
        left.pack_propagate(False)
        self.label(left, "✦  CAMPUS CONNECT", 17, "#8DBBFF", "bold").pack(anchor="w", padx=46, pady=(58, 0))
        self.label(left, "One campus.\nOne connected\ncommunity.", 39, TEXT, "bold", justify="left").pack(anchor="w", padx=46, pady=(95, 20))
        self.label(left, "Report campus issues, follow every update,\nand help make the campus better.", 15, MUTED, justify="left").pack(anchor="w", padx=46)
        # Decorative blue glow panels
        glow = ctk.CTkFrame(left, fg_color="#DCEAFF", corner_radius=22, height=150)
        glow.pack(fill="x", padx=46, pady=(75, 0))
        glow.pack_propagate(False)
        self.label(glow, "REPORT   •   TRACK   •   RESOLVE", 13, "#A9CEFF", "bold").pack(expand=True)
        self.label(left, "CAMPUS OPERATIONS PLATFORM  ·  V2.0", 10, "#617A9F").pack(side="bottom", anchor="w", padx=46, pady=30)

        right = ctk.CTkFrame(outer, fg_color=SURFACE, corner_radius=24, border_width=1, border_color=BORDER)
        right.pack(side="left", fill="both", expand=True)
        panel = ctk.CTkFrame(right, fg_color="transparent", width=390)
        panel.place(relx=.5, rely=.5, anchor="center")
        self.label(panel, "Welcome back", 29, TEXT, "bold").pack(anchor="w")
        self.label(panel, "Sign in to your Campus Connect account", 12, MUTED).pack(anchor="w", pady=(7, 28))
        self.label(panel, "USERNAME", 10, MUTED, "bold").pack(anchor="w", pady=(0, 7))
        self.login_user = self.entry(panel, "Enter your username", width=390)
        self.login_user.pack(fill="x", pady=(0, 17))
        self.label(panel, "PASSWORD", 10, MUTED, "bold").pack(anchor="w", pady=(0, 7))
        self.login_pass = self.entry(panel, "Enter your password", show="•", width=390)
        self.login_pass.pack(fill="x", pady=(0, 22))
        self.button(panel, "Sign in  →", self.login, width=390).pack(fill="x")
        self.button(panel, "Create a student / faculty account", self.show_signup, "ghost", width=390).pack(fill="x", pady=(12, 0))
        self.label(panel, "Demo administrator: admin  /  admin123", 10, "#7186A8").pack(anchor="w", pady=(28, 0))
        self.login_pass.bind("<Return>", lambda _e: self.login())

    def show_signup(self):
        self.clear()
        panel = self.card(self)
        panel.pack(fill="both", expand=True, padx=150, pady=45)
        self.label(panel, "Create your account", 27, TEXT, "bold").pack(anchor="w", padx=38, pady=(32, 5))
        self.label(panel, "Self-registration is available for students and faculty. Staff and technicians are added by an administrator.", 12, MUTED, wraplength=760).pack(anchor="w", padx=38, pady=(0, 20))
        form = ctk.CTkFrame(panel, fg_color="transparent")
        form.pack(fill="x", padx=38)
        self.reg_name = self.entry(form, "Full name")
        self.field(form, "FULL NAME", self.reg_name).pack(fill="x")
        self.reg_username = self.entry(form, "Choose a username")
        self.field(form, "USERNAME", self.reg_username).pack(fill="x")
        self.reg_password = self.entry(form, "At least 6 characters", show="•")
        self.field(form, "PASSWORD", self.reg_password).pack(fill="x")
        self.reg_email = self.entry(form, "Email address (optional)")
        self.field(form, "EMAIL", self.reg_email).pack(fill="x")
        self.reg_role = self.option(form, ("Student", "Faculty"))
        self.reg_role.set("Student")
        self.field(form, "ACCOUNT TYPE", self.reg_role).pack(fill="x")
        actions = ctk.CTkFrame(panel, fg_color="transparent")
        actions.pack(fill="x", padx=38, pady=25)
        self.button(actions, "Create account", self.register).pack(side="left")
        self.button(actions, "Back to sign in", self.show_login, "ghost").pack(side="left", padx=10)

    def login(self):
        username, password = self.login_user.get().strip(), self.login_pass.get()
        if not username or not password:
            messagebox.showwarning("Sign in", "Enter both username and password.")
            return
        with connect() as con:
            row = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not row or row["password"] != password_hash(password):
            messagebox.showerror("Sign in failed", "The username or password is incorrect.")
            return
        self.user = dict(row)
        self.check_escalations()
        self.show_dashboard()

    def register(self):
        name, username, password = self.reg_name.get().strip(), self.reg_username.get().strip(), self.reg_password.get()
        if not name or not username or not password:
            messagebox.showwarning("Registration", "Name, username and password are required.")
            return
        if len(password) < 6:
            messagebox.showwarning("Registration", "Password must contain at least 6 characters.")
            return
        try:
            with connect() as con:
                con.execute("INSERT INTO users(name,username,password,role,email) VALUES(?,?,?,?,?)",
                            (name, username, password_hash(password), self.reg_role.get(), self.reg_email.get().strip()))
            messagebox.showinfo("Account created", "Your account is ready. Sign in to continue.")
            self.show_login()
        except sqlite3.IntegrityError:
            messagebox.showerror("Registration", "That username is already taken.")

    # ---------- Shared shell / navigation ----------
    def shell(self, title, active="Dashboard"):
        self.clear()
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        sidebar = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, width=245)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        brand = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand.pack(fill="x", padx=22, pady=(28, 25))
        self.label(brand, "✦  CAMPUS", 18, TEXT, "bold").pack(anchor="w")
        self.label(brand, "       CONNECT", 14, "#6FA8FF", "bold").pack(anchor="w")
        self.label(sidebar, "WORKSPACE", 10, "#657B9D", "bold").pack(anchor="w", padx=24, pady=(4, 10))
        items = [("▦", "Dashboard", self.show_dashboard), ("＋", "Raise an issue", self.raise_issue),
                 ("▤", "My issues", self.my_issues), ("◷", "Campus activity", self.hotspot),
                 ("▥", "Insights & accountability", self.analytics),
                 ("⌁", "Ticket timeline", self.timeline)]
        if self.user["role"] in ("Admin", "Technician", "Staff"):
            items.insert(3, ("☷", "Manage issues", self.manage_issues))
        for icon, name, command in items:
            self.nav_button(sidebar, f"{icon}    {name}", command, name == active)
        spacer = ctk.CTkFrame(sidebar, fg_color="transparent")
        spacer.pack(fill="both", expand=True)
        self.nav_button(sidebar, "⚙    My profile", self.profile, active == "My profile")
        userbox = ctk.CTkFrame(sidebar, fg_color=SURFACE, corner_radius=14)
        userbox.pack(fill="x", padx=14, pady=16)
        self.image_widget(userbox, self.user.get("profile_image"), (38, 38)).pack(side="left", padx=10, pady=10)
        info = ctk.CTkFrame(userbox, fg_color="transparent")
        info.pack(side="left", fill="x", expand=True, pady=9)
        self.label(info, self.user["name"], 11, TEXT, "bold").pack(anchor="w")
        self.label(info, self.user["role"], 10, MUTED).pack(anchor="w")
        self.nav_button(sidebar, "↪    Sign out", self.logout, False, danger=True)

        main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)
        header = ctk.CTkFrame(main, fg_color=BG, corner_radius=0, height=76)
        header.grid(row=0, column=0, sticky="ew", padx=32, pady=(12, 0))
        header.grid_columnconfigure(0, weight=1)
        self.label(header, title, 21, TEXT, "bold").grid(row=0, column=0, sticky="w", pady=18)
        self.label(header, datetime.now().strftime("%A, %d %B %Y"), 11, MUTED).grid(row=0, column=1, sticky="e", padx=8)
        content = self.scroll(main)
        content.grid(row=1, column=0, sticky="nsew", padx=30, pady=(8, 25))
        return content

    def nav_button(self, parent, text, command, active=False, danger=False):
        fg = BLUE_SOFT if active else SIDEBAR
        color = "#FFFFFF" if active else (RED if danger else MUTED)
        ctk.CTkButton(parent, text=text, command=command, anchor="w", height=43,
                      corner_radius=10, fg_color=fg, hover_color=SURFACE_2,
                      text_color=color, font=(FONT, 12, "bold" if active else "normal"),
                      ).pack(fill="x", padx=13, pady=3)

    def logout(self):
        self.user = None
        self.show_login()

    # ---------- Dashboard ----------
    def visible_filter(self):
        if self.user["role"] == "Admin":
            return "", ()
        if self.user["role"] in ("Technician", "Staff"):
            return "", ()
        return " WHERE username=?", (self.user["username"],)

    def get_ticket_counts(self):
        where, args = self.visible_filter()
        with connect() as con:
            rows = con.execute(f"SELECT status,COUNT(*) n FROM tickets{where} GROUP BY status", args).fetchall()
        counts = {r["status"]: r["n"] for r in rows}
        return counts

    def show_dashboard(self):
        content = self.shell("Dashboard", "Dashboard")
        counts = self.get_ticket_counts()
        total = sum(counts.values())
        self.label(content, f"Good to see you, {self.user['name'].split()[0]} 👋", 25, TEXT, "bold").pack(anchor="w", pady=(12, 3))
        self.label(content, "Here's the latest picture of campus issue resolution.", 12, MUTED).pack(anchor="w", pady=(0, 20))
        stats = ctk.CTkFrame(content, fg_color="transparent")
        stats.pack(fill="x", pady=(0, 18))
        for col in range(4):
            stats.grid_columnconfigure(col, weight=1, uniform="stat")
        cards = [("Total issues", total, BLUE, "▤"), ("Pending", counts.get("Pending", 0), AMBER, "◷"),
                 ("In progress", counts.get("In Progress", 0) + counts.get("Assigned", 0), PURPLE, "↗"),
                 ("Resolved", counts.get("Resolved", 0), GREEN, "✓")]
        for i, (name, value, color, icon) in enumerate(cards):
            box = self.card(stats)
            box.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 9, 0), pady=3)
            self.label(box, icon, 19, color, "bold").pack(anchor="w", padx=17, pady=(15, 5))
            self.label(box, str(value), 29, TEXT, "bold").pack(anchor="w", padx=17)
            self.label(box, name, 11, MUTED).pack(anchor="w", padx=17, pady=(0, 15))
        body = ctk.CTkFrame(content, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=7)
        body.grid_columnconfigure(1, weight=4)
        recent = self.card(body)
        recent.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.label(recent, "Recent issues", 16, TEXT, "bold").pack(anchor="w", padx=18, pady=(17, 4))
        self.label(recent, "Latest reports and their current status", 11, MUTED).pack(anchor="w", padx=18, pady=(0, 12))
        where, args = self.visible_filter()
        with connect() as con:
            rows = con.execute(f"""SELECT t.*,u.name reporter FROM tickets t
                LEFT JOIN users u ON u.username=t.username{where.replace(' WHERE ', ' WHERE t.')}
                ORDER BY t.id DESC LIMIT 7""", args).fetchall()
        if not rows:
            self.empty_state(recent, "No issues yet", "When someone reports an issue, it will appear here.")
        else:
            for row in rows:
                self.ticket_row(recent, row, compact=True)
        side = ctk.CTkFrame(body, fg_color="transparent")
        side.grid(row=0, column=1, sticky="nsew")
        quick = self.card(side)
        quick.pack(fill="x", pady=(0, 12))
        self.label(quick, "Quick actions", 15, TEXT, "bold").pack(anchor="w", padx=17, pady=(16, 12))
        self.button(quick, "＋  Report a new issue", self.raise_issue).pack(fill="x", padx=15, pady=4)
        self.button(quick, "▤  View my issues", self.my_issues, "secondary").pack(fill="x", padx=15, pady=(4, 15))
        note = self.card(side)
        note.pack(fill="both", expand=True)
        self.label(note, "Campus Connect", 15, TEXT, "bold").pack(anchor="w", padx=17, pady=(17, 8))
        self.label(note, "A shared space to report, assign, track and resolve campus maintenance and service issues.", 12, MUTED, wraplength=270, justify="left").pack(anchor="w", padx=17)
        self.label(note, "TIP  ·  Add a clear photo and exact location to help the right team resolve your issue faster.", 11, "#8EBBFF", wraplength=270, justify="left").pack(anchor="w", padx=17, pady=18)

    def status_badge(self, parent, status):
        colors = {"Pending": ("#493719", AMBER), "Assigned": ("#263C65", "#9FC4FF"),
                  "In Progress": ("#30265A", PURPLE), "Resolved": ("#124936", GREEN),
                  "Escalated": ("#512631", RED)}
        bg, fg = colors.get(status, (SURFACE_3, MUTED))
        return ctk.CTkLabel(parent, text=status.upper(), fg_color=bg, text_color=fg,
                            corner_radius=8, width=104, height=27, font=(FONT, 9, "bold"))

    def empty_state(self, parent, title, message):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="x", padx=20, pady=30)
        self.label(box, "◌", 30, "#58739C").pack()
        self.label(box, title, 14, TEXT, "bold").pack(pady=(5, 2))
        self.label(box, message, 11, MUTED, wraplength=400).pack()

    def ticket_row(self, parent, row, compact=False):
        item = ctk.CTkFrame(parent, fg_color="#F8FAFE", corner_radius=13, border_width=1, border_color=BORDER)
        item.pack(fill="x", padx=13, pady=5)
        item.grid_columnconfigure(1, weight=1)
        if row["issue_image"] and Path(row["issue_image"]).exists():
            thumb = self.image_widget(item, row["issue_image"], (62, 62), "▧", 12)
        else:
            thumb = ctk.CTkLabel(item, text="▧", width=62, height=62, fg_color=SURFACE_3, corner_radius=12, text_color="#83B5FF", font=(FONT, 22))
        thumb.grid(row=0, column=0, rowspan=2, padx=12, pady=11)
        info = ctk.CTkFrame(item, fg_color="transparent")
        info.grid(row=0, column=1, sticky="ew", pady=(12, 2))
        self.label(info, f"{row['category']}  ·  #{row['id']}", 12, TEXT, "bold").pack(anchor="w")
        due_text = row["due_at"] if "due_at" in row.keys() and row["due_at"] else "Deadline not set"
        recurring_text = "  ·  ⚑ RECURRING" if "is_recurring" in row.keys() and row["is_recurring"] else ""
        self.label(info, f"{row['location']}  ·  {row['created']}  ·  Due {due_text}{recurring_text}", 10, AMBER if "is_recurring" in row.keys() and row["is_recurring"] else MUTED).pack(anchor="w", pady=(3, 0))
        if not compact:
            self.label(info, f"Reported by {row['reporter'] if 'reporter' in row.keys() else row['username']}  ·  {row['department']}", 10, MUTED).pack(anchor="w", pady=(3, 0))
        badge = self.status_badge(item, row["status"])
        badge.grid(row=0, column=2, padx=12, pady=12, sticky="e")
        self.button(item, "Open", lambda tid=row["id"]: self.issue_details(tid), "ghost", width=72, height=30).grid(row=1, column=2, padx=12, pady=(0, 10), sticky="e")

    # ---------- Raise issue ----------
    def raise_issue(self):
        """Reference-inspired ticket form: clear labels, aligned controls and a visible submit action."""
        self.current_image = ""
        content = self.shell("Raise a ticket", "Raise an issue")
        self.label(content, "Raise New Ticket", 25, TEXT, "bold").pack(anchor="w", pady=(8, 3))
        self.label(content, "Complete the reporter details and tell us exactly where the issue is.", 12, MUTED).pack(anchor="w", pady=(0, 16))

        card = self.card(content)
        card.pack(fill="x", pady=(0, 18))
        self.label(card, "1. Reporter information", 16, TEXT, "bold").pack(anchor="w", padx=22, pady=(20, 3))
        self.label(card, "These details come from your profile. Update them under My Profile if anything is incorrect.", 10, MUTED).pack(anchor="w", padx=22, pady=(0, 12))
        identity = ctk.CTkFrame(card, fg_color=SURFACE_2, corner_radius=12)
        identity.pack(fill="x", padx=22, pady=(0, 18))
        identity.grid_columnconfigure((0, 1), weight=1)
        details = [
            ("FULL NAME", self.user.get("name") or "Not provided"),
            ("STUDENT / STAFF ID", self.user.get("student_id") or self.user.get("staff_id") or "Not provided"),
            ("COURSE / DEPARTMENT", self.user.get("course") or self.user.get("designation") or "Not provided"),
            ("PHONE NUMBER", self.user.get("phone") or "Not provided"),
            ("EMAIL ADDRESS", self.user.get("email") or "Not provided"),
            ("ACCOUNT TYPE", self.user.get("role") or "Campus user"),
        ]
        for i, (title, value) in enumerate(details):
            cell = ctk.CTkFrame(identity, fg_color="transparent")
            cell.grid(row=i // 2, column=i % 2, sticky="ew", padx=14, pady=8)
            self.label(cell, title, 9, MUTED, "bold").pack(anchor="w")
            self.label(cell, value, 12, TEXT, "bold").pack(anchor="w", pady=(3, 0))

        form_card = self.card(content)
        form_card.pack(fill="x", pady=(0, 18))
        self.label(form_card, "2. Issue details", 16, TEXT, "bold").pack(anchor="w", padx=22, pady=(20, 3))
        self.label(form_card, "Fields marked * are required. Choose the closest location and category.", 10, MUTED).pack(anchor="w", padx=22, pady=(0, 12))
        form = ctk.CTkFrame(form_card, fg_color="transparent")
        form.pack(fill="x", padx=22, pady=(0, 22))
        form.grid_columnconfigure(1, weight=1)

        def add_row(row, title, widget, hint=None):
            lab = self.label(form, title, 11, TEXT, "bold", anchor="w", width=190)
            lab.grid(row=row, column=0, sticky="nw", padx=(0, 18), pady=(9, 5))
            widget.grid(row=row, column=1, sticky="ew", pady=(3, 5))
            if hint:
                self.label(form, hint, 9, MUTED).grid(row=row + 1, column=1, sticky="w", pady=(0, 5))
            return row + (2 if hint else 1)

        r = 0
        self.category = self.option(form, CATEGORIES, state="readonly")
        self.category.set("Electricity")
        r = add_row(r, "ISSUE CATEGORY *", self.category)

        self.location = self.option(form, LOCATIONS, state="readonly")
        self.location.set("Hostel")
        r = add_row(r, "WHERE IS THE ISSUE? *", self.location)

        self.hostel_fields = ctk.CTkFrame(form, fg_color="transparent")
        self.hostel_fields.grid(row=r, column=1, sticky="ew", pady=4)
        self.hostel_fields.grid_columnconfigure((0, 1), weight=1)
        self.block = self.option(self.hostel_fields, ("Block A", "Block B", "Block C", "Block D", "Other"), state="readonly")
        self.block.set("Block A")
        self.room = self.entry(self.hostel_fields, "Enter room number")
        self.block.grid(row=0, column=0, sticky="ew", padx=(0, 7))
        self.room.grid(row=0, column=1, sticky="ew", padx=(7, 0))
        self.hostel_fields_label = self.label(form, "HOSTEL BLOCK *                                      ROOM NUMBER *", 9, MUTED)
        self.hostel_fields_label.grid(row=r + 1, column=1, sticky="w", pady=(0, 6))
        r += 2

        self.other_location = self.entry(form, "Building, floor, room or exact campus area")
        self.other_location_label = self.label(form, "SPECIFIC BUILDING / FLOOR / AREA *", 10, TEXT, "bold", anchor="w", width=190)
        self.other_location_label.grid(row=r, column=0, sticky="nw", padx=(0, 18), pady=(9, 5))
        self.other_location.grid(row=r, column=1, sticky="ew", pady=(3, 5))
        r += 1

        self.description = ctk.CTkTextbox(form, height=125, corner_radius=10, border_width=1,
            border_color=BORDER, fg_color="#F7F9FD", text_color=TEXT, font=(FONT, 12))
        r = add_row(r, "ISSUE DESCRIPTION *", self.description, "Explain what happened, how often it occurs and anything the resolver should know.")

        self.expected = self.option(form, EXPECTED, state="readonly")
        self.expected.set("Within 24 hours")
        r = add_row(r, "EXPECTED RESOLUTION *", self.expected)
        self.priority_label = self.label(
          form,
            "Priority will be detected automatically",
            12,
            BLUE,
            "bold"
        )

        r - add_row(r,"AUTOMATIC PRIORITY",
        self.priority_label)
        
        image_panel = ctk.CTkFrame(form, fg_color=SURFACE_2, corner_radius=12, border_width=1, border_color=BORDER)
        image_panel.grid(row=r, column=0, columnspan=2, sticky="ew", pady=(13, 8))
        image_panel.grid_columnconfigure(0, weight=1)
        image_info = ctk.CTkFrame(image_panel, fg_color="transparent")
        image_info.grid(row=0, column=0, sticky="w", padx=14, pady=12)
        self.label(image_info, "ATTACH ISSUE PHOTOGRAPH (OPTIONAL)", 10, TEXT, "bold").pack(anchor="w")
        self.issue_image_label = self.label(image_info, "No photo selected", 10, MUTED)
        self.issue_image_label.pack(anchor="w", pady=(3, 0))
        self.button(image_panel, "＋  Choose photo", self.choose_issue_image, "secondary").grid(row=0, column=1, padx=14, pady=12)
        r += 1

        actions = ctk.CTkFrame(form, fg_color="transparent")
        actions.grid(row=r, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        self.button(actions, "Submit Ticket  →", self.submit_issue, width=220, height=46).pack(side="left")
        self.label(actions, "Your ticket ID and tracking timeline will appear after submission.", 10, MUTED).pack(side="left", padx=14)

        self.location.configure(command=self.toggle_hostel_fields)
        self.toggle_hostel_fields(self.location.get())

    def toggle_hostel_fields(self, _value=None):
        if not hasattr(self, "hostel_fields"):
            return
        if self.location.get() == "Hostel":
            self.hostel_fields.grid()
            self.hostel_fields_label.grid()
            self.other_location.grid_remove()
            self.other_location_label.grid_remove()
        else:
            self.hostel_fields.grid_remove()
            self.hostel_fields_label.grid_remove()
            self.other_location.grid()
            self.other_location_label.grid()

    def choose_issue_image(self):
        path = filedialog.askopenfilename(filetypes=[("Images", "*.png *.jpg *.jpeg *.webp")])
        if path:
            self.current_image = path
            self.issue_image_label.configure(text=Path(path).name, text_color=BLUE)

    def submit_issue(self):
        description = self.description.get("1.0", "end").strip()
        location_type = self.location.get()
        if not self.category.get().strip():
            messagebox.showwarning("Issue category", "Please select an issue category.")
            return
        if len(description) < 5:
            messagebox.showwarning("Issue details", "Please describe the issue in at least five characters.")
            return
        if location_type == "Hostel":
            if not self.room.get().strip():
                messagebox.showwarning("Location", "Enter the hostel room number.")
                return
            location = f"Hostel - {self.block.get()} - Room {self.room.get().strip()}"
            block, room = self.block.get(), self.room.get().strip()
        else:
            exact_area = self.other_location.get().strip()
            if not exact_area:
                messagebox.showwarning("Specific location", "Please enter the building, floor or exact area.")
                return
            location = f"{location_type} - {exact_area}"
            block, room = "", ""
        category = self.category.get()

        # Automatically detect complaint priority
        priority = detect_priority(category, description)
        image_path = copy_image(self.current_image, ISSUE_DIR) if self.current_image else ""
        stamp_dt = datetime.now()
        stamp = stamp_dt.strftime("%Y-%m-%d %H:%M:%S")
        expected_value = self.expected.get()
        expected_lower = expected_value.lower()
        hours = 24 if "24" in expected_lower else 48 if "2 days" in expected_lower else 72 if "3 days" in expected_lower else 168
        due_at = (stamp_dt + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        recurring_key = f"{category.strip().lower()}|{location.strip().lower()}"
        with connect() as con:
            prior = con.execute("""SELECT COUNT(*) n FROM tickets WHERE lower(category)=lower(?)
                AND lower(location)=lower(?) AND created >= ?""",
                (category, location, (stamp_dt - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S"))).fetchone()["n"]
            is_recurring = 1 if prior >= 2 else 0
            cur = con.cursor()
            cur.execute("""INSERT INTO tickets(username,category,description,location,department,expected,status,created,updated,
                issue_image,priority,hostel_block,room_number,due_at,recurring_key,is_recurring)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (self.user["username"], category, description, location, department(category), expected_value,
                 "Pending", stamp, stamp, image_path, priority, block, room, due_at, recurring_key, is_recurring))
            tid = cur.lastrowid
            add_history(tid, "Issue submitted - Pending", cur)
            if is_recurring:
                add_history(tid, "Recurring issue flagged: 3 or more reports for this category/location within 30 days", cur)
        self.current_image = ""
        messagebox.showinfo(
                "Issue submitted",
    f"Your issue has been registered.\n"
    f"Ticket ID: #{tid}\n"
    f"Department: {department(category)}\n"
    f"Automatic Priority: {priority}"
)

    # ---------- Issue lists / details / assignment ----------
    def my_issues(self):
        content = self.shell("My issues", "My issues")
        self.label(content, "Your reported issues", 22, TEXT, "bold").pack(anchor="w", pady=(8, 4))
        self.label(content, "Track status, assignment and resolution updates.", 11, MUTED).pack(anchor="w", pady=(0, 14))
        with connect() as con:
            rows = con.execute("SELECT t.*,u.name reporter FROM tickets t LEFT JOIN users u ON u.username=t.username WHERE t.username=? ORDER BY t.id DESC", (self.user["username"],)).fetchall()
        if not rows:
            self.empty_state(content, "Nothing reported yet", "Use Raise an issue to submit your first campus report.")
        for row in rows:
            self.ticket_row(content, row)

    def all_tickets(self):
        role = self.user["role"]
        with connect() as con:
            if role == "Technician":
                return con.execute("""SELECT t.*,u.name reporter FROM tickets t LEFT JOIN users u ON u.username=t.username
                    WHERE t.assigned_to=? OR t.assigned_to='' ORDER BY t.id DESC""", (self.user["username"],)).fetchall()
            return con.execute("SELECT t.*,u.name reporter FROM tickets t LEFT JOIN users u ON u.username=t.username ORDER BY t.id DESC").fetchall()

    def manage_issues(self):
        if self.user["role"] not in ("Admin", "Technician", "Staff"):
            messagebox.showerror("Access denied", "You do not have permission to manage issues.")
            return
        content = self.shell("Manage issues", "Manage issues")
        top = ctk.CTkFrame(content, fg_color="transparent")
        top.pack(fill="x", pady=(8, 14))
        self.label(top, "Issue operations", 22, TEXT, "bold").pack(side="left")
        rows = self.all_tickets()
        self.label(top, f"{len(rows)} total records", 11, MUTED).pack(side="right")
        if not rows:
            self.empty_state(content, "No issues to manage", "New reports will appear here.")
        for row in rows:
            self.ticket_row(content, row)

    def issue_details(self, ticket_id):
        with connect() as con:
            row = con.execute("""SELECT t.*,u.name reporter,u.role reporter_role,u.course reporter_course,
                u.phone reporter_phone,u.profile_image reporter_image FROM tickets t
                LEFT JOIN users u ON u.username=t.username WHERE t.id=?""", (ticket_id,)).fetchone()
            if not row:
                messagebox.showerror("Not found", "This ticket no longer exists.")
                return
            technician = con.execute("SELECT * FROM users WHERE username=?", (row["assigned_to"],)).fetchone() if row["assigned_to"] else None
            history = con.execute("SELECT action,action_time FROM history WHERE ticket_id=? ORDER BY id", (ticket_id,)).fetchall()
        content = self.shell(f"Issue #{ticket_id}", "My issues" if row["username"] == self.user["username"] else "Manage issues")
        hero = self.card(content)
        hero.pack(fill="x", pady=(8, 12))
        head = ctk.CTkFrame(hero, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(18, 8))
        self.label(head, f"{row['category']}  ·  ISSUE #{ticket_id}", 20, TEXT, "bold").pack(side="left")
        self.status_badge(head, row["status"]).pack(side="right")
        self.label(hero, row["location"], 12, MUTED).pack(anchor="w", padx=20, pady=(0, 15))
        if row["issue_image"] and Path(row["issue_image"]).exists():
            try:
                img = ctk.CTkImage(light_image=Image.open(row["issue_image"]), dark_image=Image.open(row["issue_image"]), size=(560, 270))
                self._image_refs.append(img)
                ctk.CTkLabel(hero, text="", image=img, corner_radius=13).pack(anchor="w", padx=20, pady=(0, 15))
            except Exception:
                pass
        self.label(hero, row["description"], 13, TEXT, wraplength=850, justify="left").pack(anchor="w", padx=20, pady=(0, 10))
        due_value = row["due_at"] if "due_at" in row.keys() and row["due_at"] else "Not set"
        self.label(hero, f"Reported: {row['created']}    •    Deadline: {due_value}", 11, AMBER).pack(anchor="w", padx=20, pady=(0, 8))
        if "is_recurring" in row.keys() and row["is_recurring"]:
            ctk.CTkLabel(hero, text="⚑  RECURRING ISSUE — repeated reports at this location", fg_color="#512631", text_color="#FFDDE1", corner_radius=8, height=28).pack(anchor="w", padx=20, pady=(0, 12))
        meta = ctk.CTkFrame(hero, fg_color="transparent")
        meta.pack(fill="x", padx=20, pady=(0, 18))
        self.label(meta, f"Department  {row['department']}     •     Priority  {row['priority']}     •     Expected  {row['expected']}", 11, MUTED).pack(anchor="w")
        people = ctk.CTkFrame(content, fg_color="transparent")
        people.pack(fill="x")
        people.grid_columnconfigure(0, weight=1)
        people.grid_columnconfigure(1, weight=1)
        reporter_card = self.card(people); reporter_card.grid(row=0, column=0, sticky="nsew", padx=(0, 7), pady=5)
        self.label(reporter_card, "REPORTED BY", 10, MUTED, "bold").pack(anchor="w", padx=16, pady=(14, 7))
        rline = ctk.CTkFrame(reporter_card, fg_color="transparent"); rline.pack(fill="x", padx=15, pady=(0, 14))
        self.image_widget(rline, row["reporter_image"], (48, 48)).pack(side="left", padx=(0, 10))
        rinfo = ctk.CTkFrame(rline, fg_color="transparent"); rinfo.pack(side="left", fill="x")
        self.label(rinfo, row["reporter"] or row["username"], 13, TEXT, "bold").pack(anchor="w")
        self.label(rinfo, f"{row['reporter_role'] or 'Campus user'}  ·  {row['reporter_course'] or 'Course not set'}", 10, MUTED).pack(anchor="w")
        self.label(rinfo, row["reporter_phone"] or "Contact not provided", 10, MUTED).pack(anchor="w")
        tech_card = self.card(people); tech_card.grid(row=0, column=1, sticky="nsew", padx=(7, 0), pady=5)
        self.label(tech_card, "ASSIGNED RESOLVER", 10, MUTED, "bold").pack(anchor="w", padx=16, pady=(14, 7))
        tline = ctk.CTkFrame(tech_card, fg_color="transparent"); tline.pack(fill="x", padx=15, pady=(0, 14))
        if technician:
            self.image_widget(tline, technician["profile_image"], (48, 48), "🛠").pack(side="left", padx=(0, 10))
            tinfo = ctk.CTkFrame(tline, fg_color="transparent"); tinfo.pack(side="left", fill="x")
            self.label(tinfo, technician["name"], 13, TEXT, "bold").pack(anchor="w")
            self.label(tinfo, f"{technician['designation'] or technician['role']}  ·  {department(row['category'])}", 10, MUTED).pack(anchor="w")
            self.label(tinfo, technician["phone"] or "Contact not provided", 10, MUTED).pack(anchor="w")
        else:
            self.label(tline, "Not assigned yet", 12, MUTED).pack(side="left", pady=12)
        # Controls are role-gated; students can view but cannot alter assignment/status.
        if self.user["role"] in ("Admin", "Staff", "Technician"):
            self.management_controls(content, row, technician)
        history_card = self.card(content); history_card.pack(fill="x", pady=(12, 5))
        self.label(history_card, "Activity timeline", 15, TEXT, "bold").pack(anchor="w", padx=17, pady=(15, 8))
        for action, stamp in history:
            line = ctk.CTkFrame(history_card, fg_color="transparent"); line.pack(fill="x", padx=17, pady=5)
            self.label(line, "●", 10, BLUE).pack(side="left", padx=(0, 9))
            self.label(line, action, 11, TEXT).pack(side="left")
            self.label(line, stamp, 10, MUTED).pack(side="right")

    def management_controls(self, parent, row, technician):
        panel = self.card(parent); panel.pack(fill="x", pady=(8, 4))
        self.label(panel, "Update issue", 15, TEXT, "bold").pack(anchor="w", padx=17, pady=(15, 8))
        controls = ctk.CTkFrame(panel, fg_color="transparent"); controls.pack(fill="x", padx=17, pady=(0, 14))
        controls.grid_columnconfigure(0, weight=1)
        controls.grid_columnconfigure(1, weight=1)
        controls.grid_columnconfigure(2, weight=1)
        with connect() as con:
            technicians = con.execute("SELECT username,name FROM users WHERE role='Technician' ORDER BY name").fetchall()
        tech_values = [f"{t['name']} (@{t['username']})" for t in technicians]
        self.assign_choice = self.option(controls, tech_values or ["No technician accounts"])
        current = next((f"{t['name']} (@{t['username']})" for t in technicians if t["username"] == row["assigned_to"]), None)
        self.assign_choice.set(current or (tech_values[0] if tech_values else "No technician accounts"))
        self.label(controls, "ASSIGN TECHNICIAN", 10, MUTED, "bold").grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.assign_choice.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self.status_choice = self.option(controls, STATUSES); self.status_choice.set(row["status"])
        self.label(controls, "STATUS", 10, MUTED, "bold").grid(row=0, column=1, sticky="w", pady=(0, 6))
        self.status_choice.grid(row=1, column=1, sticky="ew", padx=8)
        self.button(controls, "Save updates", lambda tid=row["id"]: self.save_ticket_updates(tid), width=130).grid(row=1, column=2, sticky="ew", padx=(8, 0))
        self.resolution = ctk.CTkTextbox(panel, height=70, corner_radius=10, border_width=1, border_color=BORDER, fg_color="#F7F9FD")
        self.resolution.pack(fill="x", padx=17, pady=(0, 8))
        if row["resolution_notes"]:
            self.resolution.insert("1.0", row["resolution_notes"])
        self.button(panel, "Save work notes", lambda tid=row["id"]: self.save_resolution(tid), "secondary", width=160).pack(anchor="e", padx=17, pady=(0, 14))

    def save_ticket_updates(self, ticket_id):
        selected = self.assign_choice.get()
        username = selected.rsplit("(@", 1)[-1].rstrip(")") if "(@" in selected else ""
        status = self.status_choice.get()
        with connect() as con:
            cur = con.cursor()
            old = cur.execute("SELECT status,assigned_to FROM tickets WHERE id=?", (ticket_id,)).fetchone()
            if not old:
                return
            stamp = now_text()
            cur.execute("UPDATE tickets SET assigned_to=?,status=?,updated=?,resolved_at=? WHERE id=?",
                        (username, status, stamp, stamp if status == "Resolved" else "", ticket_id))
            if old["assigned_to"] != username and username:
                add_history(ticket_id, f"Assigned to technician @{username}", cur)
            if old["status"] != status:
                add_history(ticket_id, f"Status changed: {old['status']} → {status}", cur)
        self.issue_details(ticket_id)

    def save_resolution(self, ticket_id):
        notes = self.resolution.get("1.0", "end").strip()
        with connect() as con:
            cur = con.cursor()
            cur.execute("UPDATE tickets SET resolution_notes=?,updated=? WHERE id=?", (notes, now_text(), ticket_id))
            add_history(ticket_id, "Work notes updated", cur)
        messagebox.showinfo("Saved", "Work notes have been saved.")
        self.issue_details(ticket_id)

    # ---------- Activity / hotspot ----------
    def hotspot(self):
        content = self.shell("Campus activity", "Campus activity")
        self.label(content, "Issue hotspots", 22, TEXT, "bold").pack(anchor="w", pady=(8, 4))
        self.label(content, "See where campus issues are being reported most frequently.", 11, MUTED).pack(anchor="w", pady=(0, 16))
        where, args = self.visible_filter()
        with connect() as con:
            rows = con.execute(f"SELECT location,COUNT(*) n FROM tickets{where} GROUP BY location ORDER BY n DESC", args).fetchall()
        panel = self.card(content); panel.pack(fill="x", pady=4)
        if not rows:
            self.empty_state(panel, "No activity data", "Location statistics will appear after issues are reported.")
            return
        maximum = max(r["n"] for r in rows)
        for row in rows:
            line = ctk.CTkFrame(panel, fg_color="transparent"); line.pack(fill="x", padx=20, pady=12)
            self.label(line, row["location"], 12, TEXT, "bold", width=190, anchor="w").pack(side="left")
            barbg = ctk.CTkFrame(line, fg_color=SURFACE_3, height=12, corner_radius=8)
            barbg.pack(side="left", fill="x", expand=True, padx=15)
            bar = ctk.CTkFrame(barbg, fg_color=BLUE, height=12, corner_radius=8, width=max(12, int(420 * row["n"] / maximum)))
            bar.pack(side="left")
            self.label(line, str(row["n"]), 12, TEXT, "bold", width=35).pack(side="right")

    # ---------- Analytics, deadlines, recurrence and staff accountability ----------
    def analytics(self):
        content = self.shell("Insights & accountability", "Insights & accountability")
        role = self.user["role"]
        self.label(content, "Campus performance", 23, TEXT, "bold").pack(anchor="w", pady=(8, 3))
        self.label(content, "Deadlines, resolution trends, recurring problems and technician workload.", 11, MUTED).pack(anchor="w", pady=(0, 15))
        with connect() as con:
            if role in ("Admin", "Staff", "Technician"):
                rows = con.execute("SELECT * FROM tickets ORDER BY id DESC").fetchall()
            else:
                rows = con.execute("SELECT * FROM tickets WHERE username=? ORDER BY id DESC", (self.user["username"],)).fetchall()
            tech_rows = con.execute("""SELECT u.username,u.name,u.designation,COUNT(t.id) assigned,
                SUM(CASE WHEN t.status='Resolved' THEN 1 ELSE 0 END) resolved,
                SUM(CASE WHEN t.status='Resolved' AND t.resolved_at<>'' AND t.due_at<>'' AND t.resolved_at<=t.due_at THEN 1 ELSE 0 END) on_time,
                SUM(CASE WHEN t.status<>'Resolved' AND t.due_at<>'' AND t.due_at<datetime('now','localtime') THEN 1 ELSE 0 END) overdue
                FROM users u LEFT JOIN tickets t ON t.assigned_to=u.username
                WHERE u.role='Technician' GROUP BY u.username,u.name,u.designation ORDER BY assigned DESC""").fetchall()
            recurring = con.execute("""SELECT category,location,COUNT(*) n,MAX(created) latest FROM tickets
                WHERE created>=datetime('now','localtime','-30 days') GROUP BY lower(category),lower(location)
                HAVING COUNT(*)>=3 ORDER BY n DESC""").fetchall() if role in ("Admin","Staff","Technician") else []
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        total = len(rows); resolved = sum(r["status"] == "Resolved" for r in rows)
        overdue = sum(r["status"] != "Resolved" and r["due_at"] and r["due_at"] < now for r in rows)
        recurring_count = sum(bool(r["is_recurring"]) for r in rows)
        kpis = ctk.CTkFrame(content, fg_color="transparent"); kpis.pack(fill="x", pady=(0, 14))
        for col in range(4):
            kpis.grid_columnconfigure(col, weight=1, uniform="akpi")
        for i,(title,value,color) in enumerate((("Total reports",total,BLUE),("Resolved",resolved,GREEN),("Overdue",overdue,RED),("Recurring flags",recurring_count,AMBER))):
            box=self.card(kpis); box.grid(row=0,column=i,sticky="ew",padx=5)
            self.label(box,title,10,MUTED,"bold").pack(anchor="w",padx=14,pady=(13,3))
            self.label(box,str(value),25,color,"bold").pack(anchor="w",padx=14,pady=(0,13))
        chart=self.card(content); chart.pack(fill="x",pady=6)
        self.label(chart,"Issue status distribution",15,TEXT,"bold").pack(anchor="w",padx=18,pady=(15,5))
        statuses=("Pending","Assigned","In Progress","Resolved","Escalated")
        colors={"Pending":AMBER,"Assigned":"#8DBBFF","In Progress":PURPLE,"Resolved":GREEN,"Escalated":RED}
        denominator=max(1,len(rows))
        for status in statuses:
            count=sum(r["status"]==status for r in rows)
            line=ctk.CTkFrame(chart,fg_color="transparent");line.pack(fill="x",padx=18,pady=6)
            self.label(line,status,11,TEXT,width=115,anchor="w").pack(side="left")
            track=ctk.CTkFrame(line,fg_color=SURFACE_3,height=13,corner_radius=8);track.pack(side="left",fill="x",expand=True,padx=10)
            if count: ctk.CTkFrame(track,fg_color=colors[status],height=13,corner_radius=8,width=max(8,int(460*count/denominator))).pack(side="left")
            self.label(line,f"{count} ({count/denominator*100:.0f}%)",10,MUTED,width=90,anchor="e").pack(side="right")
        deadline=self.card(content);deadline.pack(fill="x",pady=6)
        self.label(deadline,"Deadline watchlist",15,TEXT,"bold").pack(anchor="w",padx=18,pady=(15,7))
        due_rows=sorted([r for r in rows if r["status"]!="Resolved" and r["due_at"]],key=lambda r:r["due_at"])[:12]
        if not due_rows: self.label(deadline,"No active deadlines to display.",11,MUTED).pack(anchor="w",padx=18,pady=(0,15))
        for r in due_rows:
            late=r["due_at"]<now
            line=ctk.CTkFrame(deadline,fg_color="transparent");line.pack(fill="x",padx=18,pady=6)
            self.label(line,f"#{r['id']}  {r['category']}  ·  {r['location']}",11,TEXT,width=440,anchor="w").pack(side="left")
            self.label(line,f"Due {r['due_at']}",10,RED if late else MUTED).pack(side="left",padx=8)
            ctk.CTkLabel(line,text="OVERDUE" if late else "UPCOMING",fg_color="#512631" if late else "#17345F",text_color="#FFDDE1" if late else "#9FC4FF",corner_radius=7,width=88,height=24).pack(side="right")
        if role in ("Admin","Staff","Technician"):
            staff=self.card(content);staff.pack(fill="x",pady=6)
            self.label(staff,"Staff accountability",15,TEXT,"bold").pack(anchor="w",padx=18,pady=(15,4))
            self.label(staff,"Measures include assignments, completed work, on-time resolutions and currently overdue tickets. Interpret alongside workload and ticket complexity.",10,MUTED,wraplength=850,justify="left").pack(anchor="w",padx=18,pady=(0,8))
            if not tech_rows: self.label(staff,"No technician accounts created yet.",11,MUTED).pack(anchor="w",padx=18,pady=(0,15))
            for t in tech_rows:
                line=ctk.CTkFrame(staff,fg_color="#F8FAFE",corner_radius=10);line.pack(fill="x",padx=14,pady=5)
                self.label(line,f"{t['name']}  ·  @{t['username']}  ·  {t['designation'] or 'Technician'}",12,TEXT,"bold").pack(anchor="w",padx=12,pady=(10,4))
                self.label(line,f"Assigned: {t['assigned'] or 0}     Resolved: {t['resolved'] or 0}     On time: {t['on_time'] or 0}     Currently overdue: {t['overdue'] or 0}",10,MUTED).pack(anchor="w",padx=12,pady=(0,10))
            rec=self.card(content);rec.pack(fill="x",pady=6)
            self.label(rec,"Recurring issue flags · last 30 days",15,TEXT,"bold").pack(anchor="w",padx=18,pady=(15,7))
            if not recurring: self.label(rec,"No category/location has reached 3 reports in the last 30 days.",11,MUTED).pack(anchor="w",padx=18,pady=(0,15))
            for item in recurring: self.label(rec,f"⚑  {item['category']}  ·  {item['location']} — {item['n']} reports (latest {item['latest']})",11,AMBER).pack(anchor="w",padx=18,pady=6)
        monthly=self.card(content);monthly.pack(fill="x",pady=6)
        self.label(monthly,"Monthly reports · recent 6 months",15,TEXT,"bold").pack(anchor="w",padx=18,pady=(15,5))
        with connect() as con:
            if role in ("Admin","Staff","Technician"):
                months=con.execute("SELECT substr(created,1,7) month,COUNT(*) n FROM tickets GROUP BY month ORDER BY month DESC LIMIT 6").fetchall()
            else:
                months=con.execute("SELECT substr(created,1,7) month,COUNT(*) n FROM tickets WHERE username=? GROUP BY month ORDER BY month DESC LIMIT 6",(self.user["username"],)).fetchall()
        months=list(reversed(months))
        if months:
            maxn=max(x["n"] for x in months) or 1
            for x in months:
                line=ctk.CTkFrame(monthly,fg_color="transparent");line.pack(fill="x",padx=18,pady=5)
                self.label(line,x["month"],10,MUTED,width=90,anchor="w").pack(side="left")
                track=ctk.CTkFrame(line,fg_color=SURFACE_3,height=12,corner_radius=7);track.pack(side="left",fill="x",expand=True,padx=10)
                ctk.CTkFrame(track,fg_color=BLUE,height=12,corner_radius=7,width=max(8,int(460*x["n"]/maxn))).pack(side="left")
                self.label(line,str(x["n"]),10,TEXT,width=35).pack(side="right")
        else: self.label(monthly,"Monthly trend will appear after reports are submitted.",11,MUTED).pack(anchor="w",padx=18,pady=(0,15))

    # ---------- Timeline ----------
    def timeline(self):
        content = self.shell("Ticket timeline", "Ticket timeline")
        self.label(content, "Find a ticket", 22, TEXT, "bold").pack(anchor="w", pady=(8, 4))
        self.label(content, "Enter a ticket ID to view its complete activity history.", 11, MUTED).pack(anchor="w", pady=(0, 14))
        searchrow = ctk.CTkFrame(content, fg_color="transparent"); searchrow.pack(fill="x")
        self.timeline_entry = self.entry(searchrow, "Ticket ID")
        self.timeline_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        result = self.card(content); result.pack(fill="both", expand=True, pady=15)
        self.button(searchrow, "Search", lambda: self.search_timeline(result), width=110).pack(side="left")

    def search_timeline(self, result):
        for child in result.winfo_children(): child.destroy()
        raw = self.timeline_entry.get().strip()
        if not raw.isdigit():
            messagebox.showwarning("Ticket ID", "Enter a numeric ticket ID.")
            return
        with connect() as con:
            row = con.execute("SELECT * FROM tickets WHERE id=?", (int(raw),)).fetchone()
            history = con.execute("SELECT action,action_time FROM history WHERE ticket_id=? ORDER BY id", (int(raw),)).fetchall()
        if not row or (self.user["role"] not in ("Admin", "Staff", "Technician") and row["username"] != self.user["username"]):
            self.empty_state(result, "Ticket not found", "Check the ID or make sure you have access to this ticket.")
            return
        self.label(result, f"Ticket #{row['id']}  ·  {row['category']}", 17, TEXT, "bold").pack(anchor="w", padx=20, pady=(18, 5))
        self.status_badge(result, row["status"]).pack(anchor="w", padx=20, pady=5)
        self.label(result, row["description"], 12, MUTED, wraplength=800, justify="left").pack(anchor="w", padx=20, pady=8)
        for action, stamp in history:
            line = ctk.CTkFrame(result, fg_color="transparent"); line.pack(fill="x", padx=20, pady=6)
            self.label(line, "●", 11, BLUE).pack(side="left", padx=(0, 10))
            self.label(line, action, 11, TEXT).pack(side="left")
            self.label(line, stamp, 10, MUTED).pack(side="right")

    # ---------- Profile / admin user management ----------
    def profile(self):
        content = self.shell("My profile", "My profile")
        panel = self.card(content); panel.pack(fill="x", pady=(8, 12))
        top = ctk.CTkFrame(panel, fg_color="transparent"); top.pack(fill="x", padx=22, pady=20)
        self.image_widget(top, self.user.get("profile_image"), (90, 90)).pack(side="left", padx=(0, 18))
        info = ctk.CTkFrame(top, fg_color="transparent"); info.pack(side="left", fill="x", expand=True)
        self.label(info, self.user["name"], 22, TEXT, "bold").pack(anchor="w")
        self.label(info, f"@{self.user['username']}  ·  {self.user['role']}", 12, MUTED).pack(anchor="w", pady=5)
        self.button(top, "Change photo", self.choose_profile_image, "secondary").pack(side="right")
        form = self.card(content); form.pack(fill="x")
        inner = ctk.CTkFrame(form, fg_color="transparent"); inner.pack(fill="x", padx=22, pady=18)
        inner.grid_columnconfigure(0, weight=1)
        inner.grid_columnconfigure(1, weight=1)
        self.profile_name = self.entry(inner, "Full name"); self.profile_name.insert(0, self.user.get("name") or "")
        self.field(inner, "FULL NAME", self.profile_name).grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.profile_phone = self.entry(inner, "Phone number"); self.profile_phone.insert(0, self.user.get("phone") or "")
        self.field(inner, "PHONE", self.profile_phone).grid(row=0, column=1, sticky="ew", padx=(10, 0))
        self.profile_student_id = self.entry(inner, "Student / staff ID"); self.profile_student_id.insert(0, self.user.get("student_id") or self.user.get("staff_id") or "")
        self.field(inner, "STUDENT / STAFF ID", self.profile_student_id).grid(row=1, column=0, sticky="ew", padx=(0, 10), pady=(10, 0))
        self.profile_email = self.entry(inner, "Email address"); self.profile_email.insert(0, self.user.get("email") or "")
        self.field(inner, "EMAIL", self.profile_email).grid(row=2, column=0, sticky="ew", padx=(0, 10), pady=(10, 0))
        self.profile_course = self.entry(inner, "Course / department"); self.profile_course.insert(0, self.user.get("course") or "")
        self.field(inner, "COURSE / DEPARTMENT", self.profile_course).grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=(10, 0))
        self.profile_designation = self.entry(inner, "Designation"); self.profile_designation.insert(0, self.user.get("designation") or "")
        self.field(inner, "DESIGNATION", self.profile_designation).grid(row=3, column=0, sticky="ew", padx=(0, 10), pady=(10, 0))
        self.button(inner, "Save profile", self.save_profile, width=150).grid(row=4, column=0, sticky="w", pady=(20, 0))
        if self.user["role"] == "Admin":
            self.admin_user_panel(content)

    def choose_profile_image(self):
        path = filedialog.askopenfilename(filetypes=[("Images", "*.png *.jpg *.jpeg *.webp")])
        if not path: return
        self.current_profile_image = copy_image(path, PROFILE_DIR)
        messagebox.showinfo("Profile photo", "Photo selected. Save your profile to apply it.")

    def save_profile(self):
        image = self.current_profile_image or self.user.get("profile_image", "")
        with connect() as con:
            con.execute("UPDATE users SET name=?,phone=?,student_id=?,email=?,course=?,designation=?,profile_image=? WHERE username=?",
                        (self.profile_name.get().strip(), self.profile_phone.get().strip(), self.profile_student_id.get().strip(),
                         self.profile_email.get().strip(), self.profile_course.get().strip(), self.profile_designation.get().strip(),
                         image, self.user["username"]))
            updated = con.execute("SELECT * FROM users WHERE username=?", (self.user["username"],)).fetchone()
        self.user = dict(updated); self.current_profile_image = ""
        messagebox.showinfo("Profile", "Your profile has been updated.")
        self.profile()

    def admin_user_panel(self, parent):
        panel = self.card(parent); panel.pack(fill="x", pady=12)
        self.label(panel, "Create staff / technician account", 15, TEXT, "bold").pack(anchor="w", padx=20, pady=(16, 3))
        self.label(panel, "Only administrators can create operational staff and technician accounts.", 11, MUTED).pack(anchor="w", padx=20, pady=(0, 12))
        form = ctk.CTkFrame(panel, fg_color="transparent"); form.pack(fill="x", padx=20, pady=(0, 18))
        form.grid_columnconfigure(0, weight=1)
        form.grid_columnconfigure(1, weight=1)
        form.grid_columnconfigure(2, weight=1)
        self.new_staff_name = self.entry(form, "Full name"); self.new_staff_name.grid(row=0, column=0, padx=(0, 7), sticky="ew")
        self.new_staff_user = self.entry(form, "Username"); self.new_staff_user.grid(row=0, column=1, padx=7, sticky="ew")
        self.new_staff_pass = self.entry(form, "Temporary password", show="•"); self.new_staff_pass.grid(row=0, column=2, padx=(7, 0), sticky="ew")
        self.new_staff_role = self.option(form, ("Staff", "Technician")); self.new_staff_role.set("Technician"); self.new_staff_role.grid(row=1, column=0, padx=(0, 7), pady=10, sticky="ew")
        self.new_staff_designation = self.entry(form, "Designation / department"); self.new_staff_designation.grid(row=1, column=1, padx=7, pady=10, sticky="ew")
        self.button(form, "Create account", self.create_staff_user).grid(row=1, column=2, padx=(7, 0), pady=10, sticky="ew")

    def create_staff_user(self):
        name, username, password = self.new_staff_name.get().strip(), self.new_staff_user.get().strip(), self.new_staff_pass.get()
        if not name or not username or len(password) < 6:
            messagebox.showwarning("New account", "Enter a name, username and password of at least six characters.")
            return
        try:
            with connect() as con:
                con.execute("INSERT INTO users(name,username,password,role,designation) VALUES(?,?,?,?,?)",
                            (name, username, password_hash(password), self.new_staff_role.get(), self.new_staff_designation.get().strip()))
            messagebox.showinfo("Account created", f"{self.new_staff_role.get()} account @{username} created.")
            self.profile()
        except sqlite3.IntegrityError:
            messagebox.showerror("Account", "That username already exists.")

    # ---------- Automatic escalation ----------
    def check_escalations(self):
        """Retains the original 24-hour escalation behaviour."""
        cutoff = datetime.now() - timedelta(hours=24)
        with connect() as con:
            rows = con.execute("SELECT id,created FROM tickets WHERE status IN ('Pending','Assigned','In Progress')").fetchall()
            cur = con.cursor()
            for row in rows:
                try:
                    created = datetime.strptime(row["created"], "%Y-%m-%d %H:%M:%S")
                except (TypeError, ValueError):
                    continue
                if created <= cutoff:
                    cur.execute("UPDATE tickets SET status='Escalated',updated=? WHERE id=?", (now_text(), row["id"]))
                    add_history(row["id"], "Automatically escalated after 24 hours", cur)


if __name__ == "__main__":
    database()
    app = CampusConnect()
    app.mainloop()
