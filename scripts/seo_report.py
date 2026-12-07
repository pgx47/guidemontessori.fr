#!/usr/bin/env python3
"""Rapport SEO hebdomadaire à partir de l'API Search Console.

Réutilise le compte de service de ping_google.py (GOOGLE_SERVICE_ACCOUNT_JSON,
portée `webmasters`). La propriété est détectée automatiquement : on essaie
`sc-domain:guidemontessori.fr` puis `https://www.guidemontessori.fr/` via
`sitemaps.list`, et la première qui répond est retenue pour tout le rapport.

Le markdown est publié dans $GITHUB_STEP_SUMMARY et maintenu dans une unique
issue GitHub « 📊 Rapport SEO hebdomadaire » (mise à jour si elle existe).

Cas dégradés : permission refusée ou quota dépassé → message clair et sortie
non nulle (le workflow doit être rouge). « Aucune donnée sur la période » est
un succès avec message (site neuf). `--dry-run` construit le rapport à partir
de données factices, sans aucun appel réseau.
"""
import argparse
import json
import os
import sys
from datetime import date, timedelta
from urllib.parse import quote

import requests

SITE_CANDIDATES = ['sc-domain:guidemontessori.fr', 'https://www.guidemontessori.fr/']
API_BASE = 'https://www.googleapis.com/webmasters/v3'
ISSUE_TITLE = '📊 Rapport SEO hebdomadaire'
ISSUE_LABEL = 'seo'
ISSUE_LABEL_COLOR = '1d76db'
# GitHub refuse les corps d'issue trop longs : on tronque largement avant.
ISSUE_BODY_LIMIT = 60_000
TOP_QUERIES = 15
TOP_PAGES = 10
DROPPED_PAGES = 10

# Seuils « quick wins » calibrés pour un site jeune : lors du premier rapport
# (décembre 2026), 2 004 impressions et 5 clics sur 28 jours — aucune requête
# n'atteignait 50 impressions, la section était systématiquement vide. Ces
# seuils seront remontés vers les valeurs « site établi » (position 4-15,
# ≥ 50 impressions) quand le trafic aura grossi.
QUICK_WINS_POSITION_RANGE = (4, 20)
QUICK_WINS_MIN_IMPRESSIONS = 10
# Requêtes sans clic et opportunités : mêmes planchers que les quick wins,
# pour d'autres signaux (décalage d'intention, proximité de la page 1).
ZERO_CLICK_MIN_IMPRESSIONS = 10
ZERO_CLICK_LIMIT = 15
OPPORTUNITY_POSITION_RANGE = (11, 30)
OPPORTUNITY_MIN_IMPRESSIONS = 10
OPPORTUNITY_LIMIT = 15

# Sitemaps actifs du site (sitemap Astro servi par Cloudflare Pages) : jamais
# supprimables via --delete-sitemap, même par erreur de copier-coller.
SITEMAP_WHITELIST = (
    'https://www.guidemontessori.fr/sitemap-index.xml',
    'https://www.guidemontessori.fr/sitemap-0.xml',
)


# ---------------------------------------------------------------------------
# Calculs (fonctions pures, testées dans scripts/tests/test_seo_report.py)
# ---------------------------------------------------------------------------

def totals(rows):
    """Totaux pondérés d'une liste de lignes searchanalytics."""
    clicks = sum(row.get('clicks', 0) for row in rows)
    impressions = sum(row.get('impressions', 0) for row in rows)
    return {
        'clicks': clicks,
        'impressions': impressions,
        'ctr': (clicks / impressions) if impressions else 0.0,
        'position': (
            sum(row.get('position', 0) * row.get('impressions', 0) for row in rows) / impressions
            if impressions else 0.0
        ),
    }


def variation(current, previous):
    """(delta, pct) entre deux périodes ; pct vaut None si previous == 0."""
    delta = current - previous
    pct = (delta / previous * 100) if previous else None
    return delta, pct


def fmt_pct(pct):
    return '—' if pct is None else f'{pct:+.1f} %'


