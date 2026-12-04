"""
Generate N synthetic rows from a CSV that holds a header and 1-3 sample rows.

The output has exactly the input's columns, in the same order.

Usage:
    python synthetic_pii.py sample.csv out.csv --rows 1000 --seed 42

How it works:
  * Each column gets a role from its header name, else from the shape of the
    sample value, else the --unknown policy (default: scramble).
  * Output row i is built from sample row (i mod number_of_samples).
    State, county, city, card brand and ZIP3 come from that sample row.
  * Inside one output row, equal sample values get the same synthetic value
    (cell == call-back stays equal).
  * Empty sample cells stay empty.

Override a column with --map "Column Name=role". Roles:
    pan ssn ecn phone email employer mmn related name first_name last_name
    street unit zip cvv expiry online_id scramble keep
Only standard library is used.
"""

import argparse
import csv
import random
import re
import sys
from datetime import date

# ---------------------------------------------------------------------------
# Card brand rules: synthetic numbers use the brand's well-known prefixes
# ---------------------------------------------------------------------------
BRANDS = {
    "VISA":       {"prefixes": ["4"], "lengths": [16]},
    "MASTERCARD": {"prefixes": [str(p) for p in range(51, 56)] +
                               [str(p) for p in range(2221, 2721)], "lengths": [16]},
    "AMEX":       {"prefixes": ["34", "37"], "lengths": [15]},
    "DISCOVER":   {"prefixes": ["6011", "65"] + [str(p) for p in range(644, 650)], "lengths": [16]},
    "JCB":        {"prefixes": [str(p) for p in range(3528, 3590)], "lengths": [16]},
    "DINERS":     {"prefixes": ["300", "301", "302", "303", "304", "305", "36", "38"], "lengths": [14]},
    "UNKNOWN":    {"prefixes": ["9"], "lengths": [16]},
}


def detect_brand(n):
    if n.startswith("4"):
        return "VISA"
    if n[:2] in ("34", "37"):
        return "AMEX"
    if 51 <= int(n[:2]) <= 55 or (len(n) >= 4 and 2221 <= int(n[:4]) <= 2720):
        return "MASTERCARD"
    if n.startswith(("6011", "65")) or (len(n) >= 3 and 644 <= int(n[:3]) <= 649):
        return "DISCOVER"
    if len(n) >= 4 and 3528 <= int(n[:4]) <= 3589:
        return "JCB"
    if n[:2] in ("36", "38") or (len(n) >= 3 and 300 <= int(n[:3]) <= 305):
        return "DINERS"
    return "UNKNOWN"


def luhn_check_digit(partial):
    total = 0
    for i, ch in enumerate(reversed(partial)):
        d = int(ch)
        if i % 2 == 0:              # these positions get doubled once check digit is appended
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


# ---------------------------------------------------------------------------
# Small built-in vocabularies (no Faker dependency)
# ---------------------------------------------------------------------------
FIRST_NAMES = [
    "James", "Mary", "Robert", "Patricia", "John", "Jennifer", "Michael", "Linda",
    "David", "Elizabeth", "William", "Barbara", "Richard", "Susan", "Joseph", "Jessica",
    "Thomas", "Sarah", "Charles", "Karen", "Daniel", "Lisa", "Matthew", "Nancy",
    "Anthony", "Betty", "Mark", "Sandra", "Steven", "Ashley", "Andrew", "Emily",
    "Jose", "Maria", "Wei", "Mei", "Raj", "Priya", "Ahmed", "Fatima", "Kenji", "Yuki",
    "Carlos", "Sofia", "Luis", "Camila", "Omar", "Aisha", "Ivan", "Olga",
]
LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis",
    "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson",
    "Thomas", "Taylor", "Moore", "Jackson", "Martin", "Lee", "Perez", "Thompson",
    "White", "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson", "Walker",
    "Young", "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill", "Flores",
    "Patel", "Kim", "Chen", "Singh", "Khan", "Tanaka", "Ivanov", "Cohen", "Murphy",
]
STREET_NAMES = [
    "Oak", "Maple", "Pine", "Cedar", "Elm", "Washington", "Lake", "Hill", "Park",
    "Main", "Church", "Highland", "Sunset", "Lincoln", "Jefferson", "Madison",
    "Willow", "Meadow", "River", "Spring", "Forest", "Ridge", "Valley", "Franklin",
    "Chestnut", "Birch", "Walnut", "Jackson", "Center", "Mill", "Grove", "Prospect",
    "Hickory", "Dogwood", "Magnolia", "Laurel", "Aspen", "Sycamore", "Cherry", "Poplar",
]
STREET_SUFFIXES = ["St", "Ave", "Rd", "Blvd", "Dr", "Ln", "Ct", "Way", "Pl", "Ter", "Cir", "Pkwy"]
DIRECTIONALS = ["", "", "", "", "N ", "S ", "E ", "W "]
UNIT_TYPES = ["Apt", "Unit", "Ste", "#"]

