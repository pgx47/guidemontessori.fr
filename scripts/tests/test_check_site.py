import sys
from pathlib import Path
import unittest
import tempfile

sys.path.insert(0, str(Path(__file__).parents[1]))
import check_site


def html(title, body=''):
    return (f'<!doctype html><html><head><meta property="og:image" '
            f'content="https://www.guidemontessori.fr/img.jpg"></head>'
            f'<body><h1>{title}</h1>{body}</body></html>')


class CheckSiteTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        (self.root / 'page').mkdir(parents=True)
        (self.root / 'page' / 'index.html').write_text(html('Cible', '<section id="bon">…</section>'))

    def check(self, body):
        (self.root / 'index.html').write_text(html('Accueil', body))
        return check_site.check(self.root, list(self.root.rglob('*.html')), '4751233-21')

    def test_broken_internal_link_is_reported(self):
        errors, _, _ = self.check('<a href="/manquante/">Lien</a>')
        self.assertEqual([e for e in errors if 'broken internal link' in e],
                         ['index.html: broken internal link /manquante/'])

    def test_dead_anchor_is_reported(self):
        errors, _, _ = self.check('<a href="/page/#inexistant">Lien</a>')
        self.assertEqual([e for e in errors if 'dead anchor' in e],
                         ['index.html: dead anchor /page/#inexistant'])

    def test_same_page_dead_anchor_is_reported(self):
        errors, _, _ = self.check('<a href="#vide">Lien</a>')
        self.assertEqual([e for e in errors if 'dead anchor' in e],
                         ['index.html: dead anchor #vide'])

    def test_valid_internal_link_and_anchor_are_not_flagged(self):
        errors, _, _ = self.check('<a href="/page/">Lien</a><a href="/page/#bon">Ancre</a>')
        self.assertEqual(errors, [])

    def test_wrong_amazon_tag_is_reported(self):
        body = '<a href="https://www.amazon.fr/dp/B0882N7PS8?tag=autre-21" rel="nofollow sponsored noopener">Achat</a>'
        errors, _, amazon = self.check(body)
        self.assertEqual([e for e in errors if 'wrong Amazon tag' in e],
                         ['index.html: wrong Amazon tag https://www.amazon.fr/dp/B0882N7PS8?tag=autre-21'])
        self.assertEqual(amazon, 1)

    def test_missing_sponsored_is_reported(self):
        body = '<a href="https://www.amazon.fr/dp/B0882N7PS8?tag=4751233-21">Achat</a>'
        errors, _, _ = self.check(body)
        self.assertTrue(any('missing sponsored' in e for e in errors))


if __name__ == '__main__':
    unittest.main()
