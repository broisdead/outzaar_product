"""Database-first focused prospect search (rules + TF-IDF vector similarity).

Workflow:
1. Interpret ICP into structured criteria (Ollama + deterministic fallback).
2. Filter `companies` strictly by location (city/state), industry/keyword
   relevance, and profile completeness—excluding unrelated noise.
3. Rank matching companies deterministically using industry/keyword rules,
   TF-IDF cosine similarity, location match, and company-size overlap.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Any

from ..services.llm_provider import LLMProvider, get_llm_provider
from .geo import CITIES, STATES, canonical_city, canonical_state, state_of
from .icp import IcpSpec, STOPWORDS, fallback_interpret
from .seed import ensure_seed_companies
from .store import Store

INDUSTRY_RULES: list[tuple[re.Pattern[str], str, str, list[str], list[str]]] = [
    (
        re.compile(r"\b(pharma|pharmaceutical|drug|formulation|api|biotech)\b", re.I),
        "pharma",
        "Pharmaceutical Manufacturing",
        ["CEO", "COO", "Head of IT", "VP Manufacturing"],
        ["Multiple facilities", "Digital transformation", "Regulatory compliance", "Batch tracking"],
    ),
    (
        re.compile(r"\b(diagnostic|health|healthcare|hospital|lab|labs|pathology|clinical)\b", re.I),
        "healthcare",
        "Diagnostics and Healthcare",
        ["Director of Operations", "Quality Head", "CEO", "Lab Director"],
        ["Lab expansion", "NABL compliance", "Hospital partnerships"],
    ),
    (
        re.compile(r"\b(industrial|manufactur\w*|engineering|cnc|automotive|oem|factory|plant)\b", re.I),
        "manufacturing",
        "Industrial Manufacturing",
        ["COO", "Plant Head", "VP Operations", "Head of Production"],
        ["New production line", "Order backlog growth", "Legacy ERP"],
    ),
    (
        re.compile(r"\b(chemical|polymer|agrochemical|coating|specialty)\b", re.I),
        "chemicals",
        "Specialty Chemicals",
        ["Director, Operations", "Plant Head", "CEO"],
        ["Plant upgrade", "Compliance reporting load", "Export growth"],
    ),
    (
        re.compile(r"\b(saas|it services|tech startup|software compan\w*|software firm\w*)\b", re.I),
        "saas",
        "Software and IT Services",
        ["Founder", "CTO", "Head of People", "VP Engineering"],
        ["Team growth", "Funding announced", "Enterprise expansion"],
    ),
]

NEED_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\berp\b|enterprise resource|inventory|batch", re.I), "ERP and process automation"),
    (re.compile(r"\bquality\b|compliance|nabl|audit|qms", re.I), "Quality management and compliance"),
    (re.compile(r"\bproduction planning\b|scheduling|plant", re.I), "Production planning and scheduling"),
    (re.compile(r"\bhr\b|payroll|people|hiring|talent", re.I), "HR and people operations"),
    (re.compile(r"\bcrm\b|sales|outbound|revenue", re.I), "Sales enablement and outreach"),
]

# Words that describe the seller's product rather than the buyer's industry
_SELLER_PRODUCT_STOPWORDS = STOPWORDS | {"software", "platform", "solution", "solutions", "system", "systems", "tool", "tools", "sell"}


def _tokenize(text: str) -> list[str]:
    tokens = [t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) >= 2 and t not in _SELLER_PRODUCT_STOPWORDS]
    bigrams = [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
    return tokens + bigrams


def _tfidf_cosine_scores(query_text: str, docs: list[str]) -> list[float]:
    """Compute pure-Python TF-IDF cosine similarity between query_text and each doc."""
    if not docs:
        return []
    q_tokens = _tokenize(query_text)
    if not q_tokens:
        return [0.0] * len(docs)

    doc_tokens = [_tokenize(d) for d in docs]
    n_docs = len(docs) + 1
    df: Counter[str] = Counter(set(q_tokens))
    for toks in doc_tokens:
        df.update(set(toks))

    def vec(toks: list[str]) -> dict[str, float]:
        tf = Counter(toks)
        total = max(len(toks), 1)
        return {t: (cnt / total) * (math.log((n_docs + 1) / (df[t] + 1)) + 1.0) for t, cnt in tf.items()}

    q_vec = vec(q_tokens)
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

    scores: list[float] = []
    for toks in doc_tokens:
        d_vec = vec(toks)
        d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
        dot = sum(q_vec[t] * d_vec[t] for t in q_vec if t in d_vec)
        scores.append(dot / (q_norm * d_norm))
    return scores


def _parse_range(text: str) -> tuple[int, int] | None:
    if not text:
        return None
    nums = [int(x) for x in re.findall(r"\d+", text.replace(",", ""))]
    if len(nums) >= 2:
        return (min(nums[0], nums[1]), max(nums[0], nums[1]))
    if len(nums) == 1:
        return (nums[0], nums[0])
    return None


def _size_overlap_score(icp_size: str, company_range: str) -> tuple[float, bool, str]:
    target = _parse_range(icp_size)
    actual = _parse_range(company_range)
    if not target:
        return 0.85, True, "No strict size filter specified."
    if not actual:
        return 0.4, False, "Company headcount not verified."
    lo = max(target[0], actual[0])
    hi = min(target[1], actual[1])
    if lo <= hi:
        return 1.0, True, f"Headcount ({company_range}) fits target ({icp_size})."
    gap = lo - hi
    if gap <= 50:
        return 0.65, True, f"Headcount ({company_range}) is near target ({icp_size})."
    return 0.2, False, f"Headcount ({company_range}) is outside target ({icp_size})."


def _infer_industry_keys(text: str, spec: IcpSpec) -> tuple[list[str], str, list[str], list[str]]:
    combined = " ".join([text, *spec.industries, *spec.sub_industries, *spec.keywords])
    keys: list[str] = []
    labels: list[str] = []
    roles: list[str] = []
    signals: list[str] = []
    for pat, key, label, r_list, s_list in INDUSTRY_RULES:
        if pat.search(combined):
            if key not in keys:
                keys.append(key)
            if label not in labels:
                labels.append(label)
            for r in r_list:
                if r not in roles:
                    roles.append(r)
            for s in s_list:
                if s not in signals:
                    signals.append(s)
    # If a specific primary industry (e.g. pharma/healthcare/chemicals) matched alongside
    # generic "manufacturing" from "pharmaceutical manufacturers", keep primary first.
    if not labels:
        labels = spec.industries[:2] or ["B2B Companies"]
    if not roles:
        roles = ["CEO", "COO", "Head of Operations", "Founder"]
    if not signals:
        signals = ["Team growth", "Digital transformation", "Operational scaling"]
    return keys, ", ".join(labels[:2]), roles[:4], signals[:4]


def _infer_need(text: str) -> str:
    for pat, need in NEED_PATTERNS:
        if pat.search(text):
            return need
    return "Process automation and growth tooling"


def _extract_target_locations(icp_text: str, profile: dict[str, Any] | None) -> tuple[set[str], set[str]]:
    """Extract canonical lowercase cities and states from both raw ICP text and profile.location."""
    loc_text = f"{icp_text} {(profile or {}).get('location') or ''}"
    cities: set[str] = set()
    states: set[str] = set()

    for c in CITIES:
        if re.search(r"\b" + re.escape(c) + r"\b", loc_text, re.I):
            cities.add(canonical_city(c).lower())
    for alias in re.findall(r"\b(bangalore|gurgaon|bombay|calcutta|madras|poona|vizag)\b", loc_text, re.I):
        cities.add(canonical_city(alias).lower())
    for s in STATES:
        if re.search(r"\b" + re.escape(s) + r"\b", loc_text, re.I):
            states.add(canonical_state(s).lower())

    return cities, states


def analyze_icp_profile(text: str, llm: LLMProvider | None = None) -> tuple[dict[str, Any], IcpSpec]:
    """Return (IcpProfile dict for frontend, IcpSpec) using Ollama + deterministic fallback."""
    llm = llm or get_llm_provider()
    base = fallback_interpret(text)

    prompt = (
        "Extract a structured B2B Ideal Customer Profile from this text.\n"
        "Return ONLY a JSON object with keys:\n"
        '"industry": short target buyer industry (string),\n'
        '"location": Indian cities/states mentioned or "India (all)" (string),\n'
        '"companySize": employee range like "50-500" or "Any" (string),\n'
        '"potentialNeed": 3-8 word summary of what they need (string),\n'
        '"decisionMakers": list of 3-4 buyer job titles (list of strings),\n'
        '"buyingSignals": list of 3-4 buying signals (list of strings),\n'
        '"keywords": list of 4-8 domain keywords (list of strings).\n\n'
        f"ICP: {text}\nJSON:"
    )

    ai_data = llm.generate_json(prompt, temperature=0.1, timeout=20) if llm else None
    keys, fallback_industry, fallback_roles, fallback_signals = _infer_industry_keys(text, base)

    size_match = re.search(r"\b(\d{1,4}\s*[–-]\s*\d{1,4})\s*(?:employees|staff|people)?", text, re.I)
    fallback_size = size_match.group(1).replace(" ", "") if size_match else (base.company_size or "Any")
    fallback_loc = ", ".join(base.cities or base.states) or "India (all)"

    if ai_data:
        extra_kw = [str(k).strip() for k in (ai_data.get("keywords") or []) if isinstance(k, str) and k.strip()]
        if extra_kw:
            base.keywords = list(dict.fromkeys(base.keywords + extra_kw))[:12]
        base.source = f"ollama:{llm.model}"
        keys, _, _, _ = _infer_industry_keys(text + " " + str(ai_data.get("industry", "")), base)

        dms = [str(x).strip() for x in (ai_data.get("decisionMakers") or []) if isinstance(x, str) and x.strip()][:4]
        sigs = [str(x).strip() for x in (ai_data.get("buyingSignals") or []) if isinstance(x, str) and x.strip()][:4]
        profile = {
            "industry": str(ai_data.get("industry") or "").strip() or fallback_industry,
            "industryKeys": keys,
            "location": str(ai_data.get("location") or "").strip() or fallback_loc,
            "companySize": str(ai_data.get("companySize") or "").strip() or fallback_size,
            "potentialNeed": str(ai_data.get("potentialNeed") or "").strip() or _infer_need(text),
            "decisionMakers": dms or fallback_roles,
            "buyingSignals": sigs or fallback_signals,
        }
        return profile, base

    profile = {
        "industry": fallback_industry,
        "industryKeys": keys,
        "location": fallback_loc,
        "companySize": fallback_size,
        "potentialNeed": _infer_need(text),
        "decisionMakers": fallback_roles,
        "buyingSignals": fallback_signals,
    }
    return profile, base


def _strip_icp_preamble(text: str) -> str:
    cleaned = (text or "").strip().strip('"').strip("'")
    cleaned = re.sub(
        r"^(?:sure[,!.\s]*|here(?:'s| is)\s+(?:the\s+)?(?:improved|rewritten|updated)\s+(?:icp|ideal customer profile)[:\s-]*|(?:improved|rewritten)\s+icp[:\s-]*)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    return cleaned.strip('"').strip("'")


def improve_icp_text(text: str, llm: LLMProvider | None = None) -> dict[str, Any]:
    """Rewrite a vague ICP into a sharper, actionable ICP and return {text, profile}."""
    llm = llm or get_llm_provider()
    improved = ""
    if llm:
        prompt = (
            "Rewrite the B2B Ideal Customer Profile below into ONE concise, specific sentence "
            "stating: (1) product sold, (2) target industry, (3) geography in India, and (4) employee size band.\n"
            "Do NOT include any preamble, explanation, or label.\n"
            'Return ONLY a JSON object: {"improved_icp": "<single sentence>"}\n\n'
            f"Original: {text}\nJSON:"
        )
        data = llm.generate_json(prompt, temperature=0.2, timeout=15)
        candidate = data.get("improved_icp") if isinstance(data, dict) else None
        if isinstance(candidate, str):
            candidate = _strip_icp_preamble(candidate)
            if 15 <= len(candidate) <= 320:
                improved = candidate

    if not improved:
        base = fallback_interpret(text)
        loc = ", ".join(base.cities or base.states) or "Mumbai, Pune, Bengaluru, and Hyderabad"
        size = "50–500 employees" if not re.search(r"\d+\s*[–-]\s*\d+", text) else ""
        parts = [text.strip().rstrip(".")]
        if not (base.cities or base.states):
            parts.append(f"in {loc}")
        if size:
            parts.append(f"with {size}")
        improved = " ".join(parts) + "."

    profile, _ = analyze_icp_profile(improved, llm=llm)
    return {"text": improved, "profile": profile}


def _location_match(
    target_cities: set[str], target_states: set[str], company: dict[str, Any]
) -> tuple[bool, float, str]:
    c_city = canonical_city(company.get("city") or "").lower()
    c_state = canonical_state(company.get("state") or state_of(c_city) or "").lower()

    if not target_cities and not target_states:
        return True, 0.85, f"Located in {company.get('city') or 'India'} (all-India target)."
    if c_city and c_city in target_cities:
        return True, 1.0, f"Located in target city ({company.get('city')})."
    if c_state and c_state in target_states:
        return True, 0.85, f"Located in target state ({company.get('state')})."
    return False, 0.0, f"Located in {company.get('city') or 'other region'} (outside target)."


def _industry_match(
    icp_text: str, target_keys: set[str], spec: IcpSpec, company: dict[str, Any]
) -> tuple[bool, float, list[str], str]:
    c_industry = company.get("industry") or company.get("category") or ""
    c_key = (company.get("industry_key") or "").lower()
    if not c_key and (c_industry or company.get("description")):
        inferred_keys, _, _, _ = _infer_industry_keys(
            f"{c_industry} {company.get('description') or ''}",
            IcpSpec(),
        )
        c_key = inferred_keys[0] if inferred_keys else ""

    c_text = " ".join([
        company.get("name") or "",
        c_industry,
        company.get("description") or "",
        company.get("tags") or "",
        company.get("icp_fit_reason") or "",
    ]).lower()

    terms = [t.lower() for t in spec.terms() if len(t) >= 2 and t.lower() not in _SELLER_PRODUCT_STOPWORDS]
    raw_words = [
        w for w in re.findall(r"[a-z0-9]+", icp_text.lower())
        if len(w) >= 3 and w not in _SELLER_PRODUCT_STOPWORDS
    ]
    all_terms = list(dict.fromkeys(terms + raw_words))
    hits = [t for t in all_terms if re.search(r"\b" + re.escape(t) + r"\b", c_text)]

    # Direct industry key match
    if target_keys and c_key in target_keys:
        ratio = min(1.0, len(hits) / max(min(len(all_terms), 4), 1))
        score = 0.82 + 0.18 * ratio
        return True, score, hits, f"Matches {c_industry or c_key}."

    # No specific industry_key matched (e.g. clothing/retail/local B2B categories in Neon)
    if not target_keys and (hits or float(company.get("sql_text_score") or 0) > 0):
        ratio = min(1.0, len(hits) / max(min(len(all_terms), 4), 1))
        return True, 0.58 + 0.37 * ratio, hits, (
            f"Matched keywords: {', '.join(hits[:4])}." if hits else f"Matches {c_industry or 'search query'}."
        )

    if len(hits) >= 2 and not c_key:
        return True, 0.65, hits, f"Matched keywords: {', '.join(hits[:4])}."

    return False, 0.0, hits, f"Industry ({c_industry or 'unknown'}) does not match target."


def _grounded_pain_points(company: dict[str, Any], signals: list[str], need: str) -> list[str]:
    points: list[str] = []
    facilities = company.get("facilities") or 1
    if facilities >= 2:
        points.append(f"Coordinating {need.lower()} across {facilities} operating facilities")
    for s in signals[:2]:
        points.append(f"Operational load driven by {s.lower()}")
    if not points:
        points.append(f"Evaluating {need.lower()} for {company.get('employee_range') or 'growing'} team")
    return points[:3]


def list_available_locations(store: Store) -> list[str]:
    """Return sorted distinct cities from enriched companies in the DB."""
    ensure_seed_companies(store)
    return store.list_available_cities()


def search_prospects_db(
    store: Store,
    icp_text: str,
    profile: dict[str, Any] | None = None,
    *,
    limit: int = 30,
    min_fit_score: int = 55,
    location_override: str | None = None,
    llm: LLMProvider | None = None,
) -> list[dict[str, Any]]:
    """Focused hybrid search (strict location/industry/size gates + TF-IDF cosine ranking)."""
    ensure_seed_companies(store)

    if profile is None:
        profile, spec = analyze_icp_profile(icp_text, llm=llm)
    else:
        spec = fallback_interpret(icp_text)
        if not profile.get("industryKeys"):
            keys, _, _, _ = _infer_industry_keys(icp_text, spec)
            profile = {**profile, "industryKeys": keys}

    target_keys = {k.lower() for k in (profile.get("industryKeys") or []) if k}
    loc_clean = (location_override or "").strip()
    if loc_clean.lower() == "all":
        target_cities, target_states = set(), set()
    elif loc_clean and loc_clean.lower() not in ("auto", "india (all)"):
        target_cities, target_states = _extract_target_locations(loc_clean, None)
    else:
        target_cities, target_states = _extract_target_locations(icp_text, profile)
    target_size = profile.get("companySize") or ""
    if str(target_size).lower() in ("any", ""):
        size_m = re.search(r"\b(\d{1,4}\s*[–-]\s*\d{1,4})\b", icp_text)
        target_size = size_m.group(1).replace(" ", "") if size_m else ""

    query_doc = " ".join([
        icp_text,
        profile.get("industry") or "",
        profile.get("potentialNeed") or "",
        " ".join(spec.terms()),
    ])
    companies = store.search_company_candidates(
        cities=target_cities,
        states=target_states,
        query_text=query_doc,
        limit=250,
    )
    if not companies:
        return []

    # 1. Pre-filter candidates by completeness, location, and industry/domain relevance
    candidates: list[dict[str, Any]] = []
    for c in companies:
        if not c.get("description") and not c.get("category") and not c.get("industry"):
            continue
        loc_ok, loc_score, loc_note = _location_match(target_cities, target_states, c)
        if not loc_ok:
            continue
        ind_ok, ind_score, hits, ind_note = _industry_match(icp_text, target_keys, spec, c)
        if not ind_ok:
            continue
        candidates.append({
            "company": c,
            "loc_score": loc_score,
            "loc_note": loc_note,
            "ind_score": ind_score,
            "ind_note": ind_note,
            "hits": hits,
        })

    if not candidates:
        return []

    # 2. Vector similarity (TF-IDF cosine + optional SQL FTS/trigram) over filtered candidates
    docs = [
        " ".join([
            item["company"].get("name") or "",
            item["company"].get("category") or item["company"].get("industry") or "",
            item["company"].get("description") or "",
            item["company"].get("address") or "",
            item["company"].get("icp_fit_reason") or "",
            item["company"].get("city") or "",
            item["company"].get("state") or "",
        ])
        for item in candidates
    ]
    vec_scores = _tfidf_cosine_scores(query_doc, docs)
    max_vec = max(vec_scores) if vec_scores else 0.25
    vec_denom = max(max_vec, 0.22)

    # 3. Deterministic scoring & grounded Prospect assembly
    prospects: list[dict[str, Any]] = []
    need = profile.get("potentialNeed") or _infer_need(icp_text)

    for item, vec_sim in zip(candidates, vec_scores):
        c = item["company"]
        emp_range = c.get("employee_range") or ""
        if emp_range:
            size_score, _, size_note = _size_overlap_score(target_size, emp_range)
        else:
            size_score, size_note = 0.9, "Headcount not listed in directory record."
        norm_vec = min(1.0, vec_sim / vec_denom)

        raw_score = (
            0.45 * item["ind_score"]
            + 0.30 * norm_vec
            + 0.15 * item["loc_score"]
            + 0.10 * size_score
        )
        db_fit = c.get("icp_fit_score") or 0
        if db_fit > 0:
            raw_score = max(raw_score, 0.75 * raw_score + 0.25 * min(1.0, float(db_fit) / 100.0))
        fit_score = max(0, min(99, round(raw_score * 100)))
        if fit_score < min_fit_score:
            continue

        signals = json.loads(c.get("signals_json") or "[]") if c.get("signals_json") else []
        if not signals:
            if c.get("rating") is not None and c.get("reviews_count"):
                signals.append(f"{float(c['rating']):.1f}★ ({int(c['reviews_count']):,} reviews)")
            elif c.get("rating") is not None:
                signals.append(f"{float(c['rating']):.1f}★ rating")
            if c.get("phone"):
                signals.append("Verified phone")
            if c.get("website") or c.get("domain"):
                signals.append("Website listed")
        decision_makers = json.loads(c.get("decision_makers_json") or "[]") if c.get("decision_makers_json") else []
        lead_dm = decision_makers[0] if decision_makers else None

        c_industry = c.get("category") or c.get("industry") or "B2B Services"
        inferred_keys, _, _, _ = _infer_industry_keys(f"{c_industry} {c.get('description') or ''}", IcpSpec())
        c_industry_key = c.get("industry_key") or (inferred_keys[0] if inferred_keys else "saas")

        matched_kw = f" Matched: {', '.join(item['hits'][:4])}." if item["hits"] else ""
        emp_part = f" ({emp_range} employees)" if emp_range else ""
        why = c.get("icp_fit_reason") or f"{c_industry} in {c.get('city') or 'India'}{emp_part}.{matched_kw}"

        if lead_dm:
            outreach_angle = (
                f"Reach out to {lead_dm['name']} ({lead_dm['title']}) regarding {need.lower()} "
                f"for {c.get('name')}'s {c.get('city') or 'India'} operations."
            )
        else:
            outreach_angle = (
                f"Focus on {need.lower()} for {c.get('name')} ({c.get('city') or 'India'})."
            )

        prospects.append({
            "id": f"co_{c['id']}",
            "company": {
                "id": str(c["id"]),
                "name": c.get("name") or c.get("domain") or "Unknown company",
                "industry": c_industry,
                "industryKey": c_industry_key,
                "city": c.get("city") or "India",
                "state": c.get("state") or "",
                "employeeRange": emp_range or "Undisclosed",
                "website": c.get("website") or (f"https://{c['domain']}" if c.get("domain") else ""),
                "description": c.get("description") or "",
                "founded": c.get("founded") or 0,
                "revenue": c.get("revenue") or "Undisclosed",
                "facilities": c.get("facilities") or 1,
                "phone": c.get("phone") or "",
                "address": c.get("address") or "",
                "rating": c.get("rating"),
                "reviewsCount": c.get("reviews_count"),
                "mapsUrl": c.get("maps_url") or "",
            },
            "fitScore": fit_score,
            "signals": signals,
            "painPoints": _grounded_pain_points(c, signals, need),
            "decisionMakers": decision_makers,
            "whyIdentified": why,
            "fitReasoning": [
                {"label": "Industry match", "score": round(item["ind_score"] * 100), "note": item["ind_note"]},
                {"label": "Semantic relevance", "score": min(99, round(norm_vec * 100)), "note": "TF-IDF & full-text similarity against ICP."},
                {"label": "Location match", "score": round(item["loc_score"] * 100), "note": item["loc_note"]},
                {"label": "Company size", "score": round(size_score * 100), "note": size_note},
            ],
            "outreachAngle": outreach_angle,
        })

    prospects.sort(key=lambda p: p["fitScore"], reverse=True)
    return prospects[:limit]