DIGITS = "0123456789"
LETTERS = "abcdefghijklmnopqrstuvwxyz"
NON_EMPLOYERS = ["Retired", "Self-employed", "Unemployed", "Student", "Homemaker", "N/A"]
COMPANY_KINDS = ["Logistics", "Foods", "Systems", "Supply", "Partners", "Manufacturing",
                 "Consulting", "Medical Group", "Construction", "Holdings", "Auto Repair",
                 "Dental", "Realty", "Staffing", "Landscaping", "Freight"]
COMPANY_ENDS = ["Inc", "LLC", "Corp", "Co", ""]
EMAIL_DOMAINS = ["example.com", "example.org", "example.net"]   # reserved, undeliverable
SSN_AREAS = ["000", "666"]                                      # never issued by the SSA
UNIQUE = {"pan", "ssn", "ecn", "email", "online_id"}            # no repeats across rows
ROLES = ["pan", "ssn", "ecn", "phone", "email", "employer", "mmn", "related", "name",
         "first_name", "last_name", "street", "unit", "zip", "cvv", "expiry",
         "online_id", "scramble", "keep"]


# ---------------------------------------------------------------------------
# Role detection
# ---------------------------------------------------------------------------
def role_from_header(header):
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", header)
    t = re.sub(r"[^a-z0-9]+", " ", spaced.lower()).split()
    h = "".join(t)
    has = lambda *words: any(w in t for w in words)      # whole-word match
    sub = lambda *words: any(w in h for w in words)      # substring match
    if sub("email"): return "email"
    if sub("phone", "mobile", "callback", "fax") or has("cell", "ph", "tel"): return "phone"
    if sub("maiden"): return "mmn"
    if has("ssn") or sub("social"): return "ssn"
    if has("ecn"): return "ecn"
    if has("cvv", "cvc", "cid"): return "cvv"
    if sub("expir") or has("exp"): return "expiry"
    if sub("online", "userid", "username", "login"): return "online_id"
    if sub("zip", "postal"): return "zip"
    if has("city", "county", "state", "country") or sub("brand", "cardtype"): return "keep"
    if has("apt", "unit", "suite") or sub("line2", "address2", "addr2"): return "unit"
    if sub("address", "addr", "street", "mailing", "physical"): return "street"
    if sub("employer", "company"): return "employer"
    if sub("related"): return "related"
    if sub("first", "fname", "given", "middle"): return "first_name"
    if sub("last", "lname", "surname"): return "last_name"
    if sub("name"): return "name"
    if has("pan") or sub("card"): return "pan"
    return None


def role_from_value(value):
    v = value.strip()
    d = re.sub(r"\D", "", v)
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.\w+", v): return "email"
    if re.fullmatch(r"\d{3}-\d{2}-\d{4}", v): return "ssn"
    if not v.isdigit() and re.fullmatch(r"(\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}", v):
        return "phone"
    if re.fullmatch(r"[\d -]+", v) and 13 <= len(d) <= 19 and luhn_check_digit(d[:-1]) == d[-1]:
        return "pan"
    return None


