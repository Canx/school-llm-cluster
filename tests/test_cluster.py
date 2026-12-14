import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import update_nodes_ip as cluster


class TestClusterConfigReload(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.env_path = os.path.join(self._tmpdir.name, ".env")

    def tearDown(self):
        self._tmpdir.cleanup()
        cluster.reload_config(cluster.ENV_FILE)

    def test_reload_config_picks_up_model_and_interval_changes(self):
        with open(self.env_path, "w", encoding="utf-8") as f:
            f.write("ALLOWED_MODELS=qwen4=qwen4:latest|qwen4:35b-a3b\nSYNC_INTERVAL=120\nSYNC_WOL=false\n")

        cluster.reload_config(self.env_path)
        self.assertEqual(cluster.MODEL_SPECS, [("qwen4", ["qwen4:latest", "qwen4:35b-a3b"])])
        self.assertEqual(cluster.SYNC_INTERVAL, 120)
        self.assertFalse(cluster.SYNC_WOL)

        # Simulate ./llmctl models add + editing SYNC_INTERVAL & SYNC_WOL while node-sync is running
        with open(self.env_path, "w", encoding="utf-8") as f:
            f.write(
                "ALLOWED_MODELS=qwen4=qwen4:latest,qwen-lite=qwen3:8b\n"
                "SYNC_INTERVAL=30\n"
                "SYNC_WOL=true\n"
            )

        cluster.reload_config(self.env_path)
        self.assertEqual(
            cluster.MODEL_SPECS,
            [("qwen4", ["qwen4:latest"]), ("qwen-lite", ["qwen3:8b"])],
        )
        self.assertEqual(cluster.SYNC_INTERVAL, 30)
        self.assertTrue(cluster.SYNC_WOL)

    def test_reload_config_clearing_allowed_models_enables_auto_mode(self):
        with open(self.env_path, "w", encoding="utf-8") as f:
            f.write("ALLOWED_MODELS=qwen4=qwen4:latest\n")
        cluster.reload_config(self.env_path)
        self.assertEqual(len(cluster.MODEL_SPECS), 1)

        with open(self.env_path, "w", encoding="utf-8") as f:
            f.write("ALLOWED_MODELS=\nOLLAMA_TARGET_MODELS=\n")
        cluster.reload_config(self.env_path)
        self.assertEqual(cluster.MODEL_SPECS, [])


class TestModelSpecsAndDeployments(unittest.TestCase):
    def tearDown(self):
        cluster.reload_config(cluster.ENV_FILE)

    def test_parse_and_format_allowed_models_roundtrip(self):
        raw = "qwen4=qwen4:latest|qwen4:35b-a3b, qwen-lite=qwen3:8b|qwen2.5:7b"
        specs = cluster.parse_allowed_models(raw)
        self.assertEqual(
            specs,
            [
                ("qwen4", ["qwen4:latest", "qwen4:35b-a3b"]),
                ("qwen-lite", ["qwen3:8b", "qwen2.5:7b"]),
            ],
        )
        self.assertEqual(
            cluster.format_allowed_models(specs),
            "qwen4=qwen4:latest|qwen4:35b-a3b,qwen-lite=qwen3:8b|qwen2.5:7b",
        )

    def test_build_desired_deployments_respects_profiles(self):
        cluster.MODEL_SPECS = [("qwen4", ["qwen4:latest"]), ("qwen-lite", ["qwen3:8b"])]
        active = [
            {"name": "gpu-pc", "ip": "192.168.1.40", "models": ["qwen4:latest", "qwen3:8b"]},
            {"name": "lab-pc", "ip": "192.168.1.51", "models": ["qwen3:8b"]},
        ]
        desired = cluster.build_desired_deployments(active)
        self.assertIn("cluster::gpu-pc::qwen4", desired)
        self.assertIn("cluster::gpu-pc::qwen-lite", desired)
        self.assertNotIn("cluster::lab-pc::qwen4", desired)
        self.assertIn("cluster::lab-pc::qwen-lite", desired)

    def test_merge_discovered_nodes_adds_and_enriches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            nodes_path = os.path.join(tmpdir, "nodes.json")
            with open(nodes_path, "w", encoding="utf-8") as f:
                json.dump([{"name": "lab1", "ip": "192.168.1.10"}], f)

            discovered = [
                {"name": "lab1", "ip": "192.168.1.10", "mdns": "lab1.local", "mac": "aa:bb:cc:dd:ee:01"},
                {"name": "lab2", "ip": "192.168.1.11", "mdns": "lab2.local", "mac": "aa:bb:cc:dd:ee:02"},
            ]
            added, updated = cluster.merge_discovered_nodes(discovered, path=nodes_path)
            self.assertEqual(added, ["lab2"])
            self.assertEqual(updated, ["lab1"])

            saved = cluster.load_nodes(nodes_path)
            self.assertEqual(len(saved), 2)
            self.assertEqual(saved[0]["mac"], "aa:bb:cc:dd:ee:01")
            self.assertEqual(saved[1]["mdns"], "lab2.local")


if __name__ == "__main__":
    unittest.main()
