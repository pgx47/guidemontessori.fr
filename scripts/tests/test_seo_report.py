import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).parents[1]))
import seo_report


class VariationTests(unittest.TestCase):
    def test_variation_between_two_periods(self):
        delta, pct = seo_report.variation(150, 100)
        self.assertEqual(delta, 50)
        self.assertAlmostEqual(pct, 50.0)

    def test_variation_decrease(self):
        delta, pct = seo_report.variation(60, 120)
        self.assertEqual(delta, -60)
        self.assertAlmostEqual(pct, -50.0)

    def test_variation_zero_previous_no_division_by_zero(self):
        # Période précédente à 0 clic : pct=None plutôt que ZeroDivisionError.
        delta, pct = seo_report.variation(42, 0)
        self.assertEqual(delta, 42)
        self.assertIsNone(pct)
        self.assertEqual(seo_report.fmt_pct(None), '—')

    def test_variation_zero_both_periods(self):
        delta, pct = seo_report.variation(0, 0)
        self.assertEqual(delta, 0)
        self.assertIsNone(pct)


class TotalsTests(unittest.TestCase):
    def test_totals_weighted_by_impressions(self):
        rows = [
            {'clicks': 10, 'impressions': 100, 'position': 5.0},
            {'clicks': 10, 'impressions': 900, 'position': 1.0},
        ]
        totals = seo_report.totals(rows)
        self.assertEqual(totals['clicks'], 20)
        self.assertEqual(totals['impressions'], 1000)
        self.assertAlmostEqual(totals['ctr'], 0.02)
        self.assertAlmostEqual(totals['position'], (5 * 100 + 1 * 900) / 1000)

    def test_totals_empty_rows(self):
        totals = seo_report.totals([])
        self.assertEqual(totals['clicks'], 0)
        self.assertEqual(totals['ctr'], 0.0)
        self.assertEqual(totals['position'], 0.0)


class MarkdownTableTests(unittest.TestCase):
    def test_queries_table_format(self):
        rows = [{'keys': ['materiel montessori'], 'clicks': 150,
                 'impressions': 3000, 'ctr': 0.05, 'position': 6.3}]
        table = seo_report.queries_section(rows)
        self.assertIn('| Requête | Clics | Impressions | CTR | Position |', table)
        self.assertIn('| materiel montessori | 150 | 3 000 | 5.00 % | 6.3 |', table)

    def test_queries_table_escapes_pipes(self):
        rows = [{'keys': ['a|b'], 'clicks': 1, 'impressions': 10, 'ctr': 0.1, 'position': 4.0}]
        self.assertIn('a\\|b', seo_report.queries_section(rows))

    def test_queries_table_empty(self):
        self.assertIn('Aucune requête', seo_report.queries_section([]))

    def test_pages_table_with_ctr(self):
        rows = [{'keys': ['https://www.guidemontessori.fr/'], 'clicks': 40,
                 'impressions': 800, 'ctr': 0.05, 'position': 3.2}]
        table = seo_report.pages_section(rows, with_ctr=True)
        self.assertIn('| URL | Clics | Impressions | CTR | Position |', table)
        self.assertIn('| https://www.guidemontessori.fr/ | 40 | 800 | 5.00 % | 3.2 |', table)

    def test_overview_table_shows_both_periods_and_variation(self):
        current = {'clicks': 120, 'impressions': 2400, 'ctr': 0.05, 'position': 4.0}
        previous = {'clicks': 100, 'impressions': 2000, 'ctr': 0.05, 'position': 5.0}
        table = seo_report.overview_section(current, previous)
        self.assertIn('| Clics | 120 | 100 | +20 (+20.0 %)', table)
        self.assertIn('| Position moyenne | 4.0 | 5.0 | -1', table)
        self.assertIn('(mieux 👍)', table)


class DroppedPagesTests(unittest.TestCase):
    def test_dropped_pages_sorted_by_biggest_loss(self):
        current = [
            {'keys': ['https://a/'], 'clicks': 10, 'impressions': 100, 'position': 5.0},
            {'keys': ['https://b/'], 'clicks': 50, 'impressions': 100, 'position': 5.0},
            {'keys': ['https://c/'], 'clicks': 1, 'impressions': 100, 'position': 5.0},
        ]
        previous = [
            {'keys': ['https://a/'], 'clicks': 90, 'impressions': 100, 'position': 5.0},
            {'keys': ['https://b/'], 'clicks': 55, 'impressions': 100, 'position': 5.0},
            {'keys': ['https://d/'], 'clicks': 7, 'impressions': 100, 'position': 5.0},
        ]
        drops = seo_report.dropped_pages(current, previous)
        # a : -80 (perte la plus forte), d : -7 (disparue), b : -5, c est ignorée (+).
        self.assertEqual([item['page'] for item in drops], ['https://a/', 'https://d/',
                                                            'https://b/'])
        self.assertEqual(drops[0]['delta'], -80)
        self.assertEqual(drops[1]['current'], 0)

    def test_dropped_pages_empty_when_nothing_decreases(self):
        current = [{'keys': ['https://a/'], 'clicks': 10, 'impressions': 100, 'position': 5.0}]
        previous = [{'keys': ['https://a/'], 'clicks': 5, 'impressions': 100, 'position': 5.0}]
        self.assertEqual(seo_report.dropped_pages(current, previous), [])


