"""Generate the four SureClaim test documents (see README.md in this folder).

    python test-documents/make_test_documents.py                    # incident date = today
    python test-documents/make_test_documents.py --date 2026-12-05  # a fixed incident date
    python test-documents/make_test_documents.py --series TD        # new registrations (MH12TD1001...) for a re-run

The incident date printed on the documents must be the incident date you enter on the claim, and it cannot be
before the policy start date (the day you buy the test policy). So generate the documents on the day you test.
Test documents only: every page says so. Not an official record.
"""

import argparse
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", r"\(").replace(")", r"\)")


def pdf(items: list[tuple]) -> bytes:
    """Single A4 page. items: ("t", x, y, size, bold, text) text runs, ("l", x1, y1, x2, y2) rules."""
    ops = []
    for item in items:
        if item[0] == "t":
            _, x, y, size, bold, text = item
            ops.append(f"BT /{'F2' if bold else 'F1'} {size} Tf {x} {y} Td ({_esc(text)}) Tj ET")
        else:
            _, x1, y1, x2, y2 = item
            ops.append(f"0.6 w {x1} {y1} m {x2} {y2} l S")
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def page(issuer: list[str], title: str, fields: list[tuple[str, str]], body: list[str]) -> bytes:
    items: list[tuple] = [("t", 56, 790, 15, True, issuer[0])]
    y = 772
    for line in issuer[1:]:
        items.append(("t", 56, y, 10, False, line))
        y -= 14
    items += [("l", 56, y, 539, y), ("t", 56, y - 30, 17, True, title)]
    y -= 62
    for label, value in fields:
        items.append(("t", 56, y, 11, False, f"{label}: {value}"))
        y -= 19
    items.append(("l", 56, y + 4, 539, y + 4))
    y -= 20
    for line in body:
        items.append(("t", 56, y, 11, False, line))
        y -= 16
    items += [
        ("l", 56, 70, 539, 70),
        ("t", 56, 54, 9, False, "TEST DOCUMENT for SureClaim application testing only. Not an official record."),
    ]
    return pdf(items)


def documents(d: date, series: str = "TC") -> dict[str, bytes]:
    day = d.isoformat()

    def reg(n: str) -> str:
        return f"MH12{series}{n}"

    before = (d - timedelta(days=3)).isoformat()
    station = ["Maharashtra Police", "Deccan Gymkhana Police Station, Pune 411004"]
    return {
        "1-approve_accident-report.pdf": page(
            ["Pune City Traffic Police", "Traffic Division - Spot Survey Unit, Pune 411001"],
            "ACCIDENT REPORT",
            [
                ("Report No", "PTP/AR/2026/1101"),
                ("Date of Accident", day),
                ("Time", "09:40"),
                ("Place", "Office parking, Baner Road, Pune"),
                ("Regn No", reg("1001")),
                ("Vehicle", "Maruti Suzuki Swift, private car"),
                ("Driver", "The insured (owner-driver), valid driving licence seen"),
            ],
            [
                "Spot survey: while reversing out of a parking bay the car struck a concrete pillar.",
                "Damage: rear bumper cracked, left tail lamp broken, boot lid dented.",
                "No other vehicle involved. No injuries. Driver sober, co-operative.",
                "Surveying officer: HC 2231, Pune City Traffic Police.",
            ],
        ),
        "2-refer_fir.pdf": page(
            station,
            "FIRST INFORMATION REPORT",
            [
                ("FIR No", "MH/PUN/2026/5521"),
                ("Police Station", "Deccan Gymkhana"),
                ("Date", day),
                ("Offence", "Theft of motor vehicle (Section 303 BNS)"),
                ("Regn No", reg("2002")),
                ("Vehicle", "Hyundai Creta, white, private car"),
            ],
            [
                "The complainant parked the car outside his residence on Prabhat Road at 23:00",
                "and found it missing at 06:30 the next morning. Both keys are with the complainant.",
                "No witnesses. Nearby CCTV footage requested. Investigation in progress.",
                "Recorded by: PSI on duty, Deccan Gymkhana Police Station.",
            ],
        ),
        "3-fail_fir.pdf": page(
            station,
            "FIRST INFORMATION REPORT",
            [
                ("FIR No", "MH/PUN/2026/6634"),
                ("Police Station", "Deccan Gymkhana"),
                ("Date", before),
                ("Offence", "Theft of motor vehicle (Section 303 BNS)"),
                ("Regn No", reg("9999")),
                ("Vehicle", "Royal Enfield Classic 350, motorcycle"),
            ],
            [
                "The complainant reports that his motorcycle was stolen from a public parking lot",
                "near FC Road. The vehicle was locked with the handle lock. No witnesses.",
                "Investigation in progress.",
                "Recorded by: PSI on duty, Deccan Gymkhana Police Station.",
            ],
        ),
        "4-reject_accident-report.pdf": page(
            ["Pune City Traffic Police", "Traffic Division - Spot Survey Unit, Pune 411001"],
            "ACCIDENT REPORT",
            [
                ("Report No", "PTP/AR/2026/4404"),
                ("Date of Accident", day),
                ("Time", "23:50"),
                ("Place", "University Road divider, near Pune University chowk"),
                ("Regn No", reg("4004")),
                ("Vehicle", "Honda City, private car"),
                ("Driver", "The insured (owner-driver)"),
            ],
            [
                "Spot survey: the car mounted the road divider and hit a lamp post.",
                "Damage: front bumper, bonnet, radiator and right headlamp.",
                "No other vehicle involved. No injuries.",
                "Breath analyser test of the driver at the spot: positive, 62 mg per 100 ml blood.",
                "Case registered for drink driving under the Motor Vehicles Act, Section 185.",
            ],
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--date", type=date.fromisoformat, default=date.today(), help="incident date, YYYY-MM-DD")
    parser.add_argument("--series", default="TC", help="registration letters, MH12<series>1001 (default TC)")
    args = parser.parse_args()
    series = args.series.upper()
    if not (series.isalpha() and 1 <= len(series) <= 3):
        parser.error("--series must be 1-3 letters")
    for name, data in documents(args.date, series).items():
        (HERE / name).write_bytes(data)
        print("wrote", HERE / name)
    print("incident date on the documents:", args.date.isoformat())
    print("vehicle registrations: " + ", ".join(f"MH12{series}{n}" for n in ("1001", "2002", "3003", "4004")))


if __name__ == "__main__":
    main()
