"""Generates the synthetic ocean freight audit case (DESIGN.md): the shipper's own tables, three carrier
invoice PDFs, one service contract PDF, and the answer key with the planted cause of every line.

All names and figures are invented; the contract's structure and the charge items follow published carrier
practice (service contract essential terms, carrier surcharge lists, European import D&D tariffs).
Fixed seed: the same files every time.
Usage (from data_gen/):  python generate.py   -> out/pdfs/*.pdf, out/tables/*.csv, out/answer_key.json
"""
import csv
import datetime as dt
import json
import os
import random
from collections import Counter, defaultdict

from pdf_writer import Pdf

R = random.Random(2026)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
D = dt.date
TYPES = ("20DV", "40HC")
ISO_CODE = {"20DV": "22G1", "40HC": "45G1"}  # what Rhein prints

SHIPPER = "Northwind Home Goods B.V."
SHIPPER_ADDR = "Havenweg 12, 3089 JB Rotterdam, Netherlands"
CARRIERS = {
    "ANATOLIA": dict(name="Anatolia Box Line A.S.", owner="ANBU", pod="Antwerp", pol="Mersin", letter="A",
                     contract="NW-SC-2026-014-A", mqc=600, addr="Liman Cad. 41, 33020 Mersin, Turkiye",
                     free_dem=5, billed_free_dem=5, counts_discharge=True,
                     inv=[("AB-2611-0417", D(2026, 11, 10)), ("AB-2611-0533", D(2026, 11, 25))]),
    "RHEIN": dict(name="Rhein Container Lines GmbH", owner="RHCU", pod="Hamburg", pol="Shanghai", letter="B",
                  contract="NW-SC-2026-014-B", mqc=900, addr="Kaistrasse 7, 20457 Hamburg, Deutschland",
                  free_dem=7, billed_free_dem=5, counts_discharge=False,
                  inv=[("RCL-26-118204", D(2026, 11, 10)), ("RCL-27-000391", D(2027, 1, 5))]),
    "BLUEMERIDIAN": dict(name="Blue Meridian Shipping S.A.", owner="BMLU", pod="Rotterdam", pol="Santos",
                         letter="C", contract="NW-SC-2026-014-C", mqc=400,
                         addr="12 Quai de la Joliette, 13002 Marseille, France", free_dem=7, billed_free_dem=7,
                         counts_discharge=False,
                         inv=[("BMS/INV/26/77120", D(2026, 11, 14)), ("BMS/INV/26/77961", D(2026, 11, 25)),
                              ("BMS/FB/26/08852", D(2026, 11, 28))]),  # the third: a freight bill (FREIGHT_BILL)
}
# Contract rates (EUR). Per container unless noted.
BOF = {"ANATOLIA": {"20DV": 900.0, "40HC": 1450.0}, "RHEIN": {"20DV": 1300.0, "40HC": 2150.0},
       "BLUEMERIDIAN": {"20DV": 1150.0, "40HC": 1850.0}}
BAF_Q3, BAF_Q4 = {"20DV": 68.0, "40HC": 135.0}, {"20DV": 60.0, "40HC": 120.0}
BAF_USD = {"20DV": 70.0, "40HC": 140.0}  # Blue Meridian's USD billing (planted)
ETS_Q3, ETS_Q4 = {"20DV": 17.0, "40HC": 34.0}, {"20DV": 19.0, "40HC": 38.0}
THC_OLD, THC_NEW, THC_VALID_FROM = {"20DV": 150.0, "40HC": 210.0}, {"20DV": 140.0, "40HC": 195.0}, D(2026, 7, 1)
ISPS, DOF = 12.0, 45.0  # DOF per bill of lading
DEM_RATE, DEM_T2 = {"20DV": 50.0, "40HC": 90.0}, {"20DV": 85.0, "40HC": 150.0}  # DEM_T2: Blue Meridian from day 11
DET_RATE, FREE_DET = {"20DV": 40.0, "40HC": 70.0}, 10
PCS_EUR, EBS_EUR = 75.0, 55.0
WAIVER = (D(2026, 10, 17), D(2026, 10, 18))
N_PER_CARRIER = 30
ITEM_ORDER = ["BOF", "BAF", "ETS", "THC", "ISPS", "DOF", "PCS", "EBS", "DEM", "DET"]

# carrier wording per charge item (all in the value map) and the planted unmapped wordings
WORDING = {
    "ANATOLIA": {"BOF": "OCEAN FREIGHT", "BAF": "BAF", "ETS": "ETS SURCHARGE", "THC": "TERMINAL HANDLING CHARGE",
                 "ISPS": "ISPS", "DOF": "DOCUMENTATION FEE", "DEM": "DEMURRAGE", "DET": "DETENTION"},
    "RHEIN": {"BOF": "SEEFRACHT / OCEAN FREIGHT", "BAF": "BUNKER ADJUSTMENT FACTOR", "ETS": "EU ETS ZUSCHLAG",
              "THC": "THC DESTINATION", "ISPS": "ISPS-GEBUEHR", "DOF": "DOKUMENTENGEBUEHR", "DEM": "DEMURRAGE",
              "DET": "DETENTION", "PCS": "PORT CONGESTION SURCHARGE"},
    "BLUEMERIDIAN": {"BOF": "FRET MARITIME / OCEAN FREIGHT", "BAF": "BAF", "ETS": "EMISSIONS SURCHARGE (EU ETS)",
                     "THC": "TERMINAL HANDLING", "ISPS": "ISPS SECURITY FEE", "DOF": "DOCUMENTATION FEE",
                     "DEM": "DEMURRAGE", "DET": "DETENTION"},
}


# ---------------------------------------------------------------------------------------------- helpers
def check_digit(code10: str) -> int:
    """ISO 6346 check digit of the 4 letters + 6 digits."""
    vals, v = {}, 10
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if v % 11 == 0:
            v += 1
        vals[ch] = v
        v += 1
    total = sum((vals[c] if c.isalpha() else int(c)) * 2 ** i for i, c in enumerate(code10))
    return total % 11 % 10


def container_no(owner: str) -> str:
    serial = f"{R.randrange(100000, 999999)}"
    return f"{owner}{serial}{check_digit(owner + serial)}"


def pick(*ranges):
    return R.choice([x for r in ranges for x in r])


def money(x: float) -> str:
    return f"{x:,.2f}"


def by_quarter(q3, q4, day):
    return q4 if day >= D(2026, 10, 1) else q3


# ---------------------------------------------------------------------------------------------- containers
def make_containers():
    """Bookings + events per carrier, with the roles that carry the planted causes (disjoint sets)."""
    out = []
    bl_seq = Counter()
    for carrier, c in CARRIERS.items():
        roles = {
            "ANATOLIA": ["no_check_digit"] * 4 + ["demuraj"] * 4 + ["konteyner"] * 3 + ["dup_thc"] * 5
                        + ["thc_scatter"] * 4,
            "RHEIN": ["standgeld"] * 3 + ["pcs"] * 6 + ["dem_free_days"] * 6,
            "BLUEMERIDIAN": ["waiver"] * 4 + ["surestaries"] * 3 + ["tiered"] * 4 + ["no_empty_event"] * 3
                            + ["ebs"] * 4,
        }[carrier]
        roles += ["normal"] * (N_PER_CARRIER - len(roles))
        for i, role in enumerate(roles):
            if i % 3 == 0:
                bl_seq[carrier] += 1
                bl = f"{c['owner'][:2]}BL26{bl_seq[carrier]:05d}"
            ctype = "20DV" if R.random() < 0.35 else "40HC"
            # dwell = gate-out minus discharge (calendar days); gap = empty return minus gate-out.
            # Ranges avoid the day counts where a carrier's own counting would create a charge we expect none of.
            ok_dwell = {"ANATOLIA": (range(2, 5), range(7, 15)), "RHEIN": (range(2, 6), range(9, 16)),
                        "BLUEMERIDIAN": (range(2, 7), range(8, 17))}[carrier]
            dwell, gap = pick(*ok_dwell), pick(range(3, 10), range(12, 19))
            if carrier == "BLUEMERIDIAN":
                discharge = D(2026, 10, R.choice([15, 16, 19, 20]))
            else:
                discharge = D(2026, 10, R.randint(15, 20))
            if role == "demuraj":
                dwell = R.randint(7, 12)
            elif role == "konteyner":
                dwell, gap = R.randint(2, 4), R.randint(12, 16)
            elif role in ("standgeld", "dem_free_days"):
                dwell = R.randint(9, 15)
            elif role == "waiver":
                discharge, dwell = R.choice(WAIVER), R.randint(9, 14)
            elif role == "surestaries":
                dwell = R.randint(8, 10)
            elif role == "tiered":
                dwell, gap = R.randint(18, 22), R.randint(3, 9)
            elif role == "no_empty_event":
                gap = R.randint(12, 16)
            gate_out = discharge + dt.timedelta(days=dwell)
            empty = gate_out + dt.timedelta(days=gap)
            out.append(dict(carrier=carrier, container_no=container_no(c["owner"]), bl=bl, role=role,
                            booking_id=f"NW-BK-{len(out) + 1:05d}", booking_date=discharge - dt.timedelta(days=34),
                            container_type=ctype, pol=c["pol"], pod=c["pod"], discharge=discharge,
                            gate_out=gate_out, empty_return=empty))
    return out


