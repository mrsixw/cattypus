"""Paging through REST results, with HTTP faked."""

from itertools import islice

import pytest

from cattypus import (
    CattypusGitHubClient,
    InvalidResponseError,
    NotFoundError,
    UntrustedUrlError,
)

URL = "https://api.github.com/things"


@pytest.fixture
def client():
    return CattypusGitHubClient(token="ghp_secret")


def page(body, next_url=None):
    headers = {"Link": f'<{next_url}>; rel="next", <{URL}>; rel="first"'}
    return {"json": body, "headers": headers if next_url else {}}


def test_every_page_is_followed(requests_mock, client):
    # GitHub's links need not look like the first request.
    second = "https://api.github.com/repositories/1/things?cursor=a%3D"
    requests_mock.get(URL, **page([1, 2], second))
    requests_mock.get(second, **page([3]))
    assert list(client.paginate("/things", {"state": "open"})) == [1, 2, 3]
    first, last = requests_mock.request_history
    assert first.qs == {"state": ["open"], "per_page": ["100"]}
    assert last.url == second


@pytest.mark.parametrize(
    ("path", "params"), [("/things", {"per_page": 5}), ("/things?per_page=5", None)]
)
def test_the_caller_can_choose_the_page_size(requests_mock, client, path, params):
    requests_mock.get(URL, **page([1]))
    assert list(client.paginate(path, params)) == [1]
    assert requests_mock.last_request.qs == {"per_page": ["5"]}


def test_a_list_inside_the_reply_is_unwrapped(requests_mock, client):
    requests_mock.get(URL, **page({"total_count": 2, "items": [1]}, f"{URL}?page=2"))
    requests_mock.get(f"{URL}?page=2", **page({"total_count": 2, "items": [2]}))
    assert list(client.paginate("/things", items_key="items")) == [1, 2]


def test_an_empty_page_does_not_end_the_results(requests_mock, client):
    requests_mock.get(URL, **page([], f"{URL}?page=2"))
    requests_mock.get(f"{URL}?page=2", **page([2]))
    assert list(client.paginate("/things")) == [2]


def test_no_page_is_fetched_before_it_is_needed(requests_mock, client):
    requests_mock.get(URL, **page([1, 2], f"{URL}?page=2"))
    items = client.paginate("/things")
    assert not requests_mock.called
    assert list(islice(items, 2)) == [1, 2]
    assert requests_mock.call_count == 1


def test_a_link_to_another_host_is_refused(requests_mock, client):
    requests_mock.get(URL, **page([1], "https://evil.test/things?page=2"))
    items = client.paginate("/things")
    assert next(items) == 1
    with pytest.raises(UntrustedUrlError):
        next(items)
    assert requests_mock.call_count == 1


@pytest.mark.parametrize(
    ("body", "items_key"),
    [
        ({"items": []}, None),
        ([], "items"),
        ({"other": []}, "items"),
        ({"items": {}}, "items"),
    ],
)
def test_a_reply_without_the_list_is_invalid(requests_mock, client, body, items_key):
    requests_mock.get(URL, json=body)
    with pytest.raises(InvalidResponseError, match="/things"):
        list(client.paginate("/things", items_key=items_key))


def test_errors_are_raised_as_for_any_call(requests_mock, client):
    requests_mock.get(URL, status_code=404)
    with pytest.raises(NotFoundError):
        list(client.paginate("/things"))