def fmt_number(value):
    return f'{value:,.0f}'.replace(',', ' ')


def fmt_position(value):
    return f'{value:.1f}'


def esc(text):
    """Échappe les pipes pour un tableau markdown."""
    return str(text).replace('|', '\\|')


def quick_wins(rows, min_impressions=QUICK_WINS_MIN_IMPRESSIONS,
               position_range=QUICK_WINS_POSITION_RANGE):
    """Requêtes proches de la première page (seuils du site jeune : 4-20, ≥ 10)."""
    low, high = position_range
    selected = [
        row for row in rows
        if row.get('impressions', 0) >= min_impressions
        and low <= row.get('position', 0) <= high
    ]
    selected.sort(key=lambda row: (-row.get('impressions', 0), row.get('position', 0)))
    return selected[:TOP_QUERIES]


def zero_click_queries(rows, min_impressions=ZERO_CLICK_MIN_IMPRESSIONS,
                       limit=ZERO_CLICK_LIMIT):
    """Requêtes vues mais jamais cliquées : décalage d'intention probable.

    Le contenu existe et Google l'expose, mais il ne répond pas à la requête
    ou ce n'est pas la bonne page qui sort — le signal à traiter chaque
    semaine sur un site neuf.
    """
    selected = [
        row for row in rows
        if row.get('clicks', 0) == 0 and row.get('impressions', 0) >= min_impressions
    ]
    selected.sort(key=lambda row: -row.get('impressions', 0))
    return selected[:limit]


def opportunities(rows, excluded=(), position_range=OPPORTUNITY_POSITION_RANGE,
                  min_impressions=OPPORTUNITY_MIN_IMPRESSIONS, limit=OPPORTUNITY_LIMIT):
    """Requêtes en positions 11-30 avec assez de volume pour entrer en page 1.

    `excluded` : noms de requêtes déjà listées dans « Requêtes sans clic » —
    une requête ne doit apparaître que dans une seule section, et le signal
    prioritaire (aucun clic) prime sur la position.
    """
    low, high = position_range
    selected = [
        row for row in rows
        if row['keys'][0] not in excluded
        and row.get('impressions', 0) >= min_impressions
        and low <= row.get('position', 0) <= high
    ]
    selected.sort(key=lambda row: -row.get('impressions', 0))
    return selected[:limit]


def sitemap_delete_rejection(url, whitelist=SITEMAP_WHITELIST):
    """Raison de refus (str) si `url` est un sitemap actif du site, sinon None."""
    normalized = {candidate.rstrip('/') for candidate in whitelist}
    if url.rstrip('/') in normalized:
        return (f'Refus : {url} fait partie du sitemap courant du site '
                '(sitemap Astro actif, géré par le déploiement).')
    return None


def run_delete_sitemap(session, token, site, url):
    """Supprime un sitemap via l'API GSC ; code non nul en cas d'échec."""
    rejection = sitemap_delete_rejection(url)
    if rejection:
        print(f'::error::{rejection}')
        return 1
    try:
        gsc_request(session, token, 'DELETE', f'sitemaps/{quote(url, safe="")}', site)
    except GscError as error:
        print(f'::error::Suppression du sitemap impossible : {error}')
        return 1
    print(f'Sitemap supprimé : {url}')
    return 0


def dropped_pages(current_rows, previous_rows, limit=DROPPED_PAGES):
    """Pages dont les clics baissent le plus entre les deux périodes."""
    prev_by_page = {row['keys'][0]: row.get('clicks', 0) for row in previous_rows}
    drops = []
    for row in current_rows:
        page = row['keys'][0]
        delta = row.get('clicks', 0) - prev_by_page.get(page, 0)
        if delta < 0:
            drops.append({'page': page, 'current': row.get('clicks', 0),
                          'previous': prev_by_page.get(page, 0), 'delta': delta,
                          'position': row.get('position', 0)})
    # Pages qui ont totalement disparu de la période courante mais pas d'avant.
    current_pages = {row['keys'][0] for row in current_rows}
    for page, clicks in prev_by_page.items():
        if page not in current_pages and clicks > 0:
            drops.append({'page': page, 'current': 0, 'previous': clicks,
                          'delta': -clicks, 'position': None})
    drops.sort(key=lambda item: item['delta'])
    return drops[:limit]


