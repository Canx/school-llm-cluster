import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
import distribute_model as dist
import update_nodes_ip as cluster


def _load_llmctl():
    loader = importlib.machinery.SourceFileLoader("llmctl_mod", os.path.join(REPO_ROOT, "llmctl"))
    spec = importlib.util.spec_from_loader("llmctl_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


llmctl = _load_llmctl()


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


class TestModelUpdateAndDistribute(unittest.TestCase):
    def test_model_matches_handles_latest_alias(self):
        self.assertTrue(dist.model_matches(["qwen4:latest"], "qwen4:latest"))
        self.assertTrue(dist.model_matches(["qwen4:latest"], "qwen4"))
        self.assertTrue(dist.model_matches(["qwen4"], "qwen4:latest"))
        self.assertFalse(dist.model_matches(["qwen3:8b"], "qwen4:latest"))
        self.assertFalse(dist.model_matches([], "qwen4:latest"))

    def test_distribute_update_only_installed_pulls_once_and_replicates_to_matching_nodes(self):
        nodes = [
            {"name": "gpu1", "ip": "10.0.0.1"},
            {"name": "gpu2", "ip": "10.0.0.2"},
            {"name": "lite1", "ip": "10.0.0.3"},
        ]
        installed_map = {
            "10.0.0.1": True,
            "10.0.0.2": True,
            "10.0.0.3": False,
        }

        with (
            mock.patch.object(dist, "load_nodes", return_value=nodes),
            mock.patch.object(dist, "resolve_ip", side_effect=lambda n: n["ip"]),
            mock.patch.object(dist, "is_model_installed", side_effect=lambda ip, m: installed_map.get(ip, False)),
            mock.patch.object(dist, "is_ollama_running", return_value=False),
            mock.patch.object(dist, "pull_model_from_api", return_value=True) as mock_pull,
            mock.patch.object(dist, "sync_between_nodes", return_value=True) as mock_sync,
            mock.patch.object(dist, "register_model_in_litellm") as mock_reg,
        ):
            synced = dist.distribute_model("qwen4:latest", update=True, only_installed=True)

        self.assertEqual([n["name"] for n in synced], ["gpu1", "gpu2"])
        mock_pull.assert_called_once_with("10.0.0.1", "gpu1", "qwen4:latest")
        mock_sync.assert_called_once_with(
            {"name": "gpu1", "ip": "10.0.0.1"},
            {"name": "gpu2", "ip": "10.0.0.2"},
            force_update=True,
        )
        mock_reg.assert_called_once()

    def test_llmctl_models_pull_only_installed_skips_nodes_without_model(self):
        nodes = [
            {"name": "gpu1", "ip": "10.0.0.1"},
            {"name": "lite1", "ip": "10.0.0.3"},
        ]
        models_by_ip = {
            "10.0.0.1": ["qwen4:latest"],
            "10.0.0.3": ["qwen3:8b"],
        }
        args = types.SimpleNamespace(target="all", model="qwen4:latest", only_installed=True)

        with (
            mock.patch.object(llmctl, "_select_nodes", return_value=nodes),
            mock.patch.object(llmctl.cluster, "resolve_ip", side_effect=lambda n: n["ip"]),
            mock.patch.object(llmctl.cluster, "get_ollama_models", side_effect=lambda ip: models_by_ip[ip]),
            mock.patch.object(llmctl, "_pull_model_on_node", return_value=True) as mock_pull,
            mock.patch.object(llmctl.cluster, "sync_nodes") as mock_sync,
        ):
            llmctl.cmd_models_pull(args)

        mock_pull.assert_called_once_with("gpu1", "10.0.0.1", "qwen4:latest")
        mock_sync.assert_called_once_with(wake_offline=False, quiet=False)

    def test_llmctl_models_update_direct_all_models(self):
        nodes = [
            {"name": "gpu1", "ip": "10.0.0.1"},
            {"name": "lite1", "ip": "10.0.0.3"},
        ]
        models_by_ip = {
            "10.0.0.1": ["qwen4:latest", "qwen3:8b"],
            "10.0.0.3": ["qwen3:8b"],
        }
        args = types.SimpleNamespace(target="all", model=None, lan=False)

        with (
            mock.patch.object(llmctl, "_select_nodes", return_value=nodes),
            mock.patch.object(llmctl.cluster, "resolve_ip", side_effect=lambda n: n["ip"]),
            mock.patch.object(llmctl.cluster, "get_ollama_models", side_effect=lambda ip: models_by_ip[ip]),
            mock.patch.object(llmctl, "_pull_model_on_node", return_value=True) as mock_pull,
            mock.patch.object(llmctl.cluster, "sync_nodes") as mock_sync,
        ):
            llmctl.cmd_models_update(args)

        self.assertEqual(
            mock_pull.call_args_list,
            [
                mock.call("gpu1", "10.0.0.1", "qwen4:latest"),
                mock.call("gpu1", "10.0.0.1", "qwen3:8b"),
                mock.call("lite1", "10.0.0.3", "qwen3:8b"),
            ],
        )
        mock_sync.assert_called_once_with(wake_offline=False, quiet=False)

    def test_llmctl_models_update_lan_delegates_to_distribute(self):
        args = types.SimpleNamespace(target="all", model="qwen4:latest", lan=True)
        with (
            mock.patch.object(llmctl, "_select_nodes", return_value=[]),
            mock.patch.object(llmctl.subprocess, "run") as mock_run,
        ):
            llmctl.cmd_models_update(args)

        mock_run.assert_called_once_with(
            [
                sys.executable,
                os.path.join(llmctl.cluster.BASE_DIR, "distribute_model.py"),
                "qwen4:latest",
                "--update",
                "--only-installed",
            ],
            check=False,
        )

    def test_distribute_falls_back_to_ollama_pull_when_lan_rsync_fails(self):
        nodes = [
            {"name": "mat1", "ip": "10.0.0.1"},
            {"name": "mat5", "ip": "10.0.0.5"},
        ]
        installed_map = {"127.0.0.1": False, "10.0.0.1": True, "10.0.0.5": False}

        with (
            mock.patch.object(dist, "load_nodes", return_value=nodes),
            mock.patch.object(dist, "resolve_ip", side_effect=lambda n: n["ip"]),
            mock.patch.object(dist, "is_model_installed", side_effect=lambda ip, m: installed_map.get(ip, False)),
            mock.patch.object(dist, "is_ollama_running", return_value=False),
            mock.patch.object(dist, "sync_between_nodes", return_value=False) as mock_sync,
            mock.patch.object(dist, "pull_model_from_api", return_value=True) as mock_pull,
            mock.patch.object(dist, "register_model_in_litellm") as mock_reg,
        ):
            synced = dist.distribute_model("qwen4:latest", update=False, only_installed=False)

        self.assertEqual([n["name"] for n in synced], ["mat1", "mat5"])
        mock_sync.assert_called_once()
        mock_pull.assert_called_once_with("10.0.0.5", "mat5", "qwen4:latest", is_fallback=True)
        mock_reg.assert_called_once()

    def test_distribute_prefers_central_server_cache_when_ollama_is_running_locally(self):
        nodes = [
            {"name": "mat1", "ip": "10.0.0.1"},
            {"name": "mat5", "ip": "10.0.0.5"},
        ]
        installed_map = {"127.0.0.1": False, "10.0.0.1": True, "10.0.0.5": False}

        with (
            mock.patch.object(dist, "load_nodes", return_value=nodes),
            mock.patch.object(dist, "resolve_ip", side_effect=lambda n: n["ip"]),
            mock.patch.object(dist, "is_model_installed", side_effect=lambda ip, m: installed_map.get(ip, False)),
            mock.patch.object(dist, "is_ollama_running", return_value=True),
            mock.patch.object(dist, "pull_model_from_api", return_value=True) as mock_pull,
            mock.patch.object(dist, "find_model_files", return_value=["manifests/m", "blobs/b1"]),
            mock.patch.object(dist, "sync_from_server_to_node", return_value=True) as mock_server_sync,
            mock.patch.object(dist, "register_model_in_litellm") as mock_reg,
        ):
            synced = dist.distribute_model("qwen4:latest", update=False, only_installed=False)

        self.assertEqual([n["name"] for n in synced], ["mat1", "mat5"])
        mock_pull.assert_called_once_with("127.0.0.1", "Local Server", "qwen4:latest")
        mock_server_sync.assert_called_once_with(
            {"name": "mat5", "ip": "10.0.0.5"},
            ["manifests/m", "blobs/b1"],
            force_update=False,
        )
        mock_reg.assert_called_once()


class TestOllamaVersionCheck(unittest.TestCase):
    def test_parse_and_compare_versions(self):
        self.assertEqual(cluster.parse_version_tuple("v0.18.2"), (0, 18, 2))
        self.assertEqual(cluster.parse_version_tuple("ollama version is 0.17.1-rc1"), (0, 17, 1))
        self.assertTrue(cluster.is_ollama_outdated("0.17.1", "0.18.2"))
        self.assertFalse(cluster.is_ollama_outdated("0.18.2", "0.18.2"))
        self.assertFalse(cluster.is_ollama_outdated("0.19.0", "0.18.2"))

    def test_ensure_ollama_up_to_date_triggers_upgrade_when_outdated(self):
        with (
            mock.patch.object(cluster, "get_latest_ollama_version", return_value="0.18.2"),
            mock.patch.object(cluster, "get_node_ollama_version", side_effect=["0.17.0", "0.18.2"]),
            mock.patch.object(cluster.subprocess, "run") as mock_run,
            mock.patch.object(cluster.time, "sleep"),
        ):
            ok = cluster.ensure_ollama_up_to_date("10.0.0.5", "mat5")

        self.assertTrue(ok)
        mock_run.assert_called_once()

    def test_ensure_ollama_up_to_date_skips_when_already_latest(self):
        with (
            mock.patch.object(cluster, "get_latest_ollama_version", return_value="0.18.2"),
            mock.patch.object(cluster, "get_node_ollama_version", return_value="0.18.2"),
            mock.patch.object(cluster.subprocess, "run") as mock_run,
        ):
            ok = cluster.ensure_ollama_up_to_date("10.0.0.5", "mat5")

        self.assertTrue(ok)
        mock_run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
