"""Validación estática del dashboard y provisioning de Grafana."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "grafana" / "dashboards" / "chronos-overview.json"
DATASOURCE = ROOT / "grafana" / "provisioning" / "datasources" / "prometheus.yml"
PROVIDER = ROOT / "grafana" / "provisioning" / "dashboards" / "dashboards.yml"


def load_dashboard() -> dict:
    return json.loads(DASHBOARD.read_text(encoding="utf-8"))


def iter_panels(panels: list[dict]):
    for panel in panels:
        yield panel
        if panel.get("panels"):
            yield from iter_panels(panel["panels"])


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dashboard = load_dashboard()
        cls.panels = list(iter_panels(cls.dashboard["panels"]))

    def test_identity_and_time_range(self) -> None:
        self.assertEqual(self.dashboard["uid"], "chronos-overview")
        self.assertIn("CHRONOS", self.dashboard["title"])
        self.assertGreaterEqual(int(self.dashboard["schemaVersion"]), 36)
        self.assertIn("from", self.dashboard["time"])
        self.assertIn("to", self.dashboard["time"])
        self.assertEqual(self.dashboard["refresh"], "30s")
        self.assertFalse(self.dashboard["editable"])

    def test_panels_have_unique_ids_and_layout(self) -> None:
        self.assertGreaterEqual(len(self.panels), 20)
        ids = [panel["id"] for panel in self.panels]
        self.assertEqual(len(ids), len(set(ids)), "IDs de panel duplicados")
        for panel in self.panels:
            self.assertIn("gridPos", panel, panel.get("title"))
            grid = panel["gridPos"]
            for key in ("h", "w", "x", "y"):
                self.assertIsInstance(grid[key], int, f"{panel.get('title')} {key}")
            self.assertIn("type", panel)
            if panel["type"] == "row":
                self.assertEqual(panel.get("panels", []), [])

    def test_data_panels_use_provisioned_datasource(self) -> None:
        data_panels = [p for p in self.panels if p["type"] != "row"]
        self.assertTrue(data_panels)
        for panel in data_panels:
            self.assertEqual(
                panel.get("datasource", {}).get("uid"),
                "chronos-prometheus",
                panel.get("title"),
            )
            self.assertTrue(panel.get("targets"), panel.get("title"))
            ref_ids = {target.get("refId") for target in panel["targets"]}
            self.assertEqual(len(ref_ids), len(panel["targets"]))
            for target in panel["targets"]:
                self.assertEqual(
                    target.get("datasource", {}).get("uid"),
                    "chronos-prometheus",
                    panel.get("title"),
                )
                self.assertTrue(str(target.get("expr", "")).strip(), panel.get("title"))

    def test_required_panels_and_metrics(self) -> None:
        expressions = " ".join(
            str(target.get("expr", ""))
            for panel in self.panels
            for target in panel.get("targets", [])
        )
        required = {
            "chronos_host_cpu_usage_percent",
            "chronos_host_memory_usage_percent",
            "chronos_host_disk_usage_percent",
            "chronos_etl_job_healthy",
            "chronos_etl_freshness_seconds",
            "chronos_etl_freshness_sla_seconds",
            "chronos_etl_last_success_timestamp_seconds",
            "chronos_etl_last_run_duration_seconds",
            "chronos_etl_rows_processed_last_run",
            "chronos_etl_failures_total",
            "chronos_queue_depth",
            "chronos_queue_oldest_item_age_seconds",
            "chronos_etl_state_valid",
            "chronos_healthcheck_last_run_timestamp_seconds",
            "etl_job:chronos_etl_fresh_ratio_1h",
            "up{job=~",
        }
        for metric in required:
            self.assertIn(metric, expressions, f"falta {metric} en el dashboard")
        titles = {panel.get("title") for panel in self.panels}
        for expected in ("Host", "ETL", "Colas", "Alertas firing", "Estado de targets"):
            self.assertIn(expected, titles)

    def test_templating_variables(self) -> None:
        variables = {
            variable["name"]: variable
            for variable in self.dashboard["templating"]["list"]
        }
        for name in ("etl_job", "queue", "disk_path"):
            self.assertIn(name, variables)
            self.assertEqual(
                variables[name]["datasource"]["uid"], "chronos-prometheus"
            )
            self.assertTrue(variables[name]["includeAll"])
            self.assertEqual(variables[name]["type"], "query")
            self.assertIn("label_values", variables[name]["query"]["query"])

    def test_tables_use_table_format(self) -> None:
        tables = [panel for panel in self.panels if panel["type"] == "table"]
        self.assertGreaterEqual(len(tables), 2)
        for panel in tables:
            for target in panel["targets"]:
                self.assertEqual(target.get("format"), "table", panel["title"])
            self.assertTrue(panel.get("fieldConfig", {}).get("defaults"))

    def test_target_status_mapping(self) -> None:
        target_panel = next(
            panel for panel in self.panels if panel.get("title") == "Estado de targets"
        )
        mapping = target_panel["fieldConfig"]["defaults"]["mappings"][0]
        texts = {
            option["text"] for option in mapping["options"].values()
        }
        self.assertEqual(texts, {"UP", "DOWN"})

    def test_datasource_provisioning(self) -> None:
        content = DATASOURCE.read_text(encoding="utf-8")
        self.assertIn("uid: chronos-prometheus", content)
        self.assertIn("type: prometheus", content)
        self.assertIn("url: http://prometheus:9090", content)
        self.assertIn("isDefault: true", content)

    def test_dashboard_provider(self) -> None:
        content = PROVIDER.read_text(encoding="utf-8")
        self.assertIn("path: /var/lib/grafana/dashboards", content)
        self.assertIn("folder: CHRONOS", content)
        self.assertIn("disableDeletion: true", content)
        self.assertIn("allowUiUpdates: false", content)


if __name__ == "__main__":
    unittest.main(verbosity=2)