# ---------------------------------------------------------------------------
# Formatage markdown
# ---------------------------------------------------------------------------

def overview_section(current, previous):
    lines = [
        '| Métrique | 28 derniers jours | 28 précédents | Variation |',
        '| --- | ---: | ---: | --- |',
    ]
    for label, key, fmt in [
        ('Clics', 'clicks', fmt_number),
        ('Impressions', 'impressions', fmt_number),
        ('CTR', 'ctr', lambda v: f'{v * 100:.2f} %'),
        ('Position moyenne', 'position', fmt_position),
    ]:
        delta, pct = variation(current[key], previous[key])
        arrow = ''
        if key == 'position' and abs(delta) >= 0.05:
            arrow = ' (mieux 👍)' if delta < 0 else ' (moins bien 👎)'
        lines.append(
            f'| {label} | {fmt(current[key])} | {fmt(previous[key])} '
            f'| {delta:+,.0f} ({fmt_pct(pct)}){arrow} |'.replace(',', ' ')
        )
    lines.append('')
    lines.append('_Position : une variation négative est une amélioration._')
    return '\n'.join(lines)


def queries_section(rows):
    if not rows:
        return '_Aucune requête sur la période._'
    lines = [
        '| Requête | Clics | Impressions | CTR | Position |',
        '| --- | ---: | ---: | ---: | ---: |',
    ]
    for row in rows:
        query = row['keys'][0]
        lines.append(
            f"| {esc(query)} | {fmt_number(row.get('clicks', 0))} "
            f"| {fmt_number(row.get('impressions', 0))} "
            f"| {row.get('ctr', 0) * 100:.2f} % | {fmt_position(row.get('position', 0))} |"
        )
    return '\n'.join(lines)


def pages_section(rows, with_ctr=False):
    if not rows:
        return '_Aucune page sur la période._'
    header = '| URL | Clics | Impressions | Position |'
    if with_ctr:
        header = '| URL | Clics | Impressions | CTR | Position |'
    lines = [header, '| --- | ---: | ---: | ---: | ---: |' if with_ctr
             else '| --- | ---: | ---: | ---: |']
    for row in rows:
        url = row['keys'][0]
        cells = [
            esc(url), fmt_number(row.get('clicks', 0)),
            fmt_number(row.get('impressions', 0)),
        ]
        if with_ctr:
            cells.append(f"{row.get('ctr', 0) * 100:.2f} %")
        cells.append(fmt_position(row.get('position', 0)))
        lines.append('| ' + ' | '.join(cells) + ' |')
    return '\n'.join(lines)


def dropped_section(drops):
    if not drops:
        return '_Aucune baisse de clics sur les pages suivies._'
    lines = [
        '| Page | Clics (28 j) | Clics (28 j préc.) | Variation |',
        '| --- | ---: | ---: | ---: |',
    ]
    for item in drops:
        lines.append(
            f"| {esc(item['page'])} | {fmt_number(item['current'])} "
            f"| {fmt_number(item['previous'])} | {item['delta']:+,.0f} |".replace(',', ' ')
        )
    return '\n'.join(lines)


def sitemaps_section(items):
    if not items:
        return '_Aucun sitemap déclaré._'
    lines = [
        '| Sitemap | Dernière lecture | Erreurs | Avertissements |',
        '| --- | --- | ---: | ---: |',
    ]
    for item in items:
        lines.append(
            f"| {esc(item.get('path', '?'))} | {esc(item.get('lastDownloaded', '—'))} "
            f"| {item.get('errors', 0)} | {item.get('warnings', 0)} |"
        )
    return '\n'.join(lines)


