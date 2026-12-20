from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from tests.cleanup import delete_new_rows, snapshot_ids


def graph() -> dict[str, Any]:
    return {
        "schemaVersion": "1",
        "name": "Evaluated workflow",
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "answer", "type": "llm", "config": {"model": "mock-llm"}},
            {"id": "end", "type": "end"},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "answer"},
            {"id": "e2", "source": "answer", "target": "end"},
        ],
    }


@pytest.fixture(autouse=True)
async def clean_workflows(services_ready: None) -> AsyncIterator[None]:
    workflows = await snapshot_ids("workflows")
    yield
    await delete_new_rows("workflows", workflows)


async def create_published(client: AsyncClient) -> dict[str, Any]:
    created = await client.post(
        "/api/v1/workflows", json={"name": "Evaluated workflow", "graph": graph()}
    )
    assert created.status_code == 201, created.text
    workflow: dict[str, Any] = created.json()
    published = await client.post(f"/api/v1/workflows/{workflow['id']}/publish")
    assert published.status_code == 200, published.text
    return workflow


async def create_dataset(client: AsyncClient, workflow_id: str) -> dict[str, Any]:
    response = await client.post(
        f"/api/v1/workflows/{workflow_id}/datasets",
        json={
            "name": "Smoke dataset",
            "cases": [
                {
                    "name": "answers with the mock",
                    "input": {"question": "Where is order 1001?"},
                    "expected": {"contains": ["mock"]},
                },
                {
                    "name": "expects a refund",
                    "input": {"question": "Refund please"},
                    "expected": {"contains": ["refunded"]},
                },
            ],
        },
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_dataset_round_trip(client: AsyncClient) -> None:
    workflow = await create_published(client)

    dataset = await create_dataset(client, workflow["id"])

    assert dataset["caseCount"] == 2
    assert [case["name"] for case in dataset["cases"]] == [
        "answers with the mock",
        "expects a refund",
    ]
    detail = await client.get(f"/api/v1/datasets/{dataset['id']}")
    assert detail.status_code == 200
    assert detail.json()["cases"][1]["expected"] == {"contains": ["refunded"]}
    listing = await client.get(f"/api/v1/workflows/{workflow['id']}/datasets")
    assert [item["id"] for item in listing.json()] == [dataset["id"]]


async def test_evaluation_scores_each_case_and_pins_the_version(
    client: AsyncClient,
) -> None:
    workflow = await create_published(client)
    dataset = await create_dataset(client, workflow["id"])

    response = await client.post(f"/api/v1/datasets/{dataset['id']}/runs", json={})

    assert response.status_code == 200, response.text
    run = response.json()
    assert run["status"] == "completed"
    assert run["versionNumber"] == 1
    assert run["summary"] == {
        "total": 2,
        "passed": 1,
        "failed": 1,
        "errored": 0,
        "score": 0.5,
        "judge": "unavailable",
        "versionNumber": 1,
        "provider": "mock",
    }
    assert [item["caseName"] for item in run["results"]] == [
        "answers with the mock",
        "expects a refund",
    ]
    results = {item["caseName"]: item for item in run["results"]}
    passed = results["answers with the mock"]
    failed = results["expects a refund"]
    assert passed["status"] == "passed"
    assert passed["score"] == 1.0
    assert passed["checks"][1] == {
        "name": "contains",
        "passed": True,
        "detail": "found: mock",
        "skipped": False,
    }
    assert failed["status"] == "failed"
    assert failed["checks"][1]["detail"] == "missing: refunded"
    assert failed["error"] is None

    listing = await client.get(f"/api/v1/datasets/{dataset['id']}/runs")
    assert [item["id"] for item in listing.json()] == [run["id"]]
    fetched = await client.get(f"/api/v1/evaluation-runs/{run['id']}")
    assert fetched.json()["summary"]["score"] == 0.5


async def test_compare_two_evaluations_of_the_same_dataset(client: AsyncClient) -> None:
    workflow = await create_published(client)
    dataset = await create_dataset(client, workflow["id"])
    first = (await client.post(f"/api/v1/datasets/{dataset['id']}/runs", json={})).json()
    second = (await client.post(f"/api/v1/datasets/{dataset['id']}/runs", json={})).json()

    response = await client.get(
        "/api/v1/evaluations/compare", params={"left": first["id"], "right": second["id"]}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["scoreDelta"] == 0.0
    assert {case["caseName"] for case in body["cases"]} == {
        "answers with the mock",
        "expects a refund",
    }
    assert body["left"]["versionNumber"] == body["right"]["versionNumber"] == 1


async def test_judge_is_reported_as_skipped_without_a_provider(
    client: AsyncClient,
) -> None:
    workflow = await create_published(client)
    dataset = (
        await client.post(
            f"/api/v1/workflows/{workflow['id']}/datasets",
            json={
                "name": "Judge dataset",
                "cases": [
                    {
                        "name": "judged case",
                        "input": {"question": "hello"},
                        "expected": {"judge": {"criteria": "is polite"}},
                    }
                ],
            },
        )
    ).json()

    run = (await client.post(f"/api/v1/datasets/{dataset['id']}/runs", json={})).json()

    checks = run["results"][0]["checks"]
    judge = next(check for check in checks if check["name"] == "llmJudge")
    assert judge["skipped"] is True
    assert run["summary"]["judge"] == "unavailable"
    assert run["results"][0]["status"] == "passed"


async def test_rejects_unknown_workflow_dataset_and_version(client: AsyncClient) -> None:
    workflow = await create_published(client)
    dataset = await create_dataset(client, workflow["id"])

    missing_workflow = await client.get(
        "/api/v1/workflows/00000000-0000-0000-0000-000000000000/datasets"
    )
    bad_dataset = await client.get("/api/v1/datasets/00000000-0000-0000-0000-000000000000")
    bad_version = await client.post(
        f"/api/v1/datasets/{dataset['id']}/runs",
        json={"versionId": "00000000-0000-0000-0000-000000000000"},
    )

    assert missing_workflow.status_code == 404
    assert bad_dataset.status_code == 404
    assert bad_version.status_code == 404
