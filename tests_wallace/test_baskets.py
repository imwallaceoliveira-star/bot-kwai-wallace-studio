import tempfile
import unittest
from pathlib import Path

from wallace_baskets import Baskets, select_basket_videos
from wallace_core import Video


class BasketTests(unittest.TestCase):
    def test_preparation_can_use_only_the_explore_selection_from_a_persistent_basket(self):
        first=Video(id='first',url='https://k.kwai.com/p/first',title='Primeiro')
        second=Video(id='second',url='https://k.kwai.com/p/second',title='Segundo')
        third=Video(id='third',url='https://k.kwai.com/p/third',title='Terceiro')
        selected=select_basket_videos([first,second,third],['third','first'])
        self.assertEqual([video.id for video in selected],['third','first'])
        with self.assertRaisesRegex(ValueError,'seleção mudou'):
            select_basket_videos([first,second],['third'])

    def test_profiles_remain_separate_across_searches_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            profiles=[dict(id='a',handle='@novelas'),dict(id='b',handle='@noticias')]
            first=Video(id='first',url='https://k.kwai.com/p/first',title='Cena',author='autor')
            second=Video(id='second',url='https://k.kwai.com/p/second',title='Notícia')
            baskets=Baskets(root)
            baskets.add('a',[first])
            baskets.add('b',[second])
            baskets.add('a',[first])
            restarted=Baskets(root)
            self.assertEqual([v.id for v in restarted.records('a')],['first'])
            self.assertEqual([v.id for v in restarted.records('b')],['second'])
            self.assertEqual([x['handle'] for x in restarted.state(profiles)],['@novelas','@noticias'])
            restarted.remove('a',['first'])
            self.assertEqual(restarted.records('a'),[])
            self.assertEqual([v.id for v in restarted.records('b')],['second'])
