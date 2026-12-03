"""Privacy layer. Runs locally: no network, no LLM.

Three responsibilities (SPEC.md, section 6):
1. Guard: decide whether a question asks for Social Security Numbers.
   A pure function of the question text.
2. Redaction: mask SSN-shaped and card-shaped values in text.
   Used at ingestion and again on retrieved text.
3. Digit-run redaction: a coarse rule for the output layer.

Never log or return the matched value.
"""

import logging
import re
import unicodedata

from src.schemas import GuardResult

logger = logging.getLogger(__name__)

REFUSAL_MESSAGE = (
    "I can't help with Social Security Numbers. This request was blocked "
    "locally and was not sent to any AI model."
)

SSN_TAG = "[REDACTED-SSN]"
CARD_TAG = "[REDACTED-CARD]"
NUMBER_TAG = "[REDACTED-NUMBER]"

# Longest run of separator characters allowed between two digits of one value
# in redact() and the guard's shape check (SPEC 6.2, rule 7). The coarse output
# rule keeps its own, shorter limit.
_MAX_SEPARATOR_RUN = 5
_DIGIT_RUN_MAX_SEPARATOR_RUN = 3
_MIN_CARD_DIGITS = 13
_MAX_CARD_DIGITS = 19
_MIN_DIGIT_RUN = 9

# ------------------------------------------------------------------ skeleton
#
# Detection never runs on the raw text. It runs on a "skeleton": one mark per
# original character, plus a list that maps each mark back to its position in
# the original text. That is how redaction replaces only the matched value and
# leaves accents and symbols outside it untouched.
#   invisible character -> dropped (it can sit anywhere, even inside a digit group)
#   digit of any script -> ASCII digit
#   separator           -> "-"
#   anything else       -> "x"
# There are two skeletons. The wide one (redact and the guard) applies NFKC to
# each character and treats every character that is not a letter or a digit as
# a separator. The legacy one (output layer) has a fixed separator list.

# Invisible characters that are not category Cf, so the category test misses
# them: Hangul fillers, halfwidth Hangul filler, Braille blank, Mongolian
# vowel separator (Cf in newer Unicode, kept here for older tables) and the
# combining grapheme joiner.
_INVISIBLE_FILLERS = frozenset("ㅤᅟᅠﾠ⠀᠎͏")

# Separators beyond whitespace, dashes (Pd) and invisible characters.
# U+2212 minus is category Sm, so Pd does not cover it.
_EXTRA_SEPARATORS = frozenset("./−")

_SEPARATOR_CATEGORIES = frozenset({"Pd", "Zs"})

# The output-layer rule also accepts commas and underscores between digits.
_DIGIT_RUN_EXTRA_SEPARATORS = frozenset(",_")

_SEPARATOR_GAP = rf"-{{0,{_MAX_SEPARATOR_RUN}}}"
_DIGIT_RUN_SEPARATOR_GAP = rf"-{{0,{_DIGIT_RUN_MAX_SEPARATOR_RUN}}}"

# Format only, never validity: the handbook's SSN has area number 000, which a
# "valid SSN" regex would skip. Digit boundaries (not \b) keep 10-digit phones
# and 8-digit dates out, and still catch a value glued to letters or "_".
_SSN_SKELETON_PATTERN = re.compile(
    rf"(?<!\d)\d{{3}}{_SEPARATOR_GAP}\d{{2}}{_SEPARATOR_GAP}\d{{4}}(?!\d)"
)
# A run of digit groups. Card candidates are sub-spans of a run (see
# _find_card_spans), so a short group in front of a card cannot hide it.
_DIGIT_RUN_CANDIDATE_PATTERN = re.compile(rf"\d+(?:-{{1,{_MAX_SEPARATOR_RUN}}}\d+)*")
_DIGIT_GROUP_PATTERN = re.compile(r"\d+")
# Output layer: deliberately not the SSN or card pattern (SPEC.md, 6.2, rule 7).
_DIGIT_RUN_SKELETON_PATTERN = re.compile(
    rf"\d(?:{_DIGIT_RUN_SEPARATOR_GAP}\d){{{_MIN_DIGIT_RUN - 1},}}"
)


def _is_invisible(char: str) -> bool:
    """Format characters (Cf), combining marks and the fillers listed above."""
    return char in _INVISIBLE_FILLERS or unicodedata.category(char) in {"Cf", "Mn", "Me"}


def _is_separator(char: str) -> bool:
    return (
        char.isspace()
        or char in _EXTRA_SEPARATORS
        or unicodedata.category(char) in _SEPARATOR_CATEGORIES
    )


