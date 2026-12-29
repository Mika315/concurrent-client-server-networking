"""Everything the user sees. This file does not use the network.

The design is the WhatsApp group of the Vaad, and the Overseer is its admin:
messages are chat bubbles, statistics are group polls, and the eye of the
Overseer watches while we wait. In a small window there is no animation, and
when the output is not a terminal, plain text is printed.
"""

import atexit
import random
import re
import shutil
import sys
import threading
import time
import unicodedata

try:
    import termios
except ImportError:   # Windows has no termios module
    termios = None

from protocol import (RESULT_DENIED as DENIED, RESULT_GRANTED as GRANTED,
                      MAX_PETITION_BYTES as MAX_PETITION, NAME_FIELD_SIZE as NAME_SIZE)

# ---------- Speed and sizes ----------

FRAME_DELAY = 0.15
DRAMATIC_PAUSE = 1.5
TYPE_DELAY = 0.05
JOKE_FRAMES = 40
BAR_WIDTH = 30
TRACK_LENGTH = 14
MAX_BUBBLE_WIDTH = 60
POLL_WIDTH = 48
VOTE_FRAMES = 7
MAX_TYPED_LENGTH = 600
TYPING_STEPS = 80
PREVIEW_LENGTH = 60
MAX_TEXT_WIDTH = 90
FANCY_WIDTH = 72
FANCY_HEIGHT = 24

# ---------- Colors and screen control ----------

BLUE = "\033[38;5;26m"
GREEN = "\033[38;5;28m"
RED = "\033[38;5;160m"
YELLOW = "\033[38;5;130m"
CYAN = "\033[38;5;30m"
BLACK = "\033[38;5;234m"
GREY = "\033[38;5;242m"
TICK_BLUE = "\033[38;5;32m"
VOTE_GREEN = "\033[38;5;35m"
MY_EMPTY_VOTE = "\033[38;5;151m"
OTHER_EMPTY_VOTE = "\033[38;5;253m"
EYE_COLORS = ("\033[38;5;214m", "\033[38;5;208m", "\033[38;5;202m", "\033[38;5;166m",
              "\033[38;5;202m", "\033[38;5;208m", "\033[38;5;214m")

CHAT_BACKGROUND = "\033[48;2;245;241;235m"
WHITE_BACKGROUND = "\033[48;5;231m"
MY_BUBBLE = "\033[48;5;194m"
BOLD = "\033[1m"
AVATAR = "\033[7m"

RESET = "\033[0m" + BLACK + CHAT_BACKGROUND
RESTORE_SCREEN = "\033[0m\033[K"
CLEAR_LINE = "\033[K"
CLEAR_SCREEN = RESET + "\033[2J\033[H"
HIDE_CURSOR = "\033[?25l"
SHOW_CURSOR = "\033[?25h"

# ---------- Art ----------

LOOKS = (0, 0, 0, 0, -2, -4, -4, -4, -2, 0, 0, 2, 4, 4, 4, 2)
BLINK_EVERY = 25

# ---------- Texts ----------

STEPS = ("Write a petition", "Find a Depot", "Wait for the verdict")
GROUP_NAME = "RATION TERMINAL - THE VAAD"
GROUP_MEMBERS = "You, Depot, your rival, The Overseer (admin)"
CHAIR = "Vaad Chair"
SECRETARY = "Vaad Secretary"
TREASURER = "Vaad Treasurer"
OVERSEER = "The Overseer"
NAME_COLORS = {
    CHAIR: "\033[38;5;161m",
    SECRETARY: "\033[38;5;130m",
    TREASURER: "\033[38;5;92m",
    OVERSEER: "\033[38;5;166m",
}
HUNGER_QUESTION = "How hungry are you right now?"
HUNGER_VOTES = (("Hungry", 12), ("Very hungry", 31), ("I ate the last survey", 3))
WAIT_QUESTION = "Who deserves the ration? (Overseer never looks)"
WAIT_OPTIONS = ("Me", "Also me", "My rival")
SLOGANS = (
    "Welcome! We are the Vaad. Tell us why you deserve a ration, and naturally, we'll send out a survey.",
    "We promise this is our last email. Probably.",
    "Behind every successful Vaad is an unanswered WhatsApp message.",
)
WAIT_JOKES = (
    "The Overseer sees everything. Except our emails.",
    "Please rate this waiting experience from 1 to 5.",
    "Your petition is important to us. So is our survey.",
)
WIN_LINES = (
    "THEY FINALLY REPLIED: YOU EAT TONIGHT!",
    "Our 17 follow-up emails finally paid off: the ration is yours!",
)
LOSS_LINES = (
    "No ration tonight. Have you tried contacting another department?",
    "You go hungry tonight. Your appeal was forwarded to someone who won't answer.",
)
SILENT_LINES = (
    "The Overseer hasn't replied. Time for another follow-up email.",
)


