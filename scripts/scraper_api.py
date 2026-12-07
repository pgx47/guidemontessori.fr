#!/usr/bin/env python3
"""Rotation des clés ScraperAPI.

Un compte ScraperAPI a un quota mensuel de crédits. Dès qu'une clé répond
401/403/429 (quota épuisé, clé révoquée, trop de requêtes), on passe
automatiquement à la suivante.

Ordre de lecture des clés (les doublons sont ignorés) :
  1. SCRAPER_API_KEYS  : liste séparée par des virgules
  2. SCRAPER_API_KEY   : clé historique
  3. SCRAPER_API_KEY_2, _3, … _9

Usage :
    from scraper_api import get, ScraperExhausted

    r = get("structured/amazon/search", {"query": q, "country": "fr"})
"""
import os
import time

import requests

API = "https://api.scraperapi.com"
ROTATE_STATUS = (401, 403, 429)
# 5xx, timeouts et erreurs réseau sont souvent transitoires : on réessaie la
# même clé (backoff court) avant de passer à la suivante.
RETRY_ATTEMPTS = 3
BACKOFF = (1, 3)  # pause en secondes avant la 2e puis la 3e tentative

_exhausted: set[str] = set()


class ScraperExhausted(RuntimeError):
    """Plus aucune clé ScraperAPI disponible."""


def keys() -> list[str]:
    found: list[str] = []

    def add(value: str | None) -> None:
        for chunk in (value or "").split(","):
            key = chunk.strip()
            if key and key not in found:
                found.append(key)

    add(os.environ.get("SCRAPER_API_KEYS"))
    add(os.environ.get("SCRAPER_API_KEY"))
    for i in range(2, 10):
        add(os.environ.get(f"SCRAPER_API_KEY_{i}"))
    return found


def available() -> bool:
    return any(k not in _exhausted for k in keys())


def get(path: str = "", params: dict | None = None, timeout: int = 90):
    """GET ScraperAPI en essayant les clés à tour de rôle.

    `path` est relatif (`structured/amazon/search`), vide pour le proxy brut.
    Un 5xx, un timeout ou une erreur réseau déclenche jusqu'à RETRY_ATTEMPTS
    tentatives sur la même clé (backoff BACKOFF), puis on passe à la clé
    suivante. Un 401/403/429 épuise immédiatement la clé (quota).
    Lève ScraperExhausted quand toutes les clés sont épuisées, et la dernière
    erreur réseau si aucune requête n'a abouti.
    """
    candidates = [k for k in keys() if k not in _exhausted]
    if not candidates:
        raise ScraperExhausted("aucune clé ScraperAPI disponible")

    url = f"{API}/{path}" if path else API
    last_error: Exception | None = None

    for key in candidates:
        payload = dict(params or {})
        payload["api_key"] = key
        for attempt in range(RETRY_ATTEMPTS):
            try:
                response = requests.get(url, params=payload, timeout=timeout)
            except requests.RequestException as exc:  # réseau/timeout : on réessaie
                last_error = exc
            else:
                if response.status_code in ROTATE_STATUS:
                    _exhausted.add(key)
                    last_error = None
                    break  # clé suivante
                if 500 <= response.status_code < 600:
                    last_error = requests.HTTPError(
                        f"ScraperAPI a répondu {response.status_code}", response=response)
                else:
                    return response
            if attempt < RETRY_ATTEMPTS - 1:
                time.sleep(BACKOFF[min(attempt, len(BACKOFF) - 1)])

    if last_error is not None:
        raise last_error
    raise ScraperExhausted("crédits épuisés sur toutes les clés ScraperAPI")
