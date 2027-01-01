"""The fake GitHub these tests talk to.

It runs in a container. To run it from a fake-backends checkout instead, set
FAKE_BACKENDS_MODE=process and FAKE_BACKENDS_SOURCE to the checkout.
"""

import pytest
from fake_backends.testing import fake_fixture

from cattypus import CattypusGitHubClient

TOKEN = "token-alice"

fake_github = fake_fixture(
    "github",
    # Keep the version in step with fake-backends-testing in pyproject.toml.
    image="ghcr.io/mrsixw/fake-github:0.3.1"
    "@sha256:b889bbccb243a27dda195bec87bf613dd0a01ff08acc0a256ea1a2f2876a4613",
    seed={
        "tokens": {TOKEN: "alice"},
        "repos": [
            {
                "owner": "acme",
                "name": "widgets",
                "issues": [
                    {"number": number, "title": f"Sprocket {number}"}
                    for number in range(1, 6)
                ],
            }
        ],
    },
)


@pytest.fixture
def events():
    return []


@pytest.fixture
def client(fake_github, events):
    return CattypusGitHubClient(
        token=TOKEN, github_url=fake_github.url(), on_event=events.append
    )
