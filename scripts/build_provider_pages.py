"""Builds one static page per provider (/deals/providers/<slug>/), a provider
index (/deals/providers/), the provider link list on /deals/, and the
provider block in sitemap.xml -- all from the scraper's published data.

Everything on these pages is generated from data (plans, policies, recorded
price changes). No hand-written claims, so pages stay accurate as data moves.

Usage: python scripts/build_provider_pages.py
Run after scripts/prerender.py (same CI job). Needs no browser.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from prerender import (  # noqa: E402
    REPO_ROOT,
    base_bucket_key,
    billing_cycle_label,
    drop_mislabelled,
    build_deal_schema,
    render_mobile_page_grid,
    render_speed_page_grid,
    logo_path,
    splice,
)

SITE = "https://jrsdigital.net"
RAW = "https://raw.githubusercontent.com/jeevanshah/au-plans-scraper/main/data/"
TEMPLATE = REPO_ROOT / "deals" / "nbn-50" / "index.html"
OUT_DIR = REPO_ROOT / "deals" / "providers"
HUB_HTML = REPO_ROOT / "deals" / "index.html"
HOME_HTML = REPO_ROOT / "index.html"
HWC_HTML = REPO_ROOT / "how-we-compare" / "index.html"
CHANGES_DIR = REPO_ROOT / "deals" / "price-changes"
HOME_TIERS = [  # (label, bucket or "mobile", page path)
    ("NBN 25", "NBN 25", "/deals/nbn-25/"),
    ("NBN 50", "NBN 50", "/deals/nbn-50/"),
    ("NBN 100", "NBN 100", "/deals/nbn-100/"),
    ("NBN 250", "NBN 250", "/deals/nbn-250/"),
    ("NBN 500", "NBN 500", "/deals/nbn-500/"),
    ("NBN 750", "NBN 750", "/deals/nbn-750/"),
    ("NBN 1000", "NBN 1000", "/deals/nbn-1000/"),
    ("Mobile SIM", "mobile", "/deals/mobile-plans/"),
]
SITEMAP = REPO_ROOT / "sitemap.xml"
STALE_AFTER_FAILURES = 3
BROADBAND_TYPES = ("nbn", "opticomm", "satellite")
TYPE_LABEL = {"nbn": "NBN", "opticomm": "OptiComm", "satellite": "satellite", "mobile": "mobile"}
SPEED_PAGES = {"NBN 25": "nbn-25", "NBN 50": "nbn-50", "NBN 100": "nbn-100", "NBN 250": "nbn-250",
               "NBN 500": "nbn-500", "NBN 750": "nbn-750", "NBN 1000": "nbn-1000", "NBN 2000": "nbn-2000"}
# Every page whose title/description/TIERBEST the nightly build keeps current
TIER_PAGES = HOME_TIERS + [("NBN 2000", "NBN 2000", "/deals/nbn-2000/")]
CHEVRON = ('<svg class="deals-faq-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
           'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
           '<path d="m6 9 6 6 6-6"/></svg>')


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""))


def money(v) -> str:
    v = float(v)
    return f"${v:,.0f}" if v == int(v) else f"${v:,.2f}"


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# ---------------------------------------------------------------- data

def load(name: str, default):
    for base in (REPO_ROOT.parent / "au-plans-scraper" / "data",
                 REPO_ROOT.parent / "Desktop" / "au-plans-scraper" / "data",
                 REPO_ROOT / "data"):
        p = base / name
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    try:
        with urllib.request.urlopen(RAW + name, timeout=20) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"Notice: could not load {name} ({e}); continuing without it")
        return default


def ip_policy() -> dict:
    """Checked CGNAT facts with a source link each. assets/ip-policy.json is the
    one place to edit them; tests/test_ip_policy.py keeps the JS copies in step."""
    return json.loads((REPO_ROOT / "assets" / "ip-policy.json").read_text(encoding="utf-8"))


def notice_policy() -> dict:
    """Checked notice rules with a source link each. assets/notice-policy.json is
    the one place to edit them. days: how much warning the provider asks for.
    payTo: "month" if you still pay for the rest of it, "day" if you don't."""
    return json.loads((REPO_ROOT / "assets" / "notice-policy.json").read_text(encoding="utf-8"))


def notice_short(rule: dict) -> str:
    if rule.get("contract"):
        return f"{rule['contract']}-month contract"
    return f"{rule['days']} days" if rule["days"] else "None"


def js_meta() -> tuple[dict, dict]:
    """Provider policy + mobile network metadata, parsed from the JS files the
    live pages already use, so there is one place to edit them."""
    policy = {}
    src = (REPO_ROOT / "assets" / "speed-tier.js").read_text(encoding="utf-8")
    for m in re.finditer(r"'([^']+)':\s*\{\s*cgnat:\s*'(\w+)',\s*notice:\s*'(\w+)'(?:,\s*cisUrl:\s*'([^']*)')?", src):
        policy[m.group(1)] = {"cgnat": m.group(2), "notice": m.group(3), "cisUrl": m.group(4)}
    network = {}
    src = (REPO_ROOT / "assets" / "mobile-plans.js").read_text(encoding="utf-8")
    for m in re.finditer(r"'([^']+)':\s*\{\s*network:\s*'([^']+)',\s*popCoverage:\s*'([^']+)'", src):
        network[m.group(1)] = {"network": m.group(2), "coverage": m.group(3)}
    return policy, network


def first_year(d: dict) -> float:
    """Total cost over the first 12 months. Mirrors calc_costs() in
    prerender.render_mobile_page_grid and the speed-page sort, so the numbers
    here always match the grids on the same page."""
    def num(v, cast=float):
        try:
            return cast(v or 0)
        except (TypeError, ValueError):
            return cast(0)
    promo, regular = num(d.get("promoPrice")), num(d.get("regularPrice"))
    months, days = num(d.get("promoMonths"), int), num(d.get("billingCycleDays"), int) or 30
    has_promo = promo > 0 and months > 0 and promo != regular
    reg = regular if regular > 0 else promo
    if 360 <= days <= 370:
        return promo if promo > 0 else regular
    if 170 <= days <= 190:
        return (promo if promo > 0 else regular) + reg  # intro price on the first pack only
    if days == 28:
        n = min(months, 13)
        return promo * n + reg * (13 - n) if has_promo else reg * 13
    if days == 7:
        return reg * 52
    n = min(months, 12)
    return promo * n + reg * (12 - n) if has_promo else reg * 12


def mini_logo(provider: str) -> str:
    """Small brand icon for the provider link lists. The name beside it is the label."""
    return f'<img class="j-lg" src="{logo_path(provider)}" alt="" width="24" height="24" loading="lazy">'


def per_cycle(d: dict) -> str:
    return billing_cycle_label(d.get("billingCycleDays")).replace("month", "mo")


def provider_freshness(meta: dict, provider: str) -> tuple[str | None, bool]:
    """(last successful check date, is_stale)"""
    rows = [v for k, v in meta.items() if k.startswith(provider + " (")]
    dates = [r.get("last_success") for r in rows if r.get("last_success")]
    last = max(dates)[:10] if dates else None
    stale = any(r.get("consecutive_failures", 0) >= STALE_AFTER_FAILURES for r in rows)
    return last, stale


def fmt_date(iso: str | None, short: bool = False) -> str:
    if not iso:
        return ""
    d = dt.date.fromisoformat(iso[:10])
    return f"{d.day} {d.strftime('%b %Y' if short else '%B %Y')}"


# ---------------------------------------------------------------- template

def template_parts() -> dict:
    t = TEMPLATE.read_text(encoding="utf-8")
    grab = lambda pat: re.search(pat, t, re.S).group(0)  # noqa: E731
    return {
        "header": grab(r'<header class="w-header">.*?</header>'),
        "footer": grab(r'<footer class="w-footer">.*?</footer>'),
        "support": grab(r'<section class="deals-support-section".*?</section>'),
        "verification": (m.group(0) if (m := re.search(r'<meta name="commission-factory-verification"[^>]*>', t)) else ""),
    }


def page(parts: dict, *, title: str, description: str, path: str, robots: str,
         main: str, schema: list[dict]) -> str:
    url = SITE + path
    ld = "\n".join('<script type="application/ld+json">' + json.dumps(s, separators=(",", ":")) + "</script>"
                   for s in schema)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<!-- Generated by scripts/build_provider_pages.py. Edit the script, not this file. -->
{parts['verification']}
<script async src="https://www.googletagmanager.com/gtag/js?id=G-1Z707JNGZS"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', 'G-1Z707JNGZS');
</script>
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="robots" content="{robots}">
<meta name="theme-color" content="#FEDECD">
<link rel="canonical" href="{url}">
<link rel="preload" href="/assets/fonts/besley-600.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/assets/fonts/overpass-400.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/assets/site.css">
<link rel="stylesheet" href="/assets/site-wide.css">
<link rel="stylesheet" href="/assets/site-deals.css">
<link rel="stylesheet" href="/assets/jrs.css">
<script src="/assets/site-nav.js" defer></script>
<script src="/assets/jrs.js" defer></script>
<link rel="icon" href="/assets/img/favicon.ico" sizes="32x32">
<link rel="icon" type="image/png" sizes="32x32" href="/assets/img/favicon-32.png">
<link rel="apple-touch-icon" href="/assets/img/apple-touch-icon.png">
<meta property="og:type" content="website">
<meta property="og:locale" content="en_AU">
<meta property="og:site_name" content="JRS Digital">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}/assets/img/og-default.png">
<meta name="twitter:card" content="summary_large_image">
{ld}
</head>
<body class="wide-theme">
  <div class="w-shell">
    {set_active_nav(parts['header'], path)}

    <main id="main-content">
{main}
      {parts['support']}
    </main>

    {parts['footer']}
  </div>
