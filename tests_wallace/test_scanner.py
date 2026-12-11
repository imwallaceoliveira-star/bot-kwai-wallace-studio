import unittest
from types import SimpleNamespace
from unittest.mock import patch
from wallace_scanner import Scanner, summarize

def video(vid, views):
    return SimpleNamespace(id=vid,views=views,likes=10,comments=2,published=None,author='autor',url='https://www.kwai.com/',title='Teste')

class ScannerTests(unittest.TestCase):
    def test_missing_metrics_and_outlier(self):
        result=summarize([video('1',100),video('2',200),video('3',1000000),video('4',None)],10000)
        self.assertEqual(result['median'],200)
        self.assertEqual(result['measured'],3)
        self.assertEqual(result['strong'],1)
        self.assertEqual(result['dated'],0)
        self.assertIsNone(summarize([],10000)['median'])

    def test_dedup_partial_failure_and_next_term(self):
        scanner=Scanner()
        scanner.rows=[dict(term='a',state='Aguardando'),dict(term='b',state='Aguardando')]
        page=SimpleNamespace(videos=[video('1',100),video('1',100)],cursor=1,has_more=True)
        with patch('wallace_scanner.KwaiClient') as factory:
            factory.return_value.search_page.side_effect=[page,ValueError('indisponível'),SimpleNamespace(videos=[],cursor=None,has_more=False)]
            scanner.work(2,10000)
        self.assertEqual(scanner.rows[0]['count'],1)
        self.assertEqual(scanner.rows[0]['state'],'Falha parcial')
        self.assertEqual(scanner.rows[1]['state'],'Concluído')
        self.assertFalse(scanner.busy)

    def test_reject_overlap(self):
        scanner=Scanner();scanner.busy=True
        with self.assertRaises(ValueError):scanner.run(dict(terms=['novela']))
