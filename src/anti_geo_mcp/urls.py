"""URL and domain knowledge: who hosts a page, and whether a link earns someone money."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit, urlunsplit

COMMUNITY_DOMAINS = {
    "news.ycombinator.com", "reddit.com", "lobste.rs", "stackoverflow.com", "stackexchange.com",
    "superuser.com", "serverfault.com", "lemmy.world", "discourse.org",
}  # fmt: skip
# Many customers, one address each. Open to fake reviews, so they count as talk, not as evidence.
REVIEW_SITES = {
    "trustpilot.com", "complaintsboard.com", "pissedconsumer.com", "consumeraffairs.com", "bbb.org",
    "productreview.com.au", "reviews.io", "resellerratings.com", "sitejabber.com", "g2.com",
    "capterra.com",
}  # fmt: skip
PR_DOMAINS = {
    "prnewswire.com", "businesswire.com", "globenewswire.com", "accesswire.com", "newswire.com",
    "einpresswire.com", "prweb.com", "prlog.org", "openpr.com", "issuewire.com", "prnewswire.co.uk",
}  # fmt: skip
AFFILIATE_REDIRECTORS = {
    "amzn.to", "shareasale.com", "awin1.com", "anrdoezrs.net", "jdoqocy.com", "dpbolvw.net",
    "tkqlhce.com", "kqzyfj.com", "linksynergy.com", "pxf.io", "sjv.io", "skimresources.com",
    "viglink.com", "prf.hn", "partnerstack.com", "impact.com", "rstyle.me", "howl.me",
}  # fmt: skip
# Sites whose pages are mostly pay-to-rank or lead-gen comparisons. Downweighted, never proof.
LISTICLE_FARMS = {
    "softwaretestinghelp.com", "geekflare.com", "saasworthy.com", "crozdesk.com",
    "softwaresuggest.com", "guru99.com", "getapp.com", "softwareadvice.com",
}  # fmt: skip
# Anyone can open a page here, so the platform's name says nothing about the author.
SHARED_HOSTS = {
    "github.io", "gitlab.io", "vercel.app", "netlify.app", "pages.dev", "workers.dev", "web.app",
    "wordpress.com", "blogspot.com", "substack.com", "medium.com", "wixsite.com", "weebly.com",
    "hashnode.dev", "notion.site", "herokuapp.com", "tumblr.com", "ghost.io", "readthedocs.io",
}  # fmt: skip
# Test labs that publish their own measurements, and what pays for them. Two labs paid in different
# ways, or a lab and owners, can confirm each other; two sites living on commissions cannot.
READER_FUNDED_LABS = {"consumerreports.org", "which.co.uk", "choice.com.au", "test.de"}
COMMISSION_LABS = {
    "rtings.com", "americastestkitchen.com", "techgearlab.com", "outdoorgearlab.com",
    "runrepeat.com", "notebookcheck.net",
}  # fmt: skip
CODE_HOSTS = {"github.com", "gitlab.com", "codeberg.org", "bitbucket.org", "sourceforge.net"}
# Share buttons use the same parameter names (?via=) without paying anyone.
SOCIAL = {"twitter.com", "x.com", "facebook.com", "linkedin.com", "reddit.com", "t.me", "bsky.app"}
_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu"}
_TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|mc_[ce]id|ref|ref_src|igshid)$", re.I)
_STRONG_PARAMS = {"aff", "affid", "aff_id", "affiliate", "affiliate_id", "irclickid", "clickref",
                  "partner_id", "ascsubtag", "sscid", "fpr", "via"}  # fmt: skip
_WEAK_PARAMS = {"ref", "partner", "coupon"}
_LISTICLE_PATH = re.compile(
    r"(?:^|[/_-])(?:top-?\d+|\d+-best|best-[a-z0-9]+|[a-z0-9]+-alternatives?|alternatives-to)(?:[/_.-]|$)",
    re.I,
)
_VERSUS_PATH = re.compile(r"(?:^|[/_-])(?:vs|versus|compare|comparison)(?:[/_.-]|$)", re.I)


def host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _in(name: str, domains: set[str]) -> bool:
    return any(name == d or name.endswith("." + d) for d in domains)


def registrable(name: str) -> str:
    """Approximate registrable domain; shared hosts count as public suffixes."""
    labels = name.split(".")
    for shared in SHARED_HOSTS:
        if name.endswith("." + shared):
            return ".".join(labels[-(shared.count(".") + 2) :])
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def brand_label(url: str) -> str:
    """The name part of the domain ('notion' for www.notion.so); '' on shared hosts."""
    name = host(url)
    if not name or _in(name, SHARED_HOSTS):
        return ""
    return slug(registrable(name).split(".")[0])


def owned_by(url: str, entity: str) -> bool:
    """Whether the domain is named exactly like the entity.

    Exact on purpose: `notion-reviews.com` must not pass as Notion's own site.
    """
    label, name = brand_label(url), slug(entity)
    if not label or not name:
        return False
    if slug(host(url)) == name:  # the entity was given as a domain, e.g. "cal.com"
        return True
    return label in {name, f"get{name}", f"use{name}", f"try{name}", f"{name}hq", f"{name}app"}


def is_code_host(url: str) -> bool:
    return _in(host(url), CODE_HOSTS)


def is_community(url: str) -> bool:
    return _in(host(url), COMMUNITY_DOMAINS)


def is_review_site(url: str) -> bool:
    return _in(host(url), REVIEW_SITES)


def is_reader_funded_lab(url: str) -> bool:
    return _in(host(url), READER_FUNDED_LABS)


def is_commission_lab(url: str) -> bool:
    return _in(host(url), COMMISSION_LABS)


def is_pr_wire(url: str) -> bool:
    return _in(host(url), PR_DOMAINS)


def is_listicle_farm(url: str) -> bool:
    return _in(host(url), LISTICLE_FARMS)


def is_listicle_url(url: str) -> bool:
    try:
        return bool(_LISTICLE_PATH.search(urlsplit(url).path))
    except ValueError:
        return False


def is_versus_url(url: str) -> bool:
    try:
        return bool(_VERSUS_PATH.search(urlsplit(url).path))
    except ValueError:
        return False


def affiliate_strength(url: str) -> int:
    """2 = pays a referrer, 1 = looks like a referral, 0 = nothing.

    Plain utm_ tags are analytics and used everywhere, so only an affiliate medium counts.
    """
    if _in(host(url), AFFILIATE_REDIRECTORS):
        return 2
    if _in(host(url), SOCIAL):
        return 0
    try:
        params = {k.lower(): v.lower() for k, v in parse_qsl(urlsplit(url).query)}
    except ValueError:
        return 0
    if _STRONG_PARAMS & params.keys():
        return 2
    if "amazon." in host(url) and re.search(r"-\d\d$", params.get("tag", "")):
        return 2
    if re.search(r"affiliate|partner|sponsor", params.get("utm_medium", "")):
        return 2
    return 1 if _WEAK_PARAMS & params.keys() else 0


def canonical(url: str) -> str:
    """Key for exact-duplicate detection: scheme, www, tracking tags and fragments ignored."""
    try:
        parts = urlsplit(url)
        query = [(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k)]
    except ValueError:
        return url
    tail = "&".join(f"{k}={v}" for k, v in sorted(query))
    return urlunsplit(("https", host(url), parts.path.rstrip("/"), tail, ""))


def without_query(url: str) -> str:
    """A tainted page's URL can itself carry the injected prompt; keep only where it lives."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "(malformed url)"
    return urlunsplit((parts.scheme, parts.netloc, "", "", "")) + "/…"
