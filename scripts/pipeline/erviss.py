import csv
import datetime
import hashlib
from pathlib import Path

from .models import Observation, ParserResult


SOURCE_ID = "ecdc_erviss_nl_sars_cov_2_detections"
REQUIRED_FIELDS = {
    "survtype", "countryname", "yearweek", "pathogen", "indicator", "age", "value",
}


def parse(filename):
    path = Path(filename)
    raw = path.read_bytes()
    observations_by_date = {}
    conflicting_dates = set()
    with path.open(newline="", encoding="utf-8-sig") as source_file:
        reader = csv.DictReader(source_file)
        missing = REQUIRED_FIELDS - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"ERVISS CSV is missing fields: {sorted(missing)}")
        for index, row in enumerate(reader, start=2):
            if (
                row["countryname"] != "Netherlands"
                or row["pathogen"] != "SARS-CoV-2"
                or row["survtype"] != "non-sentinel"
                or row["indicator"] != "detections"
                or row["age"] != "total"
            ):
                continue
            date = datetime.date.fromisoformat(row["yearweek"])
            value = int(row["value"])
            if value < 0:
                raise ValueError(f"negative ERVISS detections on row {index}")
            previous = observations_by_date.get(date)
            if previous is not None:
                if previous.value != value:
                    conflicting_dates.add(date)
                continue
            observations_by_date[date] = Observation(
                source_id=SOURCE_ID,
                metric="erviss_sars_cov_2_detections_weekly",
                date=date.isoformat(),
                value=float(value),
                unit="positive_samples_per_week",
                dimensions={"yearweek": row["yearweek"]},
            )
    observations = [
        observation for date, observation in observations_by_date.items()
        if date not in conflicting_dates
    ]
    if not observations:
        raise ValueError("expected at least one Dutch SARS-CoV-2 ERVISS observation")
    return ParserResult(
        source_id=SOURCE_ID,
        observations=observations,
        newest_observation=max(item.date for item in observations),
        warnings=[
            f"Skipped ERVISS week with conflicting detection counts: "
            f"{observations_by_date[date].dimensions['yearweek']}"
            for date in sorted(conflicting_dates)
        ],
        provenance={"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()},
    )
