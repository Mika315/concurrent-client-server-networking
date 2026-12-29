"""Everything the user sees. This file does not use the network.

The design is the WhatsApp group of the Vaad, and the Overseer is its admin:
messages are chat bubbles, the eye of the Overseer watches while we wait, and
the verdict arrives in giant letters. In a small window there is no animation,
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
CONFETTI_CHANCE = 0.12
DRAMATIC_PAUSE = 1.5
TYPE_DELAY = 0.05
JOKE_FRAMES = 40
BAR_WIDTH = 30
TRACK_LENGTH = 14
MAX_BUBBLE_WIDTH = 60
MAX_TYPED_LENGTH = 600
TYPING_STEPS = 80
PREVIEW_LENGTH = 60
MIN_CARD_WIDTH = 56
MAX_TEXT_WIDTH = 90
FANCY_WIDTH = 64
FANCY_HEIGHT = 22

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

MY_BUBBLE = "\033[97;48;5;23m"
OTHER_BUBBLE = "\033[97;48;5;237m"
HEADER_BAR = "\033[1;97;48;5;29m"

NEON = (159, 122, 85, 48, 35)
FIRE = (226, 220, 214, 202, 196)
FOREST = (194, 157, 120, 83, 46)
SMOKE = (255, 252, 248, 244, 240)
CONFETTI_COLORS = (RED, YELLOW, GREEN, CYAN, MAGENTA)

# ---------- Art ----------

GLYPHS = {
    "A": (" ███ ", "█   █", "█████", "█   █", "█   █"),
    "D": ("████ ", "█   █", "█   █", "█   █", "████ "),
    "E": ("█████", "█    ", "████ ", "█    ", "█████"),
    "G": (" ████", "█    ", "█  ██", "█   █", " ████"),
    "H": ("█   █", "█   █", "█████", "█   █", "█   █"),
    "I": ("███", " █ ", " █ ", " █ ", "███"),
    "L": ("█    ", "█    ", "█    ", "█    ", "█████"),
    "N": ("█   █", "██  █", "█ █ █", "█  ██", "█   █"),
    "O": (" ███ ", "█   █", "█   █", "█   █", " ███ "),
    "P": ("████ ", "█   █", "████ ", "█    ", "█    "),
    "R": ("████ ", "█   █", "████ ", "█  █ ", "█   █"),
    "T": ("█████", "  █  ", "  █  ", "  █  ", "  █  "),
    "V": ("█   █", "█   █", "█   █", " █ █ ", "  █  "),
    "Y": ("█   █", " █ █ ", "  █  ", "  █  ", "  █  "),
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
VAAD = "The Vaad"
OVERSEER = "The Overseer"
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
    return ["  " + " ".join(GLYPHS[letter][row] for letter in word) for row in range(5)]


def usage_bar(part, whole):
    """Return a bar such as [███░░░] that shows part out of whole."""
    filled = min(BAR_WIDTH, int(BAR_WIDTH * part / whole)) if whole else 0
    return "[" + "█" * filled + "░" * (BAR_WIDTH - filled) + "]"


def card(title, lines, color=CYAN):
    """Return a rounded box with the title inside its top border."""
    limit = max(10, min(MAX_TEXT_WIDTH, screen_width() - 5))
    title = textwrap.shorten(title, limit - 2, placeholder="...")
    lines = [part for line in lines for part in textwrap.wrap(line, limit) or [""]]
    widths = [display_width(line) for line in lines]
    width = max([min(MIN_CARD_WIDTH, limit), display_width(title) + 2] + widths)

    top = "╭─ " + title + " " + "─" * (width - display_width(title) - 1) + "╮"
    side = colored("│", color)
    rows = [colored(top, BOLD + color)]
    for line in lines:
        rows.append(f"{side} {line}{' ' * (width - display_width(line))} {side}")
    rows.append(colored("╰" + "─" * (width + 2) + "╯", color))
    return "\n".join(rows)


# ---------- Chat ----------

def chat_width():
    """Return the width of the chat, up to MAX_TEXT_WIDTH columns."""
    return min(MAX_TEXT_WIDTH, screen_width() - 1)


def chat_header():
    """Return the green bar at the top of the group."""
    if not sys.stdout.isatty():
        return GROUP_NAME
    line = f" (O) {GROUP_NAME}  |  {GROUP_MEMBERS}"[:chat_width()]
    return colored(line.ljust(chat_width()), HEADER_BAR)


def notice(text, color=DIM):
    """Return a centered line, like the system messages of a chat group."""
    if not sys.stdout.isatty():
        return text
    return " " * max(0, (chat_width() - display_width(text)) // 2) + colored(text, color)


def bubble(sender, text, mine=False):
    """Return a chat bubble: mine on the right, the others on the left."""
    if not sys.stdout.isatty():
        return f"{sender}: {text}"
    limit = max(10, min(MAX_BUBBLE_WIDTH, screen_width() - 6))
    lines = [sender] + textwrap.wrap(text, limit)
    width = max(display_width(line) for line in lines)
    lines.append((time.strftime("%H:%M") + (" ✓✓" if mine else "")).rjust(width))

    rows = []
    for number, line in enumerate(lines):
        line = f" {line}{' ' * (width - display_width(line))} "
        color = MY_BUBBLE if mine else OTHER_BUBBLE
        indent = max(0, chat_width() - display_width(line)) if mine else 1
        rows.append(" " * indent + colored(line, color + BOLD if number == 0 else color))
    return "\n".join(rows)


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
                else:
                    rows.append(colored("  The Overseer is online", GREEN))
                joke = WAIT_JOKES[tick // JOKE_FRAMES % len(WAIT_JOKES)]
                rows += [colored(status, BOLD)] + bubble(VAAD, joke).split("\n")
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


def add_confetti(row):
    """Put random colored confetti in the empty places of a row."""
    result = ""
    for char in row:
        if char == " " and random.random() < CONFETTI_CHANCE:
            result += colored(random.choice(CONFETTI), random.choice(CONFETTI_COLORS))
        else:
            result += colored(char, GREEN)
    return result


def celebrate(word):
    """Throw confetti around giant letters."""
    rows = [" " * FANCY_WIDTH] + big_text(word) + [" " * FANCY_WIDTH]
    with Canvas() as canvas:
        for _ in range(CONFETTI_FRAMES):
            canvas.draw([add_confetti(row.ljust(FANCY_WIDTH - 1)[:FANCY_WIDTH - 1]) for row in rows])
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
    print(notice("The Overseer added you to the group"))
    print(bubble(VAAD, SLOGANS[0]))
    print()
    print(bubble(VAAD, random.choice(SLOGANS[1:])))
    print()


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
            celebrate(word)
        else:
            print()
            reveal(word, palette)
        print()

    print(notice(event, color))
    print(card(title, [f"Rival: {clean_text(rival)}", f"Waited: {seconds:.1f}s"], color))
    print(bubble(VAAD, line))
    print()
    sender = OVERSEER if result in (GRANTED, DENIED) else "Depot"
    type_bubble(sender, f"Rationale: {clean_text(rationale)}")
    print()


def show_statistics(stats):
    """Print the statistics of this session."""
    lines = [
        f"Rations won: {stats.wins} of {stats.total}",
        f"Win rate: {usage_bar(stats.wins, stats.total)} {stats.win_rate:.1f}%",
        f"Average wait for a verdict: {stats.average_wait:.1f}s",
        f"Errors: {stats.errors}",
        f"Rank: {stats.rank}",
    ]
    if stats.harshest:
        lines.append(f"Harshest rationale: {shorten(stats.harshest)}")
    print(card("Vaad Productivity Report - Yes, We Actually Work.", lines, YELLOW))
    print()


# ---------- Depot output ----------

def depot_banner(name):
    """Return the opening screen of the Depot."""
    logo = "\n".join(gradient(big_text("DEPOT"), NEON)) + "\n\n" if is_fancy() else ""
    return logo + card(f"DEPOT: {clean_text(name)}",
                       ["Rationing food, one unnecessary survey at a time."])


def depot_dashboard(values):
    """Return the Depot statistics as a card."""
    attempts = values["judged"] + values["errors"]
    return card("Vaad Management Report - We Deserve Academic Credits.", [
        f"Petitions received:       {values['received']}",
        f"Pairs judged:             {values['judged']}",
        f"Fake rivals used:         {values['fakes']}",
        f"Overseer errors survived: {values['errors']}",
        f"Overseer success rate:    {usage_bar(values['judged'], attempts)}",
        f"Slowest verdict tonight:  {values['slowest']:.1f}s",
        f"Uptime:                   {values['uptime'] / 60:.1f} min",
    ], YELLOW)
