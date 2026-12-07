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
    ROWS = [
        # Position 4-15 avec >= 50 impressions : retenu.
        {'keys': ['quick win'], 'clicks': 5, 'impressions': 800, 'position': 8.0},
        {'keys': ['autre quick win'], 'clicks': 2, 'impressions': 120, 'position': 12.5},
        {'keys': ['top 3'], 'clicks': 90, 'impressions': 5000, 'position': 2.1},
        # Position trop mauvaise.
        {'keys': ['position 25'], 'clicks': 1, 'impressions': 900, 'position': 25.0},
        # Trop peu d'impressions.
        {'keys': ['peu vu'], 'clicks': 3, 'impressions': 49, 'position': 6.0},
        # Frontières incluses : position 4 et 15.
        {'keys': ['bord bas'], 'clicks': 2, 'impressions': 60, 'position': 4.0},
        {'keys': ['bord haut'], 'clicks': 1, 'impressions': 55, 'position': 15.0},
    ]

    def test_selects_position_4_to_15_with_at_least_50_impressions(self):
        wins = seo_report.quick_wins(self.ROWS)
        names = [row['keys'][0] for row in wins]
        self.assertIn('quick win', names)
        self.assertIn('bord bas', names)
        self.assertIn('bord haut', names)
        self.assertNotIn('top 3', names)
        self.assertNotIn('position 25', names)
        self.assertNotIn('peu vu', names)

    def test_sorted_by_impressions_desc(self):
        wins = seo_report.quick_wins(self.ROWS)
        impressions = [row['impressions'] for row in wins]
        self.assertEqual(impressions, sorted(impressions, reverse=True))
        self.assertEqual(wins[0]['keys'][0], 'quick win')


class ReportTests(unittest.TestCase):
    def test_dry_run_builds_report_without_network(self):
        report = seo_report.build_report(seo_report.fake_data())
        self.assertIn('📊 Rapport SEO hebdomadaire — guidemontessori.fr', report)
        for section in ('## Vue d\u2019ensemble', '## Top 15 requêtes', '## Top 10 pages',
                        '## 📉 Pages décrochées', '## 🎯 Quick wins', '## 🗺️ Sitemaps'):
            self.assertIn(section, report)
        self.assertIn('montessori\\|guide', report)


if __name__ == '__main__':
    unittest.main()