</body>
</html>
"""


def set_active_nav(header: str, path: str) -> str:
    header = header.replace(' class="active" aria-current="page"', "")
    for prefix in ("/deals/price-changes/", "/deals/providers/", "/deals/mobile-plans/", "/deals/"):
        if path.startswith(prefix):
            return header.replace(f'<a href="{prefix}">', f'<a href="{prefix}" class="active" aria-current="page">', 1)
    return header


def breadcrumb(items: list[tuple[str, str | None]]) -> tuple[str, dict]:
    html_items, ld_items = [], []
    for i, (name, href) in enumerate(items):
        if i:
            html_items.append('<span class="deals-breadcrumb-sep">&rsaquo;</span>')
        if href:
            html_items.append(f'<a href="{href}">{esc(name)}</a>')
        else:
            html_items.append(f'<span class="deals-breadcrumb-current">{esc(name)}</span>')
        ld_items.append({"@type": "ListItem", "position": i + 1, "name": name,
                         **({"item": SITE + href} if href else {})})
    nav = ('      <nav class="deals-breadcrumb" aria-label="Breadcrumb">\n        '
           + "\n        ".join(html_items) + "\n      </nav>")
    return nav, {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": ld_items}


def faq_block(title: str, qa: list[tuple[str, str]]) -> tuple[str, dict | None]:
    if not qa:
        return "", None
    items = "".join(
        f'\n          <details class="deals-faq-item">\n            <summary class="deals-faq-question">'
        f"<span>{esc(q)}</span>{CHEVRON}</summary>\n"
        f'            <div class="deals-faq-answer"><p>{esc(a)}</p></div>\n          </details>'
        for q, a in qa)
    block = (f'      <section class="w-section deals-faq-section provider-section">\n'
             f'        <h2 class="w-h2">{esc(title)}</h2>\n        <div class="deals-faq-grid">{items}\n'
             f'        </div>\n      </section>\n')
    ld = {"@context": "https://schema.org", "@type": "FAQPage",
          "mainEntity": [{"@type": "Question", "name": q,
                          "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa]}
    return block, ld


# ---------------------------------------------------------------- provider page

def describe_change(e: dict) -> str:
    unit = "/mo"
    cycle = e.get("billingCycleDays")
    if cycle and not (29 <= int(cycle) <= 31):
        unit = " per " + billing_cycle_label(cycle)
    parts = []
    ch = e["changes"]
    if "regularPrice" in ch:
        a, b = ch["regularPrice"]
        verb = "rose" if b > a else "dropped"
        parts.append(f"Ongoing price {verb}: {money(a)} &rarr; {money(b)}{unit}")
    if "promoPrice" in ch:
        a, b = ch["promoPrice"]
        months = (ch.get("promoMonths") or [None, None])[1]
        tail = f" for {months} months" if months else ""
        parts.append(f"Promo price: {money(a)} &rarr; {money(b)}{unit}{tail}")
    return "; ".join(parts)


def build_provider(parts, provider, deals, policy, network, history, meta, peers, today):
    slug = slugify(provider)
    path = f"/deals/providers/{slug}/"
    bb = sorted([d for d in deals if d.get("serviceType") in BROADBAND_TYPES], key=first_year)
    mob = sorted([d for d in deals if d.get("serviceType") == "mobile"], key=first_year)
    pol = policy.get(provider)
    net = network.get(provider) if mob else None
    events = [e for e in history if e.get("provider") == provider]
    last_check, stale = provider_freshness(meta, provider)
    month = dt.date.fromisoformat(today).strftime("%b %Y")

    kinds = " & ".join(x for x in (("NBN" if bb else ""), ("Mobile" if mob else "")) if x) or "Internet"
    if bb and all(d.get("serviceType") == "satellite" for d in bb):
        kinds = kinds.replace("NBN", "Satellite")
    name = f"{provider} {kinds}".replace("Mobile Mobile", "Mobile").replace("mobile Mobile", "mobile")
    title = f"{name} Plans & Prices ({month})"
    if len(title) > 60:
        title = f"{name} Plans ({month})"
    cheapest_bb = bb[0] if bb else None
    cheapest_mob = mob[0] if mob else None
    lead = cheapest_bb or cheapest_mob
    desc = (f"{len(deals)} {provider} plans compared by real first-year cost"
            + (f", from {money(first_year(lead))} in year one" if lead else "")
            + ". Price changes, notice period and CGNAT policy, checked daily.")

    thin = len(deals) < 2 and not pol and not events
    robots = ("noindex, follow" if thin else
              "index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1")

    crumbs, crumbs_ld = breadcrumb([("Home", "/"), ("Deals", "/deals/"),
                                    ("Providers", "/deals/providers/"), (provider, None)])

    # hero
    sub_bits = [f"We track <strong>{len(deals)}</strong> {esc(provider)} plan{'s' if len(deals) != 1 else ''}"]
    if cheapest_bb:
        sub_bits.append(f"The cheapest broadband plan, {esc(cheapest_bb.get('title'))}, costs "
                        f"<strong>{money(first_year(cheapest_bb))}</strong> over the first 12 months")
    if cheapest_mob:
        sub_bits.append(f"The cheapest SIM works out to <strong>{money(first_year(cheapest_mob))}</strong> a year")
    if stale and last_check:
        fresh = (f'<p class="provider-stale" role="note">We couldn\'t refresh {esc(provider)} prices '
                 f'since {fmt_date(last_check)}. Check the provider\'s site before you sign up.</p>')
    else:
        fresh = (f'<p class="provider-checked">Prices checked {fmt_date(last_check or today)} '
                 f'from {esc(provider)}\'s official plan pages.</p>')

    # facts
    facts = [("Plans tracked", str(len(deals)))]
    if cheapest_bb:
        facts.append(("Cheapest broadband, year one", money(first_year(cheapest_bb))))
    if cheapest_mob:
        facts.append(("Cheapest SIM, year one", money(first_year(cheapest_mob))))
    ip = ip_policy().get(provider) if bb else None
    if ip:
        facts.append(("CGNAT", {"none": "Not used on NBN", "free": "Free opt-out",
                                "paid": f"{ip.get('price')} to avoid it", "no": "No opt-out"}[ip["cgnat"]]))
    elif pol:
        facts.append(("CGNAT opt-out", {"opt_out_free": "Free on request", "paid_only": "Paid static IP only"}
                      .get(pol["cgnat"], "Unknown")))
    leave = notice_policy().get(provider) if bb else None
    if leave:
        facts.append(("Notice to cancel", notice_short(leave) + (", pay to month's end" if leave["payTo"] == "month" else "")))
    if net:
        facts.append(("Mobile network", f"{net['network']} ({net['coverage']} population coverage)"))
    facts_html = "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in facts)
    cis = (f'<p class="provider-cis"><a href="{esc(pol["cisUrl"])}" rel="nofollow noopener" target="_blank">'
           f'{esc(provider)} legal and Critical Information Summaries</a></p>') if pol and pol.get("cisUrl") else ""

    # grids
    grids = ""
    if bb:
        grids += (f'      <section class="w-section deals-table-section provider-section">\n'
                  f'        <h2 class="w-h2">{esc(provider)} NBN &amp; broadband plans</h2>\n'
                  f'        <p class="provider-note">Sorted by total cost over the first 12 months, including the promo period.</p>\n'
                  f'        <div class="deals-table">{render_speed_page_grid(bb, provider)}</div>\n      </section>\n')
    if mob:
        grids += (f'      <section class="w-section deals-table-section provider-section">\n'
                  f'        <h2 class="w-h2">{esc(provider)} mobile plans</h2>\n'
                  f'        <div class="deals-table">{render_mobile_page_grid(mob)}</div>\n      </section>\n')

    # history
    hist = ""
    if events:
        rows = "".join(f"<tr><td>{fmt_date(e['date'], short=True)}</td><td>{esc(e.get('title') or e.get('tier'))}</td>"
                       f"<td>{describe_change(e)}</td></tr>" for e in events[:15])
        hist = (f'      <section class="w-section provider-section">\n'
                f'        <h2 class="w-h2">{esc(provider)} price changes</h2>\n'
                f'        <p class="provider-note">Every price change our daily checks have recorded, newest first.</p>\n'
                f'        <div class="provider-table-wrap"><table class="provider-table">'
                f'<thead><tr><th scope="col">Date</th><th scope="col">Plan</th><th scope="col">Change</th></tr></thead>'
                f'<tbody>{rows}</tbody></table></div>\n      </section>\n')

    # faq (data-backed only)
    qa = []
    if cheapest_bb:
        d = cheapest_bb
        promo, reg, m = d.get("promoPrice"), d.get("regularPrice"), d.get("promoMonths")
        if promo and reg and m and promo != reg:
            price_txt = f"{money(promo)}/mo for {m} months, then {money(reg)}/mo"
        else:
            price_txt = f"{money(reg or promo)}/mo"
        qa.append((f"What is the cheapest {provider} NBN plan?",
                   f"{d.get('title')} at {price_txt}. That is {money(first_year(d))} over the first year "
                   f"(checked {fmt_date(last_check or today)})."))
    if ip:
        lead_txt = {"none": f"No. {provider} doesn't put NBN customers on CGNAT.",
                    "free": "Yes, but you can turn it off for free.",
                    "paid": "Yes, and getting off it costs extra.",
                    "no": "Yes, by default."}[ip["cgnat"]]
        static = f" Static IP: {ip['static']}." if ip["static"][:1] == "$" else ""
        qa.append((f"Does {provider} use CGNAT?", f"{lead_txt} {ip['how']}{static}"))
    elif pol:
        qa.append((f"Does {provider} let you opt out of CGNAT?",
                   f"Yes, {provider} gives customers a public IP address free on request." if pol["cgnat"] == "opt_out_free"
                   else f"Not for free. {provider} only offers a public IP through a paid static IP add-on."))
    if leave:
        qa.append((f"How much notice does {provider} need to cancel NBN?", leave["how"]))
    if net:
        qa.append((f"Which mobile network does {provider} use?",
                   f"{provider} runs on the {net['network']}, which covers about {net['coverage']} of Australians."))
    rises = [e for e in events if "regularPrice" in e["changes"]
             and e["changes"]["regularPrice"][1] > e["changes"]["regularPrice"][0]]
    if events:
        if rises:
            e = rises[0]
            a, b = e["changes"]["regularPrice"]
            qa.append((f"Has {provider} raised its prices recently?",
                       f"Yes. The most recent ongoing price rise we recorded was {e.get('title') or e.get('tier')} "
                       f"on {fmt_date(e['date'])}, from {money(a)} to {money(b)}."))
        else:
            oldest = min(e["date"] for e in events)
            qa.append((f"Has {provider} raised its prices recently?",
                       f"We haven't recorded any ongoing price rises for {provider} since {fmt_date(oldest)}. "
                       f"Promo prices have changed; see the table above."))
    faq_html, faq_ld = faq_block(f"{provider} questions", qa)

    # internal links
    tiers = sorted({base_bucket_key(d.get("tier")) for d in bb if d.get("serviceType") == "nbn"}
                   & set(SPEED_PAGES), key=lambda t: int(t.split()[1]))
    links = [f'<a class="deals-speed-pill" href="/deals/{SPEED_PAGES[t]}/"><span>{t} plans</span></a>' for t in tiers]
    if mob:
        links.append('<a class="deals-speed-pill" href="/deals/mobile-plans/"><span>All mobile plans</span></a>')
    links += [f'<a class="deals-speed-pill" href="/deals/providers/{slugify(p)}/">{mini_logo(p)}<span>{esc(p)}</span></a>'
              for p in peers]
    if ip:
        links.append('<a class="deals-speed-pill" href="/deals/no-cgnat/"><span>NBN without CGNAT</span></a>')
    if leave:
        links.append('<a class="deals-speed-pill" href="/deals/nbn-notice-period/"><span>Notice to leave, every provider</span></a>')
    links.append('<a class="deals-speed-pill deals-speed-pill--all" href="/deals/providers/"><span>All providers &rarr;</span></a>')
    related = (f'      <section class="w-section provider-section">\n        <h2 class="w-h2">Compare with</h2>\n'
               f'        <div class="deals-speed-hub-pills" role="navigation" aria-label="Related comparisons">'
               + "".join(links) + "</div>\n      </section>\n")

    main = f"""{crumbs}

      <section class="deals-speed-hero provider-hero">
        <div class="deals-hero-copy">
          <p class="deals-eyebrow">Provider guide</p>
          <div class="j-ph1"><img src="{logo_path(provider)}" alt="" width="64" height="64"><h1 class="deals-h1"><span class="deals-h1-accent">{esc(provider)}</span> plans compared.</h1></div>
          <p class="deals-hero-sub">{'. '.join(sub_bits)}.</p>
          {fresh}
        </div>
        <dl class="provider-facts">{facts_html}</dl>
        {cis}
      </section>

