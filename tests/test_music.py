"""Background music mix (engine.mix_music) on synthetic audio. python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import engine  # noqa: E402


class MixTest(unittest.TestCase):
    def test_mix_keeps_delivery_loudness(self):
        with tempfile.TemporaryDirectory() as d:
            voice, track, out = (os.path.join(d, n) for n in ('v.wav', 't.wav', 'out'))
            # a 4 s "voice" (bursts of tone) with the profile's 0.24 s of silence at both ends, and a 10 s "track"
            engine._run(['-y', '-f', 'lavfi', '-i', 'sine=f=300:d=3.52,tremolo=f=4:d=0.9', '-af', 'adelay=240:all=1,apad=pad_dur=0.24,aformat=channel_layouts=stereo',
                         '-ar', '48000', '-c:a', 'pcm_s24le', voice])
            engine._run(['-y', '-f', 'lavfi', '-i', 'sine=f=880:d=10', '-ac', '2', '-ar', '48000', track])
            opts = engine.clean_music_opts({'track': 'x', 'level': 'medium', 'intro': 0.5, 'tail': 1.5})
            st = engine.mix_music(voice, track, out, opts)
            self.assertAlmostEqual(st['dur'], engine.duration(voice) + 2.0, delta=0.05)
            self.assertLessEqual(abs(st['lufs'] + 11.3), 0.2)
            self.assertLessEqual(st['peak'], -1.0)
            self.assertEqual(st['warn'], [])
            self.assertTrue(os.path.exists(out + '.mp3'))

    def test_options_are_clamped(self):
        o = engine.clean_music_opts({'track': 'x', 'level': 'loud', 'intro': 9, 'tail': 0, 'start': '?'})
        self.assertEqual((o['level'], o['intro'], o['tail'], o['start'], o['duck']), ('medium', 1.0, 0.5, 'random', True))
        self.assertIsNone(engine.clean_music_opts({'track': ''}))


if __name__ == '__main__':
    unittest.main()