def build_report(data):
    """Assemble le markdown complet. `data` = dictionnaire de sections."""
    low, high = QUICK_WINS_POSITION_RANGE
    parts = [
        f'# 📊 Rapport SEO hebdomadaire — {data["site_label"]}',
        '',
        f'_Période : {data["current_range"]} vs {data["previous_range"]}._',
        '',
        '## Vue d\u2019ensemble',
        '',
        data['overview'],
        '',
        f'## Top {TOP_QUERIES} requêtes',
        '',
        data['queries'],
        '',
        f'## Top {TOP_PAGES} pages',
        '',
        data['pages'],
        '',
        '## 📉 Pages décrochées',
        '',
        data['dropped'],
        '',
        f'## 🎯 Quick wins (position {low}-{high}, '
        f'≥ {QUICK_WINS_MIN_IMPRESSIONS} impressions)',
        '',
        data['wins'],
        '',
        f'## 🔍 Requêtes sans clic (≥ {ZERO_CLICK_MIN_IMPRESSIONS} impressions, 0 clic)',
        '',
        data['zero_clicks'],
        '',
        '_Décalage d\u2019intention : le contenu existe et est exposé, mais il ne '
        'répond pas à la requête (ou ce n\u2019est pas la bonne page qui sort)._',
        '',
        f'## 🧭 Opportunités (position {OPPORTUNITY_POSITION_RANGE[0]}-'
        f'{OPPORTUNITY_POSITION_RANGE[1]}, '
        f'≥ {OPPORTUNITY_MIN_IMPRESSIONS} impressions)',
        '',
        data['opportunities'],
        '',
        '_Zone où un contenu dédié ou un meilleur maillage peut faire entrer la '
        'requête en page 1. Les requêtes déjà listées dans « Requêtes sans clic » '
        'n\u2019apparaissent pas ici._',
        '',
        '## 🗺️ Sitemaps',
        '',
        data['sitemaps'],
        '',
    ]
    return '\n'.join(parts)


# ---------------------------------------------------------------------------
# API Search Console
# ---------------------------------------------------------------------------

def gsc_request(session, token, method, path, site, body=None):
    """Appel Search Console ; lève GscError avec un message clair."""
    url = f'{API_BASE}/sites/{quote(site, safe="")}/{path}'
    try:
        response = session.request(
            method, url, json=body, timeout=30,
            headers={'Authorization': f'Bearer {token}'},
        )
    except requests.RequestException as error:
        raise GscError(f'Reseau : requête Search Console impossible ({type(error).__name__}).')
    if response.status_code in (200, 204):
        try:
            return response.json()
        except ValueError:
            return {}
    if response.status_code == 403:
        raise GscError(
            'Permission refusée (HTTP 403) : le compte de service n\u2019a pas accès '
            f'à la propriété « {site} ». L\u2019ajouter comme utilisateur dans Search Console.'
        )
    if response.status_code == 429:
        raise GscError(
            'Quota Search Console dépassé (HTTP 429) : réessayer plus tard ou '
            'réduire la fréquence du rapport.'
        )
    if response.status_code == 401:
        raise GscError(
            'Authentification refusée (HTTP 401) : le jeton du compte de service '
            'est invalide ou expiré.'
        )
    raise GscError(f'Erreur Search Console (HTTP {response.status_code}).')


class GscError(Exception):
    pass


def detect_property(session, token):
    """Retient la première propriété qui répond (sitemaps.list)."""
    denied = []
    for site in SITE_CANDIDATES:
        try:
            gsc_request(session, token, 'GET', 'sitemaps', site)
            print(f'Propriété Search Console retenue : {site}')
            return site
        except GscError as error:
            message = str(error)
            denied.append(f'{site} → {message}')
            if '403' in message:
                continue
    raise GscError('Aucune propriété Search Console accessible :\n  ' + '\n  '.join(denied))


def fetch_analytics(session, token, site, start, end, dimensions):
    body = {
        'startDate': start.isoformat(),
        'endDate': end.isoformat(),
        'dimensions': dimensions,
        'rowLimit': 5000,
    }
    payload = gsc_request(session, token, 'POST', 'searchAnalytics/query', site, body)
    return payload.get('rows', [])


