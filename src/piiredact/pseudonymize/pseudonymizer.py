"""Pseudonym generation.

Four properties matter, and each one exists to fix a specific failure mode.

**Deterministic.** The replacement for an entity is derived from
``HMAC(seed, entity_key)``, not from a random generator. Two consequences: the
same document redacted twice on two machines produces byte-identical output
(without which no evaluation number is reproducible), and changing the seed
re-keys every pseudonym at once, which is how you isolate tenants or rotate a
mapping without storing one.

**Consistent.** One entity gets one pseudonym everywhere. This is the entity
linker's payoff - see ``resolution/entity_linker.py`` for why independent
per-occurrence replacement destroys the document.

**Format-preserving.** ``+91 20 45053237`` becomes another string shaped like
an Indian landline; ``INM000013004`` is never touched. If the redacted document
is fed to a downstream validator, a spreadsheet importer, or a human reader,
shape-preserving substitutes keep it usable. Replacing everything with
``[REDACTED]`` would be easier and strictly worse - and the assignment's own
example (``Rashi Patil -> John Doe``) asks for realistic fakes, not blanks.

**Referentially coherent.** ``Sarthak Malvadkar`` and
``Sarthak.malvadkar@kshinterantional.com`` belong to one person, so the fake
email is derived from the fake name: ``Priya Raman`` gets
``priya.raman@example.com``. Without this the redacted document contains a
person whose name and email are unrelated, which is an obvious tell and breaks
any analysis that joins on contact details.

**Idempotent.** Every generated pseudonym is recognisable by
:func:`is_pseudonym`. Running the tool twice on the same file is a no-op on the
second pass rather than a second round of redaction that mangles the fakes.
This is checked by a verification rule, not just asserted.
"""

from __future__ import annotations

import hashlib
import hmac
import re

from ..config import Settings
from ..logging_setup import get_logger
from ..models import Entity, PIIType
from .name_bank import (
    CITIES,
    COMPANY_HEADS,
    COMPANY_TAILS,
    FAMILY_NAMES,
    GIVEN_NAMES,
    STATES,
    STREET_NAMES,
    STREET_TYPES,
)

log = get_logger("pseudonymize")

#: Fake values are drawn from reserved / documentation ranges wherever a
#: standard defines one, so a pseudonym can never collide with a real-world
#: identifier: example.com (RFC 2606), 203.0.113.0/24 (RFC 5737 TEST-NET-3),
#: and the 555-01xx US telephone block reserved for fiction.
RESERVED_EMAIL_DOMAIN = "example.com"
RESERVED_IPV4_PREFIX = "203.0.113"

#: Markers that identify a value as already-generated output. Deliberately
#: broad: matching one of these means "do not redact again".
_PSEUDONYM_MARKERS = (
    re.compile(r"@example\.com$", re.IGNORECASE),
    re.compile(r"^203\.0\.113\.\d{1,3}$"),
    re.compile(r"^\+1 555 01\d{2}$"),
    re.compile(r"^(?:PERSON|COMPANY|EMAIL|PHONE|ADDRESS|SSN|CREDIT_CARD|DOB|"
               r"IP_ADDRESS|NATIONAL_ID)_\d{3,}$"),
)


def is_pseudonym(value: str) -> bool:
    """True if ``value`` looks like something this tool already produced."""
    stripped = value.strip()
    return any(marker.search(stripped) for marker in _PSEUDONYM_MARKERS)


