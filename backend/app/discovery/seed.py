"""Idempotent company seeding for the discovery database.

Ensures the local DB has rich, searchable B2B company profiles across target
industries while preserving any existing scraped/discovered rows.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .geo import canonical_city, canonical_state
from .normalize import normalize_name
from .store import Store, now

SEED_COMPANIES: list[dict[str, Any]] = [
    {
        "name": "MedCore Pharmaceuticals",
        "domain": "medcorepharma.in",
        "website": "https://medcorepharma.in",
        "city": "Mumbai",
        "state": "Maharashtra",
        "industry": "Pharmaceutical Manufacturing",
        "industry_key": "pharma",
        "employee_range": "201-500",
        "founded": 2004,
        "revenue": "INR 180-220 Cr",
        "facilities": 4,
        "description": "Formulations pharmaceutical manufacturer with four WHO-GMP production facilities supplying hospital chains and institutional distributors across western India.",
        "tags": "pharma formulations gmp erp batch-tracking inventory manufacturing",
        "signals": ["Expanding operations", "Multiple facilities", "Digital transformation"],
        "decision_makers": [
            {"id": "dm-medcore-1", "name": "Priya Nair", "title": "Chief Operating Officer", "department": "Operations", "seniority": "C-level", "note": "Led commissioning of the fourth plant."},
            {"id": "dm-medcore-2", "name": "Sandeep Rao", "title": "Head of IT", "department": "Technology", "seniority": "Head", "note": "Hiring for systems integration and ERP migration."},
        ],
    },
    {
        "name": "Aurobindo Lifecare Formulations",
        "domain": "aurobindolifecare.in",
        "website": "https://aurobindolifecare.in",
        "city": "Hyderabad",
        "state": "Telangana",
        "industry": "Pharmaceutical Manufacturing",
        "industry_key": "pharma",
        "employee_range": "201-500",
        "founded": 2009,
        "revenue": "INR 140-180 Cr",
        "facilities": 3,
        "description": "API and sterile injectables manufacturer serving domestic hospitals and regulated export markets with three manufacturing plants in Telangana.",
        "tags": "pharma api injectables export compliance erp quality",
        "signals": ["Export growth", "Plant automation", "Regulatory audit prep"],
        "decision_makers": [
            {"id": "dm-auro-1", "name": "Venkatesh Reddy", "title": "VP Manufacturing", "department": "Operations", "seniority": "VP", "note": "Oversees three formulation units."},
            {"id": "dm-auro-2", "name": "Ananya Sharma", "title": "IT Director", "department": "Technology", "seniority": "Director", "note": "Evaluating unified batch & inventory ERP."},
        ],
    },
    {
        "name": "Cadila BioHealth Labs",
        "domain": "cadilabiohealth.in",
        "website": "https://cadilabiohealth.in",
        "city": "Ahmedabad",
        "state": "Gujarat",
        "industry": "Pharmaceutical Manufacturing",
        "industry_key": "pharma",
        "employee_range": "51-200",
        "founded": 2013,
        "revenue": "INR 65-90 Cr",
        "facilities": 2,
        "description": "Mid-sized generic pharmaceutical and nutraceutical manufacturer operating two tablet and capsule plants in Gujarat.",
        "tags": "pharma generics nutraceuticals manufacturing gujarat erp",
        "signals": ["New packaging line", "Hiring QA/IT"],
        "decision_makers": [
            {"id": "dm-cadila-1", "name": "Harshvardhan Patel", "title": "Managing Director", "department": "Executive", "seniority": "C-level", "note": "Focused on plant digitization."},
        ],
    },
    {
        "name": "CiplaMed Specialty Drugs",
        "domain": "ciplamedspecialty.co.in",
        "website": "https://ciplamedspecialty.co.in",
        "city": "Pune",
        "state": "Maharashtra",
        "industry": "Pharmaceutical Manufacturing",
        "industry_key": "pharma",
        "employee_range": "101-250",
        "founded": 2011,
        "revenue": "INR 95-120 Cr",
        "facilities": 2,
        "description": "Specialty respiratory and oncology drug manufacturer with R&D and formulation units in Pune.",
        "tags": "pharma oncology respiratory r&d manufacturing pune",
        "signals": ["R&D expansion", "Multiple facilities"],
        "decision_makers": [
            {"id": "dm-cipla-1", "name": "Rohan Kulkarni", "title": "Head of Operations", "department": "Operations", "seniority": "Head", "note": "Driving supply chain visibility."},
        ],
    },
    {
        "name": "MetroDiag Precision Labs",
        "domain": "metrodiag.in",
        "website": "https://metrodiag.in",
        "city": "Mumbai",
        "state": "Maharashtra",
        "industry": "Diagnostics and Healthcare",
        "industry_key": "healthcare",
        "employee_range": "51-200",
        "founded": 2015,
        "revenue": "INR 45-70 Cr",
        "facilities": 6,
        "description": "NABL-accredited diagnostic pathology and molecular testing laboratory network serving hospitals and clinics across Mumbai and Navi Mumbai.",
        "tags": "diagnostics healthcare pathology nabl lab quality-management lims",
        "signals": ["Lab expansion", "NABL compliance", "Hospital partnerships"],
        "decision_makers": [
            {"id": "dm-metro-1", "name": "Dr. Kavita Deshmukh", "title": "Quality Head", "department": "Quality", "seniority": "Head", "note": "Modernizing NABL audit workflows."},
            {"id": "dm-metro-2", "name": "Nikhil Joshi", "title": "Director of Operations", "department": "Operations", "seniority": "Director", "note": "Managing 6 regional collection & processing labs."},
        ],
    },
    {
        "name": "Deccan Clinical Diagnostics",
        "domain": "deccandiagnostics.in",
        "website": "https://deccandiagnostics.in",
        "city": "Hyderabad",
        "state": "Telangana",
        "industry": "Diagnostics and Healthcare",
        "industry_key": "healthcare",
        "employee_range": "51-200",
        "founded": 2016,
        "revenue": "INR 35-55 Cr",
        "facilities": 4,
        "description": "Reference diagnostic laboratory specializing in genomics, histopathology, and automated clinical chemistry for multi-specialty hospitals.",
        "tags": "diagnostics healthcare genomics lab quality compliance hyderabad",
        "signals": ["New genomics wing", "Compliance pressure"],
        "decision_makers": [
            {"id": "dm-deccan-1", "name": "Dr. Arvind Krishnan", "title": "CEO", "department": "Executive", "seniority": "C-level", "note": "Scaling B2B hospital lab contracts."},
        ],
    },
    {
        "name": "Apex Precision Engineering",
        "domain": "apexprecision.in",
        "website": "https://apexprecision.in",
        "city": "Pune",
        "state": "Maharashtra",
        "industry": "Industrial Manufacturing",
        "industry_key": "manufacturing",
        "employee_range": "201-500",
        "founded": 2001,
        "revenue": "INR 160-210 Cr",
        "facilities": 3,
        "description": "CNC machined automotive and industrial powertrain components manufacturer supplying Tier-1 OEMs from Chakan and Pimpri-Chinchwad.",
        "tags": "industrial manufacturing automotive cnc production-planning scheduling oem",
        "signals": ["New production line", "Order backlog growth", "Legacy ERP"],
        "decision_makers": [
            {"id": "dm-apex-1", "name": "Vikramaditya Bhosale", "title": "Plant Head", "department": "Manufacturing", "seniority": "Head", "note": "Looking to cut changeover downtime."},
            {"id": "dm-apex-2", "name": "Meera Iyer", "title": "COO", "department": "Operations", "seniority": "C-level", "note": "Leading Industry 4.0 planning rollout."},
        ],
    },
    {
        "name": "Kaveri Industrial Automation",
        "domain": "kaveriindustrial.in",
        "website": "https://kaveriindustrial.in",
        "city": "Chennai",
        "state": "Tamil Nadu",
        "industry": "Industrial Manufacturing",
        "industry_key": "manufacturing",
        "employee_range": "201-500",
        "founded": 2006,
        "revenue": "INR 120-150 Cr",
        "facilities": 2,
        "description": "Heavy industrial valves, pumps, and assembly-line equipment manufacturer with two factories in Chennai's Ambattur industrial estate.",
        "tags": "industrial manufacturing valves pumps assembly production-planning chennai",
        "signals": ["Export orders up", "Hiring planners"],
        "decision_makers": [
            {"id": "dm-kaveri-1", "name": "Subramanian Natarajan", "title": "VP Operations", "department": "Operations", "seniority": "VP", "note": "Replacing spreadsheet production scheduling."},
        ],
    },
    {
        "name": "Vardhman Specialty Chemicals",
        "domain": "vardhmanchem.in",
        "website": "https://vardhmanchem.in",
        "city": "Vadodara",
        "state": "Gujarat",
        "industry": "Specialty Chemicals",
        "industry_key": "chemicals",
        "employee_range": "101-250",
        "founded": 2008,
        "revenue": "INR 110-140 Cr",
        "facilities": 2,
        "description": "Manufacturer of specialty polymers, agrochemical intermediates, and industrial coatings for domestic and European buyers.",
        "tags": "chemicals specialty polymers coatings batch manufacturing compliance",
        "signals": ["Plant upgrade", "Compliance reporting load", "Export growth"],
        "decision_makers": [
            {"id": "dm-vardh-1", "name": "Rajeshwar Shah", "title": "Director, Operations", "department": "Operations", "seniority": "Director", "note": "Seeking batch traceability and EHS reporting."},
        ],
    },
    {
        "name": "PriceLabs India",
        "domain": "pricelabs.co",
        "website": "https://pricelabs.co",
        "city": "Bengaluru",
        "state": "Karnataka",
        "industry": "Software and IT Services",
        "industry_key": "saas",
        "employee_range": "51-200",
        "founded": 2014,
        "revenue": "INR 80-120 Cr",
        "facilities": 1,
        "description": "B2B SaaS revenue management and dynamic pricing platform built by a distributed engineering and product team in Bengaluru.",
        "tags": "b2b saas software pricing analytics hr payroll bengaluru",
        "signals": ["Team growth", "Global hiring"],
        "decision_makers": [
            {"id": "dm-price-1", "name": "Richie Khandelwal", "title": "Co-Founder", "department": "Executive", "seniority": "C-level", "note": "Scaling engineering and customer success teams."},
        ],
    },
    {
        "name": "Oliv AI",
        "domain": "oliv.ai",
        "website": "https://oliv.ai",
        "city": "Bengaluru",
        "state": "Karnataka",
        "industry": "Software and IT Services",
        "industry_key": "saas",
        "employee_range": "51-200",
        "founded": 2021,
        "revenue": "INR 25-45 Cr",
        "facilities": 1,
        "description": "AI-native revenue intelligence and sales co-pilot SaaS platform serving enterprise GTM teams from Bengaluru.",
        "tags": "b2b saas ai sales-tech software bengaluru startup hr",
        "signals": ["Funding announced", "Hiring engineers"],
        "decision_makers": [
            {"id": "dm-oliv-1", "name": "Sidharth Ramachandran", "title": "Head of People", "department": "People", "seniority": "Head", "note": "Scaling onboarding and HR automation."},
        ],
    },
    {
        "name": "SellerApp",
        "domain": "sellerapp.com",
        "website": "https://www.sellerapp.com",
        "city": "Bengaluru",
        "state": "Karnataka",
        "industry": "Software and IT Services",
        "industry_key": "saas",
        "employee_range": "101-250",
        "founded": 2017,
        "revenue": "INR 50-80 Cr",
        "facilities": 1,
        "description": "E-commerce analytics and advertising automation SaaS platform helping D2C and enterprise brands optimize marketplace growth.",
        "tags": "b2b saas ecommerce analytics software bengaluru",
        "signals": ["New enterprise tier", "Team expansion"],
        "decision_makers": [
            {"id": "dm-seller-1", "name": "Brij Purohit", "title": "Co-Founder & CTO", "department": "Technology", "seniority": "C-level", "note": "Leading product and people ops expansion."},
        ],
    },
    {
        "name": "Awign Enterprise",
        "domain": "awign.com",
        "website": "https://www.awign.com",
        "city": "Bengaluru",
        "state": "Karnataka",
        "industry": "Software and IT Services",
        "industry_key": "saas",
        "employee_range": "201-500",
        "founded": 2016,
        "revenue": "INR 120-160 Cr",
        "facilities": 2,
        "description": "Enterprise work-fulfillment and gig-workforce SaaS platform managing distributed field operations across India.",
        "tags": "b2b saas workforce hr operations platform bengaluru",
        "signals": ["Enterprise expansion", "High-volume hiring"],
        "decision_makers": [
            {"id": "dm-awign-1", "name": "Annanya Sarthak", "title": "CEO", "department": "Executive", "seniority": "C-level", "note": "Focused on enterprise workflow automation."},
        ],
    },
    {
        "name": "Greytip Software (greytHR)",
        "domain": "greythr.com",
        "website": "https://www.greythr.com",
        "city": "Bengaluru",
        "state": "Karnataka",
        "industry": "Software and IT Services",
        "industry_key": "saas",
        "employee_range": "201-500",
        "founded": 1994,
        "revenue": "INR 100-140 Cr",
        "facilities": 1,
        "description": "Cloud HR and payroll SaaS platform serving over 20,000 Indian SMEs and mid-market enterprises.",
        "tags": "b2b saas hr payroll software bengaluru",
        "signals": ["Great Place to Work 2026", "Mid-market growth"],
        "decision_makers": [
            {"id": "dm-greyt-1", "name": "Girish Rowjee", "title": "Co-Founder & CEO", "department": "Executive", "seniority": "C-level", "note": "Expanding partner and GTM ecosystem."},
        ],
    },
]


def _humanize_domain(domain: str) -> str:
    if not domain:
        return "Unknown Company"
    base = domain.split(".")[0]
    base = re.sub(r"[-_]+", " ", base).strip()
    return base.title() if base else domain


def ensure_seed_companies(store: Store) -> int:
    """Upsert SEED_COMPANIES if the DB lacks rich named companies, and backfill blank names."""
    ts = now()
    inserted_or_updated = 0
    with store.tx() as c:
        for item in SEED_COMPANIES:
            existing = c.execute("SELECT id, name, industry FROM companies WHERE domain=?", (item["domain"],)).fetchone()
            fields = (
                item["name"],
                normalize_name(item["name"]),
                item["domain"],
                item["website"],
                item["city"],
                canonical_city(item["city"]).lower(),
                item["state"],
                canonical_state(item["state"]).lower(),
                "India",
                item["description"],
                "high",
                item["industry"],
                item["industry_key"],
                item["employee_range"],
                item["founded"],
                item["revenue"],
                item["facilities"],
                item["tags"],
                json.dumps(item["signals"]),
                json.dumps(item["decision_makers"]),
            )
            if existing:
                if not existing["name"] or not existing["industry"]:
                    c.execute(
                        """UPDATE companies SET
                             name=?, name_norm=?, domain=?, website=?, city=?, city_norm=?,
                             state=?, state_norm=?, country=?, description=?, confidence=?,
                             industry=?, industry_key=?, employee_range=?, founded=?, revenue=?,
                             facilities=?, tags=?, signals_json=?, decision_makers_json=?, updated_at=?
                           WHERE id=?""",
                        (*fields, ts, existing["id"]),
                    )
                    inserted_or_updated += 1
            else:
                c.execute(
                    """INSERT INTO companies(
                         name, name_norm, domain, website, city, city_norm,
                         state, state_norm, country, description, confidence,
                         industry, industry_key, employee_range, founded, revenue,
                         facilities, tags, signals_json, decision_makers_json,
                         created_at, updated_at
                       ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (*fields, ts, ts),
                )
                inserted_or_updated += 1

        # Give any remaining domain-only rows a readable fallback name so UI cards aren't blank
        blanks = c.execute("SELECT id, domain FROM companies WHERE (name IS NULL OR name='') AND domain != ''").fetchall()
        for row in blanks:
            pretty = _humanize_domain(row["domain"])
            c.execute(
                "UPDATE companies SET name=?, name_norm=?, updated_at=? WHERE id=?",
                (pretty, normalize_name(pretty), ts, row["id"]),
            )
    return inserted_or_updated