def bl_first_discharge(containers):
    first = {}
    for c in containers:
        first[c["bl"]] = min(first.get(c["bl"], c["discharge"]), c["discharge"])
    return first


# ---------------------------------------------------------------------------------------------- expected side
def thc_rate(ctype, day):
    return (THC_NEW if day >= THC_VALID_FROM else THC_OLD)[ctype]


def expected_charges(cont):
    """What the shipper expects per container, by the uniform rule the pipeline will apply: calendar days, contract
    free days, flat contract rates. The event table is the shipper's: a missing empty-return event means no DET."""
    c, t, day = CARRIERS[cont["carrier"]], cont["container_type"], cont["discharge"]
    rows = [("BOF", None, BOF[cont["carrier"]][t]), ("BAF", None, by_quarter(BAF_Q3, BAF_Q4, day)[t]),
            ("ETS", None, by_quarter(ETS_Q3, ETS_Q4, day)[t]), ("THC", None, thc_rate(t, day)), ("ISPS", None, ISPS)]
    dem = max(0, (cont["gate_out"] - cont["discharge"]).days - c["free_dem"])
    if dem:
        rows.append(("DEM", dem, DEM_RATE[t]))
    if cont["role"] != "no_empty_event":
        det = max(0, (cont["empty_return"] - cont["gate_out"]).days - FREE_DET)
        if det:
            rows.append(("DET", det, DET_RATE[t]))
    return [dict(key_type="CONTAINER", container_no=cont["container_no"], bl=cont["bl"], carrier=cont["carrier"],
                 item=i, days=d, rate=r, currency="EUR", amount=round(r * (d or 1), 2)) for i, d, r in rows]


def expected_bl_charges(containers):
    bls = {}
    for c in containers:
        bls.setdefault(c["bl"], c["carrier"])
    return [dict(key_type="BL", container_no="", bl=bl, carrier=car, item="DOF", days=None, rate=DOF, currency="EUR",
                 amount=DOF) for bl, car in bls.items()]


# ---------------------------------------------------------------------------------------------- billed side
def billed_lines(containers):
    lines = []
    scatter = iter([2.0, 4.0, -1.5, 6.0])
    first_discharge = bl_first_discharge(containers)

    def add(cont, item, days, rate, amount, currency, wording, frm, to, invoice, causes, printed_no=None,
            section="main", ctype=None, bl_level=False):
        inv_no, inv_date = CARRIERS[cont["carrier"]]["inv"][invoice]
        t = cont.get("container_type", "40HC")
        lines.append(dict(carrier=cont["carrier"], invoice_no=inv_no, invoice_date=inv_date, section=section,
                          container_printed="" if bl_level else (printed_no or cont["container_no"]),
                          container_true="" if bl_level else cont["container_no"],
                          container_type_printed="" if bl_level else
                          (ctype or (ISO_CODE[t] if cont["carrier"] == "RHEIN" else t)),
                          bl=cont["bl"], wording=wording, item_true=item, from_date=frm, to_date=to, days=days,
                          rate=rate, amount=round(amount, 2), currency=currency, causes=causes))

    bl_done = set()
    for cont in containers:
        car, role, c, t = cont["carrier"], cont["role"], CARRIERS[cont["carrier"]], cont["container_type"]
        w, day = WORDING[car], cont["discharge"]
        printed = cont["container_no"][:-1] if role == "no_check_digit" else None
        base = ["C01"] if printed else []
        if car == "RHEIN":
            base += ["C16" if t == "40HC" else "C21"]

        def flat(item, rate, causes=(), currency="EUR", wording=None, section="main"):
            add(cont, item, None, rate, rate, currency, wording or w[item], day, day, 0, list(base) + list(causes),
                printed, section)

        flat("BOF", BOF[car][t])
        if car == "BLUEMERIDIAN":
            flat("BAF", BAF_USD[t], ["C17"], currency="USD")
        else:
            flat("BAF", by_quarter(BAF_Q3, BAF_Q4, day)[t])
        flat("ETS", by_quarter(ETS_Q3, ETS_Q4, day)[t])
        rate, causes = thc_rate(t, day), []
        if car == "BLUEMERIDIAN":
            rate, causes = THC_OLD[t], ["C14"]
        if role == "thc_scatter":
            rate, causes = rate + next(scatter), ["C19"]
        flat("THC", rate, causes)
        if role == "dup_thc":
            flat("THC", rate, ["C03"], section="correction")
        flat("ISPS", ISPS)
        # documentation fee: per bill of lading; Anatolia bills it on every container (planted C20)
        if car == "ANATOLIA":
            flat("DOF", DOF, ["C20"])
        elif cont["bl"] not in bl_done:
            add(cont, "DOF", None, DOF, DOF, "EUR", w["DOF"], first_discharge[cont["bl"]],
                first_discharge[cont["bl"]], 0, [], bl_level=True)
        bl_done.add(cont["bl"])
        if role == "pcs":
            flat("PCS", PCS_EUR, ["C04"])
        if role == "ebs":
            flat("EBS", EBS_EUR, ["C10"], wording="EMERGENCY BUNKER SURCHARGE")
        # DEM, by the carrier's own counting
        cal = (cont["gate_out"] - cont["discharge"]).days
        dem = max(0, cal + (1 if c["counts_discharge"] else 0) - c["billed_free_dem"])
        if dem and role != "waiver":
            causes = list(base)
            wording = {"demuraj": "DEMURAJ", "standgeld": "STANDGELD", "surestaries": "SURESTARIES"}.get(role, w["DEM"])
            if wording != w["DEM"]:
                causes += {"DEMURAJ": ["C06"], "STANDGELD": ["C07"], "SURESTARIES": ["C08"]}[wording]
            elif car == "ANATOLIA":
                causes += ["C11"]
            elif car == "RHEIN":
                causes += ["C12"]
            amount, rate = dem * DEM_RATE[t], DEM_RATE[t]
            if car == "BLUEMERIDIAN" and dem > 10 and wording == w["DEM"]:
                amount = 10 * DEM_RATE[t] + (dem - 10) * DEM_T2[t]
                rate = round(amount / dem, 2)
                causes += ["C13"]
            start = cont["gate_out"] - dt.timedelta(days=dem - 1)
            add(cont, "DEM", dem, rate, amount, "EUR", wording, start, cont["gate_out"], 0, causes, printed)
        # DET
        det = max(0, (cont["empty_return"] - cont["gate_out"]).days - FREE_DET)
        if det:
            causes = list(base)
            wording = w["DET"]
            if role == "konteyner":
                wording, causes = "KONTEYNER GECIKME", causes + ["C09"]
            if role == "no_empty_event":
                causes += ["C18"]
            if car == "RHEIN":
                causes += ["C15"]
            start = cont["empty_return"] - dt.timedelta(days=det - 1)
            add(cont, "DET", det, DET_RATE[t], det * DET_RATE[t], "EUR", wording, start, cont["empty_return"], 1,
                causes, printed)
    # orphans: a bill of lading that is in none of our bookings
    for _ in range(2):
        ghost = dict(carrier="RHEIN", container_no=container_no("RHCU"), bl="RHBL2699990", role="orphan",
                     discharge=D(2026, 10, 18), container_type="40HC")
        for item, rate in (("BOF", BOF["RHEIN"]["40HC"]), ("THC", THC_NEW["40HC"]), ("ISPS", ISPS)):
            add(ghost, item, None, rate, rate, "EUR", WORDING["RHEIN"][item], ghost["discharge"], ghost["discharge"],
                0, ["C05", "C16"])
    return lines


