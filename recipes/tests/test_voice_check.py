import json
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from music_finish import alerts, mix, rms


class VoiceTest(unittest.TestCase):
    def test_limits(self):
        for level, count in [(-17.01, 1), (-17, 0), (-13, 0), (-12.99, 1)]:
            self.assertEqual(len(alerts(dict(integrated_lufs=level, true_peak_dbtp=-1))), count)
        self.assertTrue(alerts(dict(integrated_lufs=-15, true_peak_dbtp=-.8)))

    def test_meter(self):
        for db, warning in [(0, ['响度偏低']), (6, []), (12, ['响度偏高'])]:
            wav = subprocess.check_output(['ffmpeg', '-v', 'error', '-f', 'lavfi',
                '-i', 'sine=frequency=1000:duration=2', '-af', f'volume={db}dB',
                '-f', 'wav', '-'])
            result = subprocess.check_output([sys.executable,
                str(Path(__file__).resolve().parents[1] / 'music_finish.py'),
                '--check-voice', 'pipe:0'], input=wav)
            self.assertEqual(json.loads(result)['warnings'], warning)

    def test_mix_voice_unchanged(self):
        rng = np.random.default_rng(12)
        voice = rng.normal(0, .1, (88200, 2)).astype('float32')
        bed = rng.normal(0, .02, voice.shape).astype('float32')
        original = voice.copy()
        mixed, gap = mix(voice, bed)
        np.testing.assert_array_equal(voice, original)
        np.testing.assert_allclose(mixed - bed, original, atol=1e-7)
        self.assertAlmostEqual(rms(mixed - original)/rms(original), .1, places=5)
        self.assertAlmostEqual(gap, 20, places=4)