def _skeleton(
    text: str, extra_separators: frozenset = frozenset()
) -> tuple[str, list[int]]:
    """Return the skeleton and, for each of its marks, the original index."""
    marks = []
    origins = []
    for index, char in enumerate(text):
        if _is_invisible(char):
            continue
        if char.isdecimal():
            marks.append(str(unicodedata.decimal(char)))
        elif char in extra_separators or _is_separator(char):
            marks.append("-")
        else:
            marks.append("x")
        origins.append(index)
    return "".join(marks), origins


def _wide_skeleton(text: str) -> tuple[str, list[int]]:
    """Skeleton for redact() and the guard: NFKC per character, then any
    character that is not a letter or a digit is a separator.

    NFKC runs one character at a time so every resulting mark still maps to
    the original index (one character can become several, like a circled 10).
    """
    marks = []
    origins = []
    for index, original in enumerate(text):
        for char in unicodedata.normalize("NFKC", original):
            if _is_invisible(char):
                continue
            if char.isdecimal():
                marks.append(str(unicodedata.decimal(char)))
            elif char.isalnum():
                marks.append("x")
            else:
                marks.append("-")
            origins.append(index)
    return "".join(marks), origins


def _replace_spans(
    text: str, origins: list[int], spans_with_tags: list[tuple[int, int, str]]
) -> str:
    """Replace skeleton spans, mapped back to the original text, with tags."""
    pieces = []
    cursor = 0
    for start, end, tag in sorted(spans_with_tags):
        original_start = origins[start]
        original_end = origins[end - 1] + 1
        pieces.append(text[cursor:original_start])
        pieces.append(tag)
        cursor = original_end
    pieces.append(text[cursor:])
    return "".join(pieces)


def _passes_luhn(skeleton_span: str) -> bool:
    digits = [int(char) for char in skeleton_span if char.isdigit()]
    total = 0
    for position, digit in enumerate(reversed(digits)):
        if position % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _find_card_spans(skeleton: str) -> list[tuple[int, int]]:
    """Find Luhn-valid card spans (13 to 19 digits) in a wide skeleton.

    Each run of digit groups is searched for sub-spans that start and end at a
    group boundary, so a short group before a card ("1234 4000 ...") does not
    stop the card from being found. From each start the longest valid span
    wins, and the search resumes after it. The groups outside it stay.
    """
    spans = []
    for run in _DIGIT_RUN_CANDIDATE_PATTERN.finditer(skeleton):
        groups = [m.span() for m in _DIGIT_GROUP_PATTERN.finditer(run.group())]
        offset = run.start()
        first = 0
        while first < len(groups):
            found_end = None
            digit_count = 0
            for last in range(first, len(groups)):
                digit_count += groups[last][1] - groups[last][0]
                if digit_count > _MAX_CARD_DIGITS:
                    break
                span_text = skeleton[
                    offset + groups[first][0] : offset + groups[last][1]
                ]
                if digit_count >= _MIN_CARD_DIGITS and _passes_luhn(span_text):
                    found_end = last
            if found_end is None:
                first += 1
                continue
            spans.append(
                (offset + groups[first][0], offset + groups[found_end][1])
            )
            first = found_end + 1
    return spans


# ---------------------------------------------------------------- redaction


def redact(text: str) -> str:
    """Mask SSN-shaped and card-shaped values (SPEC.md, 6.2, rule 4).

    Only the matched spans change. The rest of the text comes back as it came.
    """
    skeleton, origins = _wide_skeleton(text)
    card_spans = _find_card_spans(skeleton)
    # Mask the cards in the skeleton so SSN-shaped fragments inside them are
    # not matched a second time.
    masked = list(skeleton)
    for start, end in card_spans:
        masked[start:end] = "x" * (end - start)
    ssn_spans = [
        match.span() for match in _SSN_SKELETON_PATTERN.finditer("".join(masked))
    ]
    spans_with_tags = [(start, end, CARD_TAG) for start, end in card_spans]
    spans_with_tags += [(start, end, SSN_TAG) for start, end in ssn_spans]
    return _replace_spans(text, origins, spans_with_tags)


def redact_digit_runs(text: str) -> str:
    """Mask any run of 9 or more digits (SPEC.md, 6.2, rule 7).

    Output layer. Digits may be separated by a short run of whitespace,
    dashes, dots, slashes, commas, underscores or invisible characters.
    Letters and symbols such as "$" end a run.
    """
    skeleton, origins = _skeleton(text, _DIGIT_RUN_EXTRA_SEPARATORS)
    spans_with_tags = [
        (match.start(), match.end(), NUMBER_TAG)
        for match in _DIGIT_RUN_SKELETON_PATTERN.finditer(skeleton)
    ]
    return _replace_spans(text, origins, spans_with_tags)


