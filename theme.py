"""Colors and fonts shared by every window."""
import sys

BG = "#121419"          # window background
SIDEBAR = "#171a21"     # library sidebar and bottom bar
PANEL = "#1c1f27"       # main panels
PANEL2 = "#242833"      # raised controls, inputs
LINE = "#2c3140"        # hairlines
TEXT = "#e8eaf0"
MUTED = "#8b91a3"
DIM = "#5d6475"
ACCENT = "#6d8dff"
ACCENT_HOVER = "#86a0ff"
ON_ACCENT = "#0d1020"
DANGER = "#ff5d5d"
WARNING = "#ffb347"
SUCCESS = "#7bd88f"
LIT = "#4fc3ff"         # karaoke highlight
STEM_COLORS = {
    "vocals": "#ff7aa8", "drums": "#ffb347", "bass": "#7bd88f",
    "guitar": "#ff6b5b", "piano": "#6cb8ff", "other": "#b392f0",
}
FONT = "Segoe UI" if sys.platform == "win32" else ("Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans")