# ---------------------------------------------------------------------------------------------- reference tables
CATALOGUE = [
    ("BOF", "Basic ocean freight", "Port-to-port freight per container at the contract rate for the port pair."),
    ("BAF", "Bunker adjustment factor", "Fuel surcharge per container, revised each quarter; includes the low "
                                        "sulphur surcharge."),
    ("LSS", "Low sulphur surcharge", "Surcharge for compliant low-sulphur fuel; under this contract included in BAF."),
    ("CAF", "Currency adjustment factor", "Percentage surcharge for currency risk; not applicable to EUR contracts."),
    ("ETS", "EU emissions surcharge", "Carrier's pass-through of EU Emissions Trading System costs on EU-linked "
                                      "voyages, per container, revised each quarter."),
    ("PSS", "Peak season surcharge", "Seasonal surcharge per container in an agreed peak period."),
    ("THC", "Destination terminal handling charge", "Fixed charge per container for handling at the destination "
                                                    "terminal."),
    ("ISPS", "Port security fee", "Fixed security fee per container under the ISPS code."),
    ("DOF", "Documentation fee", "Fee per bill of lading for issuing the delivery order and documents."),
    ("PCS", "Port congestion surcharge", "Surcharge for delays at a congested port; only where the contract allows it."),
    ("DEM", "Demurrage", "Charge for a full container kept INSIDE the port terminal after its free days, counted "
                         "from discharge until the full container leaves the terminal (gate-out)."),
    ("DET", "Detention", "Charge for a container kept OUTSIDE the terminal, with the customer, after its free days, "
                         "counted from full gate-out until the empty container is returned."),
    ("CLN", "Container cleaning fee", "Fee for cleaning a container returned dirty."),
]

VALUE_MAP = ([("CHARGE", car, wording, item) for car, m in WORDING.items() for item, wording in m.items()]
             + [("CONTAINER_TYPE", "*", t, t) for t in ("20DV", "40DV", "40HC")])

KB = [
    # key, title, explanation, status, carrier, item, field_or_category, criterion, action
    ("KB-O01", "Container numbers sent without the check digit",
     "The carrier prints the 4-letter owner code and the 6-digit serial but drops the ISO 6346 check digit, so the "
     "number is one character shorter than ours.", "APPROVED", "ANATOLIA", None, "container_no",
     {"kind": "value_pattern", "billed_regex": "^[A-Z]{4}[0-9]{6}$", "expected_regex": "^[A-Z]{4}[0-9]{7}$"}, "ACCEPT"),
    ("KB-O02", "Demurrage waived during port congestion at Rotterdam",
     "The carrier announced that containers discharged on 17-18 October 2026 at Rotterdam are not charged demurrage "
     "because of terminal congestion.", "APPROVED", "BLUEMERIDIAN", "DEM", "EXPECTED_ONLY",
     {"kind": "attribute_condition", "attribute": "discharge_date", "between": ["2026-10-17", "2026-10-18"]}, "ACCEPT"),
    ("KB-O03", "Corrected invoice repeats terminal handling lines",
     "A correction section re-issues terminal handling lines that were already billed on the same invoice; the "
     "repeated lines are identical copies.", "APPROVED", "ANATOLIA", "THC", "DUPLICATE", {"kind": "note"}, "DISPUTE"),
    ("KB-O04", "Day of discharge counts as day one of free time",
     "Under the contract (Schedule A, clause A.6) the day of discharge counts as the first day, so the carrier's "
     "demurrage days are one more than a count from the day after discharge.", "APPROVED", "ANATOLIA", "DEM", "days",
     {"kind": "note"}, "ACCEPT"),
    ("KB-O05", "Public tariff free time applied instead of contract free time",
     "The carrier applies the 5 free days of its public tariff, while the contract (Schedule B) grants 7 days of "
     "demurrage free time; the tariff applies only where the contract is silent (clause 13).", "APPROVED", "RHEIN",
     "DEM", "days", {"kind": "note"}, "DISPUTE"),
    ("KB-O06", "Tiered demurrage rate after the tenth chargeable day",
     "The contract (Schedule C, clause C.6) sets a higher daily demurrage rate from chargeable day 11; the invoice "
     "shows the average daily rate.", "APPROVED", "BLUEMERIDIAN", "DEM", "rate", {"kind": "note"}, "ACCEPT"),
    ("KB-O07", "Terminal handling billed at the superseded rate",
     "The carrier keeps billing the terminal handling rate valid until 30 June 2026 after the new rate's valid-from "
     "date.", "APPROVED", "BLUEMERIDIAN", "THC", "rate", {"kind": "note"}, "DISPUTE"),
    ("KB-O08", "Detention or demurrage invoiced later than 30 days",
     "The contract (clause 11.2) and the US maritime regulator's billing rule require demurrage and detention to be "
     "invoiced within 30 calendar days after the charge last accrued.", "APPROVED", None, None,
     "invoice_within_30_days", {"kind": "value_pattern", "billed_regex": "^N$", "expected_regex": "^Y$"}, "DISPUTE"),
    ("KB-O09", "Day of discharge counted as a demurrage day",
     "Proposed: the carrier counts the day of discharge. Checked against the events and the contract: wrong, the "
     "difference comes from the free days.", "REJECTED", "RHEIN", "DEM", "days", {"kind": "note"}, "ACCEPT"),
    ("KB-O10", "Peak season surcharge from 15 November",
     "A peak season surcharge applies to containers discharged from 15 November to 15 January.", "APPROVED",
     "ANATOLIA", "PSS", "BILLED_ONLY", {"kind": "note"}, "ACCEPT"),
    ("KB-O11", "Extra detention free time for reefer containers",
     "Reefer containers get 4 extra detention free days.", "APPROVED", None, "DET", "days", {"kind": "note"}, "ACCEPT"),
    ("KB-O12", "How detention is counted",
     "Detention runs from the full container's gate-out until the empty container is returned to the depot.",
     "APPROVED", None, "DET", None, {"kind": "note"}, "ACCEPT"),
    ("KB-O13", "Bunker surcharge revised every quarter",
     "The bunker adjustment factor is revised each quarter in line with the fuel index.", "APPROVED", None, "BAF",
     "rate", {"kind": "note"}, "ACCEPT"),
    ("KB-O14", "Port congestion surcharge at Antwerp agreed for Q4",
     "A port congestion surcharge of EUR 60 per container at Antwerp was agreed in writing for Q4 2026.", "APPROVED",
     "ANATOLIA", "PCS", "BILLED_ONLY", {"kind": "note"}, "ACCEPT"),
    ("KB-O15", "Low sulphur surcharge included in BAF",
     "Under the contracts the low sulphur surcharge is part of the bunker adjustment factor and is never billed "
     "separately.", "APPROVED", None, "LSS", None, {"kind": "note"}, "DISPUTE"),
    ("KB-O16", "EU ETS surcharge revised each quarter",
     "Carriers revise the EU emissions surcharge each quarter; the rate follows the date of discharge.", "APPROVED",
     None, "ETS", "rate", {"kind": "note"}, "ACCEPT"),
]