{grids}{hist}{faq_html}{related}"""

    item_list = build_deal_schema(deals)
    item_list["name"] = f"{provider} plans"
    schema = [crumbs_ld, item_list] + ([faq_ld] if faq_ld else [])
    out = page(parts, title=title, description=desc, path=path, robots=robots, main=main, schema=schema)
    return slug, out, (not thin), {"provider": provider, "slug": slug, "plans": len(deals),
                                   "bb": next((d for d in bb if not d.get("stale")), None),
                                   "mob": next((d for d in mob if not d.get("stale")), None), "policy": pol, "network": net}


# Providers that stopped selling what we listed. Their old address keeps a short note,
# because people still search for them and their customers still need answers.
CLOSED = {
    "Buddy Telco": {
        "title": "Buddy Telco Has Closed: What Happened to Your NBN",
        "description": "Tangerine bought Buddy Telco and moved its customers in March 2026. Who to call now, and how to compare your plan.",
        "head": "is now part of Tangerine.",
        "lede": "Tangerine bought Buddy Telco and moved its customers across in March 2026. You can't sign up to Buddy any more.",
        "body": "<p>If you were with Buddy, Tangerine is your provider now. Call Tangerine on <a href=\"tel:1800211112\">1800 211 112</a> "
                "about bills, faults or leaving.</p><p>It's a good time to check what you pay. "
                "Tangerine's offers for new customers may cost less than the plan you were moved on.</p>",
        "source": "https://www.tangerine.com.au/buddy", "source_name": "Tangerine's page for Buddy customers",
        "links": [("/deals/providers/tangerine/", "Tangerine plans"), ("/deals/", "Compare all NBN plans"), ("/deals/nbn-notice-period/", "Notice to leave, every provider")],
    },
    "Southern Phone": {
        "title": "Southern Phone NBN: New Plans on Hold",
        "description": "Southern Phone isn't taking new NBN customers for now. What it means if you're already with them, and what to compare instead.",
        "head": "has paused new NBN plans.",
        "lede": "Southern Phone isn't taking new broadband customers for now. It hasn't said when that will change.",
        "body": "<p>We've taken its NBN prices down, because you can't sign up to them. We'll list them again if sales start.</p>"
                "<p>Already with Southern Phone? If you decide to leave, its terms ask for at least 30 days' notice.</p>",
        "source": "https://www.southernphone.com.au/personal/broadband", "source_name": "Southern Phone's broadband page",
        "links": [("/deals/", "Compare all NBN plans"), ("/deals/nbn-notice-period/", "Notice to leave, every provider"), ("/deals/no-cgnat/", "NBN without CGNAT")],
    },
}


def build_closed(parts, provider, c):
    slug = slugify(provider)
    crumbs, crumbs_ld = breadcrumb([("Home", "/"), ("Deals", "/deals/"), ("Providers", "/deals/providers/"), (provider, None)])
    links = "".join(f'<a class="deals-speed-pill" href="{h}"><span>{esc(t)}</span></a>' for h, t in c["links"])
    main = f"""{crumbs}

      <section class="deals-speed-hero provider-hero">
        <div class="deals-hero-copy">
          <p class="deals-eyebrow">Provider guide</p>
          <div class="j-ph1"><img src="{logo_path(provider)}" alt="" width="64" height="64"><h1 class="deals-h1"><span class="deals-h1-accent">{esc(provider)}</span> {c["head"]}</h1></div>
          <p class="deals-hero-sub">{c["lede"]}</p>
          <p class="provider-checked">Checked 24 December 2026. Source: <a href="{esc(c["source"])}" rel="nofollow noopener" target="_blank">{esc(c["source_name"])}</a>.</p>
        </div>
      </section>

      <section class="w-section provider-section">
        <h2 class="w-h2">What to do now</h2>
        {c["body"]}
        <div style="margin-top:18px" class="deals-speed-hub-pills" role="navigation" aria-label="Related comparisons">{links}</div>
      </section>
"""
    return slug, page(parts, title=c["title"], description=c["description"], path=f"/deals/providers/{slug}/",
                      robots="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1", main=main, schema=[crumbs_ld])


# ---------------------------------------------------------------- index + hub

def build_index(parts, rows, today):
    ips = ip_policy()
    leaving = notice_policy()

    def ip_cell(r):
        ip = ips.get(r["provider"]) if r["bb"] else None
        if ip:
            return {"none": "Not used", "free": "Free", "paid": f"{ip.get('price')}", "no": "None"}[ip["cgnat"]]
        return {"opt_out_free": "Free", "paid_only": "Paid only"}.get((r["policy"] or {}).get("cgnat"), "&ndash;")
    month = dt.date.fromisoformat(today).strftime("%b %Y")
    crumbs, crumbs_ld = breadcrumb([("Home", "/"), ("Deals", "/deals/"), ("Providers", None)])
    body = []
    for r in sorted(rows, key=lambda r: r["provider"].lower()):
        body.append(
            f'<tr><th scope="row"><a href="/deals/providers/{r["slug"]}/"><img src="{logo_path(r["provider"])}" alt="" width="36" height="36" loading="lazy">{esc(r["provider"])}</a></th>'
            f'<td>{r["plans"]}</td>'
            f'<td class="money">{money(first_year(r["bb"])) + (" <small>satellite</small>" if r["bb"].get("serviceType") == "satellite" else "") if r["bb"] else "&ndash;"}</td>'
            f'<td class="money">{money(first_year(r["mob"])) if r["mob"] else "&ndash;"}</td>'
            f'<td>{ip_cell(r)}</td>'
            f'<td>{notice_short(leaving[r["provider"]]) if r["bb"] and r["provider"] in leaving else "&ndash;"}</td></tr>')
    main = f"""{crumbs}

      <section class="deals-speed-hero provider-hero">
        <div class="deals-hero-copy">
          <p class="deals-eyebrow">Provider guides</p>
          <h1 class="deals-h1">Every provider we <span class="deals-h1-accent">track</span>.</h1>
          <p class="deals-hero-sub">{len(rows)} Australian NBN and mobile providers, with each one's cheapest plan over the first year, CGNAT policy and notice period. Updated {fmt_date(today)}.</p>
        </div>
      </section>

      <section class="w-section provider-section">
        <div class="provider-table-wrap"><table class="provider-table provider-table--index" data-find="provider">
          <thead><tr><th scope="col">Provider</th><th scope="col">Plans</th><th scope="col">Cheapest broadband, year one</th><th scope="col">Cheapest SIM, year one</th><th scope="col">CGNAT opt-out</th><th scope="col">Notice to cancel</th></tr></thead>
          <tbody>{''.join(body)}</tbody>
        </table></div>
      </section>