# ---------------------------------------------------------------------------
# Value generators
# ---------------------------------------------------------------------------
def digits_like(template, digits):
    """Pour digits into the separator layout of template ('(704) 555-0123')."""
    it = iter(digits)
    return "".join(next(it, "") if c.isdigit() else c for c in template) + "".join(it)


def scramble(v, rng):
    """Same shape, random content: digit->digit, letter->letter, rest kept."""
    out = []
    for c in v:
        if c.isdigit(): out.append(rng.choice(DIGITS))
        elif c.isalpha(): out.append(rng.choice(LETTERS).upper() if c.isupper() else rng.choice(LETTERS))
        else: out.append(c)
    return "".join(out)


def cased(new, sample):
    return new.upper() if sample.isupper() else new.lower() if sample.islower() else new


def rand_digits(rng, n):
    return "".join(rng.choice(DIGITS) for _ in range(n))


def person(rng, sample):
    first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
    return cased(f"{last}, {first}" if "," in sample else f"{first} {last}", sample)


def generate(role, v, rng):
    d = re.sub(r"\D", "", v)

    if role == "pan":
        if not d:
            return scramble(v, rng)
        spec = BRANDS[detect_brand(d)]
        n = len(d) if 12 <= len(d) <= 19 else spec["lengths"][0]
        body = rng.choice(spec["prefixes"])
        body += rand_digits(rng, n - len(body) - 1)
        return digits_like(v, body + luhn_check_digit(body))

    if role == "ssn":
        if len(d) != 9:
            return scramble(v, rng)
        return digits_like(v, f"{rng.choice(SSN_AREAS)}{rng.randint(1, 99):02d}{rng.randint(1, 9999):04d}")

    if role == "ecn":
        return rng.choice("123456789") + rand_digits(rng, 14)

    if role == "phone":
        lead = ""
        if len(d) == 11 and d[0] == "1":
            lead, d = "1", d[1:]
        if len(d) != 10:
            return scramble(v, rng)
        line = rng.randint(100, 9999)
        if line == 1212:                       # 555-1212 is directory assistance
            line = 1213
        return digits_like(v, f"{lead}{d[:3]}555{line:04d}")   # sample area code kept

    if role == "email":
        return (f"{rng.choice(FIRST_NAMES)}.{rng.choice(LAST_NAMES)}{rng.randint(1, 999)}"
                f"@{rng.choice(EMAIL_DOMAINS)}").lower()

    if role == "employer":
        if rng.random() < 0.15:
            return cased(rng.choice(NON_EMPLOYERS), v)
        name = f"{rng.choice(LAST_NAMES + STREET_NAMES)} {rng.choice(COMPANY_KINDS)} {rng.choice(COMPANY_ENDS)}"
        return cased(name.strip(), v)

    if role in ("mmn", "last_name"):
        return cased(rng.choice(LAST_NAMES), v)

    if role == "first_name":
        if len(v.strip(". ")) == 1:            # middle initial
            return rng.choice(LETTERS).upper() + ("." if v.strip().endswith(".") else "")
        return cased(rng.choice(FIRST_NAMES), v)

    if role == "name":
        return person(rng, v)

    if role == "related":                      # "A B; C D" -> one fake name per entry
        parts = re.split(r"(\s*(?:[;|/&]|\band\b)\s*)", v)
        return "".join(person(rng, p) if i % 2 == 0 and p.strip() else p
                       for i, p in enumerate(parts))

    if role == "street":                       # text after the first comma is kept
        head, sep, tail = v.partition(",")
        if re.match(r"\s*P\.?\s*O\.?\s*Box", head, re.I):
            new = f"PO Box {rng.randint(1, 9999)}"
        else:
            new = (f"{rng.randint(1, 9999)} {rng.choice(DIRECTIONALS)}"
                   f"{rng.choice(STREET_NAMES)} {rng.choice(STREET_SUFFIXES)}")
        tail = re.sub(r"\b(\d{3})\d{2}(-\d{4})?\s*$",
                      lambda m: m.group(1) + rand_digits(rng, 2)
                      + ("-" + rand_digits(rng, 4) if m.group(2) else ""), tail)
        return cased(new, head) + sep + tail

    if role == "unit":
        return f"{rng.choice(UNIT_TYPES)} {rng.randint(1, 999)}"

    if role == "zip":
        m = re.fullmatch(r"(\s*\d{3})\d{2}(-?)(\d{4})?(\s*)", v)
        if not m:
            return scramble(v, rng)
        plus4 = rand_digits(rng, 4) if m.group(3) else ""
        return f"{m.group(1)}{rand_digits(rng, 2)}{m.group(2)}{plus4}{m.group(4)}"

    if role == "expiry":                       # 1-60 months ahead, input format kept
        s = v.strip()
        m = re.fullmatch(r"(\d{1,2})(\s*[/-]\s*)(\d{2}|\d{4})", s)
        m2 = re.fullmatch(r"(\d{4})-(\d{1,2})", s)
        if not (m or m2):
            return scramble(v, rng)
        today = date.today()
        year, month = divmod(today.year * 12 + today.month - 1 + rng.randint(1, 60), 12)
        month += 1
        if m2:
            return f"{year:04d}-{month:02d}"
        yy = f"{year % 100:02d}" if len(m.group(3)) == 2 else f"{year:04d}"
        return f"{month:02d}{m.group(2)}{yy}"

    return scramble(v, rng)                    # cvv, online_id, scramble


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------
def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("input", help="CSV with a header and 1-3 sample rows")
    p.add_argument("output")
    p.add_argument("--rows", type=int, default=1000)
    p.add_argument("--seed", default="0", help="Same seed + same input => same output")
    p.add_argument("--map", nargs="*", default=[], metavar="COLUMN=ROLE",
                   help="Force a column's role, e.g. --map 'Acct=pan' 'Status=keep'")
    p.add_argument("--unknown", choices=["scramble", "keep", "error"], default="scramble",
                   help="What to do with columns that are not recognised (default: scramble)")
    args = p.parse_args()

    with open(args.input, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.reader(f) if any(c.strip() for c in r)]
    if len(rows) < 2:
        sys.exit("input needs a header row and at least one sample row")
    header, samples = rows[0], [r + [""] * (len(rows[0]) - len(r)) for r in rows[1:]]

    forced = {}
    for item in args.map:
        col, _, role = item.partition("=")
        if col not in header or role not in ROLES:
            sys.exit(f"bad --map '{item}': column must exist and role must be one of {', '.join(ROLES)}")
        forced[col] = role

    roles, unknown = [], []
    print("column -> role", file=sys.stderr)
    for j, col in enumerate(header):
        sample = next((s[j] for s in samples if s[j].strip()), "")
        role, how = forced.get(col), "--map"
        if not role:
            role, how = role_from_header(col), "header"
        if not role:
            role, how = role_from_value(sample), "value shape"
        if not role:
            unknown.append(col)
            role, how = args.unknown, "NOT RECOGNISED"
        roles.append(role)
        print(f"  {col!r:40} {role:11} ({how})", file=sys.stderr)
    if unknown and args.unknown == "error":
        sys.exit("unrecognised columns: " + ", ".join(unknown) + "  (use --map COLUMN=ROLE)")

    seen = {r: set() for r in ROLES}
    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for i in range(args.rows):
            src, cache, out = samples[i % len(samples)], {}, []
            for j, role in enumerate(roles):
                v = src[j]
                if role == "keep" or not v.strip():
                    out.append(v)
                    continue
                if (role, v) not in cache:
                    for attempt in range(200):
                        val = generate(role, v, random.Random(f"{args.seed}|{i}|{role}|{v}|{attempt}"))
                        if role not in UNIQUE or (val != v and val not in seen[role]):
                            break
                    seen[role].add(val)
                    cache[(role, v)] = val
                out.append(cache[(role, v)])
            writer.writerow(out)
    print(f"wrote {args.rows} rows to {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