TERMS = []  # contract terms as the person-checked table should read after parsing
for car, c in CARRIERS.items():
    for t in TYPES:
        TERMS += [
            (car, "BOF", t, "per container", None, BOF[car][t], "EUR", "2026-01-01", "2026-12-31", None),
            (car, "BAF", t, "per container", None, BAF_Q3[t], "EUR", "2026-07-01", "2026-09-30", None),
            (car, "BAF", t, "per container", None, BAF_Q4[t], "EUR", "2026-10-01", "2026-12-31", None),
            (car, "ETS", t, "per container", None, ETS_Q3[t], "EUR", "2026-07-01", "2026-09-30", None),
            (car, "ETS", t, "per container", None, ETS_Q4[t], "EUR", "2026-10-01", "2026-12-31", None),
            (car, "THC", t, "per container", None, THC_OLD[t], "EUR", "2026-01-01", "2026-06-30", None),
            (car, "THC", t, "per container", None, THC_NEW[t], "EUR", "2026-07-01", "2026-12-31", None),
            (car, "ISPS", t, "per container", None, ISPS, "EUR", "2026-01-01", "2026-12-31", None),
            (car, "DEM", t, "per container per day", c["free_dem"], DEM_RATE[t], "EUR", "2026-01-01", "2026-12-31",
             "days 1-10" if car == "BLUEMERIDIAN" else None),
            (car, "DET", t, "per container per day", FREE_DET, DET_RATE[t], "EUR", "2026-01-01", "2026-12-31", None),
        ]
        if car == "BLUEMERIDIAN":
            TERMS.append((car, "DEM", t, "per container per day", c["free_dem"], DEM_T2[t], "EUR", "2026-01-01",
                          "2026-12-31", "from day 11"))
    TERMS.append((car, "DOF", "*", "per bill of lading", None, DOF, "EUR", "2026-01-01", "2026-12-31", None))


# ---------------------------------------------------------------------------------------------- answer key
CLASSES = [
    # cause, class definition, expected verdict, detail, action
    ("C02", dict(category="EXPECTED_ONLY", item="DEM"), "KB_MATCH", "KB-O02", "ACCEPT"),
    ("C03", dict(category="DUPLICATE", item="THC"), "KB_MATCH", "KB-O03", "DISPUTE"),
    ("C20", dict(category="DUPLICATE", item="DOF"), "KB_PROPOSAL", None, "PERSON"),
    ("C04", dict(category="BILLED_ONLY", item="PCS"), "KB_PROPOSAL", None, "PERSON"),
    ("C05", dict(category="ORPHAN"), "UNEXPLAINED", None, "PERSON"),
    ("C18", dict(category="BILLED_ONLY", item="DET"), "UNEXPLAINED", None, "PERSON"),
    ("C06", dict(category="UNMAPPED_WORDING", carrier="ANATOLIA", wording="DEMURAJ"), "VALUE_MAP_PROPOSAL", "DEM", None),
    ("C07", dict(category="UNMAPPED_WORDING", carrier="RHEIN", wording="STANDGELD"), "VALUE_MAP_PROPOSAL", "DEM", None),
    ("C08", dict(category="UNMAPPED_WORDING", carrier="BLUEMERIDIAN", wording="SURESTARIES"), "VALUE_MAP_PROPOSAL",
     "DEM", None),
    ("C09", dict(category="UNMAPPED_WORDING", carrier="ANATOLIA", wording="KONTEYNER GECIKME"), "VALUE_MAP_PROPOSAL",
     "DET", None),
    ("C10", dict(category="UNMAPPED_WORDING", carrier="BLUEMERIDIAN", wording="EMERGENCY BUNKER SURCHARGE"),
     "KB_PROPOSAL", None, "PERSON"),
    ("C01", dict(field="container_no", carrier="ANATOLIA"), "KB_MATCH", "KB-O01", "ACCEPT"),
    ("C11", dict(field="days", carrier="ANATOLIA", item="DEM"), "KB_MATCH", "KB-O04", "ACCEPT"),
    ("C12", dict(field="days", carrier="RHEIN", item="DEM"), "KB_MATCH", "KB-O05", "DISPUTE"),
    ("C13", dict(field="rate", carrier="BLUEMERIDIAN", item="DEM"), "KB_MATCH", "KB-O06", "ACCEPT"),
    ("C14", dict(field="rate", carrier="BLUEMERIDIAN", item="THC"), "KB_MATCH", "KB-O07", "DISPUTE"),
    ("C15", dict(field="invoice_within_30_days", carrier="RHEIN", item="DET", expected="Y", billed="N"), "KB_MATCH",
     "KB-O08", "DISPUTE"),
    ("C16", dict(field="container_type", carrier="RHEIN", expected="40HC", billed="45G1"), "VALUE_MAP_PROPOSAL",
     "40HC", None),
    ("C21", dict(field="container_type", carrier="RHEIN", expected="20DV", billed="22G1"), "VALUE_MAP_PROPOSAL",
     "20DV", None),
    ("C17", dict(field="currency", carrier="BLUEMERIDIAN", item="BAF", expected="EUR", billed="USD"), "KB_PROPOSAL",
     None, "PERSON"),
    ("C19", dict(field="rate", carrier="ANATOLIA", item="THC"), "UNEXPLAINED", None, "PERSON"),
    ("C22", dict(category="UNMAPPED_WORDING", carrier="BLUEMERIDIAN", wording="DISCOUNT"), "KB_PROPOSAL", None,
     "PERSON"),
]
CAUSE_TEXT = {
    "C01": "Container numbers without check digit", "C02": "Demurrage waived in congestion window",
    "C03": "Corrected invoice re-bills THC", "C04": "Port congestion surcharge, no clause", "C05": "B/L not booked",
    "C06": "DEMURAJ = demurrage", "C07": "STANDGELD = demurrage", "C08": "SURESTARIES = demurrage",
    "C09": "KONTEYNER GECIKME = detention (search ranks DEM first)", "C10": "Emergency bunker surcharge, new charge",
    "C11": "Discharge day counted (contract A.6)", "C12": "Tariff 5 free days instead of contract 7",
    "C13": "Tiered demurrage after day 10", "C14": "Superseded THC rate", "C15": "DET invoiced after 30 days",
    "C16": "ISO type code 45G1 for 40HC", "C17": "BAF billed in USD", "C18": "Empty-return event missing (our data)",
    "C19": "Scattered THC amounts", "C20": "Documentation fee per container instead of per B/L",
    "C21": "ISO type code 22G1 for 20DV", "C22": "Prompt-payment discount, not in the contract",
}


# ---------------------------------------------------------------------------------------------- invoice PDFs
INV_LABELS = {
    "ANATOLIA": dict(title="FATURA / INVOICE", no="Fatura No / Invoice No", date="Tarih / Date",
                     cust="Musteri / Customer", pod="Bosaltma Limani / Port of discharge",
                     ref="Sozlesme / Service contract",
                     cols=["Konteyner", "Tip", "Konsimento", "Aciklama / Description", "Baslangic", "Bitis", "Gun",
                           "Birim", "Tutar", "Dvz"],
                     corr="DUZELTME / CORRECTION - lines re-issued", total="TOPLAM / TOTAL",
                     foot="Odeme vadesi 30 gundur. Payment due within 30 days. Itirazlar 30 gun icinde yazili olarak "
                          "yapilmalidir / Disputes in writing within 30 days. IBAN TR00 0000 0000 0000 0000 0000 00"),
    "RHEIN": dict(title="RECHNUNG / INVOICE", no="Rechnungsnr. / Invoice No", date="Datum / Date",
                  cust="Kunde / Customer", pod="Loeschhafen / Port of discharge", ref="Servicevertrag / Service contract",
                  cols=["Container", "Typ", "B/L", "Leistung / Charge", "Von", "Bis", "Tage", "Satz", "Betrag", "Whg"],
                  corr="KORREKTUR / CORRECTION", total="SUMME / TOTAL",
                  foot="Zahlbar innerhalb von 30 Tagen ohne Abzug. Payable within 30 days. Einwaende innerhalb von 30 "
                       "Tagen / Objections within 30 days. USt-IdNr. DE000000000. IBAN DE00 0000 0000 0000 0000 00"),
    "BLUEMERIDIAN": dict(title="FACTURE / INVOICE", no="Facture No / Invoice No", date="Date",
                         cust="Client / Customer", pod="Port de dechargement / Port of discharge",
                         ref="Contrat de service / Service contract",
                         cols=["Container", "Type", "B/L", "Description", "From", "To", "Days", "Rate", "Amount", "Cur"],
                         corr="CORRECTION", total="TOTAL",
                         foot="Paiement a 30 jours. Payment within 30 days. Contestations sous 30 jours / Disputes "
                              "within 30 days. TVA FR00000000000. IBAN FR00 0000 0000 0000 0000 0000 000"),
}
WIDTHS = [70, 30, 68, 120, 48, 48, 26, 40, 46, 24]