"""
    return page(parts, title=f"Australian NBN & Mobile Providers Compared ({month})",
                description=f"{len(rows)} Australian NBN and mobile providers compared: cheapest first-year cost, "
                            "CGNAT opt-out and notice periods, updated daily.",
                path="/deals/providers/", robots="index, follow, max-snippet:-1",
                main=main, schema=[crumbs_ld])


def update_hub(rows):
    links = "".join(f'<a href="/deals/providers/{r["slug"]}/">{mini_logo(r["provider"])}{esc(r["provider"])}</a>'
                    for r in sorted(rows, key=lambda r: r["provider"].lower()))
    h = HUB_HTML.read_text(encoding="utf-8")
    h = splice(h, "PROVIDERLINKS", f'<div class="provider-link-list">{links}</div>')
    HUB_HTML.write_text(h, encoding="utf-8")


DATE_RE = re.compile(r"\b\d{1,2} (?:%s)\w* 20\d\d\b|\b(?:%s)\w* 20\d\d\b|\b20\d\d-\d\d-\d\d\b"
                     % (("Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec",) * 2))


def changed_since_last_commit(path: str) -> bool:
    """True when a page differs from the committed copy by more than its dates.
    Search engines ignore <lastmod> on sites that bump it for no reason."""
    file = path.lstrip("/") + ("index.html" if path.endswith("/") else "")
    if not (REPO_ROOT / file).exists():
        return False
    old = subprocess.run(["git", "show", f"HEAD:{file}"], cwd=REPO_ROOT, capture_output=True)
    if old.returncode:
        return True
    clean = lambda raw: DATE_RE.sub("", raw.decode("utf-8", "replace").replace("\r\n", "\n"))  # noqa: E731
    return clean(old.stdout) != clean((REPO_ROOT / file).read_bytes())


def update_sitemap(slugs, today):
    xml = SITEMAP.read_text(encoding="utf-8")
    nl = "\r\n" if "\r\n" in xml else "\n"
    seen = dict(re.findall(r"<loc>" + re.escape(SITE) + r"([^<]*)</loc>\s*<lastmod>([^<]*)</lastmod>", xml))

    def stamp(p):
        return today if p not in seen or changed_since_last_commit(p) else seen[p]
    entries = ([("/deals/providers/", "0.8"), ("/deals/price-changes/", "0.8"), ("/how-we-compare/", "0.6")]
               + [(g, "0.8") for g in GUIDE_PATHS]
               + [(f"/deals/providers/{s}/", "0.7") for s in sorted(slugs)])
    block = nl.join(f"  <url>{nl}    <loc>{SITE}{p}</loc>{nl}    <lastmod>{stamp(p)}</lastmod>{nl}"
                    f"    <changefreq>daily</changefreq>{nl}    <priority>{pr}</priority>{nl}  </url>"
                    for p, pr in entries)
    start, end = "<!-- PROVIDERS:START -->", "<!-- PROVIDERS:END -->"
    if start in xml:
        xml = re.sub(re.escape(start) + r".*?" + re.escape(end), start + nl + block + nl + "  " + end, xml, flags=re.S)
    else:
        xml = xml.replace("</urlset>", f"  {start}{nl}{block}{nl}  {end}{nl}</urlset>")
    ours = {p for p, _ in entries}
    # the hand-listed pages above the generated block (home, deals, speed pages)
    xml = re.sub(r"(<loc>" + re.escape(SITE) + r"([^<]*)</loc>\s*<lastmod>)[^<]*(</lastmod>)",
                 lambda m: m.group(0) if m.group(2) in ours else m.group(1) + stamp(m.group(2)) + m.group(3), xml)
    SITEMAP.write_text(xml, encoding="utf-8")


# ---------------------------------------------------------------- homepage, price changes, how we compare

def clean_title(t) -> str:
    """Clean scraped plan titles from repeated words or duplicated provider prefix."""
    s = str(t or "").strip()
    s = re.sub(r"^NBN ?\d+ (?=NBN \d+/)", "", s)  # "NBN50 NBN 50/20"
    words = s.split()
    half = len(words) // 2
    if words and len(words) % 2 == 0 and words[:half] == words[half:]:
        s = " ".join(words[:half])
    # Collapse repeated consecutive words/phrases (e.g. "Carbon Fixed Wireless Carbon Fixed Wireless" or "NBN NBN")
    prev = ""
    while s != prev:
        prev = s
        s = re.sub(r'\b(.+?)\s+\1\b', r'\1', s, flags=re.IGNORECASE).strip()
    # Collapse repeated speed pattern like '250/20 NBN 250/20' -> 'NBN 250/20'
    s = re.sub(r'(\d+(?:/\d+)?)\s+NBN\s+\1', r'NBN \1', s, flags=re.IGNORECASE)
    s = re.sub(r'\bNBN\s+NBN\b', 'NBN', s, flags=re.IGNORECASE)
    return " ".join(s.split())



def price_line(d: dict) -> str:
    promo, reg, m = d.get("promoPrice"), d.get("regularPrice"), d.get("promoMonths")
    cycle = int(d.get("billingCycleDays") or 30)
    if 360 <= cycle <= 370:
        return f"{money(promo or reg)} paid once for the year"
    unit = "/mo" if 29 <= cycle <= 31 else f" per {billing_cycle_label(cycle)}"
    if promo and reg and m and promo != reg:
        span = f"{m} months" if 29 <= cycle <= 31 else f"{m} renewals"
        return f"{money(promo)}{unit} for {span}, then {money(reg)}{unit}"
    return f"{money(reg or promo)}{unit}"


def change_text(e: dict) -> str:
    ch = e["changes"]
    unit = "/mo"
    cycle = e.get("billingCycleDays")
    if cycle and not (29 <= int(cycle) <= 31):
        unit = " per " + billing_cycle_label(cycle)
    bits = []
    if "regularPrice" in ch:
        a, b = ch["regularPrice"]
        bits.append(f"Ongoing {'up' if b > a else 'down'} {money(a)} &rarr; {money(b)}{unit}")
    if "promoPrice" in ch:
        a, b = ch["promoPrice"]
        months = (ch.get("promoMonths") or [None, None])[1]
        monthly = not cycle or 29 <= int(cycle) <= 31
        tail = f" for {months} months" if (months and monthly and int(months) > 1) else ""
        bits.append(f"Promo {'up' if b > a else 'down'} {money(a)} &rarr; {money(b)}{unit}{tail}")
    return "; ".join(bits)


def change_pills(e: dict) -> str:
    ch = e["changes"]
    unit = "/mo"
    cycle = e.get("billingCycleDays")
    if cycle and not (29 <= int(cycle) <= 31):
        unit = " per " + billing_cycle_label(cycle)
    pills = []
    if "regularPrice" in ch:
        a, b = ch["regularPrice"]
        is_down = (b < a)
        cls = "is-drop" if is_down else "is-rise"
        arrow = "&darr;" if is_down else "&uarr;"
        label = "Ongoing drop" if is_down else "Ongoing rise"
        pills.append(
            f'<span class="home-change-pill {cls}">'
            f'<span class="home-pill-badge">{arrow} {label}</span>'
            f'<span class="home-pill-math"><del>{money(a)}</del> &rarr; <strong>{money(b)}</strong>{unit}</span>'
            f'</span>'
        )
    if "promoPrice" in ch:
        a, b = ch["promoPrice"]
        is_down = (b < a)
        cls = "is-drop" if is_down else "is-rise"
        arrow = "&darr;" if is_down else "&uarr;"
        label = "Promo drop" if is_down else "Promo rise"
        months = (ch.get("promoMonths") or [None, None])[1]
        monthly = not cycle or 29 <= int(cycle) <= 31
        tail = f' <span class="home-pill-tail">({months} mos)</span>' if (months and monthly and int(months) > 1) else ""
        pills.append(
            f'<span class="home-change-pill {cls}">'
            f'<span class="home-pill-badge">{arrow} {label}</span>'
            f'<span class="home-pill-math"><del>{money(a)}</del> &rarr; <strong>{money(b)}</strong>{unit}{tail}</span>'
            f'</span>'
        )
    return "".join(pills) if pills else f'<span class="home-change-fallback">{change_text(e)}</span>'


def change_rows(events: list[dict]) -> str:
    rows = []
    for e in events:
        prov = esc(e["provider"])
        prov_slug = slugify(e["provider"])
        title = esc(clean_title(e.get("title") or e.get("tier")))
        date_fmt = fmt_date(e["date"], short=True)
        ch_html = change_pills(e)
        rows.append(
            f'<div class="home-change">'
            f'<time datetime="{e["date"]}" class="home-change-date">{date_fmt}</time>'
            f'<div class="home-change-plan">'
            f'<a href="/deals/providers/{prov_slug}/" class="home-change-provider"><img src="{logo_path(e["provider"])}" alt="" width="36" height="36" loading="lazy"><strong>{prov}</strong></a>'
            f'<span class="home-change-dot">&middot;</span>'
            f'<span class="home-change-name">{title}</span>'
            f'</div>'
            f'<div class="home-change-badges">{ch_html}</div>'
            f'</div>'
        )
    return "".join(rows)


def build_home(deals, history, meta, rows, today):
    if not HOME_HTML.exists() or "PRERENDER:HOMETIERS" not in HOME_HTML.read_text(encoding="utf-8"):
        return
    providers = {d["provider"] for d in deals if d.get("provider")}
    checks = [v.get("last_success") for v in meta.values() if v.get("last_success")]
    checked = fmt_date(max(checks)[:10]) if checks else fmt_date(today)
    stats = (f"{len(deals)} plans from {len(providers)} providers. Prices checked {checked} "
             f"from each provider's official plan pages.")

    tiers, calc = [], {}
    for label, bucket, href in HOME_TIERS:
        if bucket == "mobile":
            pool = [d for d in deals if d.get("serviceType") == "mobile"]
        else:
            pool = [d for d in deals if d.get("serviceType") == "nbn" and base_bucket_key(d.get("tier")) == bucket]
        if not pool:
            continue
        best = min(pool, key=first_year)
        key = slugify(label)
        item = {"label": label, "count": len(pool), "provider": best.get("provider"),
                "plan": clean_title(best.get("title") or best.get("tier")), "priceLine": price_line(best),
                "firstYear": round(first_year(best), 2), "href": href}
        tiers.append(item)
        calc[key] = item

    tier_rows = "".join(
        f'<a class="home-row" href="{t["href"]}">'
        f'<div class="home-row-tier">'
        f'<span class="home-tier-badge">{esc(t["label"])}</span>'
        f'<span class="home-tier-count">{t["count"]} plans</span>'
        f'</div>'
        f'<div class="home-row-plan">'
        f'<div class="home-plan-head">'
        f'<img src="{logo_path(t["provider"])}" alt="" width="44" height="44" loading="lazy"><strong class="home-provider-name">{esc(t["provider"])}</strong>'
        f'<span class="home-plan-dot">&middot;</span>'
        f'<span class="home-plan-name">{esc(t["plan"])}</span>'
        f'</div>'
        f'<div class="home-plan-pricing">{t["priceLine"]}</div>'
        f'</div>'
        f'<div class="home-row-price">'
        f'<span class="home-price-caption">First year</span>'
        f'<strong class="home-price-val">{money(t["firstYear"])}</strong>'
        f'</div>'
        f'<div class="home-row-arrow" aria-hidden="true">&rarr;</div>'
        f'</a>' for t in tiers)

    # five tags on the rail: the cheapest first year at the most-ordered speeds
    spots = (("10.74%", "80.96%", 4), ("31.18%", "76.67%", -3.5), ("49.63%", "79.38%", 2.5), ("70%", "75.58%", -4.5), ("88.23%", "78.3%", 3))
    tags = [calc[k] for k in ("nbn-25", "nbn-50", "nbn-100", "nbn-500", "nbn-1000") if k in calc]
    rack = "".join(
        f'<a class="j-tk" style="left:{x};top:{y};transform:translate(-50%,-50%) rotate({r}deg)" href="{t["href"]}">'
        f'<b>{esc(t["label"])}</b><span class="j-pr"><i>$</i>{int(t["firstYear"]):,}<i><s>.</s>{round(t["firstYear"] % 1 * 100):02d}</i></span><span>first year</span></a>'
        for t, (x, y, r) in zip(tags, spots))

    default = calc.get("nbn-50") or next(iter(calc.values()))
    options = "".join(f'<option value="{k}"{" selected" if v is default else ""}>{esc(v["label"])}</option>'
                      for k, v in calc.items())
    diff = 75 * 12 - default["firstYear"]
    save = (f'<p class="home-save">{money(diff)} less than you&rsquo;d pay this year</p>' if diff > 0.5 else
            f'<p class="home-save is-neutral">You already pay less than the cheapest {esc(default["label"])} plan we track.</p>')
    result = (f'<p class="home-label">Cheapest {esc(default["label"])} plan we track</p>'
              f'<p class="home-plan"><strong>{esc(default["provider"])}</strong>, {esc(default["plan"])}</p>'
              f'<p class="home-price-line">{default["priceLine"]}</p>'
              f'<div class="home-figure"><p class="home-first-year">First year <strong>{money(default["firstYear"])}</strong></p>{save}</div>'
              f'<div class="home-calc-links">'
              f'<a class="home-more" href="{default["href"]}">See all {default["count"]} {esc(default["label"])} plans &rarr;</a>'
              f'<a class="home-calc-deals-link" href="/deals/">Open full deals table &rarr;</a>'
              f'</div>')
    calc_json = json.dumps({k: {**v, "priceLine": html.unescape(v["priceLine"])} for k, v in calc.items()},
                           separators=(",", ":")).replace("</", "<\\/")
    calc_data = f'<script type="application/json" id="home-calc-data">{calc_json}</script>'

    week_ago = (dt.date.fromisoformat(today) - dt.timedelta(days=7)).isoformat()
    recent = [e for e in history if e["date"] >= week_ago]
    if len(recent) < 4:
        recent = history[:6]
    changes = change_rows(recent[:8])

    featured = sorted(rows, key=lambda r: -r["plans"])[:12]
    prov_links = "".join(f'<a href="/deals/providers/{r["slug"]}/">{mini_logo(r["provider"])}{esc(r["provider"])}</a>'
                         for r in sorted(featured, key=lambda r: r["provider"].lower()))
    prov_links += f'<a class="home-link-strong" href="/deals/providers/">All {len(rows)} providers &rarr;</a>'

    h = HOME_HTML.read_text(encoding="utf-8")
    for name, val in (("HOMESTATS", stats), ("HOMERACK", rack), ("HOMECALCOPTIONS", options), ("HOMECALCRESULT", result),
                      ("HOMETIERS", tier_rows), ("HOMECHANGES", changes), ("HOMEPROVIDERS", prov_links),
                      ("HOMECALCDATA", calc_data)):
        h = splice(h, name, val)
    HOME_HTML.write_text(h, encoding="utf-8")


def update_mobile_summary(deals):
    """Keep the two "best rate" figures on the mobile page tied to the feed."""
    page_path = REPO_ROOT / "deals" / "mobile-plans" / "index.html"
    pool = [d for d in deals if d.get("serviceType") == "mobile"]
    if not page_path.exists() or not pool:
        return
    annual = [d for d in pool if int(d.get("billingCycleDays") or 30) >= 360]
    h = page_path.read_text(encoding="utf-8")
    h = splice(h, "MOBILEBEST", f"${min(first_year(d) for d in pool) / 12:.2f}/mo")
    h = splice(h, "MOBILEANNUAL", f"From ${min(first_year(d) for d in annual) / 12:.2f}/mo equivalent" if annual else "Paid once for the year")
    page_path.write_text(h, encoding="utf-8")


def build_changes_page(parts, history, today):
    cutoff = (dt.date.fromisoformat(today) - dt.timedelta(days=90)).isoformat()
    events = [e for e in history if e["date"] >= cutoff]
    rises = sum(1 for e in events if "regularPrice" in e["changes"]
                and e["changes"]["regularPrice"][1] > e["changes"]["regularPrice"][0])
    crumbs, crumbs_ld = breadcrumb([("Home", "/"), ("Deals", "/deals/"), ("Price changes", None)])
    groups, cur = [], None
    for e in events:
        if e["date"] != cur:
            cur = e["date"]
            groups.append(f'<h2 class="w-h2 provider-day">{fmt_date(cur)}</h2>')
        groups.append(change_rows([e]))
    month = dt.date.fromisoformat(today).strftime("%b %Y")
    main = f"""{crumbs}

      <section class="deals-speed-hero provider-hero">
        <div class="deals-hero-copy">
          <p class="deals-eyebrow">Price tracker</p>
          <h1 class="deals-h1">NBN and mobile <span class="deals-h1-accent">price changes</span>.</h1>
          <p class="deals-hero-sub">Every price change our daily checks recorded in the last 90 days: <strong>{len(events)}</strong> changes, including <strong>{rises}</strong> ongoing price rises. Updated {fmt_date(today)}.</p>
          <p class="provider-note">"Ongoing" is the price you pay after the promo ends. Changes to promo prices are listed too.</p>
        </div>
      </section>

      <section class="w-section provider-section home-rows" data-find="change">
        {''.join(groups) or '<p>No price changes recorded yet.</p>'}
      </section>