class QuickWinsTests(unittest.TestCase):
    # Seuils du site jeune : position 4-20, >= 10 impressions.
    ROWS = [
        {'keys': ['quick win'], 'clicks': 5, 'impressions': 800, 'position': 8.0},
        {'keys': ['autre quick win'], 'clicks': 2, 'impressions': 120, 'position': 19.9},
        {'keys': ['top 3'], 'clicks': 90, 'impressions': 5000, 'position': 2.1},
        # Position trop mauvaise (au-dela de 20).
        {'keys': ['position 21'], 'clicks': 1, 'impressions': 900, 'position': 21.0},
        {'keys': ['position 25'], 'clicks': 1, 'impressions': 900, 'position': 25.0},
        # Trop peu d'impressions (frontiere : 9 exclu, 10 retenu).
        {'keys': ['peu vu'], 'clicks': 3, 'impressions': 9, 'position': 6.0},
        {'keys': ['juste assez vu'], 'clicks': 0, 'impressions': 10, 'position': 6.0},
        # Frontieres de position incluses : 4.0 et 20.0 retenus, 3.9 exclu.
        {'keys': ['bord bas'], 'clicks': 2, 'impressions': 60, 'position': 4.0},
        {'keys': ['bord haut'], 'clicks': 1, 'impressions': 55, 'position': 20.0},
        {'keys': ['juste avant'], 'clicks': 1, 'impressions': 55, 'position': 3.9},
    ]

    def test_selects_position_4_to_20_with_at_least_10_impressions(self):
        wins = seo_report.quick_wins(self.ROWS)
        names = [row['keys'][0] for row in wins]
        self.assertIn('quick win', names)
        self.assertIn('bord bas', names)
        self.assertIn('bord haut', names)
        self.assertIn('juste assez vu', names)
        self.assertNotIn('top 3', names)
        self.assertNotIn('position 21', names)
        self.assertNotIn('position 25', names)
        self.assertNotIn('peu vu', names)
        self.assertNotIn('juste avant', names)

    def test_sorted_by_impressions_desc(self):
        wins = seo_report.quick_wins(self.ROWS)
        impressions = [row['impressions'] for row in wins]
        self.assertEqual(impressions, sorted(impressions, reverse=True))
        self.assertEqual(wins[0]['keys'][0], 'quick win')

    def test_thresholds_are_module_constants(self):
        self.assertEqual(seo_report.QUICK_WINS_POSITION_RANGE, (4, 20))
        self.assertEqual(seo_report.QUICK_WINS_MIN_IMPRESSIONS, 10)


class ZeroClickQueriesTests(unittest.TestCase):
    ROWS = [
        {'keys': ['amenagement creche montessori'], 'clicks': 0,
         'impressions': 21, 'position': 14.5},
        {'keys': ['age lit cabane'], 'clicks': 0,
         'impressions': 11, 'position': 22.0},
        # Des clics : pas un decalage d'intention.
        {'keys': ['avec clics'], 'clicks': 4, 'impressions': 300, 'position': 5.0},
        # Trop peu d'impressions (frontiere : 9 exclu, 10 retenu).
        {'keys': ['trop peu vu'], 'clicks': 0, 'impressions': 9, 'position': 13.0},
        {'keys': ['seuil exact'], 'clicks': 0, 'impressions': 10, 'position': 13.0},
    ]

    def test_selects_zero_click_queries_with_at_least_10_impressions(self):
        selected = seo_report.zero_click_queries(self.ROWS)
        names = [row['keys'][0] for row in selected]
        self.assertEqual(names, ['amenagement creche montessori', 'age lit cabane',
                                 'seuil exact'])

    def test_sorted_by_impressions_desc(self):
        selected = seo_report.zero_click_queries(self.ROWS)
        impressions = [row['impressions'] for row in selected]
        self.assertEqual(impressions, sorted(impressions, reverse=True))

    def test_limit(self):
        rows = [{'keys': [f'r{i}'], 'clicks': 0, 'impressions': 100 - i,
                 'position': 12.0} for i in range(20)]
        self.assertEqual(len(seo_report.zero_click_queries(rows)), 15)