# How each invoice reaches the shipper. The rest arrive as digital PDF.
FORMATS = {("ANATOLIA", 1): "scan", ("RHEIN", 0): "ubl_xml", ("BLUEMERIDIAN", 2): "freight_bill"}
EXT = {"pdf": "pdf", "scan": "pdf", "ubl_xml": "xml", "freight_bill": "pdf"}


def invoice_file(carrier, k):
    inv_no = CARRIERS[carrier]["inv"][k][0]
    fmt = FORMATS.get((carrier, k), "pdf")
    safe = inv_no.replace("/", "-")
    return f"invoice_{carrier.lower()}_{safe}{'_scan' if fmt == 'scan' else ''}.{EXT[fmt]}", fmt


def write_invoice_pdf(carrier, k, lines, path, scan=False):
    c, lab = CARRIERS[carrier], INV_LABELS[carrier]
    inv_no, inv_date = c["inv"][k]
    pdf = Pdf(f"{c['name']} invoice {inv_no}")
    if True:
        mine = [l for l in lines if l["invoice_no"] == inv_no]
        pdf.text(40, pdf.y, c["name"], 15, bold=True)
        pdf.y -= 14
        pdf.text(40, pdf.y, c["addr"], 8)
        pdf.y -= 26
        pdf.text(40, pdf.y, lab["title"], 13, bold=True)
        pdf.y -= 18
        for label, value in ((lab["no"], inv_no), (lab["date"], inv_date.isoformat()),
                             (lab["cust"], f"{SHIPPER}, {SHIPPER_ADDR}"), (lab["ref"], c["contract"]),
                             (lab["pod"], c["pod"])):
            pdf.text(40, pdf.y, f"{label}:", 8.5, bold=True)
            pdf.text(210, pdf.y, value, 8.5)
            pdf.y -= 12
        pdf.y -= 10
        for section in ("main", "correction"):
            rows = [l for l in mine if l["section"] == section]
            if not rows:
                continue
            if section == "correction":
                pdf.ensure(40)
                pdf.text(40, pdf.y, lab["corr"], 9.5, bold=True)
                pdf.y -= 14
            rows.sort(key=lambda l: (l["bl"], l["container_true"], ITEM_ORDER.index(l["item_true"])
                                     if l["item_true"] in ITEM_ORDER else 99))
            pdf.table(lab["cols"], [[l["container_printed"], l["container_type_printed"], l["bl"], l["wording"],
                                     l["from_date"].strftime("%d.%m.%Y"), l["to_date"].strftime("%d.%m.%Y"),
                                     str(l["days"] or ""), money(l["rate"]), money(l["amount"]), l["currency"]]
                                    for l in rows], WIDTHS)
        totals = defaultdict(float)
        for l in mine:
            totals[l["currency"]] += l["amount"]
        for cur, amount in sorted(totals.items()):
            pdf.ensure(14)
            pdf.text(360, pdf.y, f"{lab['total']} {cur}", 9, bold=True)
            pdf.text(480, pdf.y, money(amount), 9, bold=True)
            pdf.y -= 13
        pdf.y -= 8
        pdf.para(lab["foot"], 7.5)
    if scan:
        pdf.save_scan(path, stamp="RECEIVED 27 NOV 2026")
    else:
        pdf.save(path)


def write_invoice_ubl(carrier, k, lines, path):
    """A UBL 2.1 invoice in the EN 16931 shape (as e-invoicing mandates require): one InvoiceLine per charge, the
    container, its type and the bill of lading as additional item properties."""
    import xml.etree.ElementTree as ET
    ns = {"": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
          "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
          "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"}
    for p, u in ns.items():
        ET.register_namespace(p, u)
    cac = lambda t: f"{{{ns['cac']}}}{t}"
    cbc = lambda t: f"{{{ns['cbc']}}}{t}"

    def sub(parent, tag, text=None, **attrib):
        e = ET.SubElement(parent, tag, attrib)
        if text is not None:
            e.text = str(text)
        return e

    c = CARRIERS[carrier]
    inv_no, inv_date = c["inv"][k]
    mine = sorted([l for l in lines if l["invoice_no"] == inv_no],
                  key=lambda l: (l["bl"], l["container_true"], ITEM_ORDER.index(l["item_true"])
                                 if l["item_true"] in ITEM_ORDER else 99))
    currency = Counter(l["currency"] for l in mine).most_common(1)[0][0]
    root = ET.Element(f"{{{ns['']}}}Invoice")
    sub(root, cbc("CustomizationID"), "urn:cen.eu:en16931:2017")
    sub(root, cbc("ID"), inv_no)
    sub(root, cbc("IssueDate"), inv_date.isoformat())
    sub(root, cbc("InvoiceTypeCode"), "380")
    sub(root, cbc("DocumentCurrencyCode"), currency)
    sub(sub(root, cac("ContractDocumentReference")), cbc("ID"), c["contract"])
    for role, name, addr in ((cac("AccountingSupplierParty"), c["name"], c["addr"]),
                             (cac("AccountingCustomerParty"), SHIPPER, SHIPPER_ADDR)):
        party = sub(sub(root, role), cac("Party"))
        sub(sub(party, cac("PartyName")), cbc("Name"), name)
        sub(sub(party, cac("PostalAddress")), cbc("StreetName"), addr)
    total = 0.0
    for i, l in enumerate(mine, 1):
        line = sub(root, cac("InvoiceLine"))
        sub(line, cbc("ID"), i)
        sub(line, cbc("InvoicedQuantity"), l["days"] or 1, unitCode="DAY" if l["days"] else "C62")
        sub(line, cbc("LineExtensionAmount"), f"{l['amount']:.2f}", currencyID=l["currency"])
        period = sub(line, cac("InvoicePeriod"))
        sub(period, cbc("StartDate"), l["from_date"].isoformat())
        sub(period, cbc("EndDate"), l["to_date"].isoformat())
        item = sub(line, cac("Item"))
        sub(item, cbc("Description"), l["wording"])
        sub(item, cbc("Name"), l["wording"])
        for prop, value in (("ContainerNumber", l["container_printed"]), ("ContainerType", l["container_type_printed"]),
                            ("BillOfLading", l["bl"]), ("Section", l["section"])):
            if value:
                p = sub(item, cac("AdditionalItemProperty"))
                sub(p, cbc("Name"), prop)
                sub(p, cbc("Value"), value)
        sub(sub(line, cac("Price")), cbc("PriceAmount"), f"{l['rate']:.2f}", currencyID=l["currency"])
        total += l["amount"]
    totals = sub(root, cac("LegalMonetaryTotal"))
    sub(totals, cbc("LineExtensionAmount"), f"{total:.2f}", currencyID=currency)
    sub(totals, cbc("PayableAmount"), f"{total:.2f}", currencyID=currency)
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


# ---------------------------------------------------------------------------------------------- freight bill
# Blue Meridian's third invoice, in the layout of a North American freight bill: a statement page with a remittance
# slip first, then the "original invoice" with a boxed header grid and party boxes, the charges over two pages with the
# header repeated, the totals only at the end, and a filler page for backup documents. It bills one bill of lading
# (three containers) and carries one new planted cause: a prompt-payment discount the contract never mentions (C22).
# Its containers come from their own random generator, so the other invoices and the answer key's other classes stay
# exactly as they were.
FB = dict(k=2, bl="BMBL2600011", discharge=D(2026, 10, 23), types=("40HC", "40HC", "20DV"), discount_pct=2.0,
          statement="ST-26-11-2093", account="NW-0042", vessel="MERIDIAN STAR 46N",
          shipper=("CAFE SERRA EXPORTADORA LTDA", "RUA DO PORTO 210", "SANTOS SP 11013-000 BRAZIL"))
CODE = {"BOF": "OF", "BAF": "BAF", "ETS": "ETS", "THC": "THC", "ISPS": "ISP", "DOF": "DOC", "DISCOUNT": "DISCNT"}


