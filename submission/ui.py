"""Everything the user sees. This file does not use the network.

The design is the WhatsApp group of the Vaad, and the Overseer is its admin:
messages are chat bubbles, statistics are group polls, the eye of the Overseer
watches while we wait, and the verdict arrives in giant letters. In a small window there is no animation,
and when the output is not a terminal, plain text is printed.
The previous design is kept in UI_OLD.py.
"""

import random
import re
import shutil
import sys
import textwrap
import threading
import time
import unicodedata

from protocol import (RESULT_DENIED as DENIED, RESULT_GRANTED as GRANTED,
                      MAX_PETITION_BYTES as MAX_PETITION, NAME_FIELD_SIZE as NAME_SIZE)

# ---------- Speed and sizes ----------

FRAME_DELAY = 0.12
REVEAL_FRAMES = 16
CONFETTI_FRAMES = 14
CONFETTI_CHANCE = 0.15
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

BLUE = "\033[94m"
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
MAGENTA = "\033[95m"
CYAN = "\033[96m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"
CLEAR_LINE = "\033[K"
CLEAR_SCREEN = "\033[2J\033[H"
HIDE_CURSOR = "\033[?25l"
SHOW_CURSOR = "\033[?25h"

WHITE = "\033[97m"
GREY = "\033[38;5;247m"
TICK_BLUE = "\033[38;5;75m"
POLL_GREEN = "\033[38;5;41m"
POLL_EMPTY = "\033[38;5;240m"
MY_BUBBLE = "\033[48;5;23m"
OTHER_BUBBLE = "\033[48;5;236m"
HEADER_BAR = "\033[48;5;29m"
CHIP = "\033[38;5;250;48;5;236m"
AVATAR = "\033[7m"

NEON = (159, 122, 85, 48, 35)
FIRE = (226, 220, 214, 202, 196)
FOREST = (194, 157, 120, 83, 46)
SMOKE = (255, 252, 248, 244, 240)
CONFETTI_COLORS = (RED, YELLOW, GREEN, CYAN, MAGENTA)

# ---------- Art ----------

