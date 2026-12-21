"""Hebrew reading rules (docs/hebrew-reading-rules.md). python -m unittest discover tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hebrew as h  # noqa: E402

CASES = [
    # shekels: masculine with the noun
    ('1 ₪', 'שקל אחד'), ('₪2', 'שני שקלים'), ('3 ₪', 'שלושה שקלים'), ('10 ₪', 'עשרה שקלים'), ('11 ש"ח', 'אחד עשר שקלים'),
    ('12 ₪', 'שנים עשר שקלים'), ('21 ₪', 'עשרים ואחד שקלים'), ('22 ₪', 'עשרים ושניים שקלים'), ('100 ₪', 'מאה שקלים'),
    ('1,200 ₪', 'אלף מאתיים שקלים'), ('5 שקל', 'חמישה שקלים'), ('1.00 ₪', 'שקל אחד'),
    # prices with agorot: two bare numbers, feminine counting form
    ('27.80', 'עשרים ושבע שמונים'), ('10.90', 'עשר תשעים'), ('59.90', 'חמישים ותשע תשעים'), ('₪12.90', 'שתים עשרה תשעים'),
    ('2.90', 'שתיים תשעים'), ('1.90', 'אחת תשעים'), ('9.9', 'תשע תשעים'), ('0.90', 'תשעים אגורות'), ('0.02', 'שתי אגורות'),
    ('12.50', 'שתים עשרה וחצי'), ('1.50', 'שקל וחצי'), ('3 ב-12.90', 'שלוש בשתים עשרה תשעים'),
    ('רק 10 לקילו', 'רק עשרה שקלים לקילו'),
    # a price that ends the sentence
    ('שוקו ב-4.90.', 'שוקו בארבע תשעים.'), ('רק 27.80!', 'רק עשרים ושבע שמונים!'), ('עד 26.12.', 'עד עשרים ושישה בדצמבר.'),
    # quantities: noun gender
    ('2 ק"ג', 'שני קילו'), ('5 קילו', 'חמישה קילו'), ('1 קילו', 'קילו אחד'), ('3 ק"ג', 'שלושה קילו'), ('2 גרם', 'שני גרם'),
    ('2 ליטר', 'שני ליטר'), ('2 יחידות', 'שתי יחידות'), ('3 יחידות', 'שלוש יחידות'), ('1 יחידה', 'יחידה אחת'), ('12 יחידות', 'שתים עשרה יחידות'),
    ('3 חדרים', 'שלושה חדרים'), ('2 חדרים', 'שני חדרים'), ('2 דירות', 'שתי דירות'), ('4 דירות', 'ארבע דירות'), ('11 חדרים', 'אחד עשר חדרים'),
    ('2 אגורות', 'שתי אגורות'), ('2.5 ק"ג', 'שניים וחצי קילו'), ('1.5 ק"ג', 'קילו וחצי'),
    # percent, dates, phones
    ('20%', 'עשרים אחוז'), ('50% הנחה', 'חמישים אחוז הנחה'), ('1%', 'אחוז אחד'),
    ('עד ה-26 בדצמבר', 'עד העשרים ושישה בדצמבר'), ('עד 26/12', 'עד עשרים ושישה בדצמבר'), ('מה-1 בינואר', 'מהראשון בינואר'),
    ('20/12-26/12/26', 'מעשרים עד עשרים ושישה בדצמבר אלפיים עשרים ושש'),
    ('052-325-5191', 'אפס חמש שתיים, שלוש שתיים חמש, חמש אחת תשע אחת'),
    ('17:30', 'שבע עשרה שלושים'), ('1+1', 'אחד פלוס אחד'),
    # abbreviations and fine print
    ('פילה אמנון ע"ע', 'פילה אמנון עם עור'), ('פילה אמנון עע', 'פילה אמנון עם עור'), ('ט.ל.ח', ''),
    # repair of what a writer produced
    ('שתי שקלים', 'שני שקלים'), ('שלוש שקלים', 'שלושה שקלים'), ('עשרים ושלוש שקלים', 'עשרים ושלושה שקלים'), ('שלוש עשרה שקלים', 'שלושה עשר שקלים'),
    ('שני יחידות', 'שתי יחידות'), ('חמש קילו', 'חמישה קילו'), ('שלושה אגורות', 'שלוש אגורות'), ('עשר שקלים', 'עשרה שקלים'),
    ('שלוש מאות שקלים', 'שלוש מאות שקלים'), ('שלוש חדרים', 'שלושה חדרים'),
]


class Reading(unittest.TestCase):
    def test_cases(self):
        bad = [(a, h.finalize(a), b) for a, b in CASES if h.finalize(a) != b]
        self.assertEqual(bad, [], '\n'.join(f'{a!r}: got {g!r}, want {w!r}' for a, g, w in bad))

    def test_enough_cases(self):
        self.assertGreaterEqual(len(CASES), 40)

    def test_say_price_unit(self):
        self.assertEqual(h.say_price(27.8, 'kg'), 'עשרים ושבע שמונים לקילו')
        self.assertEqual(h.say_price(10, 'unit'), 'עשרה שקלים ליחידה')


class Pronunciation(unittest.TestCase):
    ROWS = ['מזוז=מָזוּז']

    def test_word_and_prefix(self):
        self.assertEqual(h.finalize('מזוז, במזוז ולמזוז', self.ROWS), 'מָזוּז, במָזוּז ולמָזוּז')

    def test_not_inside_other_words(self):
        self.assertEqual(h.finalize('מזוזה', self.ROWS), 'מזוזה')

    def test_tags_untouched(self):
        self.assertEqual(h.finalize('[excited] מזוז', self.ROWS), '[excited] מָזוּז')

    def test_empty_spoken_removes(self):
        self.assertEqual(h.finalize('בשר טרי xx', ['xx=']), 'בשר טרי')


if __name__ == '__main__':
    unittest.main()
