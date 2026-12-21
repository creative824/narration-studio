"""Segments (split on blank lines), the pronunciation list (save / replace / apply) and one deal's own line.
No network: nothing here calls Gemini or the narrator.  python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
import deals  # noqa: E402
import hebrew as h  # noqa: E402
import saying  # noqa: E402
import server  # noqa: E402

ME = {'name': 'studio', 'token': '', 'daily_credits': 0}


class Split(unittest.TestCase):
    def test_blank_line_starts_a_segment(self):
        self.assertEqual(h.split_segments('מקבץ ראשון\n\nמקבץ שני\n\nמקבץ שלישי'), ['מקבץ ראשון', 'מקבץ שני', 'מקבץ שלישי'])

    def test_lines_of_one_paragraph_stay_together(self):
        self.assertEqual(h.split_segments('שורה א\nשורה ב\n\nפסקה שנייה'), ['שורה א\nשורה ב', 'פסקה שנייה'])

    def test_many_blank_lines_spaces_and_windows_newlines(self):
        self.assertEqual(h.split_segments('  א  \r\n \t \r\n\r\n\r\nב   ג\r\n\r\n'), ['א', 'ב ג'])

    def test_no_blank_line_is_one_segment_and_empty_is_none(self):
        self.assertEqual(h.split_segments('רק שורה אחת\nועוד שורה'), ['רק שורה אחת\nועוד שורה'])
        self.assertEqual(h.split_segments(' \n\n \n'), [])
        self.assertEqual(h.split_segments(None), [])

    def test_limit(self):
        self.assertEqual(len(h.split_segments('\n\n'.join('אבג' for _ in range(50)), 20)), 20)

    def test_every_segment_goes_through_the_reading_rules(self):
        segs = h.split_segments('יטבתה ב-5.90\n\n2 יחידות במזוז')
        self.assertEqual([h.finalize(s, ['מזוז=מָזוּז']) for s in segs], ['יטבתה בחמש תשעים', 'שתי יחידות במָזוּז'])


class Dictionary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = config.data_dir
        config.data_dir = lambda: self.tmp.name
        server.change('studio', lambda s: s['profiles'].append({'id': 'p1', 'name': 'סופר', 'say': ['מזוז=מזוז']}))

    def tearDown(self):
        config.data_dir = self.old
        self.tmp.cleanup()

    def test_save_to_the_global_list_and_replace(self):
        server.handle_post(ME, '/api/say/add', {'word': 'יטבתה', 'spoken': 'יוטבתה'})
        server.handle_post(ME, '/api/say/add', {'rows': [{'word': 'יטבתה', 'spoken': 'יוֹטְבָתָה'}, {'word': 'טרה', 'spoken': 'טָרָה'}]})
        self.assertEqual(server.read_state('studio')['say'], ['יטבתה=יוֹטְבָתָה', 'טרה=טָרָה'])
        self.assertEqual(server.handle_post(ME, '/api/spoken', {'text': 'שוקו יטבתה וליטבתה'})['spoken'], 'שוקו יוֹטְבָתָה וליוֹטְבָתָה')

    def test_save_to_an_advertiser_wins_over_global(self):
        server.handle_post(ME, '/api/say/add', {'word': 'מזוז', 'spoken': 'מֶזוּז'})
        server.handle_post(ME, '/api/say/add', {'word': 'מזוז', 'spoken': 'מָזוּז', 'profile': 'p1'})
        s = server.read_state('studio')
        self.assertEqual((s['profiles'][0]['say'], s['say']), (['מזוז=מָזוּז'], ['מזוז=מֶזוּז']))
        self.assertEqual(server.handle_post(ME, '/api/spoken', {'text': 'במזוז', 'profile': 'p1'})['spoken'], 'במָזוּז')

    def test_empty_row_is_refused(self):
        with self.assertRaises(server.Refuse):
            server.handle_post(ME, '/api/say/add', {'word': 'יטבתה', 'spoken': ''})

    def test_rejected_word_is_remembered_until_it_gets_a_row(self):
        server.handle_post(ME, '/api/say/reject', {'words': ['עמק', 'עמק', '']})
        self.assertEqual(server.read_state('studio')['sayNo'], ['עמק'])
        server.handle_post(ME, '/api/say/add', {'word': 'עמק', 'spoken': 'עֵמֶק'})
        self.assertEqual(server.read_state('studio')['sayNo'], [])


class Proposals(unittest.TestCase):
    def test_parse_keeps_only_words_of_the_text_with_a_new_spelling(self):
        res = {'words': [{'word': 'יטבתה', 'say': 'yot-VA-ta', 'plene': 'יוטבתה', 'niqqud': 'יוֹטְבָתָה', 'latin': 'Yotvata', 'sure': True},
                         {'word': 'תנובה', 'plene': 'תנובה', 'niqqud': '', 'latin': ''},          # nothing new to offer
                         {'word': 'אסם', 'niqqud': 'אֹסֶם'},                                       # not in the text
                         {'word': 'יטבתה', 'niqqud': 'x'}, 'junk']}
        got = saying.parse_check(res, 'שוקו יטבתה וגם תנובה')
        self.assertEqual([(p['word'], p['spoken'], p['say'], p['sure']) for p in got], [('יטבתה', 'יוֹטְבָתָה', 'yot-VA-ta', True)])
        self.assertEqual([o['spoken'] for o in got[0]['options']], ['יוֹטְבָתָה', 'יוטבתה', 'Yotvata'])

    def test_clean_refuses_what_could_break_a_row(self):
        self.assertEqual(saying.clean('a=b\nc'), 'a b c')
        self.assertEqual(saying.clean('<b>'), '')


class DealLine(unittest.TestCase):
    def test_default_and_own_line(self):
        d = deals.clean_deal({'name': 'קינוחי עדן', 'price': 5.9, 'unit': 'unit'})
        self.assertEqual(deals.line_of(d), 'קינוחי עדן, חמש תשעים ליחידה!')
        self.assertEqual(deals.default_line(deals.clean_deal({'name': 'שוקו', 'price': 12.9, 'qty': 3})), 'שוקו, שלוש בשתים עשרה תשעים!')
        d = deals.clean_deal(dict(d, line='  קינוחי עֵדֶן,  רק חמש תשעים! '))
        self.assertEqual(deals.line_of(d), 'קינוחי עֵדֶן, רק חמש תשעים!')


if __name__ == '__main__':
    unittest.main()


class Candidates(unittest.TestCase):
    def test_up_to_four_unique_candidates_latin_inside_the_four(self):
        res = {'niqqud': 'יוֹטְבֶתָה', 'plene': 'יוטבתה', 'latin': 'Yotveta', 'variants': ['יוט-וטה', 'יוטבתה', 'יוטבטה']}
        c = saying.candidates(res, 'יטבתה')
        self.assertEqual(len(c), 4)
        self.assertEqual(len({x['spoken'] for x in c}), 4)
        self.assertIn('Yotveta', [x['spoken'] for x in c])

    def test_written_word_is_not_a_candidate(self):
        self.assertEqual(saying.candidates({'plene': 'יטבתה', 'variants': ['יטבתה']}, 'יטבתה'), [])

    def test_compare_falls_back_to_original_order(self):
        import gemini
        old = gemini.text
        gemini.text = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('down'))
        try:
            self.assertEqual(saying.compare('a.mp3', ['b.mp3', 'c.mp3']), ([0, 1], ['', '']))
        finally:
            gemini.text = old

    def test_compare_orders_by_the_ranking(self):
        import gemini
        old = gemini.text
        gemini.text = lambda *a, **k: {'ranking': [3, 1], 'heard': ['yot-ve-ta', 'x', 'yo-ta']}
        try:
            self.assertEqual(saying.compare('a.mp3', ['b', 'c', 'd']), ([2, 0, 1], ['yot-ve-ta', 'x', 'yo-ta']))
        finally:
            gemini.text = old