GLYPHS = {
    "A": (" █████ ", "██   ██", "███████", "██   ██", "██   ██"),
    "D": ("██████ ", "██   ██", "██   ██", "██   ██", "██████ "),
    "E": ("███████", "██     ", "█████  ", "██     ", "███████"),
    "G": (" ██████", "██     ", "██  ███", "██   ██", " ██████"),
    "H": ("██   ██", "██   ██", "███████", "██   ██", "██   ██"),
    "I": ("██████", "  ██  ", "  ██  ", "  ██  ", "██████"),
    "L": ("██     ", "██     ", "██     ", "██     ", "███████"),
    "N": ("██   ██", "███  ██", "██ █ ██", "██  ███", "██   ██"),
    "O": (" █████ ", "██   ██", "██   ██", "██   ██", " █████ "),
    "P": ("██████ ", "██   ██", "██████ ", "██     ", "██     "),
    "R": ("██████ ", "██   ██", "██████ ", "██   ██", "██   ██"),
    "T": ("██████", "  ██  ", "  ██  ", "  ██  ", "  ██  "),
    "V": ("██   ██", "██   ██", "██   ██", " ██ ██ ", "  ███  "),
    "Y": ("██  ██", "██  ██", " ████ ", "  ██  ", "  ██  "),
    " ": ("  ", "  ", "  ", "  ", "  "),
}
NOISE = "█▓▒░#%&@$"
CONFETTI = "*+.o"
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
    CHAIR: "\033[38;5;211m",
    SECRETARY: "\033[38;5;179m",
    TREASURER: "\033[38;5;141m",
    OVERSEER: "\033[38;5;209m",
}
HUNGER_QUESTION = "How hungry are you right now?"
HUNGER_VOTES = (("Hungry", 12), ("Very hungry", 31), ("I ate the last survey", 3))
WAIT_QUESTION = "Who deserves tonight's ration? (The Overseer never reads surveys)"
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
    """Replace unsupported characters instead of crashing."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")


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


def gradient(rows, palette):
    """Give every row the next color of a 256-color palette."""
    return [colored(row, f"\033[38;5;{palette[number % len(palette)]}m")
            for number, row in enumerate(rows)]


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
        if not unicodedata.combining(char):
            width += 2 if unicodedata.east_asian_width(char) in "WF" else 1
    return width


def big_text(word):
    """Build a word from giant letters. Returns five rows of text."""
    return ["  " + "  ".join(GLYPHS[letter][row] for letter in word) for row in range(5)]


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
    return colored(first, HEADER_BAR + BOLD + WHITE) + "\n" + colored(second, HEADER_BAR + WHITE)


def notice(text, color=CHIP):
    """Return a centered line, like the date and system messages of a group."""
    if not sys.stdout.isatty():
        return text
    text = f" {text} "
    return " " * max(0, (chat_width() - display_width(text)) // 2) + colored(text, color)


def wrap_text(text, limit):
    """Split a text into rows, and keep its own line breaks."""
    return [row for line in text.split("\n") for row in textwrap.wrap(line, limit) or [""]]


def time_stamp(mine):
    """Return the parts of the message time, with two blue ticks if it is mine."""
    parts = [(time.strftime("%H:%M"), GREY)]
    return parts + [(" ✓✓", TICK_BLUE)] if mine else parts


def parts_width(parts):
    """Count the screen columns of (text, color) parts."""
    return sum(display_width(text) for text, _ in parts)


def chat_box(sender, lines, mine):
    """Draw a filled box. Every line is a pair: its left parts and its right parts."""
    background = MY_BUBBLE if mine else OTHER_BUBBLE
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


def bubble(sender, text, mine=False):
    """Return a chat bubble: mine on the right, the others on the left."""
    if not sys.stdout.isatty():
        return f"{sender}: {text}"
    limit = max(10, min(MAX_BUBBLE_WIDTH, screen_width() - 10))
    lines = [] if mine else [([(sender, BOLD + NAME_COLORS.get(sender, CYAN))], [])]
    lines += [([(row, WHITE)], []) for row in wrap_text(text, limit)]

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
    most = max(count for _, count in options)
    lines = [] if mine else [([(sender, BOLD + NAME_COLORS.get(sender, CYAN))], [])]
    lines += [([(row, BOLD + WHITE)], []) for row in wrap_text(question, width)]
    lines.append(([("✓ Select one or more", GREY)], []))
    for text, count in options:
        filled = (width - 2) * count // most if most else 0
        lines.append(([("○ " + text, WHITE)], [(str(count), WHITE)]))
        lines.append(([("  ", ""), ("━" * filled, POLL_GREEN),
                       ("━" * (width - 2 - filled), POLL_EMPTY)], []))
    lines.append(([], time_stamp(mine)))
    lines.append(([("─" * width, POLL_EMPTY)], []))
    for note in notes:
        lines += [([(row, WHITE)], []) for row in wrap_text(note, width)]
    if not notes:
        lines.append(([("View votes".center(width), BOLD + POLL_GREEN)], []))
    return chat_box(sender, lines, mine)


def type_bubble(sender, text):
    """Show a bubble that is typed slowly. Very long texts appear at once."""
    if not is_fancy() or len(text) > MAX_TYPED_LENGTH:
        print(bubble(sender, text))
        return
    step = max(1, len(text) // TYPING_STEPS)
    with Canvas() as canvas:
        for end in range(step, len(text) + step, step):
            canvas.draw(bubble(sender, text[:end]).split("\n"))
            time.sleep(TYPE_DELAY)


# ---------- Animation ----------

class Canvas:
    """Redraw a few lines in the same place, with the cursor hidden."""

    def __init__(self):
        self.height = 0

    def __enter__(self):
        print(HIDE_CURSOR, end="", flush=True)
        return self

    def __exit__(self, *_):
        print(SHOW_CURSOR, end="", flush=True)

    def draw(self, rows):
        """Move back up over the previous frame and print the next one."""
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
    eye = [
        "        ▄▄▄████████▄▄▄",
        "     ▄██▀▀          ▀▀██▄",
        "   ▄█▀" + middle + "▀█▄",
        "  ██" + " " * (7 + look) + large + " " * (7 - look) + "██",
        "   ▀█▄" + middle.replace("▄", "▀") + "▄█▀",
        "     ▀██▄▄          ▄▄██▀",
        "        ▀▀▀████████▀▀▀",
    ]
    return gradient(eye, FIRE)


def route_line(tick):
    """Draw a packet that travels from us, through the Depot, to the Overseer."""
    position = tick % (2 * TRACK_LENGTH)
    track = "─" * position + "●" + "─" * (2 * TRACK_LENGTH - position - 1)
    return colored(f"  YOU {track[:TRACK_LENGTH]} DEPOT {track[TRACK_LENGTH:]} OVERSEER", CYAN)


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
                rows = [""] + eye_scene(tick)
                if self.waiting_for_verdict:
                    rows.append(route_line(tick))
                    rows.append(colored("  The Overseer is typing" + "." * (tick // 3 % 4), GREEN))
                    chat = wait_poll(tick)
                else:
                    rows.append(colored("  The Overseer is online", GREEN))
                    chat = bubble(SECRETARY, WAIT_JOKES[tick // JOKE_FRAMES % len(WAIT_JOKES)])
                rows += [colored(status, BOLD)] + chat.split("\n")
                canvas.draw(rows)
                tick += 1
                if self.stop.wait(FRAME_DELAY):
                    break
            canvas.erase()

    def __enter__(self):
        if is_fancy():
            self.thread.start()
        else:
            print(self.message)
        return self

    def __exit__(self, *_):
        self.stop.set()
        if self.thread.is_alive():
            self.thread.join()


def scramble(row, chance):
    """Replace some of the visible characters with random noise."""
    return "".join(random.choice(NOISE) if char != " " and random.random() < chance else char
                   for char in row)


def reveal(word, palette):
    """Show giant letters that start as noise and slowly become readable."""
    rows = big_text(word)
    with Canvas() as canvas:
        for frame in range(REVEAL_FRAMES + 1):
            chance = 1 - frame / REVEAL_FRAMES
            canvas.draw(gradient([scramble(row, chance) for row in rows], palette))
            time.sleep(FRAME_DELAY / 2)


def confetti(length):
    """Return a row of random colored confetti."""
    return "".join(colored(random.choice(CONFETTI), random.choice(CONFETTI_COLORS))
                   if random.random() < CONFETTI_CHANCE else " " for _ in range(length))


def celebrate(word, palette):
    """Throw confetti above and below giant letters, never on top of them."""
    letters = gradient(big_text(word), palette)
    with Canvas() as canvas:
        for _ in range(CONFETTI_FRAMES):
            canvas.draw([confetti(FANCY_WIDTH - 1) for _ in range(2)] + [""] + letters
                        + [""] + [confetti(FANCY_WIDTH - 1) for _ in range(2)])
            time.sleep(FRAME_DELAY)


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
    if is_fancy():
        print(CLEAR_SCREEN)
        reveal("THE VAAD", NEON)
        print()
    print(chat_header())
    print(notice(time.strftime("%m/%d/%Y")))
    print(notice("The Overseer added you to the group"))
    print(bubble(CHAIR, SLOGANS[0]) + "\n")
    print(poll(CHAIR, HUNGER_QUESTION, HUNGER_VOTES) + "\n")
    print(bubble(SECRETARY, random.choice(SLOGANS[1:])) + "\n")


def show_step(current):
    """Show the progress line. Finding a Depot starts on a clean chat screen."""
    Spinner.waiting_for_verdict = current == 3
    if current == 2 and is_fancy():
        print(CLEAR_SCREEN + chat_header())

    parts = []
    for number, name in enumerate(STEPS, 1):
        if number < current:
            parts.append(colored(f"● {name}", GREEN))
        elif number == current:
            parts.append(colored(f"◉ {name}", BOLD + CYAN))
        else:
            parts.append(colored(f"○ {name}", DIM))
    print("\n" + " ── ".join(parts))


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
    print(bubble(clean_text(citizen), clean_text(petition), mine=True))
    print(notice("Your petition has been sent. Expect another survey soon."))


def show_error(error):
    """Print a communication failure."""
    print(colored(f"Communication failed: {clean_text(str(error))}", RED))
    print(colored("Nobody answered, as usual. Your petition is saved: "
                  "type # and its number to resend it.", RED))


def show_verdict(result, rival, rationale, seconds):
    """Reveal the decision, and then type the rationale as a chat message."""
    if result == GRANTED:
        title, line, color = "RATION GRANTED", random.choice(WIN_LINES), GREEN
        word, palette = "GRANTED", FOREST
        event = 'The Overseer added you to the group "Dinner Tonight"'
    elif result == DENIED:
        title, line, color = "RATION DENIED", random.choice(LOSS_LINES), RED
        word, palette = "DENIED", FIRE
        event = 'The Overseer removed you from the group "Dinner Tonight"'
    else:
        title, line, color = "OVERSEER UNAVAILABLE", random.choice(SILENT_LINES), YELLOW
        word, palette = "NO REPLY", SMOKE
        event = "The Overseer left your petition on read"

    if is_fancy():
        if result in (GRANTED, DENIED):
            print("\n" + notice("The Overseer has decided... Check your inbox!", YELLOW) + "\n")
            time.sleep(DRAMATIC_PAUSE)
        if result == GRANTED:
            celebrate(word, palette)
        else:
            print()
            reveal(word, palette)
        print()

    print(notice(event, color))
    sender = OVERSEER if result in (GRANTED, DENIED) else "Depot"
    type_bubble(sender, f"{title}\nRival: {clean_text(rival)}\nWaited: {seconds:.1f}s\n"
                        f"Rationale: {clean_text(rationale)}")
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
    logo = "\n".join(gradient(big_text("DEPOT"), NEON)) + "\n\n" if is_fancy() else ""
    return logo + chat_header(f"DEPOT: {clean_text(name)}",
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
