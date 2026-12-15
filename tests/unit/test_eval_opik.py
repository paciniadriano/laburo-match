import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evals.opik_experiment import publish
from evals.result import ItemScore
from evals.run_eval import code_version, task_versions
from src.config.settings import Settings
from src.llm.tasks import LLM_TASKS


@dataclass
class FakeDataset:
    rows: list[dict[str, Any]] = field(default_factory=list)

    def insert(self, items: list[dict[str, Any]]) -> None:
        for item in items:  # like Opik: content already there is skipped
            if all(row["item"] != item["item"] for row in self.rows):
                self.rows.append({"id": f"ds-{len(self.rows)}", **item})

    def get_items(self) -> list[dict[str, Any]]:
        return self.rows


@dataclass
class FakeTrace:
    id: str


@dataclass
class FakeExperiment:
    name: str
    config: dict[str, Any]
    references: list[Any] = field(default_factory=list)

    def insert(self, experiment_items_references: list[Any]) -> None:
        self.references.extend(experiment_items_references)


@dataclass
class FakeOpik:
    datasets: dict[str, FakeDataset] = field(default_factory=dict)
    experiments: list[FakeExperiment] = field(default_factory=list)
    traces: list[dict[str, Any]] = field(default_factory=list)
    flushed: bool = False

    def get_or_create_dataset(self, name: str) -> FakeDataset:
        return self.datasets.setdefault(name, FakeDataset())

    def create_experiment(
        self, dataset_name: str, name: str, experiment_config: dict[str, Any]
    ) -> FakeExperiment:
        self.experiments.append(FakeExperiment(name, experiment_config))
        return self.experiments[-1]

    def trace(self, **fields: Any) -> FakeTrace:
        self.traces.append(fields)
        return FakeTrace(f"tr-{len(self.traces)}")

    def flush(self) -> None:
        self.flushed = True


ITEMS = [
    ItemScore("01@AR", {"correct": 1.0, "wrongly_discarded": 0.0}),
    ItemScore("02@AR", {"correct": 0.0, "wrongly_discarded": 0.0}),
]


def _publish(client: FakeOpik, experiment: str, items: list[ItemScore] = ITEMS) -> bool:
    return publish(
        client,
        dataset="eligibility-dev",
        experiment=experiment,
        config={"model": "gpt-6-luna", "passed": True},
        items=items,
    )


def test_each_item_is_a_trace_with_its_scores_linked_to_its_dataset_item():
    client = FakeOpik()

    assert _publish(client, "eligibility-dev-20261213-100000")

    (experiment,) = client.experiments
    assert experiment.name == "eligibility-dev-20261213-100000"
    assert experiment.config == {"model": "gpt-6-luna", "passed": True}
    assert client.traces[0]["input"] == {"item": "01@AR"}
    assert client.traces[0]["feedback_scores"] == [
        {"name": "correct", "value": 1.0},
        {"name": "wrongly_discarded", "value": 0.0},
    ]
    links = [(r.dataset_item_id, r.trace_id) for r in experiment.references]
    assert links == [("ds-0", "tr-1"), ("ds-1", "tr-2")]
    assert client.flushed


def test_a_second_run_reuses_the_dataset_items_so_runs_compare_item_by_item():
    client = FakeOpik()
    _publish(client, "first")
    _publish(client, "second", [*ITEMS, ItemScore("03@AR", {"correct": 1.0})])

    rows = client.datasets["eligibility-dev"].rows
    assert [row["item"] for row in rows] == ["01@AR", "02@AR", "03@AR"]
    second = client.experiments[1].references
    assert [r.dataset_item_id for r in second] == ["ds-0", "ds-1", "ds-2"]


def test_only_ids_and_numbers_reach_opik():
    client = FakeOpik()
    _publish(client, "run")

    for trace in client.traces:
        assert set(trace) == {"name", "input", "feedback_scores"}
        assert set(trace["input"]) == {"item"}


def test_a_suite_without_scores_publishes_nothing():
    client = FakeOpik()

    assert not _publish(client, "letters-dev", [])
    assert client.experiments == [] and client.datasets == {}


def test_the_run_header_names_the_code_and_every_tasks_model_and_version():
    settings = Settings.from_env_file(Path(__file__).parents[2] / ".env.sample")

    versions = task_versions(settings)

    assert set(versions) == set(LLM_TASKS)  # the split and the editor too, not only main tasks
    assert all(re.fullmatch(r"\S+ [0-9a-f]{12}", value) for value in versions.values())
    assert re.fullmatch(r"[0-9a-f]{7,}(\+dirty)?", code_version())
