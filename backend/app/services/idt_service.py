"""Calls IDT's real SciTools Plus API (OligoAnalyzer) directly, so results
match IDT's own tool exactly instead of approximating it with a different
library. Endpoints/fields verified against real, executed example code
(not guessed) — see PR discussion for sources.

Requires IDT_CLIENT_ID, IDT_CLIENT_SECRET, IDT_USERNAME, IDT_PASSWORD to be
set as environment variables (never hardcoded / committed).
"""
import base64
import os

import requests

TOKEN_URL = "https://www.idtdna.com/Identityserver/connect/token"
API_BASE = "https://www.idtdna.com/Restapi/v1/OligoAnalyzer"

DEFAULT_CONDITIONS = {
    "NaConc": 50,
    "MgConc": 8,
    "dNTPsConc": 1.4,
    "OligoConc": 0.2,
    "NucleotideType": "DNA",
}


def _get_token() -> str:
    client_id = os.environ["IDT_CLIENT_ID"]
    client_secret = os.environ["IDT_CLIENT_SECRET"]
    username = os.environ["IDT_USERNAME"]
    password = os.environ["IDT_PASSWORD"]

    auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    resp = requests.post(
        TOKEN_URL,
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "password",
            "scope": "test",
            "username": username,
            "password": password,
        },
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def _analyze(token: str, sequence: str) -> dict:
    resp = requests.post(
        f"{API_BASE}/Analyze",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"Sequence": sequence, **DEFAULT_CONDITIONS},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def _hairpin(token: str, sequence: str):
    resp = requests.post(
        f"{API_BASE}/Hairpin",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "Sequence": sequence,
            "NaConc": DEFAULT_CONDITIONS["NaConc"],
            "MgConc": DEFAULT_CONDITIONS["MgConc"],
            "FoldingTemp": 37,
            "NucleotideType": DEFAULT_CONDITIONS["NucleotideType"],
        },
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    return data[0] if data else None


def _self_dimer(token: str, sequence: str):
    resp = requests.post(
        f"{API_BASE}/SelfDimer",
        headers={"Authorization": f"Bearer {token}"},
        params={"primary": sequence},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    return data[0] if data else None


def _hetero_dimer(token: str, primary: str, secondary: str):
    resp = requests.post(
        f"{API_BASE}/HeteroDimer",
        headers={"Authorization": f"Bearer {token}"},
        params={"primary": primary, "secondary": secondary},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    return data[0] if data else None


def _build_primer_result(token: str, sequence: str) -> dict:
    analyze = _analyze(token, sequence)
    hairpin = _hairpin(token, sequence)
    self_dimer = _self_dimer(token, sequence)
    return {
        "sequence": sequence,
        "length": analyze.get("Length"),
        "gc_content": analyze.get("GCContent"),
        "tm": analyze.get("MeltTemp"),
        "hairpin_tm": hairpin.get("thermo") if hairpin else None,
        "hairpin_dg": hairpin.get("deltaG") if hairpin else None,
        "self_dimer_dg": self_dimer.get("DeltaG") if self_dimer else None,
        "self_dimer_bp": self_dimer.get("BasePairs") if self_dimer else None,
    }


def analyze_primer_pair(primer1: str, primer2: str) -> dict:
    token = _get_token()
    p1 = _build_primer_result(token, primer1)
    p2 = _build_primer_result(token, primer2)
    hetero = _hetero_dimer(token, primer1, primer2)
    return {
        "primer1": p1,
        "primer2": p2,
        "hetero_dimer_dg": hetero.get("DeltaG") if hetero else None,
        "hetero_dimer_bp": hetero.get("BasePairs") if hetero else None,
    }
