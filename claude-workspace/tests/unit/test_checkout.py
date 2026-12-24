"""Unit tests for copying a repository's files: GitHub and its archives are played here."""

import io
import json
import tarfile

import pytest

from common.github import checkout
from common.github.public import Unreadable

ORG = "ExampleOrg"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
TOP = f"billing-{COMMIT}"


class FakeGitHub:
    """Answers the two questions find asks, from what it is told of one repository."""

    def __init__(self, about=None, commit=COMMIT, status=200):
        self.about = {"name": "billing", "owner": {"login": ORG}, "private": False,
                      "visibility": "public", "default_branch": "main"}
        self.about.update(about or {})
        self.commit, self.status, self.asked = commit, status, []

    def __call__(self, url):
        self.asked.append(url)
        if self.status != 200:
            return self.status, {}, b""
        answer = {"sha": self.commit} if "/commits/" in url else self.about
        return 200, {}, json.dumps(answer).encode()


def archive(members):
    """Return a .tar.gz of members, each (name, content), (name, None) for a folder or a TarInfo."""
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w:gz") as tar:
        for member in members:
            if isinstance(member, tarfile.TarInfo):
                tar.addfile(member)
                continue
            name, content = member
            info = tarfile.TarInfo(name)
            if content is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
    return held.getvalue()


class Archives:
    """Stands in for open_archive: gives one archive, and keeps what was asked for."""

    def __init__(self, data):
        self.data, self.asked = data, []

    def __call__(self, url):
        self.asked.append(url)
        if isinstance(self.data, Exception):
            raise self.data
        return io.BytesIO(self.data)


def link(name, to, kind=tarfile.SYMTYPE):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, to
    return info


def files(folder):
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())


# --- finding a repository -------------------------------------------------------


def test_a_public_repository_is_found_by_github_s_spelling_and_its_commit():
    github = FakeGitHub()
    assert checkout.find(ORG, "Billing", fetch=github) == ("billing", COMMIT)
    assert github.asked == [
        "https://api.github.com/repos/ExampleOrg/Billing",
        "https://api.github.com/repos/ExampleOrg/billing/commits/main",
    ]


@pytest.mark.parametrize("about", [
    {"private": True}, {"visibility": "internal"}, {"owner": {"login": "SomeoneElse"}}, {"private": None},
])
def test_a_repository_that_is_not_public_or_not_the_organisation_s_is_refused(about):
    with pytest.raises(Unreadable) as refused:
        checkout.find(ORG, "billing", fetch=FakeGitHub(about))
    assert refused.value.reason == "outside"


@pytest.mark.parametrize("status, reason", [(404, "not_found"), (301, "moved"), (429, "rate_limited"),
                                            (500, "unavailable")])
def test_what_github_answers_is_the_reason_a_repository_was_not_found(status, reason):
    with pytest.raises(Unreadable) as refused:
        checkout.find(ORG, "billing", fetch=FakeGitHub(status=status))
    assert refused.value.reason == reason


@pytest.mark.parametrize("name", ["", "..", "a/b", "https://github.com/ExampleOrg/billing", "a b"])
def test_what_is_not_a_repository_s_name_is_not_asked_about(name):
    github = FakeGitHub()
    with pytest.raises(Unreadable):
        checkout.find(ORG, name, fetch=github)
    assert github.asked == []


def test_a_commit_that_is_not_one_is_refused():
    with pytest.raises(Unreadable):
        checkout.find(ORG, "billing", fetch=FakeGitHub(commit="main; rm -rf /"))


# --- copying its files ----------------------------------------------------------


def test_the_files_of_the_commit_are_unpacked_without_the_archive_s_own_folder(tmp_path):
    archives = Archives(archive([
        (TOP, None), (f"{TOP}/README.md", b"# Billing\n"), (f"{TOP}/src", None),
        (f"{TOP}/src/app.py", b"print('hi')\n"),
    ]))
    folder = tmp_path / "billing"
    assert checkout.download(ORG, "billing", COMMIT, folder, open_archive=archives) == 2

    assert files(folder) == ["README.md", "src/app.py"]
    assert (folder / "src" / "app.py").read_bytes() == b"print('hi')\n"
    assert archives.asked == [f"https://codeload.github.com/ExampleOrg/billing/tar.gz/{COMMIT}"]
    assert not (tmp_path / "billing.part").exists()


