"""Shows each failed test of a JUnit report on the page of the run, without opening the log."""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SHOWN = 40


def escaped(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")


report = Path(sys.argv[1])
if not report.is_file():
    sys.exit(f"{report} was not written: the tests stopped before they ended.")
bad = [
    (case, item)
    for case in ET.parse(report).iter("testcase")
    for item in case
    if item.tag in {"failure", "error"}
]
for case, item in bad[:SHOWN]:
    name = f"{case.get('classname')}::{case.get('name')}"
    lines = [line for line in (item.text or "").splitlines() if line.startswith("E ")]
    told = "\n".join(lines[:12]) or item.get("message") or "no message"
    print(f"::error title={escaped(name).replace(',', '%2C')}::{escaped(told[:1500])}")
print(f"{len(bad)} failed")
