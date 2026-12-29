"""The payment policy, read from policy.md so the document and the program cannot disagree."""

import hashlib
import re
from pathlib import Path

PATH = Path(__file__).with_name("policy.md")


class Policy:
    def __init__(self, text=None):
        self.text = text if text is not None else PATH.read_text(encoding="utf-8")
        self.version = hashlib.sha256(self.text.encode()).hexdigest()[:12]
        parts = re.findall(r"^## (P\d+) (.+?)\n+(.+?)(?=\n+## |\Z)", self.text, re.MULTILINE | re.DOTALL)
        self.rules = {code: {"name": name.strip(), "text": body.strip()} for code, name, body in parts}
        self.price_tolerance = self._number("P3", r"at most ([\d.]+)%") / 100
        self.duplicate_days = int(self._number("P5", r"within (\d+) days"))
        self.split_days = int(self._number("P7", r"within (\d+) days"))
        self.split_limit = self._number("P7", r"below ([\d,]+) EGP")
        self.large = self._number("P8", r"above ([\d,]+) EGP")
        self.vat = self._number("P9", r"([\d.]+)% VAT") / 100

    def _number(self, rule, pattern):
        found = re.search(pattern, self.rules[rule]["text"])
        if not found:
            raise ValueError(f"policy.md: {rule} no longer says a number where one is expected")
        return float(found.group(1).replace(",", ""))
