"""Tests del exporter CHRONOS (stdlib unittest, sin dependencias)."""

from __future__ import annotations

import http.client
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

EXPORTER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EXPORTER_ROOT))

import chronos_exporter as ce  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "etl_state.json"
BASE_GENERATED_AT = 1765000000


def load_fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def shifted_fixture(state_age_seconds: int = 30) -> dict:
    """Ajusta timestamps del fixture para que el estado sea reciente."""
    document = load_fixture()
    offset = int(time.time()) - BASE_GENERATED_AT - state_age_seconds
    document["generated_at"] += offset
    for job in document["jobs"]:
        for field in ("last_success_timestamp", "last_run_timestamp"):
            if isinstance(job.get(field), (int, float)) and job[field] > 0:
                job[field] += offset
    return document


class ExporterHTTPTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.state_path = Path(self.tempdir.name) / "etl_state.json"
        self.server = None
        self.thread = None

    def tearDown(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=2)
        self.tempdir.cleanup()

    def start(self, document: dict | None = None, raw: str | None = None) -> None:
        if raw is not None:
            self.state_path.write_text(raw, encoding="utf-8")
        elif document is not None:
            self.state_path.write_text(
                json.dumps(document, ensure_ascii=False), encoding="utf-8"
            )
        self.exporter = ce.Exporter(
            state_file=self.state_path,
            disk_path=Path("/"),
            proc_path=Path("/proc"),
            state_max_age=300,
        )
        self.server = ce.ExporterHTTPServer(("127.0.0.1", 0), ce.MetricsHandler)
        self.server.exporter = self.exporter
        self.thread = threading.Thread(
            target=lambda: self.server.serve_forever(poll_interval=0.05),
            daemon=True,
        )
        self.thread.start()
        self.port = self.server.server_address[1]

    def request(
        self, path: str, method: str = "GET", body: bytes | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, path, body=body)
            response = connection.getresponse()
            payload = response.read()
            return response.status, dict(response.getheaders()), payload
        finally:
            connection.close()

    def metrics(self) -> str:
        status, headers, payload = self.request("/metrics")
        self.assertEqual(status, 200)
        self.assertIn("text/plain; version=0.0.4", headers["Content-Type"])
        return payload.decode("utf-8")

    def metric_value(
        self,
        body: str,
        name: str,
        etl_job: str | None = None,
        queue: str | None = None,
    ) -> float:
        if etl_job is not None:
            label = f'etl_job="{ce.escape_label(etl_job)}"'
        elif queue is not None:
            label = f'queue="{ce.escape_label(queue)}"'
        else:
            label = None
        if label is None:
            pattern = rf"^{re.escape(name)} ([0-9.eE+-]+)$"
        else:
            pattern = rf"^{re.escape(name)}\{{{re.escape(label)}\}} ([0-9.eE+-]+)$"
        match = re.search(pattern, body, re.MULTILINE)
        self.assertIsNotNone(
            match, f"métrica no encontrada: {name} etl_job={etl_job} queue={queue}"
        )
        assert match is not None
        return float(match.group(1))


class HostMetricsTests(ExporterHTTPTestCase):
    def test_host_metrics_are_exposed(self) -> None:
        self.start(shifted_fixture())
        body = self.metrics()
        for metric in (
            "chronos_host_cpu_usage_percent",
            "chronos_host_memory_total_bytes",
            "chronos_host_memory_usage_percent",
            "chronos_host_disk_usage_percent",
            "chronos_host_load",
            "chronos_host_uptime_seconds",
            "chronos_exporter_build_info",
        ):
            self.assertIn(f"# TYPE {metric} ", body)
            self.assertIn(metric, body)
        usage = self.metric_value(body, "chronos_host_memory_usage_percent")
        self.assertGreaterEqual(usage, 0.0)
        self.assertLessEqual(usage, 100.0)

    def test_host_metrics_survive_missing_proc(self) -> None:
        self.start(shifted_fixture())
        self.exporter.host.proc_path = Path(self.tempdir.name) / "no-proc"
        body = self.metrics()
        self.assertIn("chronos_etl_state_valid 1", body)
        self.assertIn("chronos_exporter_host_errors_total", body)


