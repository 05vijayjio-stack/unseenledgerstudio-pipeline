"""Self-refilling script queue (owner 2026-12-18: "Build the auto-refill").

Runs at the end of each daily upload step on free GitHub Actions, with no Claude use. When fewer than LOW
scripts are waiting, it writes up to PER_RUN new ones:

1. Picks the next company from refill_bank.json that no Short has covered, and a money mechanic ("template")
   that its own latest 10-K numbers actually show and that recent Shorts did not use.
2. Pulls those numbers from the SEC's free XBRL API (data.sec.gov) and works out the derived figures in code
   (margins, per-day amounts, ratios). These are the only numbers a script may use.
3. Asks a free GitHub Models writer (secret GH_MODELS_TOKEN) for a script that follows SCRIPT_BAR.md, then holds
   it to the same checks as a hand-made one: every number must match the fact sheet, the house structure and
   line rules, a review pass for unsupported claims, and the engine's own speech, rule 23 and layout checks
   (make_short.py --layout-check). A script that still fails after two fixes is dropped, never queued.
4. Writes the sources from the SEC data itself, commits the new scripts with [skip ci] and pushes, so the next
   daily run posts them.

Nothing here can fail an upload: every problem is printed and the refill simply writes fewer scripts."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dupes  # noqa: E402  no duplicate topics (ledger/dupes.py)
import rank  # noqa: E402  story types ranked by views x retention (ledger/rank.py)

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / "scripts"
STATE = ROOT / "refill_state.json"
LOW, PER_RUN, MAX_TRIES = 10, 3, 2
WORDS = (70, 95)   # spoken words per Short, checked as 70-95, asked for as 75-90 (about 30 s; was 100-145)
BUDGET_S = 15 * 60
MODELS = ["openai/gpt-4.1", "openai/gpt-4o"]
MODELS_URL = "https://models.github.ai/inference/chat/completions"
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
BRAND_LINE = "This is Unseen Ledger, where we follow the money."
FOLLOW_LINE = "Follow Unseen Ledger for more."

# concept -> XBRL names tried in order (us-gaap, USD)
CONCEPTS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"],
    "cost_of_sales": ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "rnd": ["ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    "advertising": ["AdvertisingExpense", "MarketingAndAdvertisingExpense", "MarketingExpense"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "dividends": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"],
    "stock_pay": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
}
INSTANT = {"equity"}
LABEL = {"revenue": "revenue (sales)", "cost_of_sales": "cost of what it sold", "gross_profit": "gross profit",
         "operating_income": "operating profit", "net_income": "net profit", "rnd": "research and development spend",
         "advertising": "advertising and marketing spend", "buybacks": "cash spent buying back its own shares",
         "dividends": "dividends paid to shareholders", "stock_pay": "pay to employees in company stock",
         "capex": "spending on buildings, equipment and data centers", "equity": "shareholders' equity (book value)"}

# Money mechanics. Each one only applies when the company's own numbers show it ("ok"); "wow" ranks them.
# Mechanics already told by a hand-made Short (supplier-funded stock, prepaid float) are left out on purpose.
TEMPLATES = {
    "high_gross_margin": {
        "need": ["revenue", "gross_profit"], "ok": lambda f: f["gross_margin_pct"] >= 60, "wow": lambda f: f["gross_margin_pct"] / 60,
        "mechanic": "After paying for what it sells, it keeps an unusually large share of every sales dollar (gross margin). "
                    "Explain what that says about its pricing power, and what the rest of the money pays for."},
    "high_operating_margin": {
        "need": ["revenue", "operating_income"], "ok": lambda f: f["operating_margin_pct"] >= 30, "wow": lambda f: f["operating_margin_pct"] / 30,
        "mechanic": "After every cost of running the business it still keeps a huge share of each sales dollar as operating profit. "
                    "Explain the business model that makes extra sales almost pure profit."},
    "thin_margin_volume": {
        "need": ["revenue", "net_income"], "ok": lambda f: 0 < f["net_margin_pct"] <= 3 and f["revenue"] >= 3e10,
        "wow": lambda f: 3 / max(f["net_margin_pct"], 0.3),
        "mechanic": "It keeps only pennies of profit per sales dollar, yet the total profit is huge because of sheer volume. "
                    "Show the per-dollar profit next to the total and the sales per minute."},
    "negative_equity": {
        "need": ["equity", "net_income"], "ok": lambda f: f["equity"] < 0 and f["net_income"] > 0,
        "wow": lambda f: 1.5,
        "mechanic": "On paper it is worth less than nothing (negative shareholders' equity) while it makes billions in profit. "
                    "Explain that this happens when a steady business borrows and hands more cash back to shareholders than it "
                    "keeps, so the accounting book value goes below zero; it is a choice, not a sign of trouble."},
    "buybacks_vs_profit": {
        "need": ["buybacks", "net_income"], "ok": lambda f: f["net_income"] > 0 and f["buybacks"] >= 0.9 * f["net_income"] and f["buybacks"] >= 3e9,
        "wow": lambda f: f["buybacks"] / f["net_income"],
        "mechanic": "It spent about as much or more on buying back its own shares than it earned in profit. "
                    "Explain how buybacks give each remaining share a bigger slice of the company."},
    "rnd_per_day": {
        "need": ["rnd", "revenue"], "ok": lambda f: f["rnd"] >= 5e9, "wow": lambda f: 1 + f["rnd_pct_of_revenue"] / 15,
        "mechanic": "Its research spend is enormous: show the yearly total, the amount per day, and the share of sales. "
                    "Explain why it keeps spending at that rate."},
    "ads_vs_profit": {
        "need": ["advertising", "revenue", "net_income"],
        "ok": lambda f: f["advertising"] >= 1e9 and (f["advertising"] >= 0.08 * f["revenue"] or f["advertising"] >= 0.5 * max(f["net_income"], 1)),
        "wow": lambda f: 1 + f["advertising_pct_of_revenue"] / 10,
        "mechanic": "Its advertising and marketing bill is huge compared with its sales or profit. "
                    "Explain why spending that much to win customers pays off for this business."},
    "dividends_payout": {
        "need": ["dividends", "net_income"], "ok": lambda f: f["net_income"] > 0 and f["dividends"] >= 0.75 * f["net_income"] and f["dividends"] >= 1e9,
        "wow": lambda f: f["dividends"] / f["net_income"],
        "mechanic": "It hands most or all of its profit straight to shareholders as dividends. "
                    "Explain what kind of business can afford that, and why it chooses cash over growth."},
    "stock_pay": {
        "need": ["stock_pay", "net_income"], "ok": lambda f: f["stock_pay"] >= 1e9 and f["stock_pay"] >= 0.4 * max(f["net_income"], 1),
        "wow": lambda f: 1 + f["stock_pay"] / max(f["net_income"], 1e9),
        "mechanic": "A big part of employee pay is company stock instead of cash. Compare it with profit and explain "
                    "who really pays for it (existing shareholders, whose slice gets smaller)."},
    "capex_build": {
        "need": ["capex", "revenue"], "ok": lambda f: f["capex"] >= 5e9 and f["capex"] >= 0.15 * f["revenue"],
        "wow": lambda f: 1 + f["capex_pct_of_revenue"] / 15,
        "mechanic": "It pours an enormous share of its sales into building things: show the yearly total and the amount per day, "
                    "and explain what it is betting on."},
    "sales_per_minute": {
        "need": ["revenue", "net_income"], "ok": lambda f: f["revenue"] >= 5e10, "wow": lambda f: 0.5,
        "mechanic": "Its sales are so large that they are best felt per minute and per second. Show those, then how much of each "
                    "dollar it keeps as profit, and what that scale lets it do that rivals cannot."},
}


def log(*a):
    print("refill:", *a, flush=True)


# ---------------------------------------------------------------- money and numbers, said the house way
def money_parts(v: float) -> tuple[str, str]:
    """(on-screen, spoken) for a dollar amount: ("$391B", "$391 billion"), ("$5.9B", "$5.9 billion")."""
    a = abs(v)
    for scale, short, word in ((1e12, "T", "trillion"), (1e9, "B", "billion"), (1e6, "M", "million")):
        if a >= scale:
            x = a / scale
            s = f"{x:.0f}" if x >= 100 else f"{x:.1f}".rstrip("0").rstrip(".")
            sign = "-" if v < 0 else ""
            return f"{sign}${s}{short}", f"{sign}${s} {word}"
    if a >= 1000:                                   # 3 significant figures: "$21,600", not "$21,594"
        a = round(a, -int(math.floor(math.log10(a))) + 2)
    s = f"{a:,.0f}" if a >= 100 else f"{a:.2f}"
    sign = "-" if v < 0 else ""
    return f"{sign}${s}", f"{sign}${s}"


def pct_str(p: float) -> str:
    return f"{p:.1f}%" if abs(p) < 10 else f"{p:.0f}%"


# ---------------------------------------------------------------- SEC data
def sec_get(url: str):
    ua = (secrets().get("SEC_USER_AGENT") or os.environ.get("SEC_USER_AGENT")
          or "sec-facts-reader/1.0 (automated reader of public XBRL company facts)")
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def annual(facts: dict, names: list[str], instant: bool):
    """Latest 10-K full-year value (or year-end balance) for the first concept that has one."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    for n in names:
        rows = gaap.get(n, {}).get("units", {}).get("USD", [])
        good = []
        for r in rows:
            if not str(r.get("form", "")).startswith("10-K"):
                continue
            if instant:
                if "start" in r:
                    continue
            else:
                if "start" not in r:
                    continue
                days = (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days
                if not 340 <= days <= 380:
                    continue
            good.append(r)
        if good:
            good.sort(key=lambda r: (r["end"], r.get("filed", "")))
            return n, good
    return None, []


def fact_sheet(entry: dict, facts: dict) -> dict | None:
    rev_name, rev_rows = annual(facts, CONCEPTS["revenue"], False)
    if not rev_rows:
        return None
    end = rev_rows[-1]["end"]
    if (date.today() - date.fromisoformat(end)).days > 550:
        log(entry["ticker"], "latest 10-K is too old:", end)
        return None
    f = {"_end": end, "_names": {}, "_filed": rev_rows[-1].get("filed"), "_accn": rev_rows[-1].get("accn")}
    prior = {}
    for key, names in CONCEPTS.items():
        n, rows = annual(facts, names, key in INSTANT)
        same = [r for r in rows if abs((date.fromisoformat(r["end"]) - date.fromisoformat(end)).days) <= 10]
        if not same:
            continue
        f[key] = float(same[-1]["val"])
        f["_names"][key] = n
        before = [r for r in rows if 350 <= (date.fromisoformat(end) - date.fromisoformat(r["end"])).days <= 380]
        if before:
            prior[key] = float(before[-1]["val"])
    if "gross_profit" not in f and "revenue" in f and "cost_of_sales" in f:
        f["gross_profit"] = f["revenue"] - f["cost_of_sales"]
        f["_names"]["gross_profit"] = "revenue minus cost of sales"
    rev = f["revenue"]
    for k in ("gross_profit", "operating_income", "net_income", "rnd", "advertising", "capex", "stock_pay", "buybacks", "dividends"):
        if k in f and rev > 0:
            f[{"gross_profit": "gross_margin_pct", "operating_income": "operating_margin_pct", "net_income": "net_margin_pct"}
              .get(k, k + "_pct_of_revenue")] = 100 * f[k] / rev
    f["_prior"] = prior
    return f


# ---------------------------------------------------------------- the fact sheet the writer sees
def allowed_numbers(f: dict, entry: dict, tpl: str) -> list[dict]:
    """Every figure a script may use, with how to show and say it, and where it came from."""
    out = []
    period = f"fiscal year ended {f['_end']}"
    src = f"{entry['name']} Form 10-K, {period} (SEC XBRL company facts"

    def add_money(key, v, label, how):
        screen, said = money_parts(v)
        out.append({"what": label, "value": v, "on_screen": screen, "say": said, "source": f"{src}: {how})"})

    for key in TEMPLATES[tpl]["need"] + ["revenue", "net_income", "operating_income"]:
        if key in f and not any(o.get("_key") == key for o in out):
            add_money(key, f[key], LABEL[key], f"{f['_names'][key]} = {f[key]:,.0f} USD")
            out[-1]["_key"] = key
            if key in f["_prior"] and f["_prior"][key] > 0 and key not in INSTANT:
                g = 100 * (f[key] / f["_prior"][key] - 1)
                out.append({"what": f"change in {LABEL[key]} vs the year before", "value": g, "on_screen": pct_str(g),
                            "say": pct_str(g), "source": f"{src}: {f['_names'][key]} {f['_prior'][key]:,.0f} -> {f[key]:,.0f} USD)"})
    for k, lab in (("gross_margin_pct", "gross margin: share of each sales dollar kept after the cost of what it sold"),
                   ("operating_margin_pct", "operating margin: share of each sales dollar kept as operating profit"),
                   ("net_margin_pct", "net margin: share of each sales dollar kept as net profit"),
                   ("rnd_pct_of_revenue", "research spend as a share of sales"),
                   ("advertising_pct_of_revenue", "advertising spend as a share of sales"),
                   ("capex_pct_of_revenue", "building and equipment spend as a share of sales"),
                   ("buybacks_pct_of_revenue", None), ("dividends_pct_of_revenue", None), ("stock_pay_pct_of_revenue", None)):
        if k in f and lab:
            p = f[k]
            cents = f"{p:.1f}".rstrip("0").rstrip(".")
            out.append({"what": lab, "value": p, "on_screen": pct_str(p), "say": f"{pct_str(p)}, or {cents} cents of every dollar",
                        "source": f"{src}: computed {k.replace('_', ' ')} = {p:.2f}%)"})
    per = []
    if tpl in ("sales_per_minute", "thin_margin_volume"):
        per += [("revenue", 365 * 24 * 60, "per minute"), ("revenue", 365 * 24 * 3600, "per second"), ("revenue", 365, "per day")]
    if tpl == "rnd_per_day":
        per += [("rnd", 365, "per day"), ("rnd", 365 * 24, "per hour")]
    if tpl == "capex_build":
        per += [("capex", 365, "per day")]
    if tpl == "thin_margin_volume":
        per += [("net_income", 365, "per day")]
    for key, n, how in per:
        if key in f:
            v = f[key] / n
            screen, said = money_parts(v)
            out.append({"what": f"{LABEL[key]} {how} (yearly total / {n:,})", "value": v, "on_screen": screen, "say": said,
                        "source": f"{src}: {f['_names'][key]} {f[key]:,.0f} USD / {n:,} = {v:,.2f} {how})"})
    for a, b in (("buybacks", "net_income"), ("dividends", "net_income"), ("stock_pay", "net_income"), ("advertising", "net_income")):
        if a in TEMPLATES[tpl]["need"] and a in f and b in f and f[b] > 0:
            r = 100 * f[a] / f[b]
            out.append({"what": f"{LABEL[a]} as a share of {LABEL[b]}", "value": r, "on_screen": pct_str(r), "say": pct_str(r),
                        "source": f"{src}: computed {a} / {b} = {r:.1f}%)"})
    return out


# ---------------------------------------------------------------- number check: nothing a script says or shows may be made up
NUM = re.compile(r"(?:\b(under|less than|below|over|more than|above|almost|nearly|about|around|roughly)\s+)?(\$)?(\d[\d,]*(?:\.\d+)?)\s*(trillion|billion|million|thousand|[tbmk](?![a-z])|%|percent|cents?)?", re.I)
SCALE = {"trillion": 1e12, "t": 1e12, "billion": 1e9, "b": 1e9, "million": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}


def numbers_in(text: str) -> list[tuple[str, float]]:
    out = []
    for m in NUM.finditer(str(text)):
        qual, cur, raw, unit = (m.group(1) or "").lower(), m.group(2), m.group(3).replace(",", ""), (m.group(4) or "").lower()
        try:
            v = float(raw)
        except ValueError:
            continue
        if unit in SCALE:
            v *= SCALE[unit]
        out.append((m.group(0).strip(), v, bool(cur), unit, qual))
    return out


def matches(v: float, qual: str, vals: list[float]) -> bool:
    """Exact within 4%, or rounded in the safe direction the way SCRIPT_BAR.md allows ("under 2 cents" for 1.94)."""
    for x in vals:
        if abs(v - x) <= 0.04 * max(abs(x), 1e-9):
            return True
        if qual in ("under", "less than", "below") and 0.8 * v <= x < v:
            return True
        if qual in ("over", "more than", "above") and v < x <= 1.25 * v:
            return True
        if qual in ("almost", "nearly") and 0.9 * v <= x < v:
            return True
        if qual in ("about", "around", "roughly") and abs(v - x) <= 0.08 * max(abs(x), 1e-9):
            return True
    return False


def fact_values(sheet: list[dict]) -> list[float]:
    return [abs(float(x["value"])) for x in sheet]


def number_problems(script: dict, sheet: list[dict], years: set[int]) -> list[str]:
    vals = fact_values(sheet)
    probs = []
    texts = []
    for i, sc in enumerate(script["scenes"]):
        texts += [(i, l) for l in sc.get("lines", [])]
        texts += [(i, t) for t in screen_texts(sc)]
    texts += [(-1, script.get("title", "")), (-1, re.split(r"\n\s*Sources?:", str(script.get("description", "")))[0])]
    for i, t in texts:
        for shown, v, cur, unit, qual in numbers_in(t):
            if not cur and not unit and float(v).is_integer():
                if 1 <= v <= 10:
                    continue                                    # "2 ways", "1 in 4": plain counting words
                if int(v) in years:
                    continue
            if not matches(v, qual, vals):
                where = f"scene {i + 1}" if i >= 0 else "title/description"
                probs.append(f'{where}: "{shown}" in "{t}" is not on the fact sheet (use only the listed figures)')
    return probs


def screen_texts(sc: dict) -> list[str]:
    out = []
    for k in ("tag", "pill", "stamp", "header", "card", "answer", "verdict"):
        if isinstance(sc.get(k), str):
            out.append(sc[k])
    for k in ("left", "right", "count", "ring", "part", "whole"):
        d = sc.get(k)
        if isinstance(d, dict):
            out += [str(d.get("value", "")), str(d.get("label", ""))]
    for cd in sc.get("cards") or []:
        out.append(str(cd.get("label", "")))
    return [x for x in out if x]


# ---------------------------------------------------------------- house rules a script must meet (SCRIPT_BAR.md)
MIDDLE = {"l_bars", "l_cards", "l_flip", "l_stats", "l_split"}


def house_problems(s: dict) -> list[str]:
    p = []
    sc = s.get("scenes") or []
    if not 7 <= len(sc) <= 8:
        p.append(f"use 7 or 8 scenes (has {len(sc)})")
    if not sc:
        return p
    if sc[0].get("painter") != "l_hook":
        p.append("scene 1 must be l_hook")
    if len(sc) < 2 or sc[1].get("painter") != "l_brand" or sc[1].get("lines") != [BRAND_LINE]:
        p.append(f'scene 2 must be l_brand with exactly one line: "{BRAND_LINE}"')
    last = sc[-1]
    if last.get("painter") != "l_payoff" or not last.get("lines") or last["lines"][-1] != FOLLOW_LINE:
        p.append(f'last scene must be l_payoff ending with the line "{FOLLOW_LINE}"')
    if len({x.get("painter") for x in sc[2:-1]} & MIDDLE) < 4:
        p.append("use at least 4 different middle painters (l_bars, l_cards, l_flip, l_stats, l_split)")
    words = 0
    for i, x in enumerate(sc):
        for line in x.get("lines", []):
            n = len(line.split())
            words += n
            if n > 14 and line not in (BRAND_LINE,):
                p.append(f'scene {i + 1}: line too long ({n} words, keep it 13 or fewer): "{line}"')
            if re.search(r"[~&€£¥]|\d\s*x\b|\d[BMKT]\b", line):
                p.append(f'scene {i + 1}: write it the way it is said, no "~", "&", "x" or B/M shorthand: "{line}"')
        if x.get("painter") == "l_bars":
            nums = [numbers_in(str((x.get(k) or {}).get("value", ""))) for k in ("left", "right")]
            if all(nums):
                lv, rv = nums[0][0][1], nums[1][0][1]
                if rv < 0.35 * max(lv, rv):
                    p.append(f"scene {i + 1} (l_bars): the right bar is too short, so its number lands under "
                             "YouTube's buttons. Put the smaller number on the LEFT and say it first, "
                             "or use l_split for a part of a whole")
        for t in screen_texts(x):
            if len(t) > 22:
                p.append(f'scene {i + 1}: on-screen text too long (keep it 18 characters or fewer): "{t}"')
    lo, hi = WORDS
    if not lo <= words <= hi:
        p.append(f"total spoken words {words}: keep it between {lo + 5} and {hi - 5} so the Short runs about 30 seconds")
    t = s.get("title", "")
    if len(t) > 95 or "#business" not in t:
        p.append('title: under 90 characters, ending with "#<brand> #business"')
    return p


def fix_fields(s: dict, entry: dict, f: dict, sheet: list[dict], sid: str, tpl: str) -> None:
    """Fields the code owns: identity, voice, sources, bar sizes."""
    s["id"] = sid
    s["module"] = "ledger"
    s["place"] = None
    s["narrator"] = {"tts": "kokoro", "voice": "af_heart"}
    s["refill"] = {"ticker": entry["ticker"], "template": tpl, "fiscal_year_end": f["_end"], "accession": f.get("_accn"),
                   "made": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")}
    s["sources"] = [x["source"] for x in sheet if any(
        abs(v - abs(float(x["value"]))) <= 0.04 * max(abs(float(x["value"])), 1e-9)
        for i, sc in enumerate(s.get("scenes", [])) for t in sc.get("lines", []) for _, v, _, _, _ in numbers_in(t))]
    if not s["sources"]:
        s["sources"] = [sheet[0]["source"]]
    desc = re.split(r"\n\s*Sources?:", str(s.get("description", "")))[0].strip()
    s["description"] = (desc + f"\n\nSources: {entry['name']} Form 10-K for the fiscal year ended {f['_end']}, "
                        "figures from the SEC's XBRL company facts; percentages and per-day amounts worked out from them."
                        "\n\nEmoji graphics: Twemoji, CC BY 4.0.")
    tags = [str(x) for x in (s.get("tags") or [])][:10]
    for must in ("business", "money", "shorts"):
        if must not in tags:
            tags.append(must)
    s["tags"] = tags
    for sc in s.get("scenes", []):
        if sc.get("painter") in ("l_bars", "l_split"):
            for side in ("left", "right", "part", "whole"):
                d = sc.get(side)
                if isinstance(d, dict):
                    got = numbers_in(d.get("value", ""))
                    if got:
                        d["num"] = round(got[0][1] / 1e9, 4) if got[0][1] >= 1e6 else got[0][1]
        if sc.get("painter") == "l_stats" and isinstance(sc.get("ring"), dict):
            got = numbers_in(sc["ring"].get("value", ""))
            if got and got[0][3] in ("%", "percent"):
                sc["ring"]["pct"] = max(0, min(100, round(got[0][1], 1)))
        if sc.get("painter") == "l_brand":
            sc.pop("hi", None)
        sc.setdefault("hi", [])


# ---------------------------------------------------------------- the free writer (GitHub Models)
_SECRETS = None


def secrets() -> dict:
    global _SECRETS
    if _SECRETS is None:
        try:
            _SECRETS = json.loads(os.environ.get("ALL_SECRETS") or "{}")
        except ValueError:
            _SECRETS = {}
    return _SECRETS


def chat(messages: list[dict], temperature: float) -> str:
    token = secrets().get("GH_MODELS_TOKEN") or os.environ.get("GH_MODELS_TOKEN")
    last = None
    for model in MODELS:
        body = json.dumps({"model": model, "messages": messages, "temperature": temperature,
                           "max_tokens": 3500, "response_format": {"type": "json_object"}}).encode()
        for attempt in range(3):
            req = urllib.request.Request(MODELS_URL, data=body, method="POST", headers={
                "Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    return json.loads(r.read().decode())["choices"][0]["message"]["content"]
            except urllib.error.HTTPError as e:
                last = f"{model}: HTTP {e.code} {e.read()[:300]!r}"
                if e.code == 429:
                    time.sleep(min(60, int(e.headers.get("retry-after") or 20)))
                    continue
                break
            except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as e:
                last = f"{model}: {e}"
                time.sleep(5)
    raise RuntimeError(f"writer unavailable ({last})")


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0) if m else text)


def system_prompt() -> str:
    bar = (ROOT / "SCRIPT_BAR.md").read_text()
    brief = (ROOT / "WRITER_BRIEF.md").read_text()
    short = sorted(p for p in SCRIPTS.glob("*.json") if '"tightened"' in p.read_text())   # a ~30 s script, if any
    example = (short[0] if short else SCRIPTS / "ul003_delta_amex.json").read_text()
    return (f"You write scripts for Unseen Ledger, a faceless YouTube Shorts channel on business secrets for "
            f"business-minded viewers. Reply with one JSON object only: the script.\n\n{brief}\n\n# Quality bar\n{bar}\n\n"
            f"# Example of a finished script (copy its structure and tone, not its topic)\n{example}")


def user_prompt(entry: dict, f: dict, tpl: str, sheet: list[dict], sid: str) -> str:
    facts = [{k: v for k, v in x.items() if k in ("what", "on_screen", "say")} for x in sheet]
    return (f"Write script id {sid}.\nCompany: {entry['name']}. What it sells (the only company detail you may state "
            f"besides the figures): {entry['sells']}.\nMoney mechanic to explain: {TEMPLATES[tpl]['mechanic']}\n"
            f"Period: its latest fiscal year (ended {f['_end']}); say \"last year\" or \"in one year\".\n"
            f"Suggested emoji for the company: {entry.get('emoji', '')}\n\n"
            f"Fact sheet (the ONLY numbers you may use, written exactly as shown: lines use the 'say' form, on-screen "
            f"values use the 'on_screen' form):\n{json.dumps(facts, indent=1, ensure_ascii=False)}")


def review(script: dict, entry: dict, sheet: list[dict], tpl: str) -> dict:
    facts = [{k: v for k, v in x.items() if k in ("what", "say")} for x in sheet]
    ask = (f"You are the strict editor of Unseen Ledger. Review this Shorts script about {entry['name']} "
           f"(what it sells: {entry['sells']}).\nAllowed facts: the fact sheet below, what the company sells, and plain "
           f"explanations of how such a business model works in general. Anything else stated as fact about this company "
           f"(history, people, products, rankings, comparisons with rivals, numbers not on the sheet) is unsupported.\n"
           f"Fact sheet: {json.dumps(facts, ensure_ascii=False)}\nMechanic it should explain: {TEMPLATES[tpl]['mechanic']}\n\n"
           f"Score it 0-10 against the quality bar (hook in the first 3 seconds, one jaw-drop comparison, real money "
           f"mechanic, sharp plain lines a non-expert follows, strong strategic payoff). Reply as JSON: "
           f'{{"score": number, "unsupported_claims": [exact quotes], "fixes": "concrete edits to reach 9.5"}}\n\n'
           f"Script:\n{json.dumps(script, ensure_ascii=False)}")
    return parse_json(chat([{"role": "user", "content": ask}], 0.1))


# ---------------------------------------------------------------- the engine's own checks
def engine_problems(path: Path) -> list[str]:
    out = Path("/tmp/refill_check") / path.stem
    try:
        r = subprocess.run([sys.executable, "make_short.py", str(path), "--out", str(out), "--layout-check"],
                           cwd=ROOT, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return ["layout check took too long"]
    text = (r.stdout + "\n" + r.stderr)
    probs = []
    sync = out / "sync.json"
    if sync.exists():
        rep = json.loads(sync.read_text())
        if not rep.get("passed"):
            probs += [f"rule 23 (every on-screen text must be said in its own scene): {x}" for x in rep.get("problems", [])[:6]]
    if r.returncode != 0 or "layout check passed" not in text:
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        why = [l for l in lines if re.match(r"(ValueError|SystemExit|LAYOUT PROBLEM|speech check|KeyError|TypeError)", l)]
        for w in (why or lines[-3:]):
            probs += [x.strip() for x in w.split("; ")] if w.startswith("ValueError: rule 23") else [w]
    return probs


# ---------------------------------------------------------------- queue bookkeeping
def git(*a, check=False):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=check)


def pending_count() -> int:
    """Scripts waiting to post, not counting ones a losing story type has set aside (ledger/rank.py)."""
    aside = rank.set_aside()
    n = 0
    for s in SCRIPTS.glob("*.json"):
        if s.stem in aside:
            continue
        if not (ROOT / "uploads" / f"{s.stem}.json").exists() and not (ROOT / "failed" / f"{s.stem}.json").exists():
            n += 1
    return n


def used() -> tuple[set[str], list[str]]:
    tickers, tpls = set(), []
    for s in sorted(SCRIPTS.glob("*.json")):
        try:
            r = json.loads(s.read_text()).get("refill")
        except ValueError:
            continue
        if r:
            tickers.add(r["ticker"])
            tpls.append(r["template"])
    return tickers, tpls


def next_id(entry: dict, tpl: str) -> str:
    nums = [int(m.group(1)) for s in SCRIPTS.glob("ul*.json") if (m := re.match(r"ul(\d+)_", s.stem))]
    slug = re.sub(r"[^a-z0-9]+", "_", f"{entry['name'].split(',')[0]} {tpl.replace('_', ' ')}".lower()).strip("_")
    return f"ul{max(nums, default=0) + 1:03d}_{slug[:40]}"


def choose(f: dict, recent: list[str], counts: dict[str, int]) -> str | None:
    best = None
    for name, t in TEMPLATES.items():
        if any(k not in f for k in t["need"]):
            continue
        try:
            if not t["ok"](f):
                continue
            wow = float(t["wow"](f))
        except (KeyError, ZeroDivisionError, TypeError):
            continue
        if name in recent:
            continue
        w = rank.template_weight(name)          # winner 3, testing 1, loser 0 (never written)
        if w <= 0:
            continue
        score = wow * w - 0.4 * counts.get(name, 0)
        if best is None or score > best[0]:
            best = (score, name)
    return best[1] if best else None


def write_one(entry: dict, f: dict, tpl: str, deadline: float) -> dict | None:
    sheet = allowed_numbers(f, entry, tpl)
    years = {int(f["_end"][:4]), int(f["_end"][:4]) - 1}
    sid = next_id(entry, tpl)
    path = SCRIPTS / f"{sid}.json"
    msgs = [{"role": "system", "content": system_prompt()},
            {"role": "user", "content": user_prompt(entry, f, tpl, sheet, sid)}]
    for round_ in range(3):
        if time.time() > deadline:
            log("out of time for", sid)
            break
        try:
            reply = chat(msgs, 0.7 if round_ == 0 else 0.3)
            s = parse_json(reply)
        except (RuntimeError, ValueError) as e:
            log(sid, "writer:", e)
            return None
        fix_fields(s, entry, f, sheet, sid, tpl)
        probs = house_problems(s) + number_problems(s, sheet, years)
        dup = dupes.duplicate_of(s.get("title", ""), dupes.taken(exclude_stem=sid, exclude_ids=dupes.cleaned_ids()))
        if dup:
            probs.append(f'the title repeats a video that is already {dup["where"]} ("{dup["title"]}"): '
                         "tell a different story with a different title")
        if not probs:
            path.write_text(json.dumps(s, indent=1, ensure_ascii=False) + "\n")
            probs = engine_problems(path)
        if not probs:
            try:
                rv = review(s, entry, sheet, tpl)
            except (RuntimeError, ValueError) as e:
                rv = {"score": 0, "unsupported_claims": [], "fixes": f"review unavailable: {e}"}
            score = float(rv.get("score") or 0)
            claims = [c for c in rv.get("unsupported_claims") or [] if str(c).strip()]
            log(sid, f"round {round_ + 1}: review score {score}, unsupported {claims}")
            if score >= 9 and not claims:
                return s
            probs = ([f"unsupported claim, remove or replace with a fact-sheet fact: {c}" for c in claims]
                     + [f"editor (score {score}/10): {rv.get('fixes', '')}"])
        else:
            log(sid, f"round {round_ + 1}: {len(probs)} problem(s): {probs[:3]}")
        path.unlink(missing_ok=True)
        msgs += [{"role": "assistant", "content": json.dumps(s, ensure_ascii=False)},
                 {"role": "user", "content": "Fix every problem below and reply with the full corrected script as JSON. "
                                             "Keep what works.\n- " + "\n- ".join(probs[:12])}]
    path.unlink(missing_ok=True)
    return None


def commit(paths: list[Path], msg: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        log("not on GitHub: leaving", [p.name for p in paths], "uncommitted")
        return
    git("config", "user.name", "unseenledger-pipeline")
    git("config", "user.email", "actions@github.com")
    for p in paths:
        git("add", str(p))
    if git("diff", "--cached", "--quiet").returncode == 0:
        return
    git("commit", "-q", "-m", msg)
    for _ in range(4):
        if git("push", "-q").returncode == 0:
            log("pushed:", msg)
            return
        git("pull", "-q", "--rebase")
    log("push failed; the scripts will be written again next run")


def refresh_ranking() -> list[Path]:
    """Daily views + retention (ledger/stats.py), then the story-type ranking (ledger/rank.py). Free, no Claude.
    Any problem is printed and the last ranking stays in use."""
    try:
        subprocess.run([sys.executable, str(ROOT / "stats.py")], cwd=ROOT.parent, timeout=5 * 60, check=False)
    except Exception as e:                                   # noqa: BLE001
        log("stats skipped:", e)
    try:
        rank.main()
    except Exception as e:                                   # noqa: BLE001
        log("ranking skipped:", e)
    extra = []
    try:                       # each factor tested on its own; picks the next Short's arms (ledger/experiments.py)
        import experiments
        extra = experiments.main()
    except Exception as e:                                   # noqa: BLE001
        log("experiments skipped:", e)
    try:                       # heartbeat, health score with its fixes, revenue progress (ledger/health.py)
        import health
        extra += health.main()
    except Exception as e:                                   # noqa: BLE001
        log("health check skipped:", e)
    return [p for p in (rank.OUT, rank.STATS, ROOT / "uploads" / "_stats_daily.json", *extra) if p.exists()]


def main() -> int:
    start = time.time()
    deadline = start + BUDGET_S
    git("pull", "-q", "--rebase")
    ranked = refresh_ranking()
    if not (secrets().get("GH_MODELS_TOKEN") or os.environ.get("GH_MODELS_TOKEN")):
        log("no GH_MODELS_TOKEN secret, so no new scripts are written")
        commit(ranked, "Unseen Ledger: daily stats and story-type ranking [skip ci]")
        return 0
    try:                       # cut the next queued scripts to about 30 seconds (ledger/tighten.py)
        import tighten
        ranked += tighten.main(start + 9 * 60)
    except Exception as e:                                   # noqa: BLE001
        log("tighten skipped:", e)
    waiting = pending_count()
    if waiting >= LOW:
        log(f"{waiting} scripts waiting, nothing to add")
        commit(ranked, "Unseen Ledger: daily stats, story-type ranking, tightened scripts [skip ci]")
        return 0
    bank = json.loads((ROOT / "refill_bank.json").read_text())
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    covered = set(bank["covered"])
    tickers, tpls = used()
    counts = {t: tpls.count(t) for t in set(tpls)}
    try:
        cik_of = {v["ticker"].upper(): (int(v["cik_str"]), v["title"]) for v in sec_get(SEC_TICKERS).values()}
    except Exception as e:                                   # noqa: BLE001 - never fail the upload step
        log("SEC ticker list unavailable:", e)
        return 0
    made, touched = [], [STATE] + ranked
    want = min(PER_RUN, LOW - waiting)
    for entry in bank["companies"]:
        if len(made) >= want or time.time() > deadline:
            break
        tk = entry["ticker"]
        if tk in covered or tk in tickers or state.get(tk, {}).get("tries", 0) >= MAX_TRIES or state.get(tk, {}).get("skip"):
            continue
        rec = state.setdefault(tk, {"tries": 0})
        # before any SEC call or draft: is this company already the subject of a queued, posted or live video?
        hit = dupes.company_taken([entry["name"], entry["match"], tk], dupes.taken(exclude_ids=dupes.cleaned_ids()))
        if hit:
            rec.update(skip=True, why=f'already {hit["where"]}: {hit["title"]}')
            continue
        if tk not in cik_of:
            rec.update(skip=True, why="ticker not in the SEC list")
            continue
        cik, title = cik_of[tk]
        if re.sub(r"[^a-z0-9]", "", entry["match"].lower()) not in re.sub(r"[^a-z0-9]", "", title.lower()):
            rec.update(skip=True, why=f"SEC name {title!r} does not match")
            continue
        try:
            f = fact_sheet(entry, sec_get(SEC_FACTS.format(cik=cik)))
        except Exception as e:                               # noqa: BLE001
            log(tk, "SEC facts unavailable:", e)
            continue
        if not f:
            rec.update(skip=True, why="no recent 10-K revenue in SEC data")
            continue
        tpl = choose(f, tpls[-4:], counts)
        if not tpl:
            rec.update(skip=True, why="its numbers show none of the money mechanics")
            continue
        rec["tries"] += 1
        rec["last"] = tpl
        log(tk, "->", tpl)
        s = write_one(entry, f, tpl, deadline)
        if s:
            path = SCRIPTS / f"{s['id']}.json"
            made.append(path)
            tickers.add(tk)
            tpls.append(tpl)
            counts[tpl] = counts.get(tpl, 0) + 1
            rec["made"] = s["id"]
            log("queued", s["id"], "-", s.get("title"))
        time.sleep(2)
    STATE.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
    commit(made + touched, f"Unseen Ledger: {len(made)} new script(s) from SEC filings [skip ci]")
    log(f"done in {time.time() - start:.0f}s: {len(made)} new, {pending_count()} waiting")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:                                    # noqa: BLE001
        log("stopped:", type(e).__name__, e)
        sys.exit(0)
