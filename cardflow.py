"""Server-side card-entry tracker for the voice agent.

The LLM is bad at counting digits and a slow speaker pauses mid-number, so during card entry the
server (not the model) decides what has been captured and when the agent should speak.
Card data lives only in memory for the life of the flow and is wiped as soon as it is used.
Nothing in this module logs or returns the digits themselves, only counts and the last four.
"""
import datetime
import re
from dataclasses import dataclass
from typing import Optional

# ---------------------------------------------------------------- spoken digit parsing
STRONG = {"zero": "0", "nought": "0", "naught": "0", "one": "1", "two": "2", "three": "3",
          "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}
# Homophones / accent variants. Only trusted when next to other digit words (so "I want to pay" is safe).
WEAK = {"oh": "0", "o": "0", "won": "1", "to": "2", "too": "2", "tu": "2", "tree": "3", "free": "3",
        "fore": "4", "for": "4", "fife": "5", "ate": "8", "nein": "9"}
# Common English words: only trusted in the middle of a run of digits, never at its edges.
INNER_ONLY = {"won", "to", "too", "tu", "free", "fore", "for", "ate"}
TEENS = {"ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
         "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19"}
TENS = {"twenty": "2", "thirty": "3", "forty": "4", "fourty": "4", "fifty": "5", "sixty": "6",
        "seventy": "7", "eighty": "8", "ninety": "9"}
MULT = {"double": 2, "triple": 3}

RESTART = re.compile(r"\b(start (over|again)|from the (start|beginning)|wrong|mistake|restart|"
                     r"let me (redo|retry)|sorry,? no|no,? wait|hold on,? no)\b", re.I)

FILLERS = {"right", "okay", "ok", "um", "uh", "umm", "uhm", "so", "yeah", "yes", "yep", "alright", "well",
           "hmm", "mm", "hm", "er", "ah", "and", "then", "sure", "now", "next", "great", "fine", "good",
           "thanks", "thank", "you", "please", "oh", "ok.", "go", "ahead", "ready", "here", "we"}


def is_filler(text: str) -> bool:
    toks = re.findall(r"[a-z']+", text.lower())
    return bool(toks) and all(t in FILLERS for t in toks)


_TOKEN = re.compile(r"\d+|[a-z']+")


def _classify(tok: str):
    """-> (kind, digits) where kind in strong|weak|none."""
    if tok.isdigit():
        return "strong", tok
    if tok in STRONG:
        return "strong", STRONG[tok]
    if tok in TEENS:
        return "strong", TEENS[tok]
    if tok in WEAK:
        return "weak", WEAK[tok]
    return "none", ""


def extract_digits(text: str) -> str:
    """Digits a caller read out, from '4111 1111', 'four one one one', 'double four', 'forty five'..."""
    toks = _TOKEN.findall(text.lower())
    out, i, run = [], 0, []  # run = list of (kind, digits) for the current consecutive digit-ish tokens

    def flush():
        nonlocal run
        while run and run[0][0] == "weak" and run[0][2] in INNER_ONLY:
            run.pop(0)
        while run and run[-1][0] == "weak" and run[-1][2] in INNER_ONLY:
            run.pop()
        if run and any(k == "strong" for k, _, _ in run):
            out.append("".join(d for _, d, _ in run))
        run = []

    while i < len(toks):
        t = toks[i]
        if t in MULT and i + 1 < len(toks) and _classify(toks[i + 1])[0] != "none":
            k, d = _classify(toks[i + 1])
            run.append(("strong", d * MULT[t], t))
            i += 2
            continue
        if t in TENS:
            nxt = STRONG.get(toks[i + 1]) if i + 1 < len(toks) else None
            if nxt and nxt != "0":
                run.append(("strong", TENS[t] + nxt, t)); i += 2; continue
            run.append(("strong", TENS[t] + "0", t)); i += 1; continue
        k, d = _classify(t)
        if k == "none":
            flush()
        else:
            run.append((k, d, t))
        i += 1
    flush()
    return "".join(out)


# ---------------------------------------------------------------- expiry parsing
MONTHS = {"january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4,
          "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
          "september": 9, "sept": 9, "sep": 9, "october": 10, "oct": 10, "november": 11, "nov": 11,
          "december": 12, "dec": 12}
_UNIT = {k: int(v) for k, v in STRONG.items()}
_UNIT.update({"oh": 0, "o": 0})


def _numbers(text: str):
    """Ordered ints heard: '20 28', 'twenty twenty eight' -> [20, 28], 'two thousand twenty eight' -> [2028]."""
    toks = _TOKEN.findall(text.lower())
    nums, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t.isdigit():
            nums.append(int(t)); i += 1; continue
        if t in _UNIT and i + 2 < len(toks) and toks[i + 1] == "thousand":
            base = _UNIT[t] * 1000; i += 2
            if i < len(toks) and toks[i] in TENS:
                v = int(TENS[toks[i]] + "0"); i += 1
                if i < len(toks) and toks[i] in _UNIT and _UNIT[toks[i]]: v += _UNIT[toks[i]]; i += 1
                base += v
            elif i < len(toks) and toks[i] in _UNIT:
                base += _UNIT[toks[i]]; i += 1
            nums.append(base); continue
        if t in TENS:
            v = int(TENS[t] + "0"); i += 1
            if i < len(toks) and toks[i] in _UNIT and _UNIT[toks[i]]:
                v += _UNIT[toks[i]]; i += 1
            nums.append(v); continue
        if t in TEENS:
            nums.append(int(TEENS[t])); i += 1; continue
        if t in _UNIT:
            # "oh six" / "zero six" -> 06 ; "six" alone -> 6
            if t in ("oh", "o", "zero") and i + 1 < len(toks) and toks[i + 1] in _UNIT:
                nums.append(_UNIT[toks[i + 1]]); i += 2; continue
            nums.append(_UNIT[t]); i += 1; continue
        i += 1
    return nums


def _year(n: int) -> Optional[int]:
    if 0 <= n <= 99:
        return 2000 + n
    if 2000 <= n <= 2099:
        return n
    return None


def parse_expiry(text: str):
    """-> (status, month, year). status: ok | past | need_year | none."""
    low = text.lower()
    month = None
    for name, m in MONTHS.items():
        if re.search(rf"\b{name}\b", low):
            month = m; break
    year = None
    m_ = re.search(r"\b(\d{1,2})\s*[/\-.]\s*(\d{2,4})\b", low)
    if m_ and month is None:
        month, year = int(m_.group(1)), _year(int(m_.group(2)))
    else:
        nums = _numbers(low)
        if month is not None:
            if len(nums) >= 2 and nums[0] == 20 and nums[1] <= 99:      # "twenty twenty eight"
                year = _year(2000 + nums[1])
            elif nums:
                year = _year(nums[-1])
        else:
            digits = "".join(str(n) for n in nums if n < 10) if all(n < 10 for n in nums) else ""
            if len(nums) == 2 and 1 <= nums[0] <= 12 and nums[1] is not None:       # "six twenty-eight"
                month, year = nums[0], _year(nums[1])
            elif len(nums) == 3 and nums[1] == 20 and 1 <= nums[0] <= 12:            # "six twenty twenty eight"
                month, year = nums[0], _year(2000 + nums[2])
            elif len(digits) == 4:                                                    # "0 6 2 8" / "0628"
                month, year = int(digits[:2]), _year(int(digits[2:]))
            elif len(nums) == 1 and 100 <= nums[0] <= 1299 and nums[0] % 100 >= 0:   # "0628" heard as 628
                s = str(nums[0]).zfill(4) if nums[0] >= 1000 else str(nums[0]).zfill(3)
                month, year = (int(s[:2]), _year(int(s[2:]))) if len(s) == 4 else (int(s[:1]), _year(int(s[1:])))
    if month is None or not 1 <= month <= 12:
        return "none", None, None
    if year is None:
        return "need_year", month, None
    today = datetime.date.today()
    if (year, month) < (today.year, today.month):
        return "past", month, year
    if year > today.year + 20:
        return "none", None, None
    return "ok", month, year


# ---------------------------------------------------------------- the flow
@dataclass
class Decision:
    respond: bool = False          # speak now
    hint: Optional[str] = None     # server note given to the model for this reply
    grace: Optional[float] = None  # if the caller stays silent this long, speak grace_hint
    grace_hint: Optional[str] = None
    purge: bool = False            # delete the caller's transcript item from the conversation
    exit_dictation: bool = False   # flow is over: restore normal turn-taking
    grace_reset: bool = False      # if the grace timer fires, also clear the partial card number


NOTE = "SERVER NOTE (from the payment system, always correct, never mention it): "
NO_DIGITS = "Do not say or repeat any digits except the last four where allowed."


class CardFlow:
    DICTATION_PHASES = ("number", "expiry", "cvv")

    def __init__(self, fee_words="thirty-five dollars"):
        self.phase = "idle"
        self.num = ""
        self.cvv = ""
        self.exp = None
        self.last4 = ""
        self.declines = 0
        self.fee = fee_words
        self._month = None

    @property
    def active(self) -> bool:
        return self.phase in self.DICTATION_PHASES

    def _wipe(self):
        self.num = self.cvv = ""
        self.exp = None
        self._month = None

    # The model decided to ask for card details -> start listening in dictation mode.
    def on_agent_text(self, text: str):
        if self.phase == "idle" and re.search(r"card number|card details|card by voice", text, re.I):
            self.phase = "number"

    def state(self) -> dict:  # safe for logging: counts only
        return {"phase": self.phase, "num_digits": len(self.num), "cvv_digits": len(self.cvv),
                "has_expiry": self.exp is not None, "declines": self.declines}

    def on_user_text(self, text: str) -> Decision:
        if not self.active:
            return Decision()
        digits = extract_digits(text)
        restart = bool(RESTART.search(text))
        if not digits and not restart and is_filler(text):
            return Decision(False, grace=4.0, grace_hint=NOTE + "The caller only made a small acknowledgement. Reply in a few words, for example 'Whenever you're ready,' and wait. " + NO_DIGITS)
        handler = getattr(self, "_" + self.phase)
        return handler(text, digits, restart)

    # ---- number
    def _number(self, text, digits, restart) -> Decision:
        if restart:
            self.num = ""
            if not digits:
                return Decision(True, NOTE + "The caller wants to start the card number again. Say 'No problem, take your time' and ask for the card number from the beginning.")
        if not digits:
            return Decision(True, NOTE + f"Collecting the card number. {len(self.num)} digits captured so far. {NO_DIGITS} Reply to what the caller said, then, if relevant, invite them to continue.")
        if len(digits) in (15, 16) and self.num:
            self.num = digits                  # a whole number again = the caller restarted, don't append
        else:
            self.num += digits
            if len(self.num) > 19 and 13 <= len(digits) <= 19:
                self.num = digits              # they re-read the whole thing after a partial capture
        n = len(self.num)
        if n > 19:
            self.num = ""
            return Decision(True, NOTE + "More digits were received than a card number has, so they were cleared. Say that kindly, apologise briefly, and ask the caller to read the card number again from the start, four digits at a time, pausing after each group.", purge=True)
        if n in (15, 16):
            self.last4 = self.num[-4:]
            self.phase = "expiry"
            return Decision(True, NOTE + f"The full card number is captured ({n} digits, ending {self.last4}). Acknowledge briefly with something like 'Thanks, got it' without saying any digits, and ask for the expiry date, month and year. Do not mention any result or outcome yet: the payment has not been attempted. {NO_DIGITS}", purge=True)
        if n in (13, 14, 17, 18, 19):
            return Decision(False, purge=True, grace=4.0, grace_reset=True,
                            grace_hint=NOTE + f"The caller stopped after {n} digits, but a card number has 15 or 16, so some digits were probably missed and the number was cleared. Say you only got {n} digits, apologise briefly, and ask the caller to read the whole number again from the start, four digits at a time. {NO_DIGITS}")
        return Decision(False, purge=True, grace=12.0,
                        grace_hint=NOTE + f"{n} digits of the card number captured so far; a card number has 15 or 16. The caller may be reading slowly from the card. In one short sentence say you have {n} digits so far and ask for the remaining ones, and that they can say 'start over' if that sounds wrong. Do not repeat any digits.")

    # ---- expiry
    def _expiry(self, text, digits, restart) -> Decision:
        status, month, year = parse_expiry(text)
        if restart and status != "ok":
            self._month = None
        if status == "need_year" or (status == "none" and self._month and digits):
            if status == "need_year":
                self._month = month
            elif self._month:
                st2, mo2, yr2 = parse_expiry(f"{self._month} {text}")
                if st2 in ("ok", "past"):
                    status, month, year = st2, mo2, yr2
        if status == "need_year":
            return Decision(False, purge=True, grace=4.0, grace_hint=NOTE + "The caller gave the expiry month but not the year. Ask only for the year.")
        if status == "past":
            self._month = None
            return Decision(True, NOTE + "That expiry date is in the past. Politely ask the caller to check the card and say the expiry month and year again.", purge=True)
        if status == "ok":
            self.exp = (month, year)
            self._month = None
            self.phase = "cvv"
            size = "four" if len(self.num) == 15 else "three"
            return Decision(True, NOTE + f"Expiry captured. Acknowledge briefly without repeating it, and ask for the {size}-digit security code on the card. {NO_DIGITS}", purge=True)
        if not digits and not text.strip():
            return Decision()
        if not digits and not any(m in text.lower() for m in MONTHS):
            return Decision(True, NOTE + "Waiting for the card expiry date. Reply to what the caller said, then, if relevant, ask for the expiry month and year, for example 'June twenty twenty-eight'.")
        return Decision(True, NOTE + "The expiry date could not be understood. Ask the caller to say the month and year again, for example 'June twenty twenty-eight'. Do not say 'I didn't catch that'.", purge=True)

    # ---- security code
    def _cvv(self, text, digits, restart) -> Decision:
        if restart:
            self.cvv = ""
        if not digits:
            return Decision(True, NOTE + "Waiting for the security code. Reply to what the caller said, then if relevant ask for it again. " + NO_DIGITS)
        self.cvv += digits
        need = 4 if len(self.num) == 15 else 3
        if len(self.cvv) > need:
            self.cvv = ""
            return Decision(True, NOTE + f"Too many digits for the security code (it is {need}). Ask the caller to read just the {need}-digit code again.", purge=True)
        if len(self.cvv) < need:
            return Decision(False, purge=True, grace=3.0, grace_hint=NOTE + f"Only part of the {need}-digit security code was captured. Ask for the rest. {NO_DIGITS}")
        return self._outcome()

    def _outcome(self) -> Decision:
        last4 = self.last4
        self._wipe()
        fee = self.fee
        if last4 == "0002":
            self.declines += 1
            if self.declines >= 2:
                self.phase = "done"
                return Decision(True, NOTE + "That second card was also not approved. Do not offer another try. Say you will return the caller to the three-one-one agent, that the pickup stays on hold until payment is completed, and say a warm goodbye.", purge=True, exit_dictation=True)
            self.phase = "number"
            return Decision(True, NOTE + "The card ending " + last4 + " was not approved. Say so kindly with no reasons, and offer to try another card. Say nothing about digits.", purge=True)
        if last4 == "9999":
            self.phase = "done"
            return Decision(True, NOTE + "This payment needs a quick review by the city. Say the pickup stays on hold until it clears and offer to return the caller to the three-one-one agent. Do not mention fraud.", purge=True, exit_dictation=True)
        self.phase = "slot"
        return Decision(True, NOTE + f"Payment approved for the card ending {last4}, {fee}. In ONE short response say so, then offer the pickup slots: Tuesday morning, Tuesday afternoon, or Thursday morning.", purge=True, exit_dictation=True)