"""
    CHANGES_DIR.mkdir(parents=True, exist_ok=True)
    (CHANGES_DIR / "index.html").write_text(page(
        parts, title=f"NBN Price Increases & Drops Tracker ({month})",
        description=f"{rises} NBN and mobile price increases and every price drop recorded in the last 90 days, "
                    f"by provider, with the old and new price. Checked daily.",
        path="/deals/price-changes/", robots="index, follow, max-snippet:-1",
        main=main, schema=[crumbs_ld]),
        encoding="utf-8")


# ---------------------------------------------------------------- guides (searches the big comparison sites answer badly)

GUIDE_PATHS = ("/deals/no-cgnat/", "/deals/no-price-rise/", "/deals/nbn-notice-period/")
GUIDE_TIERS = ("NBN 25", "NBN 50", "NBN 100", "NBN 250", "NBN 500", "NBN 750", "NBN 1000", "NBN 2000")
YES, FREE, PAID, NONE_ = "none", "free", "paid", "no"


def provider_cell(name: str) -> str:
    return (f'<th scope="row"><a href="/deals/providers/{slugify(name)}/"><img src="{logo_path(name)}" alt="" '
            f'width="36" height="36" loading="lazy">{esc(name)}</a></th>')


def table(head: list[str], rows: list[str], stack: bool = False) -> str:
    """stack: on phones each row becomes a small card, for tables with sentences in them."""
    if stack:
        rows = [re.sub(r"<td", lambda _, n=iter(head[1:]): f'<td data-l="{next(n)}"', row) for row in rows]
    return (f'<div class="provider-table-wrap"><table class="provider-table{" is-stack" if stack else ""}"><thead><tr>'
            + "".join(f'<th scope="col">{h}</th>' for h in head) + "</tr></thead><tbody>" + "".join(rows)
            + "</tbody></table></div>")


def section(title: str, body: str, note: str = "") -> str:
    n = f'\n        <p class="provider-note">{note}</p>' if note else ""
    return (f'      <section class="w-section provider-section">\n        <h2 class="w-h2">{title}</h2>{n}\n'
            f'        {body}\n      </section>\n')


def two_years(d: dict) -> float:
    ongoing = float(d.get("regularPrice") or 0) or float(d.get("promoPrice") or 0)
    return first_year(d) + ongoing * 12


def is_flat(d: dict) -> bool:
    promo, reg = float(d.get("promoPrice") or 0), float(d.get("regularPrice") or 0)
    return not d.get("promoMonths") or not promo or not reg or promo >= reg


def nbn_pool(deals: list[dict], tier: str) -> list[dict]:
    return sorted((d for d in deals if d.get("serviceType") == "nbn" and base_bucket_key(d.get("tier")) == tier),
                  key=first_year)


def plan_link(d: dict) -> str:
    return (f'<a href="/deals/providers/{slugify(d["provider"])}/">{esc(d["provider"])}</a>, '
            f'{esc(clean_title(d.get("title") or d.get("tier")))}')


def write_guide(parts, path, *, crumb, title, description, eyebrow, h1, sub, body, qa, today, note=""):
    crumbs, crumbs_ld = breadcrumb([("Home", "/"), ("Deals", "/deals/"), (crumb, None)])
    faq_html, faq_ld = faq_block("Common questions", qa)
    others = {"/deals/no-cgnat/": "NBN without CGNAT", "/deals/no-price-rise/": "NBN with no price rise",
              "/deals/nbn-notice-period/": "Notice to leave"}
    links = "".join(f'<a class="deals-speed-pill" href="{p}"><span>{t}</span></a>' for p, t in others.items() if p != path)
    links += "".join(f'<a class="deals-speed-pill" href="/deals/{SPEED_PAGES[t]}/"><span>{t} plans</span></a>'
                     for t in ("NBN 50", "NBN 100", "NBN 500", "NBN 1000"))
    related = section("Compare next", f'<div class="deals-speed-hub-pills" role="navigation" aria-label="Related comparisons">{links}</div>')
    main = f"""{crumbs}

      <section class="deals-speed-hero provider-hero">
        <div class="deals-hero-copy">
          <p class="deals-eyebrow">{eyebrow}</p>
          <h1 class="deals-h1">{h1}</h1>
          <p class="deals-hero-sub">{sub}</p>
          <p class="provider-note">{note or f"Prices updated {fmt_date(today)}."}</p>
        </div>
      </section>