class OpportunitiesTests(unittest.TestCase):
    ROWS = [
        {'keys': ['zone page 2'], 'clicks': 2, 'impressions': 45, 'position': 18.3},
        {'keys': ['bord bas'], 'clicks': 1, 'impressions': 40, 'position': 11.0},
        {'keys': ['bord haut'], 'clicks': 1, 'impressions': 40, 'position': 30.0},
        {'keys': ['juste avant'], 'clicks': 1, 'impressions': 40, 'position': 10.9},
        {'keys': ['juste apres'], 'clicks': 1, 'impressions': 40, 'position': 30.1},
        {'keys': ['trop peu vu'], 'clicks': 1, 'impressions': 9, 'position': 15.0},
        {'keys': ['sans clic deja listee'], 'clicks': 0, 'impressions': 80,
         'position': 16.0},
    ]

    def test_selects_positions_11_to_30_with_at_least_10_impressions(self):
        selected = seo_report.opportunities(self.ROWS)
        names = [row['keys'][0] for row in selected]
        # Sans exclusion : la requête sans clic est retenue (le tri par
        # impressions la met en tête) ; c'est l'exclusion explicite qui la retire.
        self.assertEqual(names, ['sans clic deja listee', 'zone page 2',
                                 'bord bas', 'bord haut'])

    def test_excludes_queries_already_in_zero_click_section(self):
        selected = seo_report.opportunities(self.ROWS, excluded={'sans clic deja listee'})
        names = [row['keys'][0] for row in selected]
        self.assertNotIn('sans clic deja listee', names)
        # Anti-doublon de bout en bout : une requete zero-clic en position
        # 11-30 sort dans « Requetes sans clic » et jamais dans « Opportunites ».
        zero_click = {row['keys'][0] for row in seo_report.zero_click_queries(self.ROWS)}
        opportunities = seo_report.opportunities(self.ROWS, excluded=zero_click)
        self.assertFalse(zero_click & {row['keys'][0] for row in opportunities})

    def test_limit(self):
        rows = [{'keys': [f'r{i}'], 'clicks': 1, 'impressions': 100 - i,
                 'position': 15.0} for i in range(20)]
        self.assertEqual(len(seo_report.opportunities(rows)), 15)


class SitemapDeleteTests(unittest.TestCase):
    def test_refuses_active_site_sitemaps(self):
        for url in ('https://www.guidemontessori.fr/sitemap-index.xml',
                    'https://www.guidemontessori.fr/sitemap-0.xml'):
            reason = seo_report.sitemap_delete_rejection(url)
            self.assertIsNotNone(reason)
            self.assertIn('Refus', reason)
            self.assertIn(url, reason)

    def test_accepts_obsolete_sitemap(self):
        self.assertIsNone(
            seo_report.sitemap_delete_rejection(
                'https://www.guidemontessori.fr/sitemap.xml'))


class ReportTests(unittest.TestCase):
    def test_dry_run_builds_report_without_network(self):
        report = seo_report.build_report(seo_report.fake_data())
        self.assertIn('📊 Rapport SEO hebdomadaire — guidemontessori.fr', report)
        for section in ('## Vue d\u2019ensemble', '## Top 15 requêtes', '## Top 10 pages',
                        '## 📉 Pages décrochées',
                        '## 🎯 Quick wins (position 4-20, ≥ 10 impressions)',
                        '## 🔍 Requêtes sans clic (≥ 10 impressions, 0 clic)',
                        '## 🧭 Opportunités (position 11-30, ≥ 10 impressions)',
                        '## 🗺️ Sitemaps'):
            self.assertIn(section, report)
        self.assertIn('montessori\\|guide', report)

    def test_dry_run_new_sections_contain_expected_rows(self):
        report = seo_report.build_report(seo_report.fake_data())

        def section(header):
            start = report.index(header)
            rest = report[start + len(header):]
            return rest[:rest.find('\n## ')] if '\n## ' in rest else rest

        zero_click = section('## 🔍 Requêtes sans clic')
        opportunities = section('## 🧭 Opportunités')
        # « Requêtes sans clic » : les deux signaux réels du premier rapport.
        self.assertIn('amenagement creche montessori', zero_click)
        self.assertIn('age lit cabane', zero_click)
        # « Opportunités » : la requête 11-30 avec des clics, pas celles
        # sans clic (anti-doublon) ni celles hors zone 11-30 ou < 10 impressions.
        self.assertIn('activite montessori 2 ans', opportunities)
        self.assertNotIn('bloc de base archet montessori', opportunities)
        self.assertNotIn('tapis de travail montessori', opportunities)
        self.assertNotIn('amenagement creche montessori', opportunities)
        self.assertNotIn('age lit cabane', opportunities)

    def test_dry_run_quick_wins_section_is_populated(self):
        data = seo_report.fake_data()
        self.assertIn('montessori\\|guide', data['wins'])


if __name__ == '__main__':
    unittest.main()
