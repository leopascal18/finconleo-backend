"""
Graham + Buffett Screener — Python Backend
Fetches live data from Financial Modeling Prep API
Deploy this on Render.com (free tier)
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import httpx
import os

app = FastAPI(title="FinConLeo Screener API")

# Allow requests from your Hostinger site
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Replace * with https://finconleo.com after testing
    allow_methods=["GET"],
    allow_headers=["*"],
)

# Put your FMP key in Render's environment variables (not here)
FMP_KEY = os.environ.get("FMP_API_KEY", "")
FMP_BASE = "https://financialmodelingprep.com/api/v3"


async def fmp_get(path: str) -> dict | list:
    """Fetch data from FMP API."""
    sep = "&" if "?" in path else "?"
    url = f"{FMP_BASE}{path}{sep}apikey={FMP_KEY}"
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(url)
        r.raise_for_status()
        return r.json()


@app.get("/")
async def root():
    return {"status": "FinConLeo Screener API is running"}


@app.get("/stock/{ticker}")
async def get_stock(ticker: str):
    """
    Returns all data needed for Graham + Buffett scoring for a given ticker.
    """
    sym = ticker.upper().strip()

    try:
        # Fetch all endpoints in parallel
        async with httpx.AsyncClient(timeout=15) as client:
            sep = f"?apikey={FMP_KEY}"
            amp = f"&apikey={FMP_KEY}"

            reqs = [
                client.get(f"{FMP_BASE}/profile/{sym}{sep}"),
                client.get(f"{FMP_BASE}/ratios-ttm/{sym}{sep}"),
                client.get(f"{FMP_BASE}/income-statement/{sym}{sep}&limit=5"),
                client.get(f"{FMP_BASE}/balance-sheet-statement/{sym}{sep}&limit=2"),
                client.get(f"{FMP_BASE}/cash-flow-statement/{sym}{sep}&limit=3"),
                client.get(f"{FMP_BASE}/key-metrics-ttm/{sym}{sep}"),
            ]

            import asyncio
            responses = await asyncio.gather(*reqs, return_exceptions=True)

        def safe_json(r, fallback=None):
            if isinstance(r, Exception):
                return fallback if fallback is not None else []
            try:
                return r.json()
            except Exception:
                return fallback if fallback is not None else []

        profile    = safe_json(responses[0], [])
        ratios     = safe_json(responses[1], [])
        income     = safe_json(responses[2], [])
        balance    = safe_json(responses[3], [])
        cashflow   = safe_json(responses[4], [])
        keymetrics = safe_json(responses[5], [])

        p  = profile[0]    if profile    else {}
        r  = ratios[0]     if ratios     else {}
        i0 = income[0]     if income     else {}
        i1 = income[1]     if len(income) > 1 else {}
        b0 = balance[0]    if balance    else {}
        cf = cashflow[0]   if cashflow   else {}
        km = keymetrics[0] if keymetrics else {}

        # EPS growth (year over year)
        eps_now  = i0.get("eps")
        eps_prev = i1.get("eps")
        eps_growth = None
        if eps_now is not None and eps_prev and eps_prev != 0:
            eps_growth = (eps_now - eps_prev) / abs(eps_prev)

        # NCAV per share
        current_assets = b0.get("totalCurrentAssets")
        total_liab     = b0.get("totalLiabilities")
        shares         = p.get("sharesOutstanding")
        ncav_per_share = None
        if current_assets and total_liab and shares:
            ncav_per_share = (current_assets - total_liab) / shares

        # FCF yield
        fcf  = cf.get("freeCashFlow")
        mcap = p.get("mktCap")
        fcf_yield = (fcf / mcap) if fcf and mcap else None

        # Graham Number
        eps  = eps_now or r.get("earningsPerShareTTM")
        bvps = km.get("bookValuePerShareTTM") or r.get("bookValuePerShareTTM")
        graham_number = None
        if eps and bvps and eps > 0 and bvps > 0:
            import math
            graham_number = math.sqrt(22.5 * eps * bvps)

        # Revenue + net income history (oldest first)
        rev_history = list(reversed([x.get("revenue") for x in income if x.get("revenue")]))
        ni_history  = list(reversed([x.get("netIncome") for x in income if x.get("netIncome")]))

        return {
            "ticker":           sym,
            "companyName":      p.get("companyName", sym),
            "sector":           p.get("sector", "—"),
            "industry":         p.get("industry", "—"),
            "exchange":         p.get("exchangeShortName", "—"),
            "country":          p.get("country", "—"),
            "price":            p.get("price"),
            "marketCap":        mcap,
            "pe":               r.get("peRatioTTM"),
            "pb":               r.get("priceToBookRatioTTM"),
            "eps":              eps,
            "bvps":             bvps,
            "grahamNumber":     graham_number,
            "currentRatio":     r.get("currentRatioTTM"),
            "debtToEquity":     r.get("debtEquityRatioTTM"),
            "roe":              r.get("returnOnEquityTTM"),
            "grossMargin":      r.get("grossProfitMarginTTM"),
            "operatingMargin":  r.get("operatingProfitMarginTTM"),
            "netMargin":        r.get("netProfitMarginTTM"),
            "dividendYield":    r.get("dividendYieldTTM"),
            "epsGrowth":        eps_growth,
            "freeCashFlowYield":fcf_yield,
            "ncavPerShare":     ncav_per_share,
            "revenueHistory":   rev_history,
            "netIncomeHistory": ni_history,
            "description":      p.get("description", ""),
            "image":            p.get("image", ""),
            "website":          p.get("website", ""),
        }

    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            raise HTTPException(status_code=404, detail=f"Ticker '{sym}' not found on FMP.")
        raise HTTPException(status_code=502, detail=f"FMP API error: {e.response.status_code}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