{body}{faq_html}{related}"""
    out = REPO_ROOT / path.strip("/")
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(page(parts, title=title, description=description, path=path,
                                         robots="index, follow, max-image-preview:large, max-snippet:-1",
                                         main=main, schema=[crumbs_ld] + ([faq_ld] if faq_ld else [])), encoding="utf-8")


def guide_cgnat(parts, deals, today, month):
    ips = ip_policy()
    nbn = {d["provider"] for d in deals if d.get("serviceType") == "nbn"}
    known = {p: v for p, v in ips.items() if p in nbn}
    ok = {p for p, v in known.items() if v["cgnat"] in (YES, FREE)}
    cheapest = {}
    for p in known:
        pool = [d for d in deals if d["provider"] == p and d.get("serviceType") == "nbn"]
        cheapest[p] = min(pool, key=first_year)
    groups = ""
    for key, head, note in (
            (YES, "No CGNAT to begin with", "You get a public IP address on NBN without asking."),
            (FREE, "Free to turn off", "These use CGNAT, but will move you to a public IP at no cost."),
            (PAID, "You pay to avoid it", "The cheapest way each provider lets you off CGNAT."),
            (NONE_, "Stuck with it", "No standard way out. Skip these if you need port forwarding.")):
        ps = sorted((p for p in known if known[p]["cgnat"] == key), key=lambda p: first_year(cheapest[p]))
        if not ps:
            continue
        rows = []
        for p in ps:
            v = known[p]
            src = "Provider's page" if v["official"] else ("WhistleOut, Oct 2026" if "whistleout" in v["source"] else "OzBargain post")
            rows.append(f'<tr>{provider_cell(p)}<td>{esc(v["how"])}</td><td>{esc(v["static"])}</td>'
                        f'<td class="money">{money(first_year(cheapest[p]))}</td>'
                        f'<td><a href="{esc(v["source"])}" rel="nofollow noopener" target="_blank">{src}</a></td></tr>')
        groups += section(head, table(["Provider", "What to do", "Static IP", "Cheapest NBN plan, year one", "Source"], rows, stack=True), note)
    picks = []
    for t in GUIDE_TIERS:
        pool = [d for d in nbn_pool(deals, t) if d["provider"] in ok]
        if pool:
            d = pool[0]
            picks.append(f'<tr><th scope="row"><a href="/deals/{SPEED_PAGES[t]}/">{t}</a></th><td>{plan_link(d)}</td>'
                         f'<td>{price_line(d)}</td><td class="money">{money(first_year(d))}</td></tr>')
    unknown = sorted(nbn - set(known), key=str.lower)
    unk = ", ".join(f'<a href="/deals/providers/{slugify(p)}/">{esc(p)}</a>' for p in unknown)
    body = (section("Cheapest plan at each speed without CGNAT", table(["Speed", "Plan", "Price", "First year"], picks),
                    "From providers that skip CGNAT or turn it off free.")
            + groups
            + (section("Not confirmed yet", f"<p>We couldn't find a clear public statement for {unk}. Ask before you sign up.</p>") if unknown else "")
            + section("How to check if you're on CGNAT",
                      "<ol><li>Open your router's admin page and find the WAN or internet IP address.</li>"
                      "<li>Search the web for &ldquo;what is my IP&rdquo; and compare the two.</li>"
                      "<li>If they differ, or the router's address starts with a number from 100.64 to 100.127, you're on CGNAT.</li></ol>"))
    n_none = sum(1 for v in known.values() if v["cgnat"] == YES)
    n_free = sum(1 for v in known.values() if v["cgnat"] == FREE)
    qa = [("What is CGNAT?",
           "Carrier-grade NAT puts many homes behind one shared public IP address. Browsing and streaming work as normal. "
           "Hosting a server, port forwarding, and some cameras, VPNs and games don't."),
          ("Which NBN providers don't use CGNAT?",
           ", ".join(sorted((p for p in known if known[p]["cgnat"] == YES), key=str.lower)) + " give NBN customers a public IP by default."),
          ("Which NBN providers let you turn CGNAT off for free?",
           ", ".join(sorted((p for p in known if known[p]["cgnat"] == FREE), key=str.lower)) + "."),
          ("Do I need a static IP to host a server?",
           "Usually not. A dynamic public IP plus a free dynamic DNS service is enough for most home servers. "
           "A static IP only matters if the address must never change.")]
    write_guide(parts, "/deals/no-cgnat/", crumb="NBN without CGNAT", title=f"NBN Without CGNAT: Every Provider Checked ({month})",
                description=f"{n_none} NBN providers skip CGNAT and {n_free} turn it off free. See who charges, who won't budge, "
                            "and the cheapest plan at each speed, with sources.",
                eyebrow="For home servers, cameras and gaming", h1='NBN without <span class="deals-h1-accent">CGNAT</span>.',
                sub=f"<strong>{n_none}</strong> providers don't use CGNAT on NBN and <strong>{n_free}</strong> turn it off for free. "
                    f"Every answer below links to where we found it.",
                body=body, qa=qa, today=today,
                note=f"CGNAT policies checked 24 December 2026. Prices updated {fmt_date(today)}. Policies change, so confirm before you switch.")


def guide_flat(parts, deals, today, month):
    flat = [d for d in deals if d.get("serviceType") == "nbn" and is_flat(d)]
    rows, wins, blocks = [], 0, ""
    for t in GUIDE_TIERS:
        pool = nbn_pool(deals, t)
        f, promo = [d for d in pool if is_flat(d)], [d for d in pool if not is_flat(d)]
        if not f:
            continue
        a = min(f, key=two_years)
        if promo:
            b = min(promo, key=two_years)
            gap = two_years(b) - two_years(a)
            wins += gap > 0.5
            verdict = (f"Steady plan saves {money(round(gap))}" if gap > 0.5 else
                       f"Promo plan saves {money(round(-gap))}" if gap < -0.5 else "Same cost")
            rows.append(f'<tr><th scope="row"><a href="/deals/{SPEED_PAGES[t]}/">{t}</a></th>'
                        f'<td>{plan_link(a)}<br><strong>{money(two_years(a))}</strong></td>'
                        f'<td>{plan_link(b)}<br><strong>{money(two_years(b))}</strong></td><td>{verdict}</td></tr>')
        trs = [f'<tr>{provider_cell(d["provider"])}<td>{esc(clean_title(d.get("title") or d.get("tier")))}</td>'
               f'<td class="money">{money(float(d.get("regularPrice") or d.get("promoPrice")))}</td>'
               f'<td class="money">{money(first_year(d))}</td></tr>' for d in f[:5]]
        more = f" Showing the 5 cheapest of {len(f)}." if len(f) > 5 else ""
        blocks += section(f"{t} plans with one price", table(["Provider", "Plan", "A month", "First year"], trs), more.strip())
    n_p = len({d["provider"] for d in flat})
    body = (section("Steady price or promo: which costs less over two years?",
                    table(["Speed", "Cheapest steady plan, two years", "Cheapest promo plan, two years", "Winner"], rows),
                    "Two years at today's prices, promo months included. If you switch every six months, the promo plan can still win.")
            + blocks)
    qa = [("Which NBN providers don't raise the price after 6 months?",
           f"{n_p} providers we track sell at least one NBN plan with no introductory price: "
           + ", ".join(sorted({d['provider'] for d in flat}, key=str.lower)) + "."),
          ("Can a provider still raise the price on a plan with no promo?",
           "Yes. No promo means there is no built-in jump when a discount ends. Providers can still change prices with notice, "
           "and many do around 1 July when NBN Co's wholesale prices change."),
          ("Is a promo plan cheaper than a steady one?",
           f"Over two years, the steady plan wins at {wins} of the {len(rows)} speeds we compared. "
           "Over the first year alone, promo plans usually win.")]
    write_guide(parts, "/deals/no-price-rise/", crumb="No price rise", title=f"NBN Plans With No Price Rise After 6 Months ({month})",
                description=f"{len(flat)} NBN plans from {n_p} providers with one price and no promo cliff, "
                            "plus what steady and promo plans really cost over two years.",
                eyebrow="One price, no cliff", h1='NBN plans with no <span class="deals-h1-accent">price rise</span> after six months.',
                sub=f"<strong>{len(flat)}</strong> plans from <strong>{n_p}</strong> providers have no introductory price, "
                    "so there's no jump when a discount ends.",
                body=body, qa=qa, today=today)


LEAVE_BY_JS = """<script>
(function () {
  var R = %s, box = document.querySelector('[data-leave]'), who = document.getElementById('leave-who'),
      day = document.getElementById('leave-day'), out = document.querySelector('[data-leave-out]');
  function show() {
    var r = R[who.value], p = day.value.split('-'), last = new Date(+p[0], p[1] - 1, +p[2]);
    if (!r || !day.value || isNaN(last)) { out.innerHTML = '<p>Pick your provider and the last day you want to pay for.</p>'; return; }
    var by = new Date(last); by.setDate(by.getDate() - r.d);
    var fmt = function (d) { return d.toLocaleDateString('en-AU', { weekday: 'short', day: 'numeric', month: 'long', year: 'numeric' }); };
    var now = new Date(); now.setHours(0, 0, 0, 0);
    var head = r.d ? (by < now ? 'Tell them today' : 'Tell them by ' + fmt(by)) : r.c ? 'Check your contract first' : r.m ? 'Cancel before your next bill' : 'Cancel when you\\'re ready';
    out.innerHTML = '<strong></strong><p></p>'; out.firstChild.textContent = head;
    out.lastChild.textContent = (r.d && by < now ? 'It\\'s too late for ' + fmt(last) + '. With ' + r.d + ' days\\' notice, you\\'d pay until about ' + fmt(new Date(now.getTime() + r.d * 864e5 + 36e5)) + '. ' : '') + r.h;
  }
  var d = new Date(); d.setDate(d.getDate() + 45);
  day.value = d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2);
  who.addEventListener('change', show); day.addEventListener('change', show); box.hidden = false; show();
})();
</script>"""


def guide_notice(parts, deals, today, month):
    rules = notice_policy()
    nbn = {d["provider"] for d in deals if d.get("serviceType") == "nbn"}
    cheapest = {p: min((d for d in deals if d["provider"] == p and d.get("serviceType") == "nbn"), key=first_year) for p in nbn}

    def cost(p):
        return first_year(cheapest[p]) if p in cheapest else 1e9

    def group(test, head, note, late=False):
        ps = sorted((p for p, r in rules.items() if test(r)), key=lambda p: (cost(p), p.lower()))
        rows = []
        for p in ps:
            r, d = rules[p], cheapest.get(p)
            extra = f'<td class="money">{money(float(d["regularPrice"])) if d else "&ndash;"}</td>' if late else ""
            rows.append(f'<tr>{provider_cell(p)}<td>{esc(r["how"].replace("No notice, but you pay", "You pay"))}</td>{extra}'
                        f'<td class="money">{money(first_year(d)) if d else "&ndash;"}</td>'
                        f'<td><a href="{esc(r["source"])}" rel="nofollow noopener" target="_blank">Provider\'s page</a></td></tr>')
        cols = ["Provider", "The rule"] + (["One extra month"] if late else []) + ["Cheapest NBN plan, year one", "Source"]
        return ps, section(head, table(cols, rows, stack=True), note)

    contract = lambda r: bool(r.get("contract"))
    thirty, t30 = group(lambda r: r["days"] >= 30, "You need to give 30 days&rsquo; notice",
                        "Forget, and you could pay for two providers at once. The extra month is the standard price of their cheapest NBN plan.", late=True)
    short, tshort = group(lambda r: 0 < r["days"] < 30, "A shorter notice period", "Still ask before you switch.")
    monthly, tmonth = group(lambda r: not r["days"] and r["payTo"] == "month", "No notice, but you pay out the month",
                            "Leave the day after a bill and you've paid for a month you won't use. Cancel just before the next bill instead.")
    daily, tday = group(lambda r: not r["days"] and r["payTo"] == "day", "Leave any day and stop paying",
                        "No notice period, and you can get unused days back.")
    unset, tnone = group(lambda r: not r["days"] and not r["payTo"] and not contract(r), "No set notice period",
                         "Their documents set no notice period, but don't say whether you get unused days back. Watch the modem.")
    _, tcon = group(contract, "A fixed contract", "You sign up for a set time, so a notice period isn't the catch.")

    free = set(short) | set(monthly) | set(daily) | set(unset)
    picks = []
    for t in GUIDE_TIERS:
        pool = [d for d in nbn_pool(deals, t) if d["provider"] in free]
        if pool:
            d = pool[0]
            picks.append(f'<tr><th scope="row"><a href="/deals/{SPEED_PAGES[t]}/">{t}</a></th><td>{plan_link(d)}</td>'
                         f'<td>{price_line(d)}</td><td class="money">{money(first_year(d))}</td></tr>')
    unknown = sorted(nbn - set(rules), key=str.lower)
    unk = " and ".join(f'<a href="/deals/providers/{slugify(p)}/">{esc(p)}</a>' for p in unknown)

    data = {p: {"d": r["days"], "m": r["payTo"] == "month", "c": contract(r), "h": r["how"]} for p, r in rules.items()}
    options = "".join(f"<option{' selected' if p == 'Superloop' else ''}>{esc(p)}</option>" for p in sorted(rules, key=str.lower))
    tool = (f'      <section class="w-section provider-section" data-leave hidden>\n        <div class="j-leave">'
            f'<div class="j-ask"><p><label for="leave-who">I have</label><select id="leave-who">{options}</select></p>'
            f'<p><label for="leave-day">until</label><span class="j-fld"><input type="date" id="leave-day"></span></p></div>'
            f'<div class="j-leave-out" data-leave-out aria-live="polite"></div></div>\n      </section>\n')
    body = (tool + t30 + tshort + tmonth + tday + tnone + tcon
            + (section("Not confirmed yet", f"<p>We couldn't confirm the rule for {unk}. Ask before you leave.</p>") if unknown else "")
            + section("Cheapest plan at each speed without a 30-day wait", table(["Speed", "Plan", "Price", "First year"], picks),
                      "From providers that ask for less than 30 days, or none.")
            + section("How to switch without paying twice",
                      "<ol><li>Find the last day of your promo price. It's on your sign-up email or your bill.</li>"
                      "<li>If your provider wants 30 days, tell them a month before that day. Ask for the end date in writing.</li>"
                      "<li>Book the new provider to start on or just before that day.</li>"
                      "<li>Check the old account is closed. Don't rely on the new provider to cancel it for you.</li></ol>"))
    names = lambda ps: ", ".join(sorted(ps, key=str.lower))
    qa = [("Which NBN providers need 30 days' notice to cancel?", names(thirty) + " ask for 30 days' notice."),
          ("Which NBN providers have no notice period?",
           f"{names(monthly + daily + unset)} set no notice period. {names(monthly)} still charge you to the end of the billing month."),
          ("Does my old NBN plan cancel itself when I switch?",
           "Don't count on it. Tell your old provider yourself and ask for the end date in writing. With Superloop and Exetel, "
           "the 30 days still apply even after you've moved."),
          ("Can I give notice before my promo ends?",
           "Yes. With a 30-day provider, give notice about a month before the promo ends, so the notice runs out before the price goes up.")]
    n = len(rules)
    write_guide(parts, "/deals/nbn-notice-period/", crumb="Notice to leave", title=f"Which NBN Providers Need 30 Days' Notice? ({month})",
                description=f"{len(thirty)} NBN providers want 30 days' notice before you leave. See the rule for {n} providers, "
                            "with a link to each one's own terms.",
                eyebrow="Before you switch", h1='Leaving your NBN <span class="deals-h1-accent">provider</span>.',
                sub=f"<strong>{len(thirty)}</strong> of the {n} providers we checked want 30 days' notice. Every rule below links to the provider's own terms.",
                body=body, qa=qa, today=today,
                note=f"Notice rules checked 24 December 2026. Prices updated {fmt_date(today)}. Terms change, so confirm before you leave.")
    path = REPO_ROOT / "deals/nbn-notice-period/index.html"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "</body>", LEAVE_BY_JS % json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n</body>"), encoding="utf-8")


def build_guides(parts, deals, meta, today):
    # these pages name winners, so leave out prices we haven't confirmed for a month
    cutoff = (dt.date.fromisoformat(today) - dt.timedelta(days=30)).isoformat()
    old = {k for k, v in meta.items() if (v.get("last_success") or today)[:10] < cutoff}
    deals = [d for d in deals if f"{d.get('provider')} ({d.get('serviceType')})" not in old]
    month = dt.date.fromisoformat(today).strftime("%b %Y")
    guide_cgnat(parts, deals, today, month)
    guide_flat(parts, deals, today, month)
    guide_notice(parts, deals, today, month)


def update_tier_providers(deals):
    """Link every provider that sells a speed from that speed's page."""
    for tier, slug in SPEED_PAGES.items():
        path = REPO_ROOT / "deals" / slug / "index.html"
        names = sorted({d["provider"] for d in nbn_pool(deals, tier)}, key=str.lower)
        if not path.exists() or not names:
            continue
        links = "".join(f'<a href="/deals/providers/{slugify(p)}/">{mini_logo(p)}{esc(p)}</a>' for p in names)
        block = (f'<section class="w-section provider-section"><h2 class="w-h2">Providers with {tier} plans</h2>'
                 f'<div class="provider-link-list">{links}</div></section>')
        raw = path.read_bytes().decode("utf-8")
        path.write_bytes(splice(raw, "TIERPROVIDERS", block).encode("utf-8"))


