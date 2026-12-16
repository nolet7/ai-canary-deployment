import json
import unittest
from contextlib import redirect_stderr
from io import BytesIO, StringIO
from unittest.mock import patch

from release_manager import ai_release_manager as release


class ReleaseTests(unittest.TestCase):
    def test_metric_requires_finite_observations(self):
        for values, expected in [([], None), (["NaN"], None), (["-1"], None), (["0", "2"], 2.0)]:
            with self.subTest(values=values):
                data = {"status": "success", "data": {"result": [{"value": [0, v]} for v in values]}}
                with patch.object(release.urllib.request, "urlopen", return_value=BytesIO(json.dumps(data).encode())):
                    self.assertEqual(release.prometheus_query("http://metrics", "metric"), expected)

    @patch.object(release, "http_get", return_value={"ok": True, "latency_ms": 10})
    def test_signal_absence_blocks_promotion(self, _probe):
        with patch.object(release, "prometheus_query", side_effect=[0, 0, None]):
            report = release.deterministic_score("app", "ns", "http://app", "http://metrics")
        self.assertFalse(report["pass"])
        self.assertIn("anomaly_score", report["reasons"][0])

    @patch.object(release, "prometheus_query", return_value=0)
    def test_slowest_of_five_probes_counts_toward_p95(self, _metrics):
        samples = [{"ok": True, "latency_ms": ms} for ms in [10, 20, 30, 40, 1600]]
        with patch.object(release, "http_get", side_effect=samples):
            self.assertFalse(release.deterministic_score("app", "ns", "http://app", "http://metrics")["pass"])

    @patch.object(release, "kubectl")
    def test_invalid_configuration_does_not_mutate_cluster(self, kubectl):
        base = ["manager", "--app", "app", "--canary-image", "image", "--public-url", "http://app"]
        for flags in [[], ["--weights", "25,5"], ["--weights", "0,100"]]:
            with patch.dict(release.os.environ, {}, clear=True), patch("sys.argv", base + flags), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit):
                    release.main()
        kubectl.assert_not_called()