def freight_bill_containers():
    rnd = random.Random(2027)
    out = []
    for i, t in enumerate(FB["types"]):
        serial = f"{rnd.randrange(100000, 999999)}"
        dwell, gap = rnd.randint(2, 6), rnd.randint(3, 9)  # inside the free days: no demurrage, no detention
        gate_out = FB["discharge"] + dt.timedelta(days=dwell)
        out.append(dict(carrier="BLUEMERIDIAN", container_no=f"BMLU{serial}{check_digit('BMLU' + serial)}",
                        bl=FB["bl"], role="freight_bill", booking_id=f"NW-BK-{91 + i:05d}",
                        booking_date=FB["discharge"] - dt.timedelta(days=34), container_type=t, pol="Santos",
                        pod="Rotterdam", discharge=FB["discharge"], gate_out=gate_out,
                        empty_return=gate_out + dt.timedelta(days=gap)))
    return out


def freight_bill_lines(conts):
    """The billed lines, by Blue Meridian's usual habits (BAF in USD: C17; THC at the superseded rate: C14), the
    documentation fee once for the bill of lading, and the discount: 2% of the EUR charges, as a minus line."""
    inv_no, inv_date = CARRIERS["BLUEMERIDIAN"]["inv"][FB["k"]]
    w, day, lines = WORDING["BLUEMERIDIAN"], FB["discharge"], []

    def add(cont, item, rate, currency, causes, wording=None):
        lines.append(dict(carrier="BLUEMERIDIAN", invoice_no=inv_no, invoice_date=inv_date, section="main",
                          container_printed=cont["container_no"] if cont else "",
                          container_true=cont["container_no"] if cont else "",
                          container_type_printed=cont["container_type"] if cont else "", bl=FB["bl"],
                          wording=wording or w[item], item_true=item, from_date=day, to_date=day, days=None,
                          rate=rate, amount=round(rate, 2), currency=currency, causes=causes))

    for cont in conts:
        t = cont["container_type"]
        add(cont, "BOF", BOF["BLUEMERIDIAN"][t], "EUR", [])
        add(cont, "BAF", BAF_USD[t], "USD", ["C17"])
        add(cont, "ETS", ETS_Q4[t], "EUR", [])
        add(cont, "THC", THC_OLD[t], "EUR", ["C14"])
        add(cont, "ISPS", ISPS, "EUR", [])
    add(None, "DOF", DOF, "EUR", [])
    eur = sum(l["amount"] for l in lines if l["currency"] == "EUR")
    add(None, "DISCOUNT", -round(eur * FB["discount_pct"] / 100, 2), "EUR", ["C22"], wording="DISCOUNT")
    return lines


def write_freight_bill_pdf(lines, path):
    c = CARRIERS["BLUEMERIDIAN"]
    inv_no, inv_date = c["inv"][FB["k"]]
    mine = [l for l in lines if l["invoice_no"] == inv_no]
    totals = defaultdict(float)
    for l in mine:
        totals[l["currency"]] += l["amount"]
    due = inv_date + dt.timedelta(days=30)
    when = lambda d: d.strftime("%b %d, %Y").upper()
    amounts = "   ".join(f"{cur} {money(a)}" for cur, a in sorted(totals.items()))
    pdf = Pdf(f"{c['name']} freight bill {inv_no}")

    def letterhead(y):
        pdf.text(40, y, "BLUE MERIDIAN SHIPPING S.A.", 8.5)
        pdf.text(40, y - 10, "12 QUAI DE LA JOLIETTE", 8.5)
        pdf.text(40, y - 20, "13002 MARSEILLE, FRANCE", 8.5)
        pdf.text(225, y - 8, "BLUE MERIDIAN", 20, bold=True)
        pdf.text(420, y, "QUESTIONS OR INQUIRIES", 8)
        pdf.text(420, y - 10, "PHONE: +33 4 91 00 00 00", 8)
        pdf.text(420, y - 20, "FAX:   +33 4 91 00 00 01", 8)

    # page 1: the statement, with the remittance slip at the bottom
    letterhead(800)
    pdf.text(215, 765, f"STATEMENT NUMBER: {FB['statement']}", 9)
    for x, h in ((40, "FREIGHT BILL"), (150, "DATE"), (225, "B/L OR INTL#"), (450, "CHARGES")):
        pdf.text(x, 742, h, 8.5)
    pdf.text(40, 730, inv_no, 8.5)
    pdf.text(150, 730, inv_date.strftime("%m/%d/%Y"), 8.5)
    pdf.text(225, 730, FB["bl"], 8.5)
    for i, (cur, a) in enumerate(sorted(totals.items())):
        pdf.text(450, 730 - i * 11, f"{cur} {money(a)}", 8.5)
    for i, s in enumerate(["* Want to track a container or get a quote?  *", "* Check free time and charges online? *",
                           "*      Ask your Blue Meridian agent.         *"]):
        pdf.text(40, 330 - i * 10, s, 8)
    pdf.text(330, 320, "STATEMENT TOTAL:", 8)
    pdf.text(420, 320, amounts, 8.5)
    pdf.text(330, 309, "PAGE:", 8)
    pdf.text(420, 309, "1", 8.5)
    for x in range(40, 556, 8):
        pdf.line(x, 290, x + 4, 290, 0.4)
    pdf.text(215, 280, "PLEASE DETACH AND SUBMIT WITH PAYMENT", 6.5, bold=True)
    pdf.text(255, 271, "THANK YOU", 6.5)
    pdf.text(45, 262, "PLEASE SEND REMITTANCE TO", 7.5)
    for i, s in enumerate([c["name"].upper(), "B.P. 2208", "13216 MARSEILLE CEDEX 02, FRANCE"]):
        pdf.text(45, 251 - i * 10, s, 8.5)
    pdf.text(320, 262, f"DATE: {when(inv_date)}", 8.5)
    pdf.text(285, 251, f"STATEMENT NUMBER: {FB['statement']}", 8.5)
    pdf.text(60, 205, f"CUSTOMER ACCOUNT:   {FB['account']}", 8.5)
    pdf.text(330, 165, f"AMOUNT DUE:  {amounts}", 8.5)
    for i, s in enumerate([SHIPPER.upper(), "ACCOUNTS PAYABLE", "HAVENWEG 12", "3089 JB ROTTERDAM, NETHERLANDS"]):
        pdf.text(70, 120 - i * 10, s, 8.5)
    pdf.text(330, 110, f"PAYMENT DUE: {when(due)}", 8.5)

    # pages 2-3: the original invoice, the charges split over two pages, the header repeated
    head = ["CONTAINER", "TYPE", "B/L", "DESCRIPTION OF CHARGES", "CODE", "DAYS", "RATE", "CUR", "TOTAL CHARGES"]
    widths = [70, 30, 66, 130, 34, 28, 48, 26, 68]
    rows = [[l["container_printed"], l["container_type_printed"], l["bl"], l["wording"], CODE[l["item_true"]],
             "", "" if l["item_true"] == "DISCOUNT" else money(l["rate"]),
             l["currency"], money(abs(l["amount"])) + ("-" if l["amount"] < 0 else "")] for l in mine]
    n_cont = len({l["container_true"] for l in mine if l["container_true"]})
    end = [["", "", "", f"TOTAL CONTAINERS {n_cont}", "", "", "", cur, f"{money(a)}COL"]
           for cur, a in sorted(totals.items())]
    pages = [rows[:9], rows[9:] + end]

    def vertical(x, y_top, word):
        for i, ch in enumerate(word):
            pdf.text(x, y_top - i * 6.4, ch, 6, bold=True)

    for p, body in enumerate(pages):
        pdf.new_page()
        pdf.text(40, 800, "FREIGHT", 13, bold=True)
        pdf.text(110, 806, "BLUE MERIDIAN", 20, bold=True)
        pdf.text(300, 800, "BILL      ORIGINAL INVOICE", 11)
        pdf.text(455, 812, "INVOICE NUMBER", 9, bold=True)
        pdf.text(455, 802, "REFER TO THIS NUMBER", 7)
        grid = [("DATE", 60, when(inv_date)), ("BILLER", 38, "MRS"), ("ACCTS.REC.", 58, FB["account"]),
                ("DUE BMS", 62, money(totals["EUR"])), ("SERVICE CONTRACT", 88, c["contract"]),
                ("DEST.", 40, "NLRTM"), ("ORIGIN", 40, "BRSSZ"),
                ("PAGE 2" if p else "", 129, inv_no)]
        x, top = 40, 790
        for label, wd, value in grid:
            pdf.rect_fill(x, top - 11, wd, 11, 0.88)
            pdf.text(x + 3, top - 8.5, label, 6.5, bold=True)
            pdf.text(x + 3, top - 22, value, 8.5)
            for yy in (top, top - 11, top - 27):
                pdf.line(x, yy, x + wd, yy)
            pdf.line(x, top, x, top - 27)
            x += wd
        pdf.line(x, top, x, top - 27)
        # party boxes: consignee and shipper on the left, bill-to and references on the right
        bh = 62  # box height: room for the tallest vertical label (CONSIGNEE)
        boxes = [(40, 755, "CONSIGNEE", [SHIPPER.upper(), "HAVENWEG 12", "3089 JB ROTTERDAM", "NETHERLANDS"]),
                 (40, 755 - bh, "SHIPPER", list(FB["shipper"])),
                 (300, 755 - bh, "BILL TO", [SHIPPER.upper(), "ACCOUNTS PAYABLE", "HAVENWEG 12", "3089 JB ROTTERDAM"])]
        for bx, by, label, text in boxes:
            pdf.line(bx, by, bx + 255, by)
            pdf.line(bx, by - bh, bx + 255, by - bh)
            pdf.line(bx, by, bx, by - bh)
            pdf.line(bx + 12, by, bx + 12, by - bh)
            vertical(bx + 3, by - 6, label)
            for i, s in enumerate(text):
                pdf.text(bx + 18, by - 11 - i * 10, s, 8.5)
        pdf.line(300, 755, 555, 755)
        pdf.text(304, 746, "SHIPPER'S NUMBER / BILL OF LADING", 6.5, bold=True)
        pdf.text(420, 735, FB["bl"], 9)
        pdf.text(304, 722, "VESSEL / VOYAGE", 6.5, bold=True)
        pdf.text(420, 712, FB["vessel"], 9)
        pdf.y = 610
        pdf.table(head, body, widths, x=40, size=7.5, row_h=15)
        pdf.text(110, 120, f"B/L# {FB['bl']}", 9)
        pdf.text(40, 92, "The freight bill may be subject to further discounts or allowances.", 7)
        pdf.text(330, 92, "PAY TO", 7, bold=True)
        for i, s in enumerate([c["name"].upper(), "B.P. 2208", "13216 MARSEILLE CEDEX 02"]):
            pdf.text(365, 92 - i * 11, s, 9)

    # page 4: the backup documents separator
    pdf.new_page()
    for i, s in enumerate(["BACKUP IMAGES", "DELIVERY RECEIPTS", "OR", "BILLS OF LADING", "OR", "BOTH"]):
        pdf.text(297 - len(s) * 9.5, 720 - i * 85, s, 30, bold=True)
    pdf.save(path)