def fetch_sitemaps(session, token, site):
    payload = gsc_request(session, token, 'GET', 'sitemaps', site)
    return payload.get('sitemap', [])


# ---------------------------------------------------------------------------
# Publication : step summary + issue GitHub
# ---------------------------------------------------------------------------

def write_step_summary(markdown):
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if not path:
        print('$GITHUB_STEP_SUMMARY absent : rapport affiché ci-dessous.\n')
        print(markdown)
        return
    with open(path, 'a', encoding='utf-8') as handle:
        handle.write(markdown + '\n')
    print('Rapport ajouté au résumé du job (GITHUB_STEP_SUMMARY).')


def github_request(method, url, token, body=None, ok=(200, 201, 204)):
    headers = {
        'Authorization': f'Bearer {token}',
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
    }
    response = requests.request(method, url, json=body, headers=headers, timeout=30)
    if response.status_code not in ok:
        raise RuntimeError(f'GitHub API {method} {url} → HTTP {response.status_code}')
    return response


def ensure_label(base, repo, token):
    url = f'{base}/repos/{repo}/labels/{ISSUE_LABEL}'
    response = requests.get(url, headers={'Authorization': f'Bearer {token}',
                                          'Accept': 'application/vnd.github+json'}, timeout=30)
    if response.status_code == 200:
        return
    try:
        github_request('POST', f'{base}/repos/{repo}/labels', token,
                       body={'name': ISSUE_LABEL, 'color': ISSUE_LABEL_COLOR,
                             'description': 'Suivi SEO du site'})
        print(f'Label « {ISSUE_LABEL} » créé.')
    except RuntimeError as error:
        print(f'::warning::Label « {ISSUE_LABEL} » non créé : {error}')


def find_issue(base, repo, token):
    url = f'{base}/repos/{repo}/issues'
    page = 1
    while True:
        response = requests.get(
            url, params={'state': 'all', 'per_page': 100, 'page': page},
            headers={'Authorization': f'Bearer {token}',
                     'Accept': 'application/vnd.github+json'}, timeout=30,
        )
        if response.status_code != 200:
            raise RuntimeError(f'GitHub API list issues → HTTP {response.status_code}')
        issues = response.json()
        if not issues:
            return None
        for issue in issues:
            if issue.get('title') == ISSUE_TITLE and 'pull_request' not in issue:
                return issue
        page += 1


def publish_issue(markdown, token):
    base = os.environ.get('GITHUB_API_URL', 'https://api.github.com').rstrip('/')
    repo = os.environ.get('GITHUB_REPOSITORY')
    if not repo:
        raise RuntimeError('GITHUB_REPOSITORY absent : impossible de publier l\u2019issue.')
    ensure_label(base, repo, token)
    body = markdown[:ISSUE_BODY_LIMIT]
    existing = find_issue(base, repo, token)
    if existing:
        github_request('PATCH', f'{base}/repos/{repo}/issues/{existing["number"]}', token,
                       body={'title': ISSUE_TITLE, 'body': body, 'state': 'open',
                             'labels': [ISSUE_LABEL]})
        print(f'Issue mise à jour : {existing["html_url"]}')
    else:
        created = github_request('POST', f'{base}/repos/{repo}/issues', token,
                                 body={'title': ISSUE_TITLE, 'body': body,
                                       'labels': [ISSUE_LABEL]}).json()
        print(f'Issue créée : {created.get("html_url")}')


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def get_token():
    credentials_json = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON')
    if not credentials_json:
        # Contrairement à ping_google.py (warning et succès), un rapport absent
        # doit rendre le workflow rouge : pas de rapport silencieusement manquant.
        print('::error::GOOGLE_SERVICE_ACCOUNT_JSON absent : rapport SEO impossible. '
              'Ajouter le secret du compte de service Search Console.')
        return None
    try:
        from google.oauth2 import service_account
        from google.auth.transport.requests import Request
        credentials = service_account.Credentials.from_service_account_info(
            json.loads(credentials_json), scopes=['https://www.googleapis.com/auth/webmasters'])
        credentials.refresh(Request())
        if not credentials.token:
            raise RuntimeError('jeton non obtenu')
        return credentials.token
    except Exception as error:
        # Ne jamais imprimer les identifiants ni le jeton dans les logs publics.
        print(f'::error::Impossible de s\u2019authentifier auprès de Search Console '
              f'({type(error).__name__}). Vérifier GOOGLE_SERVICE_ACCOUNT_JSON.')
        return None


