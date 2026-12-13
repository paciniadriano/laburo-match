"""Publish an eval run to Opik as an experiment, so runs can be compared item by item.

Our runner drives the run (budget, cache, concurrency, each suite's gate) and the results file
stays the source of truth; Opik only receives the finished scores. In Opik an experiment links
each item of a dataset to a trace that carries that item's scores, so one trace per item is
created here, holding the item's id and scores and nothing else.
"""

from typing import Any, Protocol

from opik.api_objects.experiment.experiment_item import ExperimentItemReferences

from evals.result import ItemScore


class _OpikClient(Protocol):  # the part of `opik.Opik` this module uses
    def get_or_create_dataset(self, name: str) -> Any: ...
    def create_experiment(
        self, dataset_name: str, name: str, experiment_config: dict[str, Any]
    ) -> Any: ...
    def trace(self, **fields: Any) -> Any: ...
    def flush(self) -> Any: ...


def publish(
    client: _OpikClient,
    *,
    dataset: str,
    experiment: str,
    config: dict[str, Any],
    items: list[ItemScore],
) -> bool:
    """Create the experiment `experiment` on the Opik dataset `dataset` (its items are added
    the first time they are seen); False when the suite scored no items."""
    if not items:
        return False
    opik_dataset = client.get_or_create_dataset(name=dataset)
    opik_dataset.insert([{"item": scored.item} for scored in items])  # skips the ones it has
    item_ids = {row["item"]: row["id"] for row in opik_dataset.get_items()}

    run = client.create_experiment(dataset_name=dataset, name=experiment, experiment_config=config)
    references = []
    for scored in items:
        trace = client.trace(
            name=dataset,
            input={"item": scored.item},
            feedback_scores=[{"name": k, "value": v} for k, v in scored.scores.items()],
        )
        references.append(
            ExperimentItemReferences(dataset_item_id=item_ids[scored.item], trace_id=trace.id)
        )
    run.insert(experiment_items_references=references)
    client.flush()
    return True
