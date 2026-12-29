"""Everything the user sees. This file does not use the network."""

import itertools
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

# ---------- Easy to change: speed, colors, art and texts ----------

TYPE_DELAY = 0.025
MAX_TYPE_TIME = 8
SPIN_DELAY = 0.15
DRAMATIC_PAUSE = 1.5
BAR_WIDTH = 30
PREVIEW_LENGTH = 60
MIN_PANEL_WIDTH = 46
MAX_TEXT_WIDTH = 90

BLUE = "\033[94m"
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"
CLEAR_LINE = "\033[K"

# The three Terminal states from the assignment, in order.
STEPS = ("Write a petition", "Find a Depot", "Wait for the verdict")

# The r prefix keeps every backslash as a normal character. A raw string cannot
# end with a backslash, so two of the rows end with a space.
OVERSEER_EYE = (
    r"      ___________",
    r"   .-'  _______  '-.",
    r"  /   .'  ___  '.   \ ",
    r" |   |   ( O )   |   |",
    r"  \   '._______.'   /",
    r"   '-.___________.-'",
)

SLOGANS = (
    "Welcome! We are the Vaad. Tell us why you deserve a ration, and naturally, we'll send out a survey.",
    "We promise this is our last email. Probably.",
    "Behind every successful Vaad is an unanswered WhatsApp message.",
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


# ---------- Building blocks ----------

def prepare_output():
    """Replace unsupported characters instead of crashing."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")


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
        if not unicodedata.combining(char):
            width += 2 if unicodedata.east_asian_width(char) in "WF" else 1
    return width


def screen_width():
    """Return the current width of the terminal window."""
    return shutil.get_terminal_size().columns


def panel(title, lines, color=BLUE):
    """Return a box with a title and several lines."""
    # Keep the box inside the window: the borders and spaces take 4 columns.
    limit = max(10, min(MAX_TEXT_WIDTH, screen_width() - 5))
    title = textwrap.shorten(title, limit, placeholder="...")
    lines = [part for line in lines for part in textwrap.wrap(line, limit) or [""]]
    widths = [display_width(line) for line in [title] + lines]
    width = max([min(MIN_PANEL_WIDTH, limit)] + widths)

    def row(text):
        return "║ " + text + " " * (width - display_width(text)) + " ║"

    border = "═" * (width + 2)
    rows = ["╔" + border + "╗", row(title), "╠" + border + "╣"]
    rows += [row(line) for line in lines]
    rows.append("╚" + border + "╝")
    rows = [colored(line, color) for line in rows]
    rows[1] = colored(rows[1], BOLD)   # rows[1] is the title
    return "\n".join(rows)


def usage_bar(part, whole):
    """Return a bar such as [███░░░] that shows part out of whole."""
    filled = min(BAR_WIDTH, int(BAR_WIDTH * part / whole)) if whole else 0
    return "[" + "█" * filled + "░" * (BAR_WIDTH - filled) + "]"


def typewriter(text):
    """Print slowly, but never spend more than MAX_TYPE_TIME on one text."""
    if not sys.stdout.isatty():
        print(text)
        return

    # Break lines between words instead of in the middle of a word.
    text = textwrap.fill(text, max(1, min(MAX_TEXT_WIDTH, screen_width() - 1)))
    delay = min(TYPE_DELAY, MAX_TYPE_TIME / max(1, len(text)))
    for char in text:
        print(char, end="", flush=True)
        time.sleep(delay)
    print()


class Spinner:
    """Show an animation and the elapsed time until the 'with' block ends."""

    def __init__(self, message):
        self.message = message
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        started = time.monotonic()
        for frame in itertools.cycle("|/-\\"):
            seconds = int(time.monotonic() - started)
            # A line wider than the window would wrap and leave copies behind,
            # so it is cut. The time comes first, so it always stays visible.
            line = f"{frame} {seconds}s {self.message}"
            line = line[:max(1, screen_width() - 1)]
            print("\r" + CLEAR_LINE + colored(line, BLUE), end="", flush=True)
            # wait() sleeps between frames, so this is not busy-waiting.
            if self.stop.wait(SPIN_DELAY):
                break
        print("\r" + CLEAR_LINE, end="", flush=True)

    def __enter__(self):
        if sys.stdout.isatty():
            self.thread.start()
        else:
            print(self.message)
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


def ask_petition(entries):
    """Petition composer: write a new petition or reuse a previous one."""
    options = sorted(entries[-10:], key=lambda entry: not entry["won"])
    if options:
        print("\nPrevious petitions (winners first):")
        for number, entry in enumerate(options, 1):
            if entry["won"] is None:   # the round failed, nobody decided
                mark = colored("FAIL", YELLOW)
            elif entry["won"]:
                mark = colored("WON ", GREEN)
            else:
                mark = colored("LOST", RED)
            print(f"  #{number} {mark} {shorten(entry['text'])}")
        print("Write a new petition, or type # and a number to reuse one.")

    while True:
        petition = read_text("Petition (tell the Vaad why you deserve today's ration): ")

        # Only a complete "#number" is a choice; other text is a petition.
        choice = re.fullmatch(r"#([0-9]{1,3})", petition)
        if options and choice:
            number = int(choice.group(1))
            if not 1 <= number <= len(options):
                print(f"Choose a number from #1 to #{len(options)}.")
                continue
            petition = options[number - 1]["text"]

        # Check the byte length, not the number of characters.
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
    print(panel("RATION TERMINAL - THE VAAD", [SLOGANS[0], random.choice(SLOGANS[1:])]))


def show_step(current):
    """Show the three states: finished in green, current in bold, next ones dim."""
    parts = []
    for number, name in enumerate(STEPS, 1):
        if number < current:
            parts.append(colored(f"[x] {name}", GREEN))
        elif number == current:
            parts.append(colored(f"[>] {name}", BOLD))
        else:
            parts.append(colored(f"[ ] {name}", DIM))
    print("\n" + "  ".join(parts))


def show_started(preferred_name):
    """Announce that the Terminal is looking for a Depot."""
    print(colored("Terminal started, listening for offers...", BLUE))
    if preferred_name:
        print(f"Looking only for Depot {clean_text(preferred_name)}")


def show_offer(depot_name, ip):
    """Print the selected offer."""
    print(colored(f"Received offer from Depot {clean_text(depot_name)} at {ip}", GREEN))


def show_error(error):
    """Print a communication failure."""
    print(colored(f"Communication failed: {clean_text(str(error))}", RED))
    print(colored("Nobody answered, as usual. Your petition is saved: type # and its number to resend it.", RED))


def show_verdict(result, rival, rationale, seconds):
    """Reveal the decision, and then type the rationale slowly."""
    # Without a decision (result 0xF) there is nothing to reveal.
    if sys.stdout.isatty() and result in (GRANTED, DENIED):
        print()
        for row in OVERSEER_EYE:
            print(colored(row, YELLOW))
        print(colored("The Overseer has decided... Check your inbox!", YELLOW))
        time.sleep(DRAMATIC_PAUSE)

    if result == GRANTED:
        title, line, color = "RATION GRANTED", random.choice(WIN_LINES), GREEN
    elif result == DENIED:
        title, line, color = "RATION DENIED", random.choice(LOSS_LINES), RED
    else:
        title, line, color = "OVERSEER UNAVAILABLE", random.choice(SILENT_LINES), YELLOW

    print(panel(title, [f"Rival: {clean_text(rival)}",
                        f"Waited: {seconds:.1f}s", line], color))
    typewriter(f"Rationale: {clean_text(rationale)}")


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
    print(panel("Vaad Productivity Report - Yes, We Actually Work.", lines, YELLOW))
    print()


# ---------- Depot output ----------

def depot_banner(name):
    """Return the opening screen of the Depot."""
    return panel(f"DEPOT: {clean_text(name)}", ["Rationing food, one unnecessary survey at a time."])


def depot_dashboard(values):
    """Return the Depot statistics as a panel."""
    return panel("Vaad Management Report - We Deserve Academic Credits.", [
        f"Petitions received:       {values['received']}",
        f"Pairs judged:             {values['judged']}",
        f"Fake rivals used:         {values['fakes']}",
        f"Overseer errors survived: {values['errors']}",
        f"Slowest verdict tonight:  {values['slowest']:.1f}s",
        f"Uptime:                   {values['uptime'] / 60:.1f} min",
    ], YELLOW)