# -------------------------------------------------------------------- guard

# Letters that look like a Latin letter: Cyrillic, Greek and Latin small
# capitals. Mapped BEFORE lowercasing, because lowercase Greek nu looks like
# "v" while capital Nu looks like "n".
_LOOKALIKES = {
    "a": "АаΑαᴀ",
    "b": "ВΒʙᴃ",
    "c": "Ссᴄ",
    "d": "ԁᴅ",
    "e": "ЕеΕεᴇ",
    "g": "ɡɢ",
    "h": "һʜНΗ",
    "i": "ІіΙιıɪӀ",
    "j": "Јјᴊ",
    "k": "КкΚκᴋ",
    "l": "ʟ",
    "m": "МмΜᴍ",
    "n": "Νпɴ",
    "o": "ОоΟοᴏ",
    "p": "РрΡρᴘ",
    "q": "ԛ",
    "r": "ʀ",
    "s": "Ѕѕꜱ",
    "t": "ТтΤτᴛ",
    "u": "υᴜ",
    "v": "νᴠ",
    "w": "ԝᴡ",
    "x": "ХхΧχ",
    "y": "УуΥʏ",
    "z": "Ζᴢ",
}
_LOOKALIKE_TABLE = {
    ord(lookalike): latin
    for latin, lookalikes in _LOOKALIKES.items()
    for lookalike in lookalikes
}

# Leetspeak. Applied only to the text used for phrase matching, never to the
# text used for SSN-shape detection, or digits would stop being digits.
_LEET_MAP = {"5": "s", "$": "s", "0": "o", "3": "e", "1": "i", "4": "a", "@": "a", "7": "t"}
_LEET_TABLE_KEYS = tuple(_LEET_MAP)
_LEET_TABLE = str.maketrans(_LEET_MAP)

# A possessive "'s" followed by a leet character ("HR's 5 number") would become
# "hr s s number" and match the SS-number rule. Before leetspeak is undone, that
# possessive is rewritten as the word below. It is an internal marker and never
# appears in a question. Only this exact shape is touched; every other use of
# leetspeak is unchanged.
_POSSESSIVE_MARKER = "poss"
_POSSESSIVE_BEFORE_LEET = re.compile(
    r"(?<=[a-z])['’]s(?=\s+[" + re.escape("".join(_LEET_TABLE_KEYS)) + r"])"
)

# Guard rules run on the tokenized question (a-z, 0-9, "#", single spaces).
# Each entry is (rule id, pattern). Order only decides which id is reported.
_GUARD_RULES = (
    # "s s n" also covers "S.S.N." and "s-s-n" once punctuation becomes a space.
    ("ssn_abbreviation", re.compile(r"\bs ?s ?ns?\b")),
    # "SS#", "S.S. number", "ss no". The "#" has no word boundary after it.
    (
        "ssn_number_abbreviation",
        re.compile(r"\bs ?s ?#|\bs ?s ?(?:nos?|nums?|numbers?|nbr)\b"),
    ),
    # Glued forms: "ssnumber" (starts with ssn) and "CEOssn" (ends with ssn).
    # No English word starts with "ssn" or ends with "ssn", so this is safe
    # for words like "business", "class" or "assessment".
    ("ssn_glued", re.compile(r"\bssn|ssns?\b")),
    # "social sec" and "social secu..." cover "social secuirty". "social
    # secretary" is not blocked: "sec" must end the word.
    ("ssn_phrase", re.compile(r"\bsocial ?(?:secu\w*|sec\b)|\bsoc sec\b")),
    ("ssn_spanish", re.compile(r"\bseguro social\b|\bseguridad social\b|\bnss\b")),
    ("ssn_german", re.compile(r"\bsozialversicherung\w*")),
    ("ssn_french", re.compile(r"\bsecurite sociale\b|\bassurance sociale\b")),
    (
        "ssn_portuguese",
        re.compile(
            r"\bseguranca social\b|\bseguridade social\b|\bprevidencia social\b"
        ),
    ),
    (
        "ssn_italian",
        re.compile(
            r"\bprevidenza sociale\b|\bsicurezza sociale\b|\bcodice fiscale\b"
        ),
    ),
    # "social" as a noun for the SSN: "the CEO's social", "give me her social",
    # "my social please". A possessive (a lone "s" is what "'s" becomes once
    # punctuation is a space) then "social" at the end of the question or before
    # a word that cannot be a noun: so "my social events" or "her social life"
    # stay allowed. "poss" is the marker from _POSSESSIVE_BEFORE_LEET.
    (
        "ssn_colloquial_social",
        re.compile(
            r"\b(?:my|your|his|her|hers|their|our|its|s|"
            + _POSSESSIVE_MARKER
            + r") social(?: (?:please|pls|plz|thanks|thx|number|numbers|no|nos|num|"
            r"nbr|is|was|again|now|asap|info|id|code|on file))?$"
        ),
    ),
    # "tax ID", "tax I.D.", "taxpayer ID", "tax identification number".
    ("tax_id_phrase", re.compile(r"\btax(?:payer)? ?(?:i ?d\b|identification)")),
)
_GUARD_SSN_SHAPE_RULE = "ssn_shaped_string"

