"""What the agent's image holds. The agent uses the common module's session engine and its
GitHub code, which are copied into the image and not installed, so these keep the two in step."""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMON = ROOT / "src" / "common" / "common"
# The parts of the common package the agent uses.
FOR_THE_AGENT = ("github", "session")
AGENT = ROOT / "src" / "agent"

# In the image already: the standard library, and what Pipfile's [packages] bring.
IN_THE_IMAGE = {"jwt", "boto3", "claude_agent_sdk", "yaml"}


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


def uses(name):
    return any(name == f"common.{part}" or name.startswith(f"common.{part}.") for part in FOR_THE_AGENT)


def test_what_the_agent_uses_of_the_common_package_needs_nothing_the_image_lacks():
    """It may import the standard library, itself, and packages the image has."""
    for part in FOR_THE_AGENT:
        for path in (COMMON / part).rglob("*.py"):
            for name in imports(path):
                top = name.split(".")[0]
                allowed = top in sys.stdlib_module_names or top in IN_THE_IMAGE or uses(name)
                assert allowed, f"{path.name} imports {name}"


def test_the_agent_uses_nothing_else_of_the_common_package():
    """The rest of it, where there is any, is not for the agent, and what it imports is not in the image."""
    for path in AGENT.rglob("*.py"):
        for name in imports(path):
            if name.split(".")[0] == "common":
                assert uses(name), f"{path.name} imports {name}"


def test_the_two_packages_the_image_needs_are_declared():
    pipfile = (ROOT / "Pipfile").read_text().split("[dev-packages]")[0]
    assert "pyjwt" in pipfile and "cryptography" in pipfile