# ---------- Text helpers ----------

def prepare_output():
    """Replace unsupported characters, and paint the chat background.

    The normal colors come back when the program ends.
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if sys.stdout.isatty():
        print(CLEAR_SCREEN, end="", flush=True)
        atexit.register(print, RESTORE_SCREEN, end="", flush=True)


def screen_width():
    """Return the current width of the terminal window."""
    return shutil.get_terminal_size().columns


def is_fancy():
    """Return True if the output is a real terminal, big enough for the art."""
    size = shutil.get_terminal_size()
    return sys.stdout.isatty() and size.columns >= FANCY_WIDTH and size.lines >= FANCY_HEIGHT


def colored(text, color):
    """Add terminal colors when the output supports them."""
    if sys.stdout.isatty():
        return color + text + RESET
    return text


def clean_text(text):
    """Remove control codes that another team could send us."""
    return "".join(char if char.isprintable() else " " for char in text)


def shorten(text):
    """Fit a long text into one preview line."""
    text = clean_text(text)
    if len(text) <= PREVIEW_LENGTH:
        return text
    return text[:PREVIEW_LENGTH - 3] + "..."


def display_width(text):
    """Count screen columns: wide characters take two, accents take none."""
    width = 0
    for char in text:
        if unicodedata.category(char) not in ("Mn", "Me"):
            width += 2 if unicodedata.east_asian_width(char) in "WF" else 1
    return width


def usage_bar(part, whole):
    """Return a bar such as [███░░░] that shows part out of whole."""
    filled = min(BAR_WIDTH, int(BAR_WIDTH * part / whole)) if whole else 0
    return "[" + "█" * filled + "░" * (BAR_WIDTH - filled) + "]"


# ---------- Chat ----------

def chat_width():
    """Return the width of the chat, up to MAX_TEXT_WIDTH columns."""
    return min(MAX_TEXT_WIDTH, screen_width() - 1)


def chat_header(name=GROUP_NAME, members=GROUP_MEMBERS):
    """Return the two header rows: the group name, and its members below."""
    if not sys.stdout.isatty():
        return name
    first = f" (O)  {name}"[:chat_width()].ljust(chat_width())
    second = f"      {members}"[:chat_width()].ljust(chat_width())
    return (colored(first, WHITE_BACKGROUND + BOLD + GREEN) + "\n"
            + colored(second, WHITE_BACKGROUND + GREY))


def notice(text, color=GREY):
    """Return centered text, like the date and system messages of a group."""
    if not sys.stdout.isatty():
        return text
    rows = []
    for row in wrap_text(text, max(10, chat_width() - 2)):
        margin = " " * max(0, (chat_width() - display_width(row) - 2) // 2)
        rows.append(margin + colored(f" {row} ", WHITE_BACKGROUND + color))
    return "\n".join(rows)


def wrap_text(text, limit):
    """Split a text into rows of at most limit screen columns.

    textwrap counts characters, but an emoji takes two columns, so its rows
    could be wider than the window and run over each other.
    """
    rows = []
    for line in text.split("\n"):
        while display_width(line) > limit:
            end = len(line)
            while display_width(line[:end]) > limit:
                end -= 1
            space = line.rfind(" ", 1, end + 1)
            if space > 0:
                end = space
            rows.append(line[:end].rstrip())
            line = line[end:].lstrip()
        rows.append(line)
    return rows


def time_stamp(mine):
    """Return the parts of the message time, with two blue ticks if it is mine."""
    parts = [(time.strftime("%H:%M"), GREY)]
    return parts + [(" ✓✓", TICK_BLUE)] if mine else parts


def parts_width(parts):
    """Count the screen columns of (text, color) parts."""
    return sum(display_width(text) for text, _ in parts)


def chat_box(sender, lines, mine):
    """Draw a filled box. Every line is a pair: its left parts and its right parts."""
    background = MY_BUBBLE if mine else WHITE_BACKGROUND
    width = max(parts_width(left) + parts_width(right) for left, right in lines)
    rows = []
    for number, (left, right) in enumerate(lines):
        gap = " " * (width - parts_width(left) - parts_width(right))
        parts = [(" ", "")] + left + [(gap, "")] + right + [(" ", "")]
        row = "".join(colored(text, background + color) for text, color in parts)
        if mine:
            margin = " " * max(0, chat_width() - width - 2)
        elif number == 0:
            margin = colored(f" {sender.split()[-1][0]} ", AVATAR + BOLD + NAME_COLORS.get(sender, CYAN)) + " "
        else:
            margin = " " * 4
        rows.append(margin + row)
    return "\n".join(rows)


def bubble(sender, text, mine=False, title="", color=BLACK):
    """Return a chat bubble: mine on the right, the others on the left.

    A title is an optional first row, in bold and in the given color.
    """
    if not sys.stdout.isatty():
        return f"{sender}: {title}\n{text}" if title else f"{sender}: {text}"
    limit = max(10, min(MAX_BUBBLE_WIDTH, screen_width() - 10))
    lines = [] if mine else [([(sender, BOLD + NAME_COLORS.get(sender, CYAN))], [])]
    if title:
        lines.append(([(title, BOLD + color)], []))
    lines += [([(row, BLACK)], []) for row in wrap_text(text, limit)]

    stamp = [("  ", "")] + time_stamp(mine)
    last = lines[-1][0]
    if parts_width(last) + parts_width(stamp) <= limit:
        lines[-1] = (last, stamp)
    else:
        lines.append(([], stamp))
    return chat_box(sender, lines, mine)


def poll(sender, question, options, notes=(), mine=False):
    """Return a group poll. options holds pairs of (text, number of votes)."""
    if not sys.stdout.isatty():
        votes = [f"  {text}: {count}" for text, count in options]
        return "\n".join([f"{sender}: {question}"] + votes + list(notes))

    width = max(20, min(POLL_WIDTH, screen_width() - 10))
    empty = MY_EMPTY_VOTE if mine else OTHER_EMPTY_VOTE
    most = max(count for _, count in options)
    lines = [] if mine else [([(sender, BOLD + NAME_COLORS.get(sender, CYAN))], [])]
    lines += [([(row, BOLD + BLACK)], []) for row in wrap_text(question, width)]
    lines.append(([("✓ Select one or more", GREY)], []))
    for text, count in options:
        filled = (width - 2) * count // most if most else 0
        lines.append(([("○ " + text, BLACK)], [(str(count), BLACK)]))
        lines.append(([("  ", ""), ("━" * filled, VOTE_GREEN),
                       ("━" * (width - 2 - filled), empty)], []))
    lines.append(([], time_stamp(mine)))
    lines.append(([("─" * width, empty)], []))
    for note in notes:
        lines += [([(row, BLACK)], []) for row in wrap_text(note, width)]
    if not notes:
        lines.append(([("View votes".center(width), BOLD + GREEN)], []))
    return chat_box(sender, lines, mine)


def type_bubble(sender, text, title, color):
    """Show a bubble that is typed slowly. Very long texts appear at once."""
    if not is_fancy() or display_width(text) > MAX_TYPED_LENGTH:
        print(bubble(sender, text, title=title, color=color))
        return
    step = max(1, len(text) // TYPING_STEPS)
    with Canvas() as canvas:
        for end in range(step, len(text) + step, step):
            canvas.draw(bubble(sender, text[:end], title=title, color=color).split("\n"))
            time.sleep(TYPE_DELAY)


# ---------- Animation ----------

class Canvas:
    """Redraw a few lines in the same place, with the cursor hidden.

    Keys that are pressed during the animation are not shown and not kept,
    because they would move the cursor and mix with the drawing.
    """

    def __init__(self):
        self.height = 0
        self.size = shutil.get_terminal_size()
        self.keyboard = None

    def __enter__(self):
        if termios and sys.stdin.isatty():
            self.keyboard = termios.tcgetattr(sys.stdin)
            silent = termios.tcgetattr(sys.stdin)
            silent[3] &= ~termios.ECHO
            termios.tcsetattr(sys.stdin, termios.TCSANOW, silent)
        print(HIDE_CURSOR, end="", flush=True)
        return self

    def __exit__(self, *_):
        print(SHOW_CURSOR, end="", flush=True)
        if self.keyboard:
            termios.tcsetattr(sys.stdin, termios.TCSAFLUSH, self.keyboard)

    def draw(self, rows):
        """Move back up over the previous frame and print the next one."""
        if shutil.get_terminal_size() != self.size:
            self.size = shutil.get_terminal_size()
            self.height = 0
            print(CLEAR_SCREEN + chat_header(), flush=True)
        rows = rows + [""] * (self.height - len(rows))
        back = f"\033[{self.height}A" if self.height else ""
        frame = "".join("\r" + CLEAR_LINE + row + "\n" for row in rows)
        print(back + frame, end="", flush=True)
        self.height = len(rows)

    def erase(self):
        """Clear the last frame and leave the cursor where it began."""
        if self.height:
            self.draw([""] * self.height)
            print(f"\033[{self.height}A", end="", flush=True)


def eye_scene(tick):
    """Draw the eye of the Overseer. It looks around and sometimes blinks."""
    look = LOOKS[tick % len(LOOKS)]
    small, large = "▄████▄", "████████"
    if tick % BLINK_EVERY == BLINK_EVERY - 1:
        small, large = " " * 6, "━" * 8
    middle = " " * (6 + look) + small + " " * (6 - look)
    return [
        "        ▄▄▄████████▄▄▄",
        "     ▄██▀▀          ▀▀██▄",
        "   ▄█▀" + middle + "▀█▄",
        "  ██" + " " * (7 + look) + large + " " * (7 - look) + "██",
        "   ▀█▄" + middle.replace("▄", "▀") + "▄█▀",
        "     ▀██▄▄          ▄▄██▀",
        "        ▀▀▀████████▀▀▀",
    ]


def route_line(tick):
    """Draw a packet that travels from us, through the Depot, to the Overseer."""
    position = tick % (2 * TRACK_LENGTH)
    track = "─" * position + "●" + "─" * (2 * TRACK_LENGTH - position - 1)
    return f"YOU {track[:TRACK_LENGTH]} DEPOT {track[TRACK_LENGTH:]} OVERSEER"


def overseer_message(tick, typing):
    """Return a message from the Overseer that shows its eye, like a sticker."""
    state = "typing" + "." * (tick // 3 % 4) if typing else "online"
    lines = [([(OVERSEER, BOLD + NAME_COLORS[OVERSEER])], [(state.ljust(9), GREEN)])]
    lines += [([(row, color)], []) for row, color in zip(eye_scene(tick), EYE_COLORS)]
    if typing:
        lines.append(([(route_line(tick), CYAN)], []))
    return chat_box(OVERSEER, lines, mine=False)


def wait_poll(tick):
    """Return our own poll. It gets more votes as the time passes."""
    votes = (tick // VOTE_FRAMES, tick // (2 * VOTE_FRAMES), 0)
    return poll("You", WAIT_QUESTION, list(zip(WAIT_OPTIONS, votes)), mine=True)


class Spinner:
    """Show the watching Overseer and the chat until the 'with' block ends."""

    waiting_for_verdict = False

    def __init__(self, message):
        self.message = message
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        started = time.monotonic()
        tick = 0
        with Canvas() as canvas:
            while True:
                seconds = int(time.monotonic() - started)
                status = f"  {seconds}s {self.message}"[:screen_width() - 1]
                if self.waiting_for_verdict:
                    chat = wait_poll(tick)
                else:
                    chat = bubble(SECRETARY, WAIT_JOKES[tick // JOKE_FRAMES % len(WAIT_JOKES)])
                rows = [""] + overseer_message(tick, self.waiting_for_verdict).split("\n")
                rows += [colored(status, BOLD), ""] + chat.split("\n")
                if not is_fancy():
                    rows = [colored(status, BOLD)]
                canvas.draw(rows)
                tick += 1
                if self.stop.wait(FRAME_DELAY):
                    break
            canvas.erase()

    def __enter__(self):
        if is_fancy():
            self.thread.start()
        else:
            print(notice(self.message))
        return self

    def __exit__(self, *_):
        self.stop.set()
        if self.thread.is_alive():
            self.thread.join()


# ---------- Terminal input ----------

def read_text(prompt):
    """Read input and ask again if it cannot be encoded as UTF-8."""
    while True:
        try:
            text = input(prompt).strip()
            text.encode("utf-8")
            return text
        except UnicodeError:
            print("Invalid characters. Please enter the text again.")


def ask_citizen():
    """Read a name that fits in the packet."""
    while True:
        citizen = read_text("Citizen name (anonymous petitions are not accepted): ")
        if citizen and "\x00" not in citizen:
            if len(citizen.encode("utf-8")) <= NAME_SIZE:
                return citizen
        print(f"Enter a name of 1 to {NAME_SIZE} UTF-8 bytes.")


def size_bar(length):
    """Show how much of the petition limit is used."""
    return f"{usage_bar(length, MAX_PETITION)} {length}/{MAX_PETITION} bytes"


def result_mark(won):
    """Return a short colored label for one past round."""
    if won is None:
        return colored("FAIL", YELLOW)
    return colored("WON ", GREEN) if won else colored("LOST", RED)


def ask_petition(entries):
    """Petition composer: write a new petition or reuse a previous one."""
    options = sorted(entries[-10:], key=lambda entry: not entry["won"])
    if options:
        print("\nPrevious petitions (winners first):")
        for number, entry in enumerate(options, 1):
            print(f"  #{number} {result_mark(entry['won'])} {shorten(entry['text'])}")
        print("Write a new petition, or type # and a number to reuse one.")

    while True:
        petition = read_text("Petition (tell the Vaad why you deserve today's ration): ")

        choice = re.fullmatch(r"#([0-9]{1,3})", petition)
        if options and choice:
            number = int(choice.group(1))
            if not 1 <= number <= len(options):
                print(f"Choose a number from #1 to #{len(options)}.")
                continue
            petition = options[number - 1]["text"]

        length = len(petition.encode("utf-8"))
        if 1 <= length <= MAX_PETITION:
            print(colored(size_bar(length), GREEN))
            return petition

        if length > MAX_PETITION:
            print(colored(size_bar(length), RED))
            print(f"Too long by {length - MAX_PETITION} bytes.")
        else:
            print("The petition cannot be empty.")


# ---------- Terminal output ----------

def show_welcome():
    """Print the opening screen."""
    print(chat_header() + "\n")
    print(notice(time.strftime("%m/%d/%Y")) + "\n")
    print(notice("The Overseer added you to the group") + "\n")
    print(bubble(CHAIR, SLOGANS[0]) + "\n")
    print(poll(CHAIR, HUNGER_QUESTION, HUNGER_VOTES) + "\n")
    print(bubble(SECRETARY, random.choice(SLOGANS[1:])) + "\n")


def show_step(current):
    """Show the progress line. Finding a Depot starts on a clean chat screen."""
    Spinner.waiting_for_verdict = current == 3
    if current == 2 and is_fancy():
        print(CLEAR_SCREEN + chat_header())

    fits = display_width("● " + " ── ● ".join(STEPS)) < screen_width()
    parts = []
    for number, name in enumerate(STEPS, 1):
        if number < current:
            parts.append(colored(f"● {name}", GREEN))
        elif number == current:
            parts.append(colored(f"◉ {name}", BOLD + CYAN))
        else:
            parts.append(colored(f"○ {name}", GREY))
    print("\n" + (" ── " if fits else "\n").join(parts))


def show_started(preferred_name):
    """Announce that the Terminal is looking for a Depot."""
    print(notice("Terminal started, listening for offers...", BLUE))
    if preferred_name:
        print(notice(f"Looking only for Depot {clean_text(preferred_name)}"))


def show_offer(depot_name, ip):
    """Print the selected offer."""
    print(notice(f"Received offer from Depot {clean_text(depot_name)} at {ip}", GREEN))


def show_sent(citizen, petition):
    """Show our petition as a chat message, after it was sent."""
    print("\n" + bubble(clean_text(citizen), clean_text(petition), mine=True) + "\n")
    print(notice("Your petition has been sent. Expect another survey soon."))


def show_error(error):
    """Print a communication failure."""
    print(notice(f"Communication failed: {clean_text(str(error))}", RED))
    print(notice("Nobody answered, as usual. Your petition is saved: "
                 "type # and its number to resend it.", RED))


def show_verdict(result, rival, rationale, seconds):
    """Reveal the decision, and then type the rationale as a chat message."""
    if result == GRANTED:
        title, line, color = "RATION GRANTED", random.choice(WIN_LINES), GREEN
        event = 'The Overseer added you to the group "Dinner Tonight"'
    elif result == DENIED:
        title, line, color = "RATION DENIED", random.choice(LOSS_LINES), RED
        event = 'The Overseer removed you from the group "Dinner Tonight"'
    else:
        title, line, color = "OVERSEER UNAVAILABLE", random.choice(SILENT_LINES), YELLOW
        event = "The Overseer left your petition on read"

    if is_fancy() and result in (GRANTED, DENIED):
        print("\n" + notice("The Overseer has decided... Check your inbox!", YELLOW) + "\n")
        time.sleep(DRAMATIC_PAUSE)

    sender = OVERSEER if result in (GRANTED, DENIED) else "Depot"
    type_bubble(sender, f"Rival: {clean_text(rival)}\nWaited: {seconds:.1f}s\n"
                        f"Rationale: {clean_text(rationale)}", title, color)
    print("\n" + notice(event, color))
    print("\n" + bubble(SECRETARY, line) + "\n")


def show_statistics(stats):
    """Print the statistics of this session as a group poll."""
    votes = (("Ration won", stats.wins), ("Ration lost", stats.total - stats.wins),
             ("Nobody replied", stats.errors))
    notes = [
        f"Rations won: {stats.wins} of {stats.total}",
        f"Win rate: {stats.win_rate:.1f}%",
        f"Average wait for a verdict: {stats.average_wait:.1f}s",
        f"Errors: {stats.errors}",
        f"Rank: {stats.rank}",
    ]
    if stats.harshest:
        notes.append(f"Harshest rationale: {shorten(stats.harshest)}")
    print(poll(TREASURER, "Vaad Productivity Report - Yes, We Actually Work.", votes, notes))
    print()


# ---------- Depot output ----------

def depot_banner(name):
    """Return the opening screen of the Depot."""
    return chat_header(f"DEPOT: {clean_text(name)}",
                       "Rationing food, one unnecessary survey at a time.")


def depot_dashboard(values):
    """Return the Depot statistics as a group poll."""
    votes = (("Judged by the Overseer", values["judged"]), ("Left on read", values["errors"]))
    return poll(TREASURER, "Vaad Management Report - We Deserve Academic Credits.", votes, [
        f"Petitions received:       {values['received']}",
        f"Pairs judged:             {values['judged']}",
        f"Fake rivals used:         {values['fakes']}",
        f"Overseer errors survived: {values['errors']}",
        f"Slowest verdict tonight:  {values['slowest']:.1f}s",
        f"Uptime:                   {values['uptime'] / 60:.1f} min",
    ])