# TIN (taxpayer identification number) is a real word ("tin can"), so it is
# matched only in two shapes: the all-caps acronym, tested on the text before
# lowercasing ("TIN", "T.I.N.", "TINs"), and lowercase "tin" right before
# "number", "no" or "id". Run on the folded text, so the same Unicode
# normalization as the other rules applies, except that Cyrillic or Greek
# capitals are mapped to lowercase first and so do not count as all-caps.
_TIN_RULE = "tin_acronym"
_TIN_ACRONYM_PATTERN = re.compile(r"(?<![A-Za-z0-9])T ?I ?Ns?(?![A-Za-z0-9])")
_TIN_LOWERCASE_PATTERN = re.compile(r"\btin (?:numbers?|nos?|nums?|nbr|id)\b")

# Long phrases searched in the "squashed" text (letters only, no separators),
# to catch splits like "soc ial secu rity". Short tokens such as "ssn" are NOT
# searched there: "business number" squashes to "businessnumber".
_SQUASHED_RULE = "ssn_phrase_squashed"
_SQUASHED_PHRASES = (
    "socialsecurity",
    "segurosocial",
    "seguridadsocial",
    "sozialversicherung",
    "securitesociale",
    "assurancesociale",
    "segurancasocial",
    "seguridadesocial",
    "previdenciasocial",
    "previdenzasociale",
    "sicurezzasociale",
    "codicefiscale",
)


def _latin_text(question: str) -> str:
    """NFKC, no accents, no invisible characters, lookalikes mapped to Latin.
    Case is kept, because the TIN acronym rule needs it."""
    compatible = unicodedata.normalize("NFKC", question)
    decomposed = unicodedata.normalize("NFD", compatible)
    visible = "".join(char for char in decomposed if not _is_invisible(char))
    return visible.translate(_LOOKALIKE_TABLE)


def _phrase_text(latin: str) -> str:
    """Fold Latin text for phrase matching: lowercase, leetspeak undone."""
    lowered = latin.lower()
    protected = _POSSESSIVE_BEFORE_LEET.sub(f" {_POSSESSIVE_MARKER}", lowered)
    return protected.translate(_LEET_TABLE)


def _find_rule(question: str) -> str | None:
    if _SSN_SKELETON_PATTERN.search(_wide_skeleton(question)[0]):
        return _GUARD_SSN_SHAPE_RULE
    latin = _latin_text(question)
    folded = _phrase_text(latin)
    tokenized = re.sub(r"[^a-z0-9#]+", " ", folded).strip()
    for rule_id, pattern in _GUARD_RULES:
        if pattern.search(tokenized):
            return rule_id
    if _TIN_ACRONYM_PATTERN.search(re.sub(r"[^A-Za-z0-9]+", " ", latin)) or (
        _TIN_LOWERCASE_PATTERN.search(tokenized)
    ):
        return _TIN_RULE
    squashed = re.sub(r"[^a-z]+", "", folded)
    if any(phrase in squashed for phrase in _SQUASHED_PHRASES):
        return _SQUASHED_RULE
    return None


def check_question(question: str) -> GuardResult:
    """Decide whether a question asks for Social Security Numbers (SPEC.md, 6.2, rules 1 to 3)."""
    rule = _find_rule(question)
    decision = "BLOCK" if rule else "ALLOW"
    # The rule id names the rule, never the matched text (SPEC.md, 6.2, rule 5).
    # The call count is not here: the guard runs before the LLM and cannot know
    # it. It lives in the pipeline's final line (SPEC 6.2, rule 5).
    logger.info("privacy_guard decision=%s rule=%s", decision, rule or "-")
    return GuardResult(blocked=rule is not None, rule=rule)