def build_hwc(deals, meta, today):
    if not HWC_HTML.exists():
        return
    providers = {d["provider"] for d in deals if d.get("provider")}
    stale = []
    for p in sorted(providers):
        last, is_stale = provider_freshness(meta, p)
        if is_stale and last:
            stale.append(f'<a href="/deals/providers/{slugify(p)}/">{esc(p)}</a> (last confirmed {fmt_date(last)})')
    stale_txt = ("Right now we're waiting on fresh prices from " + ", ".join(stale) + "."
                 if stale else "Right now every provider we track was checked successfully.")
    h = HWC_HTML.read_text(encoding="utf-8")
    h = splice(h, "HWCSTATS", f"{len(deals)} plans from {len(providers)} providers")
    h = splice(h, "HWCSTALE", stale_txt)
    HWC_HTML.write_text(h, encoding="utf-8")

def update_tier_best(deals):
    """Speed pages with a TIERBEST marker show the tier's cheapest first-year cost."""
    for label, bucket, href in TIER_PAGES:
        if not href.startswith("/deals/nbn-"):
            continue
        path = REPO_ROOT / href.strip("/") / "index.html"
        if not path.exists():
            continue
        h = path.read_text(encoding="utf-8")
        if "PRERENDER:TIERBEST:START" not in h:
            continue
        pool = [d for d in deals if d.get("serviceType") == "nbn" and base_bucket_key(d.get("tier")) == bucket]
        if pool:
            path.write_text(splice(h, "TIERBEST", money(min(first_year(d) for d in pool))), encoding="utf-8")