def collect_data(token, site):
    session = requests.Session()
    today = date.today()
    end = today - timedelta(days=1)
    start = today - timedelta(days=28)
    prev_start = start - timedelta(days=28)
    prev_end = start - timedelta(days=1)

    current_range = f'{start.isoformat()} → {end.isoformat()}'
    previous_range = f'{prev_start.isoformat()} → {prev_end.isoformat()}'

    current_queries = fetch_analytics(session, token, site, start, end, ['query'])
    previous_queries = fetch_analytics(session, token, site, prev_start, prev_end, ['query'])
    current_pages = fetch_analytics(session, token, site, start, end, ['page'])
    previous_pages = fetch_analytics(session, token, site, prev_start, prev_end, ['page'])

    zero_click_rows = zero_click_queries(current_queries)
    # Une requête sans clic n'apparaît jamais aussi dans « Opportunités » :
    # le signal « 0 clic » prime sur la position.
    zero_click_names = {row['keys'][0] for row in zero_click_rows}

    return {
        'site_label': site.removeprefix('sc-domain:'),
        'current_range': current_range,
        'previous_range': previous_range,
        'overview': overview_section(totals(current_queries), totals(previous_queries)),
        'queries': queries_section(current_queries[:TOP_QUERIES]),
        'pages': pages_section(current_pages[:TOP_PAGES], with_ctr=True),
        'dropped': dropped_section(dropped_pages(current_pages, previous_pages)),
        'wins': queries_section(quick_wins(current_queries)),
        'zero_clicks': queries_section(zero_click_rows),
        'opportunities': queries_section(
            opportunities(current_queries, excluded=zero_click_names)),
        'sitemaps': sitemaps_section(fetch_sitemaps(session, token, site)),
        'row_count': len(current_queries) + len(current_pages),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='Rapport SEO hebdomadaire Search Console.')
    parser.add_argument('--dry-run', action='store_true',
                        help='construit le rapport à partir de données factices, sans réseau')
    parser.add_argument('--delete-sitemap', metavar='URL', default=None,
                        help='supprime ce sitemap de Search Console (action ponctuelle '
                             'manuelle, jamais dans le run planifié) puis termine')
    args = parser.parse_args(argv)

    if args.dry_run:
        data = fake_data()
        print(build_report(data))
        return 0

    token = get_token()
    if token is None:
        return 1

    session = requests.Session()
    try:
        site = detect_property(session, token)
        if args.delete_sitemap:
            return run_delete_sitemap(session, token, site, args.delete_sitemap)
        data = collect_data(token, site)
    except GscError as error:
        print(f'::error::{error}')
        return 1

    if data['row_count'] == 0:
        print('Aucune donnée sur la période (site neuf ou pas encore indexé) : '
              'rapport vide, succès.')
        empty = build_report({**data,
                              'overview': '_Aucune donnée sur la période._',
                              'queries': '', 'pages': '', 'dropped': '',
                              'wins': '', 'zero_clicks': '', 'opportunities': '',
                              'sitemaps': ''})
        write_step_summary(empty)
        return 0

    report = build_report(data)
    write_step_summary(report)

    gh_token = os.environ.get('GITHUB_TOKEN')
    if not gh_token:
        print('::error::GITHUB_TOKEN absent : publication de l\u2019issue impossible.')
        return 1
    try:
        publish_issue(report, gh_token)
    except RuntimeError as error:
        print(f'::error::Publication de l\u2019issue impossible : {error}')
        return 1
    return 0


