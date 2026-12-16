#!/usr/bin/env python3
"""CMS NPPES NPI Registry v2.1 US Healthcare Provider Leads Scraper (Apify PPE Actor)."""
import asyncio
import json
import sys
from datetime import datetime, timezone
import httpx

API = "https://npiregistry.cms.hhs.gov/api/"


def pick_address(addresses: list, purpose: str) -> dict:
    for a in addresses or []:
        if str(a.get("address_purpose", "")).upper() == purpose.upper():
            return a
    return (addresses or [{}])[0]


def parse_provider(rec: dict) -> dict:
    basic = rec.get("basic") or {}
    addrs = rec.get("addresses") or []
    loc = pick_address(addrs, "LOCATION")
    mail = pick_address(addrs, "MAILING")
    taxonomies = rec.get("taxonomies") or []
    primary_tax = next((t for t in taxonomies if t.get("primary")), taxonomies[0] if taxonomies else {})
    endpoints = rec.get("endpoints") or []

    is_org = rec.get("enumeration_type") == "NPI-2"
    org_name = basic.get("organization_name")
    first = basic.get("first_name") or ""
    last = basic.get("last_name") or ""
    display_name = org_name if is_org and org_name else f"{first} {last}".strip()
    official = f"{basic.get('authorized_official_first_name') or ''} {basic.get('authorized_official_last_name') or ''}".strip()
    npi = str(rec.get("number") or "")

    return {
        "npi": npi,
        "entity_type": "organization" if is_org else "individual",
        "display_name": display_name,
        "organization_name": org_name,
        "first_name": first or None,
        "last_name": last or None,
        "credential": basic.get("credential"),
        "gender": basic.get("gender"),
        "status": basic.get("status"),
        "enumeration_date": basic.get("enumeration_date"),
        "last_updated": basic.get("last_updated"),
        "specialty": primary_tax.get("desc"),
        "taxonomy_code": primary_tax.get("code"),
        "taxonomy_state": primary_tax.get("state"),
        "taxonomy_license": primary_tax.get("license"),
        "taxonomy_primary": bool(primary_tax.get("primary")),
        "all_taxonomies": [t.get("desc") for t in taxonomies if t.get("desc")],
        "phone": loc.get("telephone_number") or mail.get("telephone_number"),
        "fax": loc.get("fax_number") or mail.get("fax_number"),
        "address_1": loc.get("address_1"),
        "address_2": loc.get("address_2"),
        "city": loc.get("city"),
        "state": loc.get("state"),
        "postal_code": loc.get("postal_code"),
        "country": loc.get("country_code"),
        "mailing_city": mail.get("city"),
        "mailing_state": mail.get("state"),
        "authorized_official_name": official or None,
        "authorized_official_title": basic.get("authorized_official_title_or_position"),
        "authorized_official_phone": basic.get("authorized_official_telephone_number"),
        "authorized_official_credential": basic.get("authorized_official_credential"),
        "endpoints": [
            {"type": e.get("endpointType"), "description": e.get("endpointTypeDescription"), "value": e.get("endpoint")}
            for e in endpoints
        ],
        "npi_record_url": f"https://npiregistry.cms.hhs.gov/provider-view/{npi}",
        "scraped_at": datetime.now(timezone.utc).isoformat(),
    }


async def run_scraper(inp: dict) -> list[dict]:
    specialty = str(inp.get("specialty") or "").strip()
    state = str(inp.get("state") or "").strip().upper()
    city = str(inp.get("city") or "").strip()
    postal = str(inp.get("postalCode") or "").strip()
    org_kw = str(inp.get("organizationName") or "").strip()
    ent = str(inp.get("entityType") or "all").lower()
    max_items = min(1200, int(inp.get("maxItems") or 100))

    out = []
    skip = 0
    page_size = min(200, max(50, max_items))

    async with httpx.AsyncClient(follow_redirects=True, timeout=30.0, headers={"User-Agent": "KaiSailNPILeads/1.0"}) as client:
        while len(out) < max_items and skip <= 1000:
            params = {"version": "2.1", "limit": page_size, "skip": skip}
            if specialty:
                params["taxonomy_description"] = specialty
            if state:
                params["state"] = state
            if city:
                params["city"] = city
            if postal:
                params["postal_code"] = postal
            if org_kw:
                params["organization_name"] = org_kw
            if ent == "individual":
                params["enumeration_type"] = "NPI-1"
            elif ent == "organization":
                params["enumeration_type"] = "NPI-2"

            r = await client.get(API, params=params)
            r.raise_for_status()
            data = r.json()
            recs = data.get("results") or []
            if not recs:
                break
            for rec in recs:
                out.append(parse_provider(rec))
                if len(out) >= max_items:
                    break
            if len(recs) < page_size:
                break
            skip += page_size

    return out[:max_items]


async def main():
    try:
        from apify import Actor
        async with Actor:
            inp = await Actor.get_input() or {}
            rows = await run_scraper(inp)
            for row in rows:
                await Actor.push_data(row)
                try:
                    cr = await Actor.charge(event_name="provider_lead_scraped", count=1)
                    if getattr(cr, "event_charge_limit_reached", False):
                        break
                except Exception:
                    pass
            Actor.log.info(f"Extracted {len(rows)} US healthcare NPI provider leads.")
    except ImportError:
        inp = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {"specialty": "Oncology", "state": "FL", "maxItems": 3}
        print(json.dumps(await run_scraper(inp), indent=2))


if __name__ == "__main__":
    asyncio.run(main())