MONTH_YEAR_RE = re.compile(
    r"\b(?:(?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December) )?20[2-9]\d\b")


def update_page_meta(deals, today):
    """Keep tier-page titles and descriptions current: the month in the title
    and the cheapest plan in the description. Both are what searchers scan on
    "best X plans" results, so stale copy costs clicks."""
    month_year = dt.date.fromisoformat(today).strftime("%B %Y")
    for label, bucket, href in TIER_PAGES:
        path = REPO_ROOT / href.strip("/") / "index.html"
        if not path.exists():
            continue
        if bucket == "mobile":
            pool = [d for d in deals if d.get("serviceType") == "mobile"]
        else:
            pool = [d for d in deals if d.get("serviceType") == "nbn"
                    and base_bucket_key(d.get("tier")) == bucket]
        if not pool:
            continue
        best = min(pool, key=first_year)
        n_prov = len({d.get("provider") for d in pool})
        cost = money(round(first_year(best)))
        if bucket == "mobile":
            desc = (f"Cheapest SIM-only plan today: {best.get('provider')} at {cost} for the year. "
                    f"Compare {len(pool)} plans from {n_prov} providers by true yearly cost, "
                    f"28-day billing included. Checked daily.")
        else:
            desc = (f"Cheapest {label} plan today: {best.get('provider')} at {cost} for the first year. "
                    f"Compare {len(pool)} plans from {n_prov} providers by first-year cost, "
                    f"not promo price. Checked daily.")
        desc = esc(desc)
        raw = path.read_bytes().decode("utf-8")
        nl = "\r\n" if "\r\n" in raw else "\n"
        h = raw

        def retitle(m):
            return m.group(1) + MONTH_YEAR_RE.sub(month_year, m.group(2), count=1) + m.group(3)
        h = re.sub(r"(<title>)(.*?)(</title>)", retitle, h, count=1)
        h = re.sub(r'(<meta (?:property="og:title"|name="twitter:title") content=")([^"]*)(")', retitle, h)
        h = re.sub(r'(<meta (?:name="description"|property="og:description"|name="twitter:description") content=")[^"]*(")',
                   lambda m: m.group(1) + desc + m.group(2), h)
        if h != raw:
            path.write_bytes(h.replace("\r\n", "\n").replace("\n", nl).encode("utf-8"))


def main():
    today = dt.date.today().isoformat()
    deals = load("deals.json", [])  # provider pages keep stale plans, with a warning
    fresh = drop_mislabelled(deals)  # everything that ranks or counts plans
    if not deals:
        raise SystemExit("No deals data")
    history = load("price_history.json", [])
    meta = load("meta.json", {})
    policy, network = js_meta()
    parts = template_parts()

    by_provider: dict[str, list] = {}
    for d in deals:
        if d.get("provider"):
            by_provider.setdefault(d["provider"], []).append(d)

    # peers: cheapest other providers offering the same main service
    def main_type(ds):
        return "mobile" if all(d.get("serviceType") == "mobile" for d in ds) else "broadband"
    def cheapest_of_type(p, t):
        ds = [d for d in by_provider[p]
              if (d.get("serviceType") == "mobile") == (t == "mobile")]
        return min((first_year(d) for d in ds), default=float("inf"))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows, indexable = [], []
    for provider, ds in by_provider.items():
        t = main_type(ds)
        peers = sorted((p for p in by_provider if p != provider and main_type(by_provider[p]) == t),
                       key=lambda p: cheapest_of_type(p, t))[:4]
        slug, out, index_it, row = build_provider(parts, provider, ds, policy, network, history, meta, peers, today)
        (OUT_DIR / slug).mkdir(exist_ok=True)
        (OUT_DIR / slug / "index.html").write_text(out, encoding="utf-8")
        rows.append(row)
        if index_it:
            indexable.append(slug)

    for provider, c in CLOSED.items():
        if provider not in by_provider:
            slug, out = build_closed(parts, provider, c)
            (OUT_DIR / slug).mkdir(exist_ok=True)
            (OUT_DIR / slug / "index.html").write_text(out, encoding="utf-8")
            indexable.append(slug)

    (OUT_DIR / "index.html").write_text(build_index(parts, rows, today), encoding="utf-8")
    update_hub(rows)
    build_home(fresh, history, meta, rows, today)
    build_changes_page(parts, history, today)
    build_guides(parts, fresh, meta, today)
    update_tier_providers(fresh)
    build_hwc(fresh, meta, today)
    update_mobile_summary(fresh)
    update_tier_best(fresh)
    update_page_meta(fresh, today)
    update_sitemap(indexable, today)
    print(f"Built {len(rows)} provider pages ({len(indexable)} indexable) + providers index")


if __name__ == "__main__":
    main()