# ---------------------------------------------------------------------------------------------- contract PDF
def clause(pdf, head, text):
    pdf.ensure(40)
    pdf.text(50, pdf.y, head, 10, bold=True)
    pdf.y -= 14
    for part in text if isinstance(text, list) else [text]:
        pdf.para(part, 8.8)


def write_contract_pdf(path):
    pdf = Pdf("Ocean transport service contract 2026")
    pdf.text(50, pdf.y, "OCEAN TRANSPORT SERVICE CONTRACT", 15, bold=True)
    pdf.y -= 16
    pdf.text(50, pdf.y, "Master terms No. NW-SC-2026-014 with Carrier Schedules A, B and C", 10)
    pdf.y -= 22
    pdf.para(f"This Service Contract is made between {SHIPPER}, {SHIPPER_ADDR} (the Merchant), and each carrier "
             "named in a Carrier Schedule (the Carrier). Each Carrier Schedule, read with these master terms, forms a "
             "separate contract between the Merchant and that Carrier.", 8.8)
    clause(pdf, "1. Definitions", [
        "1.1 Container: a 20' dry (20DV) or 40' high cube (40HC) container supplied by the Carrier. FEU: forty-foot "
        "equivalent unit; one 40HC counts as one FEU, one 20DV as half an FEU.",
        "1.2 Free Time: the period during which no demurrage or detention accrues. Chargeable Day: each calendar day "
        "after the Free Time.",
        "1.3 Demurrage: the charge for a full container remaining inside the discharge terminal after the Free Time. "
        "Detention: the charge for a container held outside the terminal after the Free Time, from full gate-out to "
        "the return of the empty container to the depot named by the Carrier.",
        "1.4 Local Charges: charges at the port of discharge listed in the Carrier Schedule."])
    clause(pdf, "2. Term", "From 1 January 2026 to 31 December 2026. Rates in a Carrier Schedule apply by date of "
                           "discharge unless the Schedule states otherwise.")
    clause(pdf, "3. Scope", "Port-to-port carriage of the Merchant's household goods and furniture (HS chapters 39, "
                            "44, 69, 70 and 94), not hazardous, not temperature controlled, between the port pairs "
                            "in each Carrier Schedule.")
    clause(pdf, "4. Minimum Quantity Commitment", [
        "4.1 The Merchant shall tender at least the number of FEU stated in the Carrier Schedule during the Term "
        "(the MQC).",
        "4.2 If the Merchant tenders less than the MQC, it shall pay liquidated damages of EUR 75 per FEU of "
        "shortfall, as the Carrier's sole remedy. If the Carrier fails to provide space for tendered cargo, the "
        "shortfall is reduced accordingly.",
        "4.3 For every FEU tendered above 110% of the MQC, the Carrier grants a rebate of EUR 20."])
    clause(pdf, "5. Ocean freight", "The basic ocean freight (BOF) per container is stated in the Carrier Schedule "
                                    "and is fixed for the Term. No general rate increase applies during the Term.")
    clause(pdf, "6. Surcharges", [
        "6.1 Bunker adjustment factor (BAF): per container, revised each calendar quarter by the Carrier Schedule's "
        "table. The low sulphur surcharge (LSS) is included in the BAF and is not billed separately.",
        "6.2 EU emissions surcharge (ETS): per container on voyages to EU ports, revised each calendar quarter.",
        "6.3 Currency adjustment factor (CAF) does not apply.",
        "6.4 No other surcharge, including peak season, congestion or emergency surcharges, is payable unless agreed "
        "in writing by the Merchant at least 30 days before the date of discharge."])
    clause(pdf, "7. Local charges at the port of discharge", "Destination terminal handling (THC), port security "
                                                             "(ISPS) per container and the documentation fee (DOF) "
                                                             "per bill of lading, at the rates and validity in the "
                                                             "Carrier Schedule.")
    clause(pdf, "8. Demurrage and detention", [
        "8.1 Free Time and daily rates per container type are stated in the Carrier Schedule. Demurrage and "
        "detention are separate; they are not combined.",
        "8.2 Unless the Carrier Schedule states otherwise, Free Time starts on the day after discharge (demurrage) "
        "or the day after full gate-out (detention), and the day of gate-out or empty return counts as a Chargeable "
        "Day.",
        "8.3 No demurrage or detention accrues for days on which the terminal or depot could not deliver or accept "
        "the container for reasons outside the Merchant's control."])
    clause(pdf, "9. Currency", "All charges are invoiced in EUR. Where the Carrier invoices another currency, the "
                               "amount is converted at the European Central Bank reference rate of the booking date.")
    clause(pdf, "10. Payment", "Invoices are payable within 30 days of receipt. Undisputed parts of an invoice are "
                               "paid when due.")
    clause(pdf, "11. Invoicing", [
        "11.1 Each invoice states the service contract number, bill of lading, container number and type, charge, "
        "period, number of days, rate and amount.",
        "11.2 Demurrage and detention are invoiced within 30 calendar days after the charge last accrued; charges "
        "invoiced later are not payable.",
        "11.3 The Merchant may dispute any charge in writing within 30 days of receipt. The Carrier answers within "
        "30 days."])
    clause(pdf, "12. Liability", "The Carrier's liability for loss of or damage to cargo is governed by its bill of "
                                 "lading terms and the Hague-Visby Rules.")
    clause(pdf, "13. Carrier's tariff", "The Carrier's published tariff and local charges apply only where this "
                                        "Contract is silent. Where they differ, this Contract prevails.")
    clause(pdf, "14. Law and disputes", "Dutch law. Disputes are referred to the courts of Rotterdam.")

    specials = {
        "ANATOLIA": ["A.6 By way of exception to clause 8.2, the day of discharge counts as the first day of "
                     "demurrage Free Time.",
                     "A.7 Free Time for demurrage is 5 calendar days; for detention 10 calendar days."],
        "RHEIN": ["B.6 Free Time for demurrage is 7 calendar days; for detention 10 calendar days. The Carrier's "
                  "public tariff free time does not apply (clause 13).",
                  "B.7 No port congestion surcharge applies at Hamburg unless agreed under clause 6.4."],
        "BLUEMERIDIAN": ["C.6 Demurrage is tiered: the rate in the table applies to Chargeable Days 1 to 10, the "
                         "higher rate from Chargeable Day 11.",
                         "C.7 All charges, including the bunker adjustment factor, are invoiced in EUR (clause 9)."],
    }
    for car, c in CARRIERS.items():
        pdf.new_page()
        pdf.text(50, pdf.y, f"CARRIER SCHEDULE {c['letter']} - {c['name']}", 12.5, bold=True)
        pdf.y -= 16
        pdf.para(f"Contract reference {c['contract']}. Carrier address: {c['addr']}.", 8.8)
        pdf.para(f"Port pair: {c['pol']} to {c['pod']}. Equipment: 20DV and 40HC. MQC: {c['mqc']} FEU.", 8.8)
        terms = [t for t in TERMS if t[0] == car]

        def rows(items):
            return [[t[1], t[2], t[3], "" if t[4] is None else str(t[4]),
                     money(t[5]) + (f" ({t[9]})" if t[9] else ""), t[6], t[7], t[8]] for t in terms if t[1] in items]

        head = ["Charge", "Equip.", "Basis", "Free days", "Rate", "Cur", "Valid from", "Valid to"]
        widths = [42, 38, 105, 44, 92, 30, 62, 62]
        for title, items in (("Ocean freight and surcharges", ("BOF", "BAF", "ETS")),
                             ("Local charges at the port of discharge", ("THC", "ISPS", "DOF")),
                             ("Demurrage and detention", ("DEM", "DET"))):
            pdf.ensure(50)
            pdf.text(50, pdf.y, title, 9.5, bold=True)
            pdf.y -= 13
            pdf.table(head, rows(items), widths, x=50)
        for cl in specials[car]:
            pdf.para(cl, 8.8)
    pdf.ensure(80)
    pdf.y -= 10
    pdf.para("Signed for the Merchant: ______________________   Date: 15 December 2025", 8.8)
    for c in CARRIERS.values():
        pdf.para(f"Signed for {c['name']}: ______________________   Date: 15 December 2025", 8.8)
    pdf.save(path)


