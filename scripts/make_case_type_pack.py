"""Documents of kinds outside the published list, for the same fictional borrower as
scripts/make_sample_pack.py (Ospreyline Packaging Private Limited), to try the types a person makes
for an appraisal (FRD F-09.8 to F-09.10), their reading (F-15.8), the gap fields (F-15.9) and the
identity checks that count them (F-19.10). Upload them with the baseline pack.

- Shop and establishment registration: no PAN or GSTIN; the legal name only.
- Udyam registration: the borrower's PAN, as in the baseline pack.
- Fire insurance policy schedule: the borrower's GSTIN, as in the baseline pack.
- Factory lease deed: a PAN that differs from the baseline pack's in two transposed digits.
- Pollution control consent to operate: no identifier of the kinds the checks read.

Every name and number is fictional; each page carries only the single-line footer.

    .venv/bin/python scripts/make_case_type_pack.py OUT_DIR
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from make_sample_pack import CIN, GSTIN, NAME, OFFICE, PAN, Writer, inr, long_date  # noqa: E402

LEASE_PAN = PAN[:6] + PAN[7] + PAN[6] + PAN[8:]  # AADCO4281K: the 7th and 8th characters swapped
UDYAM = "UDYAM-MH-33-0048217"


def rs(n: int) -> str:
    return f"Rs. {inr(n)}"


def shop_establishment(w: Writer) -> None:
    w.line("FORM 'F'", 9, True, align="center", gap=14)
    w.line("REGISTRATION CERTIFICATE OF ESTABLISHMENT", 12, True, align="center", gap=14)
    w.line("(Under the Shops and Establishments (Regulation of Employment and Conditions of Service) Act)", 8,
           align="center", gap=24)
    w.kv("Registration Number", "2318 0004 1127 6652")
    w.kv("Date of Registration", long_date(date(2019, 7, 18)))
    w.kv("Name of the Establishment", NAME)
    w.kv("Postal Address", OFFICE)
    w.kv("Category of Establishment", "Factory office and godown")
    w.kv("Nature of Business", "Manufacture and sale of corrugated boxes and printed cartons")
    w.kv("Name of the Employer", "Nandini Gokhale, Director")
    w.kv("Total Number of Workers", "86")
    w.kv("Valid Up To", "Valid until the establishment closes or its particulars change")
    w.y -= 18
    w.para("The establishment named above is registered under the Act. Any change in the particulars shall be "
           "intimated within thirty days of the change.", after=20)
    w.line("Facilitator, Shops and Establishments", 9, True)
    w.line("Thane Municipal Area", 9)


def udyam(w: Writer) -> None:
    w.line("MINISTRY OF MICRO, SMALL AND MEDIUM ENTERPRISES", 10, True, align="center", gap=16)
    w.line("UDYAM REGISTRATION CERTIFICATE", 13, True, align="center", gap=26)
    w.kv("Udyam Registration Number", UDYAM)
    w.kv("Type of Enterprise", "Small (as classified for the year 2026-27)")
    w.kv("Major Activity", "Manufacturing")
    w.kv("Name of Enterprise", NAME)
    w.kv("Social Category of Entrepreneur", "General")
    w.kv("Permanent Account Number", PAN)
    w.kv("Official Address of Enterprise", OFFICE)
    w.kv("Date of Incorporation / Registration", long_date(date(2018, 3, 12)))
    w.kv("Date of Commencement of Production", long_date(date(2018, 9, 3)))
    w.kv("National Industry Classification", "17021 Manufacture of corrugated paper and paperboard")
    w.kv("Date of Udyam Registration", long_date(date(2020, 8, 21)))
    w.y -= 16
    w.para("Classification history: Micro (2020-21 to 2022-23); Small (2023-24 onwards).", after=10)
    w.para("The enterprise is required to update its information online, including its turnover and investment "
           "details, at the end of each financial year.", 9)


def fire_policy(w: Writer) -> None:
    w.line("NORTHBAY GENERAL INSURANCE COMPANY LIMITED", 11, True, align="center", gap=14)
    w.line("STANDARD FIRE AND SPECIAL PERILS POLICY - SCHEDULE", 12, True, align="center", gap=24)
    w.kv("Policy Number", "NB/FIR/2026/0731948")
    w.kv("Name of the Insured", NAME)
    w.kv("GSTIN of the Insured", GSTIN)
    w.kv("Address of the Insured", OFFICE)
    w.kv("Period of Insurance", f"{long_date(date(2026, 4, 1))} to {long_date(date(2027, 3, 31))} (both days inclusive)")
    w.kv("Location of Risk", "Plot B-14 and B-15, MIDC Additional Ambernath")
    w.kv("Occupancy", "Manufacture of corrugated boxes and printed cartons")
    w.y -= 8
    w.line("Sum Insured", 9.5, True, gap=14)
    rows = [("Building", 3_40_00_000), ("Plant and machinery", 4_85_00_000), ("Stocks", 2_60_00_000)]
    for label, amount in rows:
        w.kv(label, rs(amount))
    w.kv("Total Sum Insured", rs(sum(a for _, a in rows)))
    w.y -= 8
    w.kv("Premium (excluding GST)", rs(4_96_850))
    w.kv("GST at 18%", rs(89_433))
    w.kv("Total Premium", rs(5_86_283))
    w.y -= 8
    w.kv("Hypothecation", "Stocks hypothecated to the bank providing the cash credit facility")
    w.y -= 14
    w.para("Subject to the Standard Fire and Special Perils Policy wording, the clauses and the warranties attached.", 9)


def lease_deed(w: Writer) -> None:
    w.line("DEED OF LEASE", 13, True, align="center", gap=24)
    w.para(f"This Deed of Lease is made at Thane on {long_date(date(2023, 6, 1))} between AMBERNATH INDUSTRIAL "
           "ESTATES LLP, a limited liability partnership with its office at 4th Floor, Kalyan Road Commercial Centre, "
           "Thane 421301 (the Lessor), and", after=6)
    w.para(f"{NAME.upper()}, a company incorporated under the Companies Act, 2013, Corporate Identity Number {CIN}, "
           f"Permanent Account Number {LEASE_PAN}, having its registered office at {OFFICE} (the Lessee).", after=12)
    w.line("NOW THIS DEED WITNESSES AS FOLLOWS:", 9.5, True, gap=16)
    clauses = [
        "Premises. The Lessor leases to the Lessee the industrial shed with its open area on Plot B-15, MIDC "
        "Additional Ambernath, admeasuring 14,200 square feet of built-up area (the Premises).",
        f"Term. The lease is for nine years from {long_date(date(2023, 6, 1))}, with a lock-in of three years for both "
        "parties.",
        f"Rent. The monthly rent is {rs(3_55_000)} for the first three years, increasing by five per cent at the end "
        "of every three years, payable in advance by the seventh day of each month.",
        f"Security deposit. The Lessee has paid an interest-free refundable security deposit of {rs(21_30_000)}.",
        "Use. The Premises shall be used for the manufacture and storage of packaging material only.",
        "Mortgage. The Lessor consents to the Lessee hypothecating its stocks and machinery at the Premises to its "
        "bankers.",
    ]
    for n, text in enumerate(clauses, 1):
        w.para(f"{n}. {text}", after=6)
    w.page()
    w.line("SCHEDULE OF PAYMENTS", 10, True, gap=16)
    w.kv("Monthly rent (years 1 to 3)", rs(3_55_000))
    w.kv("Monthly rent (years 4 to 6)", rs(3_72_750))
    w.kv("Monthly rent (years 7 to 9)", rs(3_91_388))
    w.kv("Security deposit", rs(21_30_000))
    w.y -= 20
    w.para("IN WITNESS WHEREOF the parties have signed this deed on the day and year first written above.", after=24)
    w.cells([("For Ambernath Industrial Estates LLP", 50, "left"), (f"For {NAME}", 320, "left")], 9, bold=True, gap=36)
    w.cells([("Designated Partner", 50, "left"), ("Director", 320, "left")], 9)


def consent_to_operate(w: Writer) -> None:
    w.line("STATE POLLUTION CONTROL BOARD", 10, True, align="center", gap=16)
    w.line("CONSENT TO OPERATE", 13, True, align="center", gap=14)
    w.line("(Under the Water Act, 1974 and the Air Act, 1981)", 8, align="center", gap=24)
    w.kv("Consent Number", "Format1.0/RO-THN/CTO/2025/14092")
    w.kv("Date of Issue", long_date(date(2025, 11, 20)))
    w.kv("Valid Up To", long_date(date(2030, 10, 31)))
    w.kv("Name of the Industry", NAME)
    w.kv("Address", OFFICE)
    w.kv("Category", "Green, Small Scale Industry")
    w.kv("Products", "Corrugated boxes 1,800 MT per month; printed cartons 450 MT per month")
    w.kv("Capital Investment", rs(9_40_00_000))
    w.y -= 10
    w.line("Conditions", 9.5, True, gap=14)
    for n, text in enumerate([
        "Trade effluent generation shall not exceed 2.5 cubic metres per day and shall be treated before reuse.",
        "Stack emissions from the boiler shall comply with the prescribed standards.",
        "Hazardous waste (used ink containers, waste oil) shall be disposed of through an authorised agency.",
    ], 1):
        w.para(f"{n}. {text}", after=4)
    w.y -= 12
    w.line("Sub-Regional Officer", 9, True)


DOCUMENTS = [
    ("12 Shop and Establishment Registration.pdf", shop_establishment),
    ("13 Udyam Registration Certificate.pdf", udyam),
    ("14 Fire Insurance Policy Schedule.pdf", fire_policy),
    ("15 Factory Lease Deed.pdf", lease_deed),
    ("16 Consent to Operate.pdf", consent_to_operate),
]


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for name, draw in DOCUMENTS:
        w = Writer(out / name)
        draw(w)
        w.close()
    print(f"{len(DOCUMENTS)} documents in {out}; baseline PAN {PAN}, lease deed PAN {LEASE_PAN}, GSTIN {GSTIN}")


if __name__ == "__main__":
    main()