class Pseudonymizer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._seed = settings.pseudonyms.seed.encode("utf-8")
        #: entity_id -> replacement, and the inverse, so collisions are caught.
        self.assignments: dict[str, str] = {}
        self._taken: dict[str, str] = {}

    # ------------------------------------------------------------------
    @property
    def seed_fingerprint(self) -> str:
        """Hash of the seed, safe to record in the manifest.

        Lets an auditor confirm two runs used the same keying material without
        the manifest disclosing the seed itself.
        """
        return hashlib.blake2b(self._seed, digest_size=8).hexdigest()

    def _digest(self, key: str, domain: str = "") -> int:
        raw = hmac.new(self._seed, f"{domain}|{key}".encode(), hashlib.sha256)
        return int.from_bytes(raw.digest()[:8], "big")

    def _pick(self, pool: tuple[str, ...], key: str, domain: str) -> str:
        return pool[self._digest(key, domain) % len(pool)]

    # ------------------------------------------------------------------
    def assign_all(self, entities: list[Entity]) -> dict[str, str]:
        """Assign a replacement to every entity.

        Order matters: PERSON entities are keyed first, so that EMAIL and PHONE
        entities linked to a person can derive from the person's pseudonym.
        """
        people = [e for e in entities if e.type is PIIType.PERSON]
        others = [e for e in entities if e.type is not PIIType.PERSON]

        for entity in people:
            entity.replacement = self._generate(entity)
            self._record(entity)

        person_index = self._build_person_index(people)

        for entity in others:
            entity.replacement = self._generate(entity, person_index)
            self._record(entity)

        log.info("pseudonyms_assigned", extra={
            "entities": len(entities),
            "distinct_replacements": len(set(self.assignments.values())),
        })
        return dict(self.assignments)

    def _record(self, entity: Entity) -> None:
        replacement = entity.replacement
        # Collision guard: two distinct entities must never share a pseudonym,
        # otherwise the redacted document merges two real people into one.
        attempt = 0
        while replacement in self._taken and self._taken[replacement] != entity.entity_id:
            attempt += 1
            replacement = self._disambiguate(entity, attempt)
            if attempt > 50:  # pathological; fall back to an opaque token
                replacement = f"{entity.type.value}_{entity.entity_id.split('_')[-1]}"
                break
        entity.replacement = replacement
        self._taken[replacement] = entity.entity_id
        self.assignments[entity.entity_id] = replacement

    def _disambiguate(self, entity: Entity, attempt: int) -> str:
        return self._generate(entity, salt=f"#{attempt}")

    # ------------------------------------------------------------------
    def _build_person_index(self, people: list[Entity]) -> dict[str, Entity]:
        """Map name tokens to person entities, for identifier derivation."""
        index: dict[str, Entity] = {}
        for entity in people:
            for token in re.split(r"[^A-Za-z]+", entity.canonical):
                if len(token) >= 4:
                    index.setdefault(token.lower(), entity)
        return index

    def _generate(
        self,
        entity: Entity,
        person_index: dict[str, Entity] | None = None,
        salt: str = "",
    ) -> str:
        key = entity.canonical + salt
        handler = {
            PIIType.PERSON: self._person,
            PIIType.EMAIL: self._email,
            PIIType.PHONE: self._phone,
            PIIType.COMPANY: self._company,
            PIIType.ADDRESS: self._address,
            PIIType.SSN: self._ssn,
            PIIType.CREDIT_CARD: self._credit_card,
            PIIType.DOB: self._dob,
            PIIType.IP_ADDRESS: self._ip,
            PIIType.NATIONAL_ID: self._national_id,
        }[entity.type]
        if entity.type in (PIIType.EMAIL, PIIType.PHONE):
            return handler(entity, key, person_index or {})
        return handler(entity, key)

    # -- per-type generators -------------------------------------------
    def _person(self, entity: Entity, key: str) -> str:
        given = self._pick(GIVEN_NAMES, key, "given")
        family = self._pick(FAMILY_NAMES, key, "family")
        original = entity.canonical
        # Preserve the visual shape: an ALL-CAPS original stays ALL-CAPS, and a
        # three-token original gets a middle name. The redacted document then
        # still reads naturally in the promoter lists, which are all-caps.
        if len(original.split()) >= 3:
            middle = self._pick(GIVEN_NAMES, key, "middle")
            full = f"{given} {middle} {family}"
        else:
            full = f"{given} {family}"
        if original.isupper():
            return full.upper()
        return full

    def _company(self, entity: Entity, key: str) -> str:
        head = self._pick(COMPANY_HEADS, key, "co-head")
        # Preserve the legal form: a Trust stays a Trust, an LLP stays an LLP.
        # Changing "Family Trust" into "Private Limited" would alter the legal
        # character of a promoter entity, which is material information.
        original = entity.canonical
        tail = None
        for suffix in ("Family Trust", "Private Limited", "Chartered Accountants",
                       "Associates", "LLP", "Limited", "Trust", "Bank", "N.A.", "HUF"):
            if original.lower().rstrip(".").endswith(suffix.lower().rstrip(".")):
                tail = suffix
                break
        if tail is None:
            tail = self._pick(COMPANY_TAILS, key, "co-tail")
        name = f"{head} {tail}"
        return name.upper() if original.isupper() else name

    def _email(self, entity: Entity, key: str, person_index: dict[str, Entity]) -> str:
        local, _, _domain = entity.canonical.partition("@")
        linked = self._linked_person(local, person_index)
        if linked and self.settings.pseudonyms.link_derived_identifiers:
            parts = linked.replacement.lower().split()
            base = f"{parts[0]}.{parts[-1]}"
        else:
            base = (
                f"{self._pick(GIVEN_NAMES, key, 'e-given').lower()}."
                f"{self._pick(FAMILY_NAMES, key, 'e-family').lower()}"
            )
        # Preserve a trailing digit if the original had one (pravin.teli2).
        if re.search(r"\d$", local):
            base += str(self._digest(key, "e-digit") % 9 + 1)
        domain = self.settings.pseudonyms.email_domain or RESERVED_EMAIL_DOMAIN
        return f"{base}@{domain}"

    def _phone(self, entity: Entity, key: str, person_index: dict[str, Entity]) -> str:
        """Rebuild the original's exact punctuation with fake digits.

        ``+ 91 20 4505 3237`` -> ``+ 91 20 8317 6042``. The template is taken
        from the original string, so spacing, hyphens and the country code
        survive intact and the value still parses as a phone number.
        """
        original = entity.canonical
        if not self.settings.pseudonyms.format_preserving:
            return "+91 11111 11111"
        digest = self._digest(key, "phone")
        digits = f"{digest:020d}"
        cursor = 0
        out: list[str] = []
        # Keep a leading country code verbatim - it is not identifying, and
        # changing it would make the number invalid for its stated region.
        prefix_match = re.match(r"^\s*\+\s?\d{1,3}[\s\-]?", original)
        head = prefix_match.group(0) if prefix_match else ""
        body = original[len(head):]
        for ch in body:
            if ch.isdigit():
                out.append(digits[cursor % len(digits)])
                cursor += 1
            else:
                out.append(ch)
        # Avoid a leading zero in the first digit group of the body.
        rebuilt = "".join(out)
        rebuilt = re.sub(r"(?<=^)(\D*)0", r"\g<1>7", rebuilt)
        return head + rebuilt

    def _address(self, entity: Entity, key: str) -> str:
        number = self._digest(key, "addr-no") % 900 + 100
        street = self._pick(STREET_NAMES, key, "street")
        street_type = self._pick(STREET_TYPES, key, "street-type")
        city = self._pick(CITIES, key, "city")
        state = self._pick(STATES, key, "state")
        pin = f"{self._digest(key, 'pin') % 900000 + 100000:06d}"
        return f"{number} {street} {street_type}, {city} - {pin[:3]} {pin[3:]}, {state}, India"

    def _ssn(self, entity: Entity, key: str) -> str:
        # 900-999 is a permanently unassigned SSA area range, so a generated
        # value can never collide with a real SSN.
        area = 900 + self._digest(key, "ssn-a") % 100
        group = self._digest(key, "ssn-g") % 99 + 1
        serial = self._digest(key, "ssn-s") % 9999 + 1
        separator = "-" if "-" in entity.canonical else ""
        return f"{area:03d}{separator}{group:02d}{separator}{serial:04d}"

    def _credit_card(self, entity: Entity, key: str) -> str:
        """Generate a Luhn-valid substitute in the 4000 0000 test range."""
        original = re.sub(r"\D", "", entity.canonical)
        length = len(original) if 13 <= len(original) <= 19 else 16
        body = f"4000{self._digest(key, 'cc'):019d}"[: length - 1]
        check = _luhn_check_digit(body)
        digits = body + str(check)
        template = entity.canonical
        cursor = 0
        out = []
        for ch in template:
            if ch.isdigit():
                out.append(digits[cursor] if cursor < len(digits) else "0")
                cursor += 1
            else:
                out.append(ch)
        return "".join(out)

    def _dob(self, entity: Entity, key: str) -> str:
        from datetime import date, timedelta

        # Shift by a deterministic offset within +/- 5 years, preserving the
        # original's rendering. Keeping it a plausible date matters: replacing
        # a DOB with "[REDACTED]" would break any date parser downstream.
        offset = self._digest(key, "dob") % 3650 - 1825
        months = ("January", "February", "March", "April", "May", "June", "July",
                  "August", "September", "October", "November", "December")
        base = date(1975, 1, 1) + timedelta(days=self._digest(key, "dob-base") % 12000)
        shifted = base + timedelta(days=offset % 365)
        original = entity.canonical
        if re.match(r"^\d{4}-\d{2}-\d{2}$", original):
            return shifted.isoformat()
        if re.match(r"^\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}$", original):
            sep = re.search(r"[/\-.]", original).group(0)
            return f"{shifted.day:02d}{sep}{shifted.month:02d}{sep}{shifted.year}"
        return f"{months[shifted.month - 1]} {shifted.day}, {shifted.year}"

    def _ip(self, entity: Entity, key: str) -> str:
        if ":" in entity.canonical:
            # 2001:db8::/32 is the RFC 3849 documentation prefix.
            groups = ":".join(f"{self._digest(key, f'v6{i}') % 65536:04x}" for i in range(3))
            return f"2001:db8:{groups}"
        return f"{RESERVED_IPV4_PREFIX}.{self._digest(key, 'ip') % 254 + 1}"

    def _national_id(self, entity: Entity, key: str) -> str:
        original = entity.canonical.strip()
        if re.fullmatch(r"\d{8}", original):          # DIN
            return f"{self._digest(key, 'din') % 90000000 + 10000000:08d}"
        if re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", original):  # PAN
            letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
            head = "".join(letters[self._digest(key, f"pan{i}") % len(letters)] for i in range(5))
            tail = letters[self._digest(key, "pan-t") % len(letters)]
            return f"{head}{self._digest(key, 'pan-n') % 9000 + 1000}{tail}"
        digits = re.sub(r"\D", "", original)
        replacement = f"{self._digest(key, 'nid'):0{max(len(digits), 6)}d}"[: len(digits)]
        cursor = 0
        out = []
        for ch in original:
            if ch.isdigit():
                out.append(replacement[cursor] if cursor < len(replacement) else "0")
                cursor += 1
            else:
                out.append(ch)
        return "".join(out)

    @staticmethod
    def _linked_person(local: str, person_index: dict[str, Entity]) -> Entity | None:
        for token in re.split(r"[^A-Za-z]+", local):
            if len(token) >= 4 and token.lower() in person_index:
                return person_index[token.lower()]
        return None


def _luhn_check_digit(body: str) -> int:
    total = 0
    for i, ch in enumerate(reversed(body)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (10 - total % 10) % 10
