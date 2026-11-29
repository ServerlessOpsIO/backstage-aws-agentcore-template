"""What the agent's image holds. The agent uses the common module's GitHub code, which is
copied into the image and not installed, so these keep the two in step."""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GITHUB = ROOT / "src" / "common" / "common" / "github"
AGENT = ROOT / "src" / "agent"

# In the image already: the standard library, and what Pipfile's [packages] bring.
IN_THE_IMAGE = {"jwt", "boto3"}


def imports(path):
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            found.add(node.module)
    return found


def test_the_image_is_given_the_common_package():
    dockerfile = (AGENT / "Dockerfile").read_text()
    assert "COPY src/common/common/ ./common/" in dockerfile
    ignored = (ROOT / ".dockerignore").read_text().splitlines()
    assert "!src/common" in ignored and "!src/agent" in ignored


def test_the_github_code_needs_nothing_the_image_lacks():
    """It may import the standard library, itself, and two packages the image has."""
    for path in GITHUB.glob("*.py"):
        for name in imports(path):
            top = name.split(".")[0]
            allowed = (top in sys.stdlib_module_names or top in IN_THE_IMAGE
                       or name.startswith("common.github"))
            assert allowed, f"{path.name} imports {name}"


def test_the_agent_uses_nothing_else_of_the_common_package():
    """The rest of it is for the Slack functions, and what it imports is not in the image."""
    for path in AGENT.rglob("*.py"):
        for name in imports(path):
            if name.split(".")[0] == "common":
                assert name.startswith("common.github"), f"{path.name} imports {name}"


def test_the_two_packages_the_image_needs_are_declared():
    pipfile = (ROOT / "Pipfile").read_text().split("[dev-packages]")[0]
    assert "pyjwt" in pipfile and "cryptography" in pipfile