# ---------------------------------------------------------------------------------------------- main
def write_csv(name, header, rows):
    with open(os.path.join(OUT, "tables", name), "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(header)
        wr.writerows(rows)


def main():
    os.makedirs(os.path.join(OUT, "pdfs"), exist_ok=True)
    os.makedirs(os.path.join(OUT, "tables"), exist_ok=True)
    containers = make_containers()
    lines = billed_lines(containers)
    fb = freight_bill_containers()  # Blue Meridian's freight bill: own containers, own lines
    lines += freight_bill_lines(fb)
    containers += fb
    expected = [e for c in containers for e in expected_charges(c)] + expected_bl_charges(containers)

    docs = os.path.join(OUT, "pdfs")
    for f in os.listdir(docs):
        os.remove(os.path.join(docs, f))
    for car, c in CARRIERS.items():
        for k, (inv_no, _) in enumerate(c["inv"]):
            name, fmt = invoice_file(car, k)
            for l in lines:
                if l["invoice_no"] == inv_no:
                    l["source_file"], l["source_format"] = name, fmt
            path = os.path.join(docs, name)
            if fmt == "ubl_xml":
                write_invoice_ubl(car, k, lines, path)
            elif fmt == "freight_bill":
                write_freight_bill_pdf(lines, path)
            else:
                write_invoice_pdf(car, k, lines, path, scan=fmt == "scan")
    write_contract_pdf(os.path.join(docs, "contract_2026.pdf"))

    write_csv("bookings.csv", ["booking_id", "booking_date", "bl_number", "carrier_id", "service_contract",
                               "container_no", "container_type", "port_of_loading", "port_of_discharge"],
              [(c["booking_id"], c["booking_date"], c["bl"], c["carrier"], CARRIERS[c["carrier"]]["contract"],
                c["container_no"], c["container_type"], c["pol"], c["pod"]) for c in containers])
    events = []
    for c in containers:
        events += [(c["container_no"], "DISCHARGE", c["discharge"], c["pod"]),
                   (c["container_no"], "GATE_OUT_FULL", c["gate_out"], c["pod"])]
        if c["role"] != "no_empty_event":
            events.append((c["container_no"], "EMPTY_RETURN", c["empty_return"], c["pod"]))
    write_csv("container_events.csv", ["container_no", "event_type", "event_date", "location"], events)
    write_csv("carriers.csv", ["carrier_id", "name", "port_of_discharge", "service_contract"],
              [(k, v["name"], v["pod"], v["contract"]) for k, v in CARRIERS.items()])
    write_csv("charge_catalogue.csv", ["item", "name", "definition"], CATALOGUE)
    write_csv("value_map.csv", ["map_type", "carrier_id", "carrier_value", "standard_value"], VALUE_MAP)
    write_csv("knowledge_base.csv", ["entry_key", "title", "explanation", "status", "scope_carrier", "scope_item",
                                     "scope_field_or_category", "criterion", "action"],
              [k[:7] + (json.dumps(k[7]), k[8]) for k in KB])
    write_csv("contract_terms_truth.csv", ["carrier_id", "item", "container_type", "basis", "free_days", "rate",
                                           "currency", "valid_from", "valid_to", "tier"], TERMS)
    write_csv("billed_lines_truth.csv", ["carrier_id", "invoice_no", "invoice_date", "section", "container_printed",
                                         "container_true", "container_type_printed", "bl_number", "wording",
                                         "item_true", "from_date", "to_date", "days", "rate", "amount", "currency",
                                         "causes", "source_file", "source_format"],
              [(l["carrier"], l["invoice_no"], l["invoice_date"], l["section"], l["container_printed"],
                l["container_true"], l["container_type_printed"], l["bl"], l["wording"], l["item_true"],
                l["from_date"], l["to_date"], l["days"], l["rate"], l["amount"], l["currency"], "|".join(l["causes"]),
                l["source_file"], l["source_format"])
               for l in lines])
    write_csv("expected_charges_truth.csv", ["key_type", "container_no", "bl_number", "carrier_id", "item", "days",
                                             "rate", "currency", "amount"],
              [(e["key_type"], e["container_no"], e["bl"], e["carrier"], e["item"], e["days"], e["rate"],
                e["currency"], e["amount"]) for e in expected])

    # answer key: one class per planted cause, with how many billed lines (or expected charges) carry it
    by_cause = Counter(c for l in lines for c in l["causes"])
    waived = sum(1 for c in containers if c["role"] == "waiver"
                 and any(e["item"] == "DEM" for e in expected_charges(c)))
    key = [dict(cause=cause, cause_text=CAUSE_TEXT[cause], cls=definition, expected_type=verdict,
                expected_detail=detail, action=action, n=waived if cause == "C02" else by_cause[cause])
           for cause, definition, verdict, detail, action in CLASSES]
    json.dump(key, open(os.path.join(OUT, "answer_key.json"), "w"), indent=1)

    print(f"containers {len(containers)} ({Counter(c['container_type'] for c in containers)}) | billed lines "
          f"{len(lines)} | expected charges {len(expected)}")
    for k in key:
        print(f"  {k['cause']} n={k['n']:3} {k['expected_type']:18} {k['expected_detail'] or '':6} {k['cause_text']}")
    for f in sorted(os.listdir(docs)):
        print(f"  file {f} {os.path.getsize(os.path.join(docs, f)) // 1024} KB")


if __name__ == "__main__":
    main()