class EtlMetricsTests(ExporterHTTPTestCase):
    def test_etl_job_metrics_and_freshness(self) -> None:
        document = shifted_fixture(state_age_seconds=30)
        self.start(document)
        body = self.metrics()
        self.assertIn("chronos_etl_state_valid 1", body)
        self.assertEqual(self.metric_value(body, "chronos_etl_jobs_total"), 3)
        self.assertEqual(self.metric_value(body, "chronos_etl_jobs_healthy"), 1)
        self.assertEqual(self.metric_value(body, "chronos_etl_jobs_unhealthy"), 2)
        self.assertEqual(
            self.metric_value(body, "chronos_etl_jobs_critical_unhealthy"), 1
        )
        self.assertEqual(self.metric_value(body, "chronos_etl_jobs_stale"), 1)
        self.assertEqual(
            self.metric_value(
                body, "chronos_etl_job_healthy", etl_job="orders_cdc"
            ),
            1,
        )
        self.assertEqual(
            self.metric_value(body, "chronos_etl_failures_total", "billing_reconcile"),
            2,
        )
        self.assertEqual(
            self.metric_value(
                body, "chronos_etl_rows_processed_last_run", "orders_cdc"
            ),
            12450,
        )
        self.assertEqual(
            self.metric_value(
                body, "chronos_etl_freshness_sla_seconds", "orders_cdc"
            ),
            1800,
        )
        freshness = self.metric_value(
            body, "chronos_etl_freshness_seconds", "orders_cdc"
        )
        self.assertGreaterEqual(freshness, 140)
        self.assertLess(freshness, 200)
        last_success = self.metric_value(
            body, "chronos_etl_last_success_timestamp_seconds", "orders_cdc"
        )
        self.assertAlmostEqual(
            last_success, document["jobs"][0]["last_success_timestamp"], delta=1
        )

    def test_source_and_queue_metrics(self) -> None:
        self.start(shifted_fixture())
        body = self.metrics()
        self.assertEqual(
            self.metric_value(
                body, "chronos_etl_source_file_present", "orders_cdc"
            ),
            1,
        )
        self.assertEqual(
            self.metric_value(body, "chronos_queue_depth", queue="orders_pending"), 3
        )
        self.assertEqual(
            self.metric_value(
                body, "chronos_queue_oldest_item_age_seconds", queue="orders_pending"
            ),
            900,
        )
        self.assertEqual(
            self.metric_value(body, "chronos_queue_lagging", queue="orders_pending"), 0
        )
        self.assertNotIn(
            'chronos_queue_oldest_item_age_seconds{queue="billing_pending"}',
            body,
        )

    def test_label_values_are_escaped(self) -> None:
        self.start(shifted_fixture())
        body = self.metrics()
        self.assertIn('etl_job="weird\\"job\\\\name"', body)
        self.assertIn("chronos_etl_job_state_valid", body)

    def test_never_succeeded_has_zero_timestamp_and_large_freshness(self) -> None:
        self.start(shifted_fixture())
        body = self.metrics()
        self.assertEqual(
            self.metric_value(
                body, "chronos_etl_last_success_timestamp_seconds", "weird\"job\\name"
            ),
            0,
        )
        freshness = self.metric_value(
            body, "chronos_etl_freshness_seconds", "weird\"job\\name"
        )
        self.assertGreater(freshness, 1_000_000_000)