def fake_data():
    """Données factices pour --dry-run : aucun appel réseau."""
    current_queries = [
        {'keys': [f'requête exemple {i}'], 'clicks': 120 - i * 7, 'impressions': 2000 - i * 90,
         'ctr': 0.06 - i * 0.002, 'position': 3.5 + i * 0.6}
        for i in range(12)
    ]
    current_queries.append({'keys': ['montessori|guide'], 'clicks': 18,
                            'impressions': 420, 'ctr': 0.043, 'position': 7.8})
    # Signaux type « site neuf » (issus du premier vrai rapport) : sans clic,
    # positions 11-30, faible volume — chacun atterrit dans la bonne section.
    current_queries.append({'keys': ['amenagement creche montessori'],
                            'clicks': 0, 'impressions': 21, 'position': 14.5})
    current_queries.append({'keys': ['age lit cabane'],
                            'clicks': 0, 'impressions': 11, 'position': 22.0})
    current_queries.append({'keys': ['activite montessori 2 ans'],
                            'clicks': 2, 'impressions': 45, 'position': 18.3})
    current_queries.append({'keys': ['bloc de base archet montessori'],
                            'clicks': 1, 'impressions': 12, 'position': 31.0})
    current_queries.append({'keys': ['tapis de travail montessori'],
                            'clicks': 0, 'impressions': 9, 'position': 13.0})
    previous_queries = [
        {'keys': [f'requête exemple {i}'], 'clicks': 100 - i * 6, 'impressions': 1800 - i * 80,
         'ctr': 0.055, 'position': 4.0 + i * 0.5}
        for i in range(12)
    ]
    current_pages = [
        {'keys': [f'https://www.guidemontessori.fr/articles/page-{i}/'], 'clicks': 90 - i * 8,
         'impressions': 1500 - i * 100, 'ctr': 0.06, 'position': 4.2 + i * 0.4}
        for i in range(10)
    ]
    previous_pages = [
        {'keys': [f'https://www.guidemontessori.fr/articles/page-{i}/'], 'clicks': 80 - i * 5,
         'impressions': 1400 - i * 90, 'ctr': 0.057, 'position': 4.6 + i * 0.3}
        for i in range(10)
    ]
    previous_pages.append({'keys': ['https://www.guidemontessori.fr/articles/vieille-page/'],
                           'clicks': 12, 'impressions': 300, 'ctr': 0.04, 'position': 9.0})
    sitemaps = [
        {'path': 'https://www.guidemontessori.fr/sitemap-index.xml',
         'lastDownloaded': '2026-12-07T05:12:00Z', 'errors': 0, 'warnings': 0},
        # Sitemap hérité de l'ancien site Next.js : 404 réel, 1 erreur,
        # supprimable ponctuellement via --delete-sitemap.
        {'path': 'https://www.guidemontessori.fr/sitemap.xml',
         'lastDownloaded': '2026-04-02T03:40:00Z', 'errors': 1, 'warnings': 0},
    ]
    zero_click_rows = zero_click_queries(current_queries)
    zero_click_names = {row['keys'][0] for row in zero_click_rows}
    return {
        'site_label': 'guidemontessori.fr',
        'current_range': '2026-11-09 → 2026-12-06',
        'previous_range': '2026-10-12 → 2026-11-08',
        'overview': overview_section(totals(current_queries), totals(previous_queries)),
        'queries': queries_section(current_queries[:TOP_QUERIES]),
        'pages': pages_section(current_pages[:TOP_PAGES], with_ctr=True),
        'dropped': dropped_section(dropped_pages(current_pages, previous_pages)),
        'wins': queries_section(quick_wins(current_queries)),
        'zero_clicks': queries_section(zero_click_rows),
        'opportunities': queries_section(
            opportunities(current_queries, excluded=zero_click_names)),
        'sitemaps': sitemaps_section(sitemaps),
        'row_count': 1,
    }


if __name__ == '__main__':
    sys.exit(main())