def test_links_and_what_is_not_a_file_are_left_out(tmp_path):
    fifo = tarfile.TarInfo(f"{TOP}/pipe")
    fifo.type = tarfile.FIFOTYPE
    archives = Archives(archive([
        (f"{TOP}/README.md", b"read me"),
        link(f"{TOP}/secrets", "/proc/self/environ"),
        link(f"{TOP}/up", "../../outside"),
        link(f"{TOP}/hard", f"{TOP}/README.md", tarfile.LNKTYPE),
        fifo,
    ]))
    folder = tmp_path / "billing"
    checkout.download(ORG, "billing", COMMIT, folder, open_archive=archives)

    assert sorted(path.name for path in folder.iterdir()) == ["README.md"]


def test_nothing_is_unpacked_outside_the_folder(tmp_path):
    archives = Archives(archive([
        (f"{TOP}/README.md", b"read me"),
        (f"{TOP}/../../escaped.txt", b"out"),
        (f"{TOP}/a/../../../escaped.txt", b"out"),
        ("/etc/escaped.txt", b"kept in"),
    ]))
    folder = tmp_path / "copies" / "billing"
    checkout.download(ORG, "billing", COMMIT, folder, open_archive=archives)

    assert files(tmp_path) == ["copies/billing/README.md", "copies/billing/etc/escaped.txt"]


def test_too_many_files_is_too_large_and_leaves_no_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(checkout, "MAX_FILES", 2)
    archives = Archives(archive([(f"{TOP}/{number}.txt", b"x") for number in range(3)]))
    with pytest.raises(Unreadable) as refused:
        checkout.download(ORG, "billing", COMMIT, tmp_path / "billing", open_archive=archives)
    assert refused.value.reason == "too_large" and list(tmp_path.iterdir()) == []


def test_files_too_large_once_unpacked_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(checkout, "MAX_UNPACKED_BYTES", 10)
    archives = Archives(archive([(f"{TOP}/big.txt", b"x" * 11)]))
    with pytest.raises(Unreadable) as refused:
        checkout.download(ORG, "billing", COMMIT, tmp_path / "billing", open_archive=archives)
    assert refused.value.reason == "too_large" and list(tmp_path.iterdir()) == []


def test_an_archive_over_the_limit_is_not_read_to_its_end(tmp_path, monkeypatch):
    data = archive([(f"{TOP}/{number}.txt", bytes([number]) * 4000) for number in range(40)])
    monkeypatch.setattr(checkout, "MAX_ARCHIVE_BYTES", 200)
    with pytest.raises(Unreadable) as refused:
        checkout.download(ORG, "billing", COMMIT, tmp_path / "billing", open_archive=Archives(data))
    assert refused.value.reason == "too_large" and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("data", [b"this is not an archive", archive([]), Unreadable("moved")])
def test_what_cannot_be_unpacked_leaves_no_copy(data, tmp_path):
    with pytest.raises(Unreadable):
        checkout.download(ORG, "billing", COMMIT, tmp_path / "billing", open_archive=Archives(data))
    assert list(tmp_path.iterdir()) == []


def test_a_copy_already_there_is_replaced_whole(tmp_path):
    folder = tmp_path / "billing"
    folder.mkdir()
    (folder / "old.txt").write_text("from before", encoding="utf-8")
    checkout.download(ORG, "billing", COMMIT, folder,
                      open_archive=Archives(archive([(f"{TOP}/new.txt", b"now")])))
    assert files(folder) == ["new.txt"]


@pytest.mark.parametrize("name, commit", [("../billing", COMMIT), ("billing", "main"), ("billing", "")])
def test_a_name_or_a_commit_that_is_not_one_is_not_asked_for(name, commit, tmp_path):
    archives = Archives(archive([(f"{TOP}/README.md", b"x")]))
    with pytest.raises(Unreadable):
        checkout.download(ORG, name, commit, tmp_path / "billing", open_archive=archives)
    assert archives.asked == []
