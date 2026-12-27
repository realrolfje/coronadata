import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from modules.brondata import dateCache
from modules.buildtime import build_datetime, reference_datetime
from modules.defaults import PRESERVED_HISTORY_END
from pipeline.calculations import (
    calculate_coronadata_estimate,
    calculate_cumulative_totals,
    calculate_wastewater_estimate,
)
from pipeline.legacy_transform import transform_prevalence, transform_rivm_tests
from pipeline.site_export import build_surveillance_export
from createZiekGraph import merge_lcps_history, select_date_range
from pipeline.sari import observation_date
from pipeline.weekly_trend import parser as weekly_trend_parser
from pipeline.erviss import parse as parse_erviss
from createRtGraph import select_rt_date_range
from createCovidTestsGraph import select_test_date_range
from createHeatmap import select_age_date_range
from createVariantenGraph import createVariantenGraph, estimate_on_date


def record():
    return {
        "positief": 0, "nu_opgenomen": 0, "overleden": 0,
        "rivm_schatting_besmettelijk": {"min": None, "max": None, "value": None},
    }


class PipelineRefactorTest(unittest.TestCase):
    def test_variant_chart_keeps_existing_svg_without_usable_estimates(self):
        variant = {
            "Date_of_statistics_week_start": "2026-10-19",
            "Variant_code": "Example",
            "Variant_name": "",
            "Variant_cases": 1,
            "Is_subvariant_of": "",
        }
        cases = (
            ([], "geen bruikbare weken"),
            ([dict(variant, Sample_size=5)], "geen bruikbare weken"),
            ([dict(variant, Sample_size=20)], "geen variantenschattingen"),
        )
        for variants, warning in cases:
            with (
                self.subTest(warning=warning, variants=variants),
                tempfile.TemporaryDirectory() as directory,
                patch("createVariantenGraph.GRAPHS_DIR", Path(directory)),
                patch("createVariantenGraph.arguments.lastDays", return_value=365),
                patch("createVariantenGraph.logError") as log_error,
            ):
                chart = Path(directory) / "variants-365.svg"
                chart.write_text("existing SVG")
                createVariantenGraph({"2026-10-19": {"rolf_besmettelijk": None}}, variants)
                self.assertIn(warning, log_error.call_args.args[0])
                self.assertEqual("existing SVG", chart.read_text())

    def test_date_parser_sanitizes_and_reuses_dates(self):
        first = dateCache.parse("2020-03-01T10:30:00Z")
        second = dateCache.parse("2020-03-01")
        self.assertEqual("2020-03-01", dateCache.sanitizeDate("2020-03-01T10:30:00Z"))
        self.assertEqual(first.date(), second.date())

    def test_fixture_transform_merges_without_discarding_existing_fields(self):
        daily = {"2020-03-01": record() | {"preserved": 42}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prevalence.json"
            path.write_text(json.dumps([{"Date": "2020-03-01", "prev_low": "10", "prev_up": "30", "prev_avg": "20"}]))
            report = transform_prevalence(path, daily)
        self.assertEqual(3, report.observations_written)
        self.assertEqual(42, daily["2020-03-01"]["preserved"])
        self.assertEqual(20, daily["2020-03-01"]["rivm_schatting_besmettelijk"]["value"])

    def test_source_transform_aggregates_rows_by_date(self):
        daily = {}
        def ensure(date):
            return daily.setdefault(date, record())
        fixture = [
            {"Date_of_statistics": "2020-03-01", "Tested_with_result": 10, "Tested_positive": 2},
            {"Date_of_statistics": "2020-03-01", "Tested_with_result": 5, "Tested_positive": 1},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tests.json"
            path.write_text(json.dumps(fixture))
            transform_rivm_tests(path, daily, ensure)
        self.assertEqual(15, daily["2020-03-01"]["rivm_totaal_tests"])
        self.assertEqual(3, daily["2020-03-01"]["rivm_totaal_tests_positief"])

    def test_cumulative_calculation_is_deterministic(self):
        daily = {"2020-03-01": record(), "2020-03-02": record()}
        daily["2020-03-01"].update(positief=2, nu_opgenomen=1)
        daily["2020-03-02"].update(positief=3, overleden=1)
        first, second = copy.deepcopy(daily), copy.deepcopy(daily)
        calculate_cumulative_totals(first)
        calculate_cumulative_totals(second)
        self.assertEqual(first, second)
        self.assertEqual(5, first["2020-03-02"]["totaal_positief"])

    def test_derived_estimates_do_not_rewrite_preserved_history(self):
        daily = {
            PRESERVED_HISTORY_END: {
                "RNA": {
                    "totaal_RNA_per_100k": 10_000,
                    "totaal_RNA_metingen": 31,
                    "RNA_per_100k_avg": 10_000,
                    "besmettelijk": 123,
                },
                "rivm_schatting_besmettelijk": {"value": 10_000},
                "rivm_totaal_tests": 10,
                "rivm_totaal_tests_positief": 2,
                "varianten": {},
                "rolf_besmettelijk": 456,
            },
            "2024-09-24": {
                "RNA": {
                    "totaal_RNA_per_100k": 20_000,
                    "totaal_RNA_metingen": 31,
                    "RNA_per_100k_avg": 20_000,
                    "besmettelijk": None,
                },
                "rivm_schatting_besmettelijk": {"value": 20_000},
                "rivm_totaal_tests": 10,
                "rivm_totaal_tests_positief": 2,
                "varianten": {},
                "rolf_besmettelijk": None,
            },
        }
        calculate_wastewater_estimate(daily)
        calculate_coronadata_estimate(daily)
        self.assertEqual(123, daily[PRESERVED_HISTORY_END]["RNA"]["besmettelijk"])
        self.assertEqual(456, daily[PRESERVED_HISTORY_END]["rolf_besmettelijk"])
        self.assertIsNotNone(daily["2024-09-24"]["RNA"]["besmettelijk"])
        self.assertIsNotNone(daily["2024-09-24"]["rolf_besmettelijk"])

    def test_variant_estimate_interpolates_only_bounded_gaps(self):
        daily = {
            "2024-08-19": {"rolf_besmettelijk": 80_000},
            "2024-09-30": {"rolf_besmettelijk": 62_000},
        }
        self.assertEqual(71_000, estimate_on_date(daily, "2024-09-09"))
        self.assertIsNone(
            estimate_on_date(daily, "2024-09-09", max_gap_days=28)
        )

    def test_project_paths_do_not_depend_on_current_directory(self):
        from modules.defaults import DAILY_STATS
        self.assertEqual(PROJECT_ROOT / "data/daily-stats.json", DAILY_STATS)

    def test_site_export_labels_reported_and_calculated_series(self):
        daily = {
            "2024-01-01": {
                "RNA": {"RNA_per_100k_avg": 120, "besmettelijk": 4500}
            },
            "2024-01-02": {
                "RNA": {"RNA_per_100k_avg": 0, "besmettelijk": None}
            },
        }
        export = build_surveillance_export(daily)
        self.assertEqual("2024-01-01", export["newest_observation"])
        self.assertEqual(["reported", "calculated"], [item["status"] for item in export["series"]])
        self.assertEqual(1, len(export["observations"]))

    def test_render_time_is_based_on_newest_observation(self):
        daily = {"2020-01-01": {}, "2024-05-06": {}}
        self.assertEqual("2024-05-06T12:00:00", reference_datetime(daily).isoformat())

    def test_build_time_uses_override(self):
        from unittest import mock
        with mock.patch.dict("os.environ", {"CORONADATA_BUILD_DATE": "2026-11-04T09:02:00"}):
            self.assertEqual("2026-11-04T09:02:00", build_datetime().isoformat())

    def test_short_hospital_chart_ends_at_last_hospital_observation(self):
        daily = {
            "2024-01-01": {"nu_opgenomen": 10, "nu_op_ic": 2},
            "2024-01-02": {"nu_opgenomen": 0, "nu_op_ic": 0},
            "2025-01-01": {"nu_opgenomen": 0, "nu_op_ic": 0},
        }
        selected = select_date_range(daily, 365)
        self.assertEqual("2024-01-01", selected[-1].strftime("%Y-%m-%d"))

    def test_short_rt_chart_ends_at_last_rt_observation(self):
        daily = {
            "2023-07-09": {"Rt_avg": None, "Rt_low": 0.1, "Rt_up": 0.3},
            "2023-07-10": {"Rt_avg": None, "Rt_low": None, "Rt_up": None},
            "2025-01-01": {"Rt_avg": None, "Rt_low": None, "Rt_up": None},
        }
        selected = select_rt_date_range(daily, 365)
        self.assertEqual("2023-07-09", selected[-1].strftime("%Y-%m-%d"))

    def test_short_test_chart_ends_at_last_test_observation(self):
        daily = {
            "2023-03-17": {"rivm_totaal_tests": 100},
            "2023-03-18": {"rivm_totaal_tests": None},
            "2025-01-01": {"rivm_totaal_tests": None},
        }
        selected = select_test_date_range(daily, 365)
        self.assertEqual("2023-03-17", selected[-1].strftime("%Y-%m-%d"))

    def test_full_test_chart_ends_at_last_test_observation(self):
        daily = {
            "2023-03-17": {"rivm_totaal_tests": 100},
            "2025-01-01": {"rivm_totaal_tests": None},
        }
        selected = select_test_date_range(daily, 0)
        self.assertEqual("2023-03-17", selected[-1].strftime("%Y-%m-%d"))

    def test_short_age_chart_ends_at_last_age_observation(self):
        daily = {
            "2023-04-04": {"besmettingleeftijd": {"65": 3}},
            "2023-04-05": {"besmettingleeftijd": {"65": 0}},
            "2025-01-01": {"besmettingleeftijd": {}},
        }
        selected = select_age_date_range(daily, 365)
        self.assertEqual("2023-04-04", selected[-1].strftime("%Y-%m-%d"))

    def test_full_age_chart_ends_at_last_age_observation(self):
        daily = {
            "2023-04-04": {"besmettingleeftijd": {"65": 3}},
            "2025-01-01": {"besmettingleeftijd": {}},
        }
        selected = select_age_date_range(daily, 0)
        self.assertEqual("2023-04-04", selected[-1].strftime("%Y-%m-%d"))

    def test_full_age_chart_starts_at_first_age_observation(self):
        daily = {
            "2020-03-01": {"besmettingleeftijd": {}},
            "2021-10-04": {"besmettingleeftijd": {"45": 2}},
            "2023-04-04": {"besmettingleeftijd": {"65": 3}},
        }
        selected = select_age_date_range(daily, 0)
        self.assertEqual("2021-10-04", selected[0].strftime("%Y-%m-%d"))

    def test_lcps_extension_does_not_modify_original_daily_data(self):
        import tempfile
        from pathlib import Path

        daily = {"2024-01-01": {"nu_opgenomen": 1006, "nu_op_ic": 52}}
        csv_text = (
            "datum,IC_bezetting_covid,kliniek_bezetting_covid\n"
            "02-01-2024,47,672\n"
            "31-05-2024,5,52\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "lcps.csv"
            path.write_text(csv_text)
            merged = merge_lcps_history(daily, path)
        self.assertNotIn("2024-01-02", daily)
        self.assertEqual(672, merged["2024-01-02"]["nu_opgenomen"])
        self.assertEqual(5, merged["2024-05-31"]["nu_op_ic"])

    def test_sari_season_week_becomes_iso_monday(self):
        self.assertEqual("2025-09-29", observation_date("2025/2026", "40").isoformat())
        self.assertEqual("2026-01-05", observation_date("2025/2026", "2").isoformat())

    def test_weekly_trend_parser_keeps_missing_values_missing(self):
        import tempfile
        from pathlib import Path

        parse = weekly_trend_parser("trend", "trend_value", "percent")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trend.csv"
            path.write_text(
                '"week";"season";"value"\n'
                '40;"2026/2027";4.18\n'
                '41;"2026/2027";\n'
            )
            result = parse(path)
        self.assertEqual(1, len(result.observations))
        self.assertEqual("2026-09-28", result.newest_observation)
        self.assertEqual(["1 weeks have no reported value"], result.warnings)

    def test_erviss_parser_keeps_only_dutch_sars_cov_2_detection_totals(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "erviss.csv"
            path.write_text(
                "survtype,countryname,yearweek,pathogen,pathogentype,pathogensubtype,indicator,age,value\n"
                "non-sentinel,Netherlands,2026-W42,SARS-CoV-2,SARS-CoV-2,SARS-CoV-2,detections,total,111\n"
                "non-sentinel,Netherlands,2026-W43,SARS-CoV-2,SARS-CoV-2,SARS-CoV-2,detections,total,116\n"
                "non-sentinel,Netherlands,2026-W43,SARS-CoV-2,SARS-CoV-2,SARS-CoV-2,detections,total,116\n"
                "non-sentinel,Netherlands,2026-W43,SARS-CoV-2,SARS-CoV-2,SARS-CoV-2,detections,65+,40\n"
                "non-sentinel,Netherlands,2023-W40,SARS-CoV-2,SARS-CoV-2,SARS-CoV-2,tests,total,9000\n"
                "non-sentinel,Netherlands,2026-W43,Influenza,Influenza,total,detections,total,12\n"
                "non-sentinel,Austria,2026-W43,SARS-CoV-2,SARS-CoV-2,SARS-CoV-2,detections,total,300\n"
            )
            result = parse_erviss(path)
        self.assertEqual(
            [("2026-10-12", 111.0), ("2026-10-19", 116.0)],
            [(item.date, item.value) for item in result.observations],
        )
        self.assertEqual("2026-10-19", result.newest_observation)
        self.assertEqual([], result.warnings)

    def test_erviss_parser_skips_weeks_with_conflicting_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "erviss.csv"
            path.write_text(
                "survtype,countryname,yearweek,pathogen,indicator,age,value\n"
                "non-sentinel,Netherlands,2026-W49,SARS-CoV-2,detections,total,111\n"
                "non-sentinel,Netherlands,2026-W50,SARS-CoV-2,detections,total,116\n"
                "non-sentinel,Netherlands,2026-W50,SARS-CoV-2,detections,total,119\n"
                "non-sentinel,Netherlands,2026-W50,SARS-CoV-2,detections,total,116\n"
            )
            result = parse_erviss(path)
        self.assertEqual([111.0], [item.value for item in result.observations])
        self.assertEqual("2026-11-30", result.newest_observation)
        self.assertEqual(
            ["Skipped ERVISS week with conflicting detection counts: 2026-W50"],
            result.warnings,
        )


if __name__ == "__main__":
    unittest.main()
