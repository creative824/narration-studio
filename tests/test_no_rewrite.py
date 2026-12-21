"""The text is read as written: no Gemini rewrite in the text flow, and names survive in the flyer flow. No network."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
import deals  # noqa: E402
import server  # noqa: E402

ME = {'name': 'studio', 'token': '', 'daily_credits': 0}


class TextFlow(unittest.TestCase):
    def test_text_is_read_as_written_and_gemini_is_never_called(self):
        tmp = tempfile.TemporaryDirectory()
        old = config.data_dir
        config.data_dir = lambda: tmp.name
        sent = []
        try:
            with mock.patch.object(deals.gemini, 'text', side_effect=AssertionError('Gemini called')), \
                 mock.patch.object(server, 'guard', side_effect=lambda me, clip, work: work()), \
                 mock.patch.object(server, 'say_paid', side_effect=lambda me, text, *a: sent.append(text) or (_ for _ in ()).throw(StopIteration())), \
                 mock.patch.object(server, 'allow'):
                try:
                    server.clip_from_text(ME, {'text': 'מבצע במזוז, ב-5.90 בלבד'})
                except StopIteration:
                    pass
        finally:
            config.data_dir = old
            tmp.cleanup()
        self.assertEqual(sent, ['מבצע במזוז, בחמש תשעים בלבד'])
        self.assertIn('במזוז', sent[0])
        self.assertNotIn('במארז', sent[0])


class Guards(unittest.TestCase):
    def fake(self, fixed):
        return mock.patch.object(deals.gemini, 'text', return_value={'fixed': fixed, 'notes': [], 'ok': True})

    def test_review_that_changes_a_store_name_is_rejected(self):
        with self.fake('מבצע במארז היום'):
            r = deals.review('מבצע במזוז היום', keep=['מזוז'])
        self.assertEqual(r['fixed'], 'מבצע במזוז היום')
        self.assertFalse(r['ok'])

    def test_line_review_keeps_the_original_line_when_a_name_changes(self):
        with self.fake('מזוז פותחים\nגבינת טרה, בחמש תשעים'):
            r = deals.review('', lines=['מזוז פותחים', 'גבינת טרה, בחמש תשעים'], keep=['טרה'])
        self.assertEqual(r['fixed'], ['מזוז פותחים', 'גבינת טרה, בחמש תשעים'])
        with self.fake('מארז פותחים\nגבינת טרה, בחמש תשעים'):
            r = deals.review('', lines=['מזוז פותחים', 'גבינת טרה, בחמש תשעים'], keep=['מזוז'])
        self.assertEqual(r['fixed'][0], 'מזוז פותחים')

    def test_notes_only_never_replaces_the_text(self):
        with self.fake('משהו אחר לגמרי'):
            r = deals.review('הטקסט שלי', notes_only=True)
        self.assertEqual(r['fixed'], 'הטקסט שלי')

    def test_write_script_keeps_store_and_price_from_our_rules(self):
        d = {'id': 'd1', 'name': 'טרה', 'price': 5.9, 'unit': '', 'qty': 1, 'badges': [], 'limits': '', 'category': 'x', 'details': ''}
        res = {'opener': 'ברוכים הבאים לסופר אחר', 'lines': [{'id': 'd1', 'text': 'טרה ב-{מחיר}'}], 'closer': ''}
        with mock.patch.object(deals.gemini, 'text', return_value=res):
            sc = deals.write_script({'store': 'מזוז'}, [d], closer='none')
        self.assertIn('מזוז', sc['opener'])
        self.assertIn('חמש תשעים', sc['lines'][0]['text'])


if __name__ == '__main__':
    unittest.main()