class StateValidationTests(ExporterHTTPTestCase):
    def test_missing_state_is_not_ready(self) -> None:
        self.start()
        body = self.metrics()
        self.assertIn("chronos_etl_state_valid 0", body)
        self.assertNotIn("chronos_etl_jobs_total", body)
        status, _, payload = self.request("/readyz")
        self.assertEqual(status, 503)
        payload_json = json.loads(payload)
        self.assertEqual(payload_json["status"], "not_ready")
        self.assertEqual(
            payload_json["checks"]["state"]["reason"], "state_file_missing"
        )

    def test_invalid_json_is_reported(self) -> None:
        self.start(raw="{not-json")
        self.assertIn("chronos_etl_state_valid 0", self.metrics())
        status, _, payload = self.request("/readyz")
        self.assertEqual(status, 503)
        self.assertIn("invalid_json", json.loads(payload)["checks"]["state"]["reason"])

    def test_schema_validation_rejects_bad_jobs(self) -> None:
        document = shifted_fixture()
        document["jobs"] = "not-a-list"
        self.start(document)
        self.assertIn("chronos_etl_state_valid 0", self.metrics())
        status, _, payload = self.request("/readyz")
        self.assertEqual(status, 503)
        self.assertIn("schema", json.loads(payload)["checks"]["state"]["reason"])

    def test_state_too_large_is_rejected(self) -> None:
        self.state_path.write_bytes(b"x" * (ce.DEFAULT_STATE_MAX_BYTES + 1))
        self.start()
        self.assertIn("chronos_etl_state_valid 0", self.metrics())

    def test_future_generated_at_is_clamped_to_zero_age(self) -> None:
        document = shifted_fixture()
        document["generated_at"] = int(time.time()) + 3600
        self.start(document)
        status, _, payload = self.request("/readyz")
        self.assertEqual(status, 200)
        body = self.metrics()
        self.assertEqual(self.metric_value(body, "chronos_healthcheck_age_seconds"), 0)

    def test_stale_state_is_not_ready_but_metrics_are_valid(self) -> None:
        self.start(shifted_fixture(state_age_seconds=600))
        self.assertIn("chronos_etl_state_valid 1", self.metrics())
        status, _, payload = self.request("/readyz")
        self.assertEqual(status, 503)
        self.assertEqual(
            json.loads(payload)["checks"]["state"]["reason"], "state_too_old"
        )


class HTTPTests(ExporterHTTPTestCase):
    def test_healthz_root_and_404(self) -> None:
        self.start(shifted_fixture())
        status, _, payload = self.request("/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)["status"], "ok")
        status, _, payload = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("chronos-exporter", json.loads(payload)["service"])
        status, _, _ = self.request("/no-existe")
        self.assertEqual(status, 404)

    def test_post_is_method_not_allowed(self) -> None:
        self.start(shifted_fixture())
        status, headers, _ = self.request("/metrics", method="POST", body=b"x")
        self.assertEqual(status, 405)
        self.assertEqual(headers["Allow"], "GET, HEAD")

    def test_head_has_no_body(self) -> None:
        self.start(shifted_fixture())
        status, headers, payload = self.request("/metrics", method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(payload, b"")
        self.assertGreater(int(headers["Content-Length"]), 0)

    def test_readyz_ready_payload(self) -> None:
        self.start(shifted_fixture(state_age_seconds=20))
        status, _, payload = self.request("/readyz")
        self.assertEqual(status, 200)
        data = json.loads(payload)
        self.assertEqual(data["status"], "ready")
        self.assertLessEqual(data["checks"]["state"]["age_seconds"], 300)


class HelpersTests(unittest.TestCase):
    def test_escape_label(self) -> None:
        self.assertEqual(ce.escape_label('a"b\\c\nd'), 'a\\"b\\\\c\\nd')

    def test_format_number(self) -> None:
        self.assertEqual(ce.format_number(True), "1")
        self.assertEqual(ce.format_number(42), "42")
        self.assertEqual(ce.format_number(42.5), "42.5")
        self.assertIsNone(ce.format_number(float("nan")))
        self.assertIsNone(ce.format_number(float("inf")))
        self.assertIsNone(ce.format_number("no-number"))

    def test_env_int_invalid(self) -> None:
        import os

        os.environ["CHRONOS_TEST_BAD_INT"] = "nope"
        try:
            with self.assertRaises(SystemExit):
                ce.env_int("CHRONOS_TEST_BAD_INT", 1)
        finally:
            del os.environ["CHRONOS_TEST_BAD_INT"]


if __name__ == "__main__":
    unittest.main(verbosity=2)
